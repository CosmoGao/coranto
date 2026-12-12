from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.providers import SystemSetting
from app.services.ai import cli_handoff
from tests.integration.test_accounts import setup
from tests.integration.test_cli_provider_deletion import runner as runner
from tests.integration.test_v193_provider_lifecycle import CLI, create_provider


@pytest.mark.parametrize("cli_runner_url", ["auth_stub.py"], indirect=True)
@pytest.mark.parametrize(
    "fault",
    [
        "embedding_disabled",
        "commit_failed",
        "lost_reply",
        "offline_before",
        "offline_after",
        "redis_after",
    ],
)
async def test_worker_recovers_authoritative_commit(
    app, new_client, runner, tmp_path, monkeypatch, fault
):
    settings = app.state.settings
    monkeypatch.setattr(settings, "coranto_cli_runner_url", runner.url)
    monkeypatch.setattr(settings, "coranto_cli_runner_token", runner.token)
    async with new_client() as admin:
        assert (await setup(admin)).status_code == 201
        path = await create_provider(admin, "已有订阅", CLI)
        vectors = "/api/v1/admin/embedding-providers"
        created = await admin.post(
            vectors,
            json={
                "name": "向量服务",
                "embedding_model": "embedding-fixture",
                "base_url": "https://fixture.example/v1",
                "is_default": True,
            },
        )
        vectors += "/" + created.json()["id"]
        original = (await admin.get(path)).json()
        auth = path + "/cli-auth"
        assert not (await admin.get(auth + "/status")).json()["authenticated"]
        live = tmp_path / "homes" / original["id"]
        (live / ".codex/auth.json").write_text("original")
        sid = (await admin.post(auth + "/staging", json={"cli_engine": "agy"})).json()["staging_id"]
        stage = live.parent / ".staging" / sid
        assert not (await admin.get(auth + "/status", params={"staging_id": sid})).json()[
            "authenticated"
        ]
        (stage / ".gemini/auth.json").write_text("replacement")
        payload = {
            **CLI,
            "cli_engine": "agy",
            "cli_staging_id": sid,
        }
        committed = fault in {"embedding_disabled", "lost_reply", "offline_after", "redis_after"}
        with monkeypatch.context() as patch:
            if fault == "embedding_disabled":
                prepare = runner.adopt_staging

                async def disable_after_preparing(*args, **kwargs):
                    await prepare(*args, **kwargs)
                    assert (
                        await admin.patch(vectors, json={"is_enabled": False})
                    ).status_code == 200

                patch.setattr(runner, "adopt_staging", disable_after_preparing)
            elif fault == "redis_after":
                patch.setattr(app.state.redis, "delete", AsyncMock(side_effect=ConnectionError()))
            else:
                commit = AsyncSession.commit

                async def interrupt_commit(db):
                    if any(
                        isinstance(row, SystemSetting) and row.key.startswith(cli_handoff.PREFIX)
                        for row in db.new
                    ):
                        if committed:
                            await commit(db)
                        raise AppError(503, "TEST_COMMIT_INTERRUPTED", "模拟提交应答中断")
                    await commit(db)

                patch.setattr(AsyncSession, "commit", interrupt_commit)
            if fault.startswith("offline"):
                patch.setattr(cli_handoff, "reconcile", AsyncMock(side_effect=ConnectionError()))
            response = await admin.patch(path, json=payload)
        assert response.status_code == {
            "embedding_disabled": 200,
            "lost_reply": 200,
            "redis_after": 502,
        }.get(fault, 503), response.text
        if fault.startswith("offline"):
            (backup,) = (live.parent / ".handoffs").glob("*.old")
            assert (backup / ".codex/auth.json").read_text() == "original"
            assert (live / ".gemini/auth.json").read_text() == "replacement"
            assert (await admin.get(auth + "/status")).status_code == 503
        if fault == "redis_after":
            assert response.json()["error"]["code"] == "CLI_HANDOFF_PENDING"
            assert (await runner.request("/v1/handoffs")) == {"handoffs": []}
            assert await app.state.redis.exists(cli_handoff.staging_key(sid))
        if fault.startswith("offline") or fault == "redis_after":
            for _ in range(2):
                await cli_handoff.recover_cli_handoffs_cron(
                    {"settings": settings, "redis": app.state.redis, "sessions": app.state.sessions}
                )
        assert (await runner.request("/v1/handoffs")) == {"handoffs": []}
        assert not list((live.parent / ".handoffs").glob("*.old"))
        assert (await admin.get(auth + "/status")).json()["authenticated"]
        if committed:
            assert (await admin.get(path)).json()["cli_engine"] == "agy"
            assert (live / ".gemini/auth.json").read_text() == "replacement"
            assert not stage.exists() and not await app.state.redis.exists(
                cli_handoff.staging_key(sid)
            )
            assert (await admin.patch(path, json=payload)).status_code == 200
        else:
            assert (await admin.get(path)).json() == original
            assert (live / ".codex/auth.json").read_text() == "original"
            assert (stage / ".gemini/auth.json").read_text() == "replacement"
            assert await app.state.redis.exists(cli_handoff.staging_key(sid))
            assert (await admin.patch(path, json=payload)).status_code == 200
