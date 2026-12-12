import asyncio
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from tests.integration.conftest import ORIGIN
from tests.integration.test_accounts import setup
from tests.integration.test_cli_provider_deletion import runner as runner
from tests.integration.test_cli_provider_deletion import start_login
from tests.integration.test_reader import PROVIDERS
from tests.integration.test_v193_provider_lifecycle import CLI, HTTP, create_provider


@pytest.mark.parametrize("cli_runner_url", ["auth_stub.py"], indirect=True)
@pytest.mark.parametrize("make_default", [False, True], ids=["regular", "default"])
async def test_conflicting_http_name_preserves_original_login(
    app, runner, tmp_path, make_default, monkeypatch
):
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url=ORIGIN,
        headers={"Origin": ORIGIN},
    ) as admin:
        assert (await setup(admin)).status_code == 201
        http = {
            "name": "已有 HTTP 服务",
            "provider_type": "openai_compatible",
            "base_url": "https://fixture.example/v1",
            "light_model": "fixture",
            "reasoning_model": "fixture",
        }
        existing = await admin.post(PROVIDERS, json={**http, "is_default": True})
        assert existing.status_code == 201
        target, session = await start_login(admin, "原 CLI 服务", "codex")
        path = f"{PROVIDERS}/{target}"
        home = tmp_path / "homes" / target
        (home / "approve").touch()
        async with asyncio.timeout(8):
            events = await admin.get(f"{path}/cli-auth/sessions/{session}/events")
        assert '"authenticated"' in events.text
        assert (home / ".codex/auth.json").is_file()

        prepare = AsyncMock(wraps=runner.adopt_staging)
        monkeypatch.setattr(runner, "adopt_staging", prepare)
        failed = await admin.patch(path, json={**http, "is_default": make_default})
        original = (await admin.get(path)).json()
        assert original["name"] == "原 CLI 服务" and original["provider_type"] == "cli_native"
        status = (await admin.get(path + "/cli-auth/status")).json()
        assert (failed.status_code, status["authenticated"]) == (409, True)
        assert failed.json()["error"]["code"] == "CONFLICT"
        prepare.assert_not_awaited()
        assert (home / ".codex/auth.json").is_file()
        assert (await admin.get(f"{PROVIDERS}/{existing.json()['id']}")).json()["is_default"]

        retried = await admin.patch(
            path, json={**http, "name": "可用名称", "is_default": make_default}
        )
        assert retried.status_code == 200 and retried.json()["is_default"] == make_default
        prepare.assert_awaited_once()
        assert not home.exists()


async def test_concurrent_name_claim_while_runner_cleans_up(app, new_client, monkeypatch):
    entered, release = asyncio.Event(), asyncio.Event()

    async def hold_cleanup(*args, **kwargs):
        entered.set()
        await release.wait()

    prepare = AsyncMock(side_effect=hold_cleanup)
    monkeypatch.setattr(app.state.cli_runner, "adopt_staging", prepare)
    monkeypatch.setattr(app.state.cli_runner, "resolve_handoff", AsyncMock())
    async with new_client() as admin:
        assert (await setup(admin)).status_code == 201
        first = await create_provider(admin, "先切换", CLI)
        second = await create_provider(admin, "后切换", CLI)
        unrelated = await create_provider(admin, "独立服务", HTTP)
        target = {**HTTP, "name": "新名称", "is_default": True}
        async with asyncio.timeout(10), asyncio.TaskGroup() as group:
            converting = group.create_task(admin.patch(first, json=target))
            await entered.wait()
            try:
                creating = group.create_task(
                    admin.post(
                        PROVIDERS,
                        json={**target, "light_model": "fixture", "reasoning_model": "fixture"},
                    )
                )
                renaming = group.create_task(admin.patch(second, json=target))
                assert (await admin.delete(unrelated)).status_code == 204
                done, _ = await asyncio.wait({creating, renaming}, timeout=0.2)
                assert not done
            finally:
                release.set()
        assert converting.result().status_code == 200
        assert creating.result().status_code == renaming.result().status_code == 409
        assert (await admin.get(second)).json()["provider_type"] == "cli_native"
        prepare.assert_awaited_once()
