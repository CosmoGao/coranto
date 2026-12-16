import json
import secrets
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.errors import AppError
from app.core.timezone import (
    DEFAULT_QUOTA_TIMEZONE,
    MAX_TIMEZONE_LENGTH,
    current_day_bounds_utc,
    format_utc_offset,
    local_day_end_utc,
    local_day_start_utc,
    validate_iana_timezone,
)
from app.schemas.ai import QuotaTimezoneUpdate
from app.services.system_settings_service import (
    env_default_quota_timezone,
    parse_quota_timezone_record,
    validate_quota_timezone_update,
)


def _settings(*, coranto_quota_timezone: str = "", tz: str = "") -> Settings:
    return Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://coranto:fixture@localhost:5432/coranto",
        coranto_secret_key=secrets.token_urlsafe(32),
        coranto_quota_timezone=coranto_quota_timezone,
        tz=tz,
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Asia/Shanghai", "Asia/Shanghai"),
        ("  Asia/Shanghai  ", "Asia/Shanghai"),
        ("UTC", "UTC"),
        ("Etc/UTC", "Etc/UTC"),
        ("Asia/Tokyo", "Asia/Tokyo"),
        ("Asia/Singapore", "Asia/Singapore"),
        ("Asia/Kathmandu", "Asia/Kathmandu"),
        ("America/New_York", "America/New_York"),
        ("America/Los_Angeles", "America/Los_Angeles"),
        ("America/Havana", "America/Havana"),
        ("America/Santiago", "America/Santiago"),
        ("America/Argentina/Buenos_Aires", "America/Argentina/Buenos_Aires"),
        ("Europe/London", "Europe/London"),
        ("Africa/Cairo", "Africa/Cairo"),
        ("Australia/Sydney", "Australia/Sydney"),
        ("Pacific/Auckland", "Pacific/Auckland"),
        ("Atlantic/Reykjavik", "Atlantic/Reykjavik"),
        ("Indian/Maldives", "Indian/Maldives"),
        ("Antarctica/McMurdo", "Antarctica/McMurdo"),
        ("Arctic/Longyearbyen", "Arctic/Longyearbyen"),
    ],
)
def test_validate_iana_timezone_accepts_standard_iana_names(raw: str, expected: str):
    assert validate_iana_timezone(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "A" * (MAX_TIMEZONE_LENGTH + 1),
        "+08:00",
        "-05:00",
        "UTC+8",
        "GMT+8",
        "Etc/GMT+8",
        "Etc/GMT-8",
        "CST",
        "EST",
        "PST",
        "CET",
        "GMT",
        "PRC",
        "asia/shanghai",
        "utc",
        "localtime",
        "Factory",
        "posix/Asia/Shanghai",
        "right/Asia/Shanghai",
        "Asia/ Shanghai",
        "Asia/Not_A_City",
        "Mars/Phobos",
        "../Asia/Shanghai",
    ],
)
def test_validate_iana_timezone_rejects_invalid_names(raw: str):
    with pytest.raises(ValueError):
        validate_iana_timezone(raw)


def test_format_utc_offset_supports_fixed_half_quarter_and_dst_zones():
    winter = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)
    summer = datetime(2026, 7, 15, 12, 0, 0, tzinfo=UTC)

    assert format_utc_offset(ZoneInfo("Asia/Shanghai"), winter) == "+08:00"
    assert format_utc_offset(ZoneInfo("UTC"), winter) == "+00:00"
    assert format_utc_offset(ZoneInfo("Etc/UTC"), winter) == "+00:00"
    assert format_utc_offset(ZoneInfo("America/New_York"), winter) == "-05:00"
    assert format_utc_offset(ZoneInfo("America/New_York"), summer) == "-04:00"
    assert format_utc_offset(ZoneInfo("Europe/London"), winter) == "+00:00"
    assert format_utc_offset(ZoneInfo("Europe/London"), summer) == "+01:00"
    assert format_utc_offset(ZoneInfo("Asia/Kathmandu"), winter) == "+05:45"


def test_beijing_early_morning_window_day_bounds():
    tz = ZoneInfo("Asia/Shanghai")
    # 北京时间 2026-06-16 02:30:00（UTC 仍为 2026-06-15 18:30:00）
    now = datetime(2026, 6, 15, 18, 30, 0, tzinfo=UTC)
    today, start_utc, end_utc = current_day_bounds_utc(tz, now=now)
    assert today == date(2026, 6, 16)
    assert start_utc == datetime(2026, 6, 15, 16, 0, 0, tzinfo=UTC)
    assert end_utc == datetime(2026, 6, 16, 16, 0, 0, tzinfo=UTC)
    assert end_utc - start_utc == timedelta(hours=24)


@pytest.mark.parametrize(
    ("tz_name", "day", "expected_hours"),
    [
        # 美国夏令时：23 小时春跳与 25 小时秋拨
        ("America/New_York", date(2026, 3, 8), 23),
        ("America/New_York", date(2026, 11, 1), 25),
        # 英国夏令时：23 小时春跳与 25 小时秋拨
        ("Europe/London", date(2026, 3, 29), 23),
        ("Europe/London", date(2026, 10, 25), 25),
        # 午夜跳时区（00:00 -> 01:00 春跳与秋拨，采用历史固定年份避免各国政策变动差异）
        ("America/Havana", date(2025, 3, 9), 23),
        ("America/Havana", date(2025, 11, 2), 25),
        ("America/Santiago", date(2025, 9, 7), 23),
        ("America/Santiago", date(2025, 4, 5), 25),
    ],
)
def test_dst_day_bounds_are_exact_and_seamless(tz_name: str, day: date, expected_hours: int):
    tz = ZoneInfo(tz_name)
    prev_day = day - timedelta(days=1)
    next_day = day + timedelta(days=1)

    prev_end = local_day_end_utc(prev_day, tz)
    start = local_day_start_utc(day, tz)
    end = local_day_end_utc(day, tz)
    next_start = local_day_start_utc(next_day, tz)

    assert start is not None and end is not None
    assert prev_end == start
    assert end == next_start
    assert end - start == timedelta(hours=expected_hours)

    # 验证半开区间 [start, end) 边界前后 1 微秒精确归属相邻自然日
    assert (start - timedelta(microseconds=1)).astimezone(tz).date() == prev_day
    assert start.astimezone(tz).date() == day
    assert (end - timedelta(microseconds=1)).astimezone(tz).date() == day
    assert end.astimezone(tz).date() == next_day


def test_extreme_date_bounds_avoid_overflow():
    shanghai = ZoneInfo("Asia/Shanghai")
    utc = ZoneInfo("UTC")
    new_york = ZoneInfo("America/New_York")

    # 正偏移时区 0001-01-01 转 UTC 溢出，优雅返回 None 而不抛异常
    assert local_day_start_utc(date.min, shanghai) is None
    assert local_day_end_utc(date.min, shanghai) is not None
    assert local_day_start_utc(date.min, utc) == datetime(1, 1, 1, 0, 0, 0, tzinfo=UTC)
    assert local_day_start_utc(date.min, new_york) is not None

    # 9999-12-31 结束边界优雅返回 None
    for tz in (shanghai, utc, new_york):
        assert local_day_start_utc(date.max, tz) is not None
        assert local_day_end_utc(date.max, tz) is None


def test_settings_quota_timezone_priority_and_startup_validation():
    assert env_default_quota_timezone(_settings()) == DEFAULT_QUOTA_TIMEZONE
    assert env_default_quota_timezone(_settings(tz="UTC")) == "UTC"
    assert (
        env_default_quota_timezone(_settings(coranto_quota_timezone="America/New_York", tz="UTC"))
        == "America/New_York"
    )
    # 显式配置 CORANTO_QUOTA_TIMEZONE 时不校验 TZ
    assert (
        env_default_quota_timezone(_settings(coranto_quota_timezone="Asia/Shanghai", tz="CST-8"))
        == "Asia/Shanghai"
    )
    # 环境变量为非法值时启动早校验拒绝
    with pytest.raises(ValidationError):
        _settings(coranto_quota_timezone="UTC+8")
    with pytest.raises(ValidationError):
        _settings(tz="CST-8")
    with pytest.raises(ValidationError):
        _settings(tz="asia/shanghai")


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"timezone": None},
        {"timezone": 8},
        {"timezone": True},
        {"timezone": "A" * (MAX_TIMEZONE_LENGTH + 1)},
        {"timezone": "Asia/Shanghai", "extra": "unexpected"},
    ],
)
def test_quota_timezone_schema_rejects_invalid_types_length_and_extra(payload: dict):
    with pytest.raises(ValidationError):
        QuotaTimezoneUpdate.model_validate_json(json.dumps(payload))


def test_quota_timezone_update_validation_and_record_parsing():
    assert validate_quota_timezone_update(QuotaTimezoneUpdate(timezone="  UTC  ")) == "UTC"
    with pytest.raises(AppError) as exc_info:
        validate_quota_timezone_update(QuotaTimezoneUpdate(timezone="UTC+8"))
    assert exc_info.value.status == 422
    assert exc_info.value.code == "VALIDATION_ERROR"
    assert "timezone" in exc_info.value.details.get("fields", {})

    env_tokyo = _settings(coranto_quota_timezone="Asia/Tokyo")
    assert parse_quota_timezone_record(None, env_tokyo) == ("Asia/Tokyo", "environment")
    assert parse_quota_timezone_record({"timezone": "Europe/London"}, env_tokyo) == (
        "Europe/London",
        "database",
    )
    # 容错：异常记录优雅回退至环境变量默认
    assert parse_quota_timezone_record({"timezone": "UTC+8"}, env_tokyo) == (
        "Asia/Tokyo",
        "environment",
    )
    assert parse_quota_timezone_record({"timezone": 123}, env_tokyo) == (
        "Asia/Tokyo",
        "environment",
    )
