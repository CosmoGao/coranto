"""待配置服务在选模后遇到订阅到期，仍应保持待配置。"""

from unittest.mock import AsyncMock

import pytest

from app.services.ai.cli_runner_client import error
from tests.integration.test_accounts import setup
from tests.integration.test_reader import PROVIDERS


@pytest.mark.parametrize("engine", ["codex", "grok_build", "codebuddy", "agy"])
async def test_pending_provider_first_save(app, new_client, monkeypatch, engine):
    subscription_active = True

    async def runner_reply(path, *args, **kwargs):
        if path == f"/v1/providers/{provider_id}/status?engine={engine}":
            return {"installed": True, "authenticated": True}
        if path == f"/v1/providers/{provider_id}/models?engine={engine}":
            if subscription_active:
                return {"models": ["account-light", "account-deep"]}
            raise error("CLI_AUTH_REQUIRED")
        raise AssertionError(path)

    monkeypatch.setattr(app.state.cli_runner, "request", AsyncMock(side_effect=runner_reply))
    async with new_client() as admin:
        assert (await setup(admin)).status_code == 201
        draft = await admin.post(PROVIDERS + "/cli-setup", json={"cli_engine": engine})
        assert draft.status_code == 201
        provider_id = draft.json()["id"]
        path = f"{PROVIDERS}/{provider_id}"
        catalog_request = {
            "provider_id": provider_id,
            "provider_type": "cli_native",
            "cli_engine": engine,
        }
        catalog = await admin.post(PROVIDERS + "/models", json=catalog_request)
        assert catalog.json()["models"] == ["account-light", "account-deep"]
        subscription_active = False
        selection = {
            "light_model": "account-light",
            "reasoning_model": "manual-model",
            "is_enabled": True,
        }
        saved = await admin.patch(path, json=selection)
        record = (await admin.get(path)).json()
        catalog_after = await admin.post(PROVIDERS + "/models", json=catalog_request)
        result = (saved.status_code, record["is_enabled"], catalog_after.status_code)
        assert result == (401, False, 401)
        assert saved.json()["error"]["code"] == "CLI_AUTH_REQUIRED"
        assert record == draft.json()

        subscription_active = True
        retry = await admin.patch(path, json=selection)
        assert retry.status_code == 200
        record = (await admin.get(path)).json()
        assert {key: record[key] for key in selection} == selection
