import json
import secrets

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.errors import AppError
from app.schemas.ai import SharedQuotaUpdate
from app.services.system_settings_service import (
    MAX_SHARED_QUOTA,
    env_default_shared_quota,
    parse_shared_quota_record,
    validate_shared_quota_update,
)


def _settings(shared_quota: int = 2_000_000) -> Settings:
    return Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://coranto:fixture@localhost:5432/coranto",
        coranto_secret_key=secrets.token_urlsafe(32),
        coranto_shared_daily_token_quota=shared_quota,
    )


def test_settings_shared_quota_bounds():
    assert _settings(0).coranto_shared_daily_token_quota == 0
    assert _settings(MAX_SHARED_QUOTA).coranto_shared_daily_token_quota == MAX_SHARED_QUOTA
    with pytest.raises(ValidationError):
        _settings(-1)
    with pytest.raises(ValidationError):
        _settings(MAX_SHARED_QUOTA + 1)


@pytest.mark.parametrize(
    "payload",
    [
        {"mode": "limited", "daily_token_quota": True},
        {"mode": "limited", "daily_token_quota": False},
        {"mode": "limited", "daily_token_quota": "1000"},
        {"mode": "limited", "daily_token_quota": 1.5},
        {"mode": "limited", "daily_token_quota": 1.0},
        {"mode": "limited", "daily_token_quota": -1},
        {"mode": "limited", "daily_token_quota": MAX_SHARED_QUOTA + 1},
        {"mode": "invalid", "daily_token_quota": 100},
        {"mode": "unlimited", "extra": 1},
    ],
)
def test_shared_quota_schema_rejects_invalid_types_bounds_and_extra_fields(payload):
    with pytest.raises(ValidationError):
        SharedQuotaUpdate.model_validate_json(json.dumps(payload))


@pytest.mark.parametrize(
    "payload",
    [
        {"mode": "limited"},
        {"mode": "limited", "daily_token_quota": None},
        {"mode": "limited", "daily_token_quota": 0},
        {"mode": "unlimited", "daily_token_quota": 0},
        {"mode": "unlimited", "daily_token_quota": 100},
        {"mode": "disabled", "daily_token_quota": 1},
        {"mode": "disabled", "daily_token_quota": 200},
    ],
)
def test_shared_quota_cross_field_validation_errors(payload):
    data = SharedQuotaUpdate.model_validate(payload)
    with pytest.raises(AppError) as exc_info:
        validate_shared_quota_update(data)
    error = exc_info.value
    assert error.status == 422
    assert error.code == "VALIDATION_ERROR"
    assert "daily_token_quota" in error.details.get("fields", {})


def test_shared_quota_valid_updates_and_parsing():
    assert validate_shared_quota_update(SharedQuotaUpdate(mode="limited", daily_token_quota=1)) == (
        "limited",
        1,
    )
    assert validate_shared_quota_update(
        SharedQuotaUpdate(mode="limited", daily_token_quota=MAX_SHARED_QUOTA)
    ) == ("limited", MAX_SHARED_QUOTA)
    assert validate_shared_quota_update(SharedQuotaUpdate(mode="unlimited")) == ("unlimited", None)
    assert validate_shared_quota_update(SharedQuotaUpdate(mode="disabled")) == ("disabled", 0)
    assert validate_shared_quota_update(
        SharedQuotaUpdate(mode="disabled", daily_token_quota=0)
    ) == ("disabled", 0)

    env_limited = _settings(1_500_000)
    env_disabled = _settings(0)
    assert env_default_shared_quota(env_limited) == ("limited", 1_500_000)
    assert env_default_shared_quota(env_disabled) == ("disabled", 0)

    assert parse_shared_quota_record(None, env_limited) == ("limited", 1_500_000, "environment")
    assert parse_shared_quota_record(None, env_disabled) == ("disabled", 0, "environment")
    assert parse_shared_quota_record(
        {"mode": "limited", "daily_token_quota": 500}, env_disabled
    ) == ("limited", 500, "database")
    assert parse_shared_quota_record(
        {"mode": "unlimited", "daily_token_quota": None}, env_limited
    ) == ("unlimited", None, "database")
    assert parse_shared_quota_record({"mode": "disabled", "daily_token_quota": 0}, env_limited) == (
        "disabled",
        0,
        "database",
    )
    # 容错：异常记录优雅回退到环境变量默认。
    assert parse_shared_quota_record({"mode": "limited", "daily_token_quota": 0}, env_limited) == (
        "limited",
        1_500_000,
        "environment",
    )
    assert parse_shared_quota_record(
        {"mode": "limited", "daily_token_quota": True}, env_limited
    ) == ("limited", 1_500_000, "environment")
