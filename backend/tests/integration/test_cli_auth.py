import asyncio
import json
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from pydantic import SecretStr

from tests.integration.test_reader import PROVIDERS
from tests.integration.test_sources import accounts


@pytest.mark.parametrize("cli_runner_url", ["auth_stub.py"], indirect=True)
async def test_admin_login_proxy(app, new_client, cli_runner_url):
    app.state.cli_runner.url = cli_runner_url
    # 共用 runner 测试夹具的内部认证。
    app.state.cli_runner.token = SecretStr("fixture")
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        cli = {
            "name": "网页测试",
            "provider_type": "cli_native",
            "cli_engine": "codex",
            "light_model": "fixture",
            "reasoning_model": "fixture",
        }
        saved = (await admin.post(PROVIDERS, json=cli)).json()
        base = f"{PROVIDERS}/{saved['id']}/cli-auth"
        operations = [
            ("GET", "/status"),
            ("POST", "/sessions"),
            ("POST", "/logout"),
            *[
                (method, f"/sessions/{uuid4()}{suffix}")
                for method, suffix in (
                    ("GET", "/events"),
                    ("POST", "/input"),
                    ("POST", "/callback"),
                    ("DELETE", ""),
                )
            ],
        ]
        for method, suffix in operations:
            for client, headers in ((admin, {"Authorization": "Bearer fixture"}), (member, {})):
                response = await client.request(method, base + suffix, headers=headers, json={})
                assert response.status_code == 403
                assert response.headers["cache-control"] == "no-store"
        status = await admin.get(base + "/status")
        assert status.json()["installed"] and not status.json()["authenticated"]
        response = await admin.post(base + "/sessions", json={})
        assert response.status_code == 201
        path = base + "/sessions/" + response.json()["session_id"]
        second = (await admin.post(PROVIDERS, json={**cli, "name": "第二个服务"})).json()
        mismatch = await admin.get(path.replace(saved["id"], second["id"]) + "/events")
        assert mismatch.status_code == 404
        response = await admin.post(path + "/input", json={"key": "ctrl_c"})
        assert response.status_code == 200
        events = await admin.get(path + "/events", headers={"Last-Event-ID": "1"})
        assert (
            events.status_code == 200
            and "event: status" in events.text
            and '"closed"' in events.text
        )
        assert events.headers["x-accel-buffering"] == "no"
        assert (await admin.delete(path)).status_code == 200
        assert not (await admin.post(base + "/logout")).json()["authenticated"]
        assert (await admin.get(f"{PROVIDERS}/{saved['id']}")).json()["credential_updated_at"]

        buddy = (
            await admin.post(PROVIDERS, json={**cli, "name": "回调测试", "cli_engine": "codebuddy"})
        ).json()
        base = f"{PROVIDERS}/{buddy['id']}/cli-auth"
        session = (await admin.post(base + "/sessions", json={})).json()
        path = base + "/sessions/" + session["session_id"]
        upstream = (
            f"/v1/auth/sessions/{session['session_id']}/events"
            f"?provider_id={buddy['id']}&engine=codebuddy"
        )
        async with asyncio.timeout(5), app.state.cli_runner.auth_events(upstream, 0) as chunks:
            buffer = b""
            async for chunk in chunks:
                buffer += chunk
                if b"event: auth_prompt" in buffer and buffer.endswith(b"\n\n"):
                    break
        prompt = next(line for line in buffer.splitlines() if line.startswith(b'data: {"url"'))
        port = parse_qs(urlsplit(json.loads(prompt[6:])["url"]).query)["port"][0]
        result = await admin.post(
            path + "/callback",
            json={"callback_url": f"http://localhost:{port}/complete?code=private-fixture"},
        )
        assert result.json() == {"ok": True, "status_code": 302}
        async with asyncio.timeout(5):
            frames = await admin.get(path + "/events")
        assert '"authenticated"' in frames.text and "private-fixture" not in frames.text
        assert (await admin.get(base + "/status")).json()["authenticated"]
        assert not (await admin.post(base + "/logout")).json()["authenticated"]
