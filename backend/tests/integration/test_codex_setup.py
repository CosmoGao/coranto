import asyncio
import json

import pytest

from tests.integration.test_cli_provider_deletion import runner as runner
from tests.integration.test_reader import PROVIDERS
from tests.integration.test_sources import accounts


@pytest.mark.parametrize("cli_runner_url", ["auth_stub.py"], indirect=True)
async def test_codex_setup_catalog_and_probe(app, new_client, runner, tmp_path, monkeypatch):
    monkeypatch.setattr(app.state.settings, "coranto_cli_runner_url", runner.url)
    monkeypatch.setattr(app.state.settings, "coranto_cli_runner_token", runner.token)
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        setup = PROVIDERS + "/codex-setup"
        assert (await member.post(setup)).status_code == 403
        first, second = [(await admin.post(setup)).json() for _ in range(2)]
        target = first["id"]
        path = f"{PROVIDERS}/{target}"
        assert not first["is_enabled"] and not first["is_default"]
        assert first["light_model"] == first["reasoning_model"] == ""
        assert (await admin.post(path + "/test")).status_code == 422
        assert (await admin.patch(path, json={"is_enabled": True})).status_code == 422
        selection = {"light_model": "fixture-fast", "reasoning_model": "fixture-deep"}
        assert (await admin.patch(path, json=selection)).status_code == 401
        request = {"provider_type": "cli_native", "cli_engine": "codex"}
        catalog = PROVIDERS + "/models"
        assert (await admin.post(catalog, json=request)).status_code == 422
        request["provider_id"] = target
        assert (await admin.post(catalog, json=request)).status_code == 401

        for provider in (first, second):
            provider_id = provider["id"]
            auth = f"{PROVIDERS}/{provider_id}/cli-auth"
            session = (await admin.post(auth + "/sessions", json={})).json()["session_id"]
            home = tmp_path / "homes" / provider_id
            (home / "approve").touch()
            async with asyncio.timeout(8):
                events = await admin.get(f"{auth}/sessions/{session}/events")
            assert '"authenticated"' in events.text
            assert (await admin.get(auth + "/status")).json()["authenticated"]
            slugs = list(selection.values()) if provider is first else ["another-account"]
            entries = [{"slug": slug, "visibility": "list"} for slug in slugs]
            entries += [entries[0], {"slug": "internal", "visibility": "hide"}]
            (home / ".codex/fixture-models.json").write_text(json.dumps({"models": entries}))

        assert (await admin.post(catalog, json=request)).json() == {
            "models": list(selection.values())
        }
        other = {**request, "provider_id": second["id"]}
        assert (await admin.post(catalog, json=other)).json() == {"models": ["another-account"]}
        home = tmp_path / "homes" / target
        model_file = home / ".codex/fixture-models.json"
        model_file.unlink()
        assert (await admin.post(catalog, json=request)).status_code == 502
        # 上游离线时 CLI 仍成功输出内置目录，业务调用原有的缓存应保留。
        cache = home / ".codex/models_cache.json"
        assert json.loads(cache.read_bytes())["models"][0]["slug"] == "fixture-fast"
        model_file.write_text("invalid")
        assert (await admin.post(catalog, json=request)).status_code == 502
        model_file.write_text('{"models":[{"slug":"fixture-new","visibility":"list"}]}')
        assert (await admin.post(catalog, json=request)).json() == {"models": ["fixture-new"]}

        response = await admin.patch(path, json={**selection, "name": "已配置", "is_enabled": True})
        assert response.status_code == 200 and response.json()["id"] == target
        assert (await admin.get(path)).json()["light_model"] == selection["light_model"]
        response = await admin.post(path + "/test")
        assert response.status_code == 200, response.text
        assert (home / "probe-model").read_text() == selection["light_model"]
        (home / "revoked").touch()
        assert (await admin.get(path + "/cli-auth/status")).json()["authenticated"]
        rejected = await admin.post(catalog, json=request)
        assert (
            rejected.status_code == 401 and rejected.json()["error"]["code"] == "CLI_AUTH_REQUIRED"
        )
        assert (home / ".codex/auth.json").is_file()
        assert not (await admin.get(path + "/cli-auth/status")).json()["authenticated"]
        assert (await admin.post(catalog, json=other)).json() == {"models": ["another-account"]}
        (home / "approve").unlink()
        retry = await admin.post(path + "/cli-auth/sessions", json={"mode": "device"})
        assert retry.status_code == 201, retry.text
        assert not (await admin.get(path + "/cli-auth/status")).json()["authenticated"]
        (home / "revoked").unlink()
        (home / "approve").touch()
        async with asyncio.timeout(8):
            events = await admin.get(
                f"{path}/cli-auth/sessions/{retry.json()['session_id']}/events"
            )
        assert '"authenticated"' in events.text
        assert (await admin.post(catalog, json=request)).json() == {"models": ["fixture-new"]}
        await admin.post(path + "/cli-auth/logout")
        assert (await admin.post(catalog, json=request)).status_code == 401
