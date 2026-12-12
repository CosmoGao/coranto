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
        values = {**selection, "name": "已配置", "is_enabled": True}
        failed = await admin.patch(path, json=values)
        assert (
            failed.status_code == 502 and failed.json()["error"]["code"] == "CLI_EXECUTION_FAILED"
        )
        assert (await admin.get(path)).json() == first
        assert (await admin.get(path + "/cli-auth/status")).json()["authenticated"]
        # 上游离线时 CLI 仍成功输出内置目录，业务调用原有的缓存应保留。
        cache = home / ".codex/models_cache.json"
        assert json.loads(cache.read_bytes())["models"][0]["slug"] == "fixture-fast"
        model_file.write_text("invalid")
        assert (await admin.post(catalog, json=request)).status_code == 502
        model_file.write_text('{"models":[{"slug":"fixture-new","visibility":"list"}]}')
        assert (await admin.post(catalog, json=request)).json() == {"models": ["fixture-new"]}

        response = await admin.patch(path, json=values)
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


@pytest.mark.parametrize("cli_runner_url", ["auth_stub.py"], indirect=True)
async def test_cli_setup_for_each_engine(app, new_client, runner, tmp_path):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        setup = PROVIDERS + "/cli-setup"
        for engine, cred in (
            ("codex", ".codex/auth.json"),
            ("agy", ".gemini/auth.json"),
            ("codebuddy", ".local/share/CodeBuddyExtension/Data/Public/auth/stub.info"),
            ("grok_build", ".grok/auth.json"),
        ):
            body = {"cli_engine": engine}
            assert (await member.post(setup, json=body)).status_code == 403
            response = await admin.post(setup, json=body)
            assert response.status_code == 201
            provider = response.json()
            path = PROVIDERS + "/" + provider["id"]
            assert not provider["is_enabled"] and not provider["is_default"]
            assert provider["light_model"] == provider["reasoning_model"] == ""
            assert (await admin.post(path + "/test")).status_code == 422
            models = PROVIDERS + "/models"
            request = {"provider_type": "cli_native", **body}
            assert (await admin.post(models, json=request)).status_code == 422
            request["provider_id"] = provider["id"]
            other = "agy" if engine == "codex" else "codex"
            assert (
                await admin.post(models, json={**request, "cli_engine": other})
            ).status_code == 422
            assert (await admin.post(models, json=request)).status_code == 401
            values = {
                "light_model": "fixture-model",
                "reasoning_model": "manual",
                "is_enabled": True,
            }
            assert (await admin.patch(path, json=values)).status_code == 401
            home = tmp_path / "homes" / provider["id"]
            credential = home / cred
            credential.parent.mkdir(parents=True, exist_ok=True)
            credential.write_text("{}")
            if engine == "codex":
                (credential.parent / "fixture-models.json").write_text(
                    '{"models":[{"slug":"fixture-model","visibility":"list"}]}'
                )
            assert (await admin.post(models, json=request)).json() == {"models": ["fixture-model"]}
            assert (await admin.patch(path, json=values)).status_code == 200
            assert (await admin.delete(path)).status_code == 204 and not home.exists()


@pytest.mark.parametrize("cli_runner_url", ["auth_stub.py"], indirect=True)
@pytest.mark.parametrize("source", ["openai_compatible", "cli_native"])
@pytest.mark.parametrize("save", [False, True], ids=["discard", "save"])
async def test_staged_login(app, new_client, runner, tmp_path, source, save, monkeypatch):
    monkeypatch.setattr(app.state.settings, "coranto_cli_runner_url", runner.url)
    monkeypatch.setattr(app.state.settings, "coranto_cli_runner_token", runner.token)
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        body = {
            "name": "原服务",
            "light_model": "before",
            "reasoning_model": "old-deep",
            "provider_type": source,
        }
        if source == "cli_native":
            body["cli_engine"] = "agy"
        else:
            body["base_url"] = "https://fixture.example/v1"
            body["api_key"] = "http-fixture-key"
        original = (await admin.post(PROVIDERS, json=body)).json()
        assert original["credential_configured"] == (source == "openai_compatible")
        path = PROVIDERS + "/" + original["id"]
        auth = path + "/cli-auth"
        if source == "cli_native":
            assert not (await admin.get(auth + "/status")).json()["authenticated"]
            old = tmp_path / "homes" / original["id"] / ".gemini/auth.json"
            old.write_text("original-fixture")
            assert (await admin.get(auth + "/status")).json()["authenticated"]
        login = {"cli_engine": "codex"}
        other = (await admin.post(PROVIDERS + "/cli-setup", json=login)).json()["id"]
        assert (await member.post(auth + "/staging", json=login)).status_code == 403
        binding = (await admin.post(auth + "/staging", json=login)).json()
        sid = binding["staging_id"]
        query = {"staging_id": sid}
        assert (
            await admin.get(f"{PROVIDERS}/{other}/cli-auth/status", params=query)
        ).status_code == 422
        request = {"provider_type": "cli_native", **login, **query, "provider_id": original["id"]}
        assert (await admin.post(PROVIDERS + "/models", json=request)).status_code == 401
        session = (await admin.post(auth + "/sessions", params=query, json={})).json()["session_id"]
        home = tmp_path / "homes" / ".staging" / sid
        (home / "approve").touch()
        async with asyncio.timeout(8):
            events = await admin.get(f"{auth}/sessions/{session}/events", params=query)
        assert '"authenticated"' in events.text
        assert (await admin.get(auth + "/status", params=query)).json()["authenticated"]
        (home / ".codex/fixture-models.json").write_text(
            '{"models":[{"slug":"staged-model","visibility":"list"}]}'
        )
        assert (await admin.post(PROVIDERS + "/models", json=request)).json() == {
            "models": ["staged-model"]
        }
        if save:
            payload = {
                **login,
                "provider_type": "cli_native",
                "light_model": "staged-model",
                "cli_staging_id": sid,
            }
            conflict = (await admin.get(PROVIDERS + "/" + other)).json()["name"]
            assert (await admin.patch(path, json={**payload, "name": conflict})).status_code == 409
            assert (await admin.get(path)).json() == original
            assert (home / ".codex/auth.json").is_file()
            if source == "cli_native":
                assert old.read_text() == "original-fixture"
            assert (
                await admin.patch(path, json={**payload, "cli_engine": "codebuddy"})
            ).status_code == 401
            assert (
                await admin.patch(path, json={**payload, "cli_staging_id": other})
            ).status_code == 401
            upstream = home / ".codex/fixture-models.json"
            offline = upstream.with_suffix(".offline")
            upstream.rename(offline)
            failed = await admin.patch(path, json=payload)
            assert (
                failed.status_code == 502
                and failed.json()["error"]["code"] == "CLI_EXECUTION_FAILED"
            )
            assert (await admin.get(path)).json() == original
            assert (await admin.get(auth + "/status", params=query)).json()["authenticated"]
            offline.rename(upstream)
            if source == "cli_native":
                revoked = home / "revoked"
                revoked.touch()
                denied = await admin.patch(path, json=payload)
                assert (
                    denied.status_code == 401
                    and denied.json()["error"]["code"] == "CLI_AUTH_REQUIRED"
                )
                assert (await admin.get(path)).json() == original
                assert not (await admin.get(auth + "/status", params=query)).json()["authenticated"]
                assert old.read_text() == "original-fixture"
                original_catalog = {
                    "provider_type": "cli_native",
                    "provider_id": original["id"],
                    "cli_engine": "agy",
                }
                assert (await admin.post(PROVIDERS + "/models", json=original_catalog)).json() == {
                    "models": ["fixture-model"]
                }
                revoked.unlink()
                relogin = await admin.post(auth + "/sessions", params=query, json={})
                assert relogin.status_code == 201
                async with asyncio.timeout(8):
                    events = await admin.get(
                        f"{auth}/sessions/{relogin.json()['session_id']}/events", params=query
                    )
                assert '"authenticated"' in events.text
            saved = await admin.patch(path, json=payload)
            assert saved.status_code == 200, saved.text
            assert saved.json()["cli_engine"] == "codex" and saved.json()["credential_updated_at"]
            assert (await admin.patch(path, json=payload)).json() == saved.json()
            changed = await admin.patch(path, json={**payload, "light_model": "another-model"})
            assert changed.status_code == 409 and changed.json()["error"]["code"] == "CONFLICT"
            assert (await admin.get(path)).json() == saved.json()
            assert not home.exists()
            assert not await app.state.redis.exists("coranto:cli_staging:" + sid)
            if source == "cli_native":
                assert not old.exists()
            assert (await admin.get(auth + "/status")).json()["authenticated"]
            assert (await admin.post(path + "/test")).status_code == 200
            assert (
                home.parent.parent / original["id"] / "probe-model"
            ).read_text() == "staged-model"
            return
        assert (await admin.delete(auth + "/staging/" + sid)).status_code == 204
        assert not home.exists()
        assert (await admin.delete(auth + "/staging/" + sid)).status_code == 204
        assert (await admin.get(path)).json() == original
        if source == "cli_native":
            assert old.read_text() == "original-fixture"
            assert (await admin.get(auth + "/status")).json()["authenticated"]
        assert (await admin.get(auth + "/status", params=query)).status_code == 401
