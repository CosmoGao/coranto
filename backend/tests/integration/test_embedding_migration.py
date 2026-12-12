"""在每个测试的独立数据库中用真实 Alembic 命令验证 0019 升级。"""

import asyncio
import os
import secrets
import sys
from uuid import uuid4

import pytest
from sqlalchemy import select, text

from app.core.crypto import CredentialCipher, credential_aad
from app.models.providers import EmbeddingProvider, LLMProvider, LLMUsageLog
from app.services.ai.embedding_provider import saved_embedding_api_key

OLD = "0019_cli_native_providers"
NEW = "0020_independent_embedding_providers"


async def migrate(app, command, revision, *, previous="", success=True):
    settings = app.state.settings
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "alembic",
        command,
        revision,
        env={
            **os.environ,
            "DATABASE_URL": settings.database_url.get_secret_value(),
            "CORANTO_SECRET_KEY": settings.coranto_secret_key.get_secret_value(),
            "CORANTO_SECRET_KEY_PREVIOUS": previous,
        },
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await process.communicate()
    assert (process.returncode == 0) == success, (out + err).decode(errors="replace")
    await app.state.engine.dispose()


@pytest.mark.parametrize(
    "mode", ["http", "cli", "non_default", "none", "disabled", "inactive_default", "rotate"]
)
async def test_upgrade_preserves_credentials_defaults_and_history(app, mode):
    await migrate(app, "downgrade", OLD)
    settings = app.state.settings
    previous = secrets.token_urlsafe(32) if mode == "rotate" else ""
    cipher = (
        CredentialCipher(previous.encode())
        if previous
        else CredentialCipher.from_settings(settings)
    )
    source, cli, other = uuid4(), uuid4(), uuid4()
    key = secrets.token_urlsafe(24)
    encrypted = cipher.encrypt(
        key.encode(), aad=credential_aad("llm_providers", source, "encrypted_api_key")
    )
    async with app.state.engine.begin() as db:
        await db.execute(
            text("""
            INSERT INTO llm_providers (id, name, base_url, light_model, reasoning_model,
                embedding_model, is_enabled, is_default, encrypted_api_key, credential_updated_at)
            VALUES (:source, '旧服务', 'https://fixture.example/v1', 'a', 'b',
                :model, :enabled, :active, :encrypted, now()),
                (:other, '其他服务', 'https://other.example/v1', 'a', 'b',
                :other_model, false, false, NULL, NULL)
        """),
            dict(
                source=source,
                other=other,
                model=" " if mode == "none" else "  vec  ",
                other_model=None if mode == "none" else "another",
                enabled=mode not in {"disabled", "inactive_default"},
                active=mode in {"http", "rotate", "inactive_default"},
                encrypted=encrypted,
            ),
        )
        await db.execute(
            text("""
            INSERT INTO llm_providers (id, name, provider_type, cli_engine, light_model,
                reasoning_model, embedding_provider_id, is_default)
            VALUES (:cli, '订阅', 'cli_native', 'codex', 'a', 'b', :source, :active)
        """),
            dict(cli=cli, source=source, active=mode in {"cli", "disabled"}),
        )
        await db.execute(
            text("""
            INSERT INTO llm_usage_logs (id, provider_id, billed_scope, task_type, model_tier,
                model_name, total_tokens, status)
            VALUES (gen_random_uuid(), :source, 'system_shared', 'embed',
                    'embedding', 'vec', 17, 'ok')
        """),
            {"source": source},
        )

    if previous:
        await migrate(app, "upgrade", NEW, success=False)
        async with app.state.engine.connect() as db:
            assert await db.scalar(text("SELECT version_num FROM alembic_version")) == OLD
            assert await db.scalar(text("SELECT to_regclass('embedding_providers')")) is None

    await migrate(app, "upgrade", NEW, previous=previous)
    async with app.state.sessions() as db:
        assert set(await db.scalars(select(LLMProvider.id))) == {source, cli, other}
        log = (await db.scalars(select(LLMUsageLog))).one()
        assert (log.provider_id, log.embedding_provider_id, log.total_tokens) == (source, None, 17)
        assert log.task_type == "embed" and log.model_tier == "embedding"
        rows = {row.name: row for row in await db.scalars(select(EmbeddingProvider))}
        if mode == "none":
            assert not rows
            return
        assert set(rows) == {"旧服务", "其他服务"}
        old = await db.get(LLMProvider, source)
        assert old.encrypted_api_key == encrypted
        row = rows["旧服务"]
        assert row.id != source and row.id.version == 7
        assert row.embedding_model == "vec" and row.base_url == old.base_url
        assert (row.credential_updated_at, row.created_at, row.updated_at) == (
            old.credential_updated_at,
            old.created_at,
            old.updated_at,
        )
        assert row.is_enabled == (mode not in {"disabled", "inactive_default"})
        assert row.is_default == (mode in {"http", "cli", "rotate"})
        assert not rows["其他服务"].is_default and not rows["其他服务"].is_enabled
        assert row.encrypted_api_key != encrypted
        assert saved_embedding_api_key(row, settings) == key
    if mode == "http":
        await migrate(app, "downgrade", OLD, success=False)
        async with app.state.engine.connect() as db:
            assert await db.scalar(text("SELECT version_num FROM alembic_version")) == NEW
            assert await db.scalar(text("SELECT count(*) FROM embedding_providers")) == 2
