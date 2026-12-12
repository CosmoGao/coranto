import asyncio
from unittest.mock import ANY, AsyncMock
from uuid import UUID

import pytest

from tests.integration.test_accounts import setup
from tests.integration.test_reader import PROVIDERS


async def create_provider(admin, name, fields):
    result = await admin.post(
        PROVIDERS,
        json={"name": name, "light_model": "fixture", "reasoning_model": "fixture", **fields},
    )
    assert result.status_code == 201
    return f"{PROVIDERS}/{result.json()['id']}"


CLI = {"provider_type": "cli_native", "cli_engine": "codex"}
HTTP = {"provider_type": "openai_compatible", "base_url": "https://fixture.example/v1"}


@pytest.mark.asyncio
async def test_original_cli_cleanup_after_changing_type(app, new_client, monkeypatch):
    prepare, finish = AsyncMock(), AsyncMock()
    monkeypatch.setattr(app.state.cli_runner, "adopt_staging", prepare)
    monkeypatch.setattr(app.state.cli_runner, "resolve_handoff", finish)
    async with new_client() as admin:
        assert (await setup(admin)).status_code == 201
        path = await create_provider(admin, "接入类型验收", CLI)
        converted = await admin.patch(path, json=HTTP)
        assert converted.status_code == 200
        pid = UUID(path.split("/")[-1])
        prepare.assert_awaited_once_with(pid, None, None, "codex", handoff_id=ANY)
        finish.assert_awaited_once_with(
            pid, prepare.await_args.kwargs["handoff_id"], committed=True
        )
        deleted = await admin.delete(path)
        assert deleted.status_code == 204
        assert prepare.await_count == finish.await_count == 1


@pytest.mark.parametrize("convert", [False, True], ids=["delete", "convert"])
async def test_http_deletion_during_cli_cleanup(app, new_client, monkeypatch, convert):
    entered, released = asyncio.Event(), asyncio.Event()

    async def slow_runner(*args, **kwargs):
        entered.set()
        await released.wait()

    monkeypatch.setattr(app.state.cli_runner, "adopt_staging" if convert else "logout", slow_runner)
    monkeypatch.setattr(app.state.cli_runner, "resolve_handoff", AsyncMock())
    async with new_client() as admin:
        assert (await setup(admin)).status_code == 201
        cli = await create_provider(admin, "原生服务", {**CLI, "is_default": True})
        http = await create_provider(admin, "独立 HTTP 服务", HTTP)
        async with asyncio.timeout(10), asyncio.TaskGroup() as group:
            change = group.create_task(
                admin.patch(cli, json=HTTP) if convert else admin.delete(cli)
            )
            try:
                await entered.wait()
                login = group.create_task(admin.post(cli + "/cli-auth/sessions", json={}))
                edit = group.create_task(admin.patch(cli, json={"name": "可编辑的服务"}))
                promoted = await admin.patch(http, json={"is_default": True})
                assert promoted.status_code == 200 and promoted.json()["is_default"]
                http_deletion = group.create_task(admin.delete(http))
                await asyncio.wait_for(http_deletion, timeout=1)
                assert http_deletion.result().status_code == 204
                assert not login.done() and not edit.done()
            finally:
                released.set()
        assert change.result().status_code == (200 if convert else 204)
        assert login.result().status_code == (422 if convert else 404)
        assert edit.result().status_code == (200 if convert else 404)
        if convert:
            assert not change.result().json()["is_default"]
            assert edit.result().json()["provider_type"] == "openai_compatible"
