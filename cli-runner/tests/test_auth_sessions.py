import asyncio
import os
import shutil
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest

from app import auth_sessions, executor
from app.auth_api import sessions
from app.main import app


@pytest.fixture
async def client(tmp_path, monkeypatch):
    homes = tmp_path / "homes"
    homes.mkdir()
    monkeypatch.setattr(executor, "HOMES", homes)
    monkeypatch.setenv("CORANTO_CLI_RUNNER_TOKEN", "shared-test-token")
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.defpath)
    for name in ("codex", "grok", "agy", "codebuddy"):
        binary = tmp_path / name
        binary.write_bytes(Path(__file__).with_name("auth_stub.py").read_bytes())
        binary.chmod(0o755)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://runner",
        headers={"X-CLI-Runner-Token": "shared-test-token"},
    ) as http:
        yield http
    for session in list(sessions.sessions.values()):
        sessions.remove(session)


async def start(client, engine, provider=None, mode=None):
    binding = {"engine": engine, "provider_id": str(provider or uuid4())}
    response = await client.post("/v1/auth/sessions", json={**binding, "mode": mode})
    assert response.status_code == 201
    return binding, sessions.sessions[UUID(response.json()["session_id"])]


async def until(predicate):
    async with asyncio.timeout(6):
        while not predicate():
            await asyncio.sleep(0.01)


@pytest.mark.parametrize(
    ("engine", "mode"),
    [
        ("codex", "device"),
        ("grok_build", "device"),
        ("agy", "authorization_code"),
        ("codebuddy", "callback"),
        ("grok_build", "oauth"),
    ],
)
async def test_login_to_logout(client, engine, mode, caplog):
    binding, session = await start(client, engine, mode=mode)
    path = f"/v1/auth/sessions/{session.id}"
    home = session.home
    if engine == "agy":
        await until(lambda: session.stage == "menu")
        assert (
            await client.post(path + "/input", params=binding, json={"key": "enter"})
        ).is_success
        await until(lambda: session.prompt)
        assert session.prompt["url"].endswith("?client_id=test")
        assert (
            await client.post(path + "/input", params=binding, json={"text": "a\nb"})
        ).status_code == 400
        assert (
            await client.post(path + "/input", params=binding, json={"text": "private-fixture"})
        ).is_success
    elif mode in {"callback", "oauth"}:
        await until(lambda: session.prompt)
        port = (home / "port").read_text()
        for address in (
            "https://localhost:" + port,
            "http://backend:" + port,
            "http://169.254.169.254:" + port,
            "http://localhost:8095",
            "http://127.0.0.1:1",
            "http://user@localhost:" + port,
            "http://localhost:65534",
        ):
            bad = await client.post(
                path + "/callback", params=binding, json={"callback_url": address}
            )
            assert bad.status_code == 400 and bad.json()["code"] == "CALLBACK_PORT_NOT_OWNED"
        # 同机其他登录会话也有真实监听套接字，不能将授权回调交给它。
        _, other = await start(client, "codebuddy")
        await until(lambda: other.prompt)
        other_port = (other.home / "port").read_text()
        rejected = await client.post(
            path + "/callback",
            params=binding,
            json={
                "callback_url": f"http://127.0.0.1:{other_port}/complete?code=private-fixture"
            },
        )
        assert (
            rejected.status_code == 400 and rejected.json()["code"] == "CALLBACK_PORT_NOT_OWNED"
        )
        assert other.state == "active"
        host = "[::1]" if mode == "oauth" else "localhost"
        good = await client.post(
            path + "/callback",
            params=binding,
            json={"callback_url": f"http://{host}:{port}/complete?code=private-fixture"},
        )
        assert good.json() == {"ok": True, "status_code": 302}
    else:
        await until(lambda: session.prompt.get("device_code"))
        assert session.prompt["device_code"] == "ABCD-EFGH"
        (home / "approve").touch()
    await until(lambda: session.state == "authenticated")
    result = await client.get(path + "/events", params=binding, headers={"Last-Event-ID": "1"})
    assert "event: auth_prompt" in result.text and '"authenticated"' in result.text
    assert "id: 1\n" not in result.text and result.headers["cache-control"] == "no-store"
    assert "private-fixture" not in result.text + caplog.text
    assert not session.run.exists()
    api = f"/v1/providers/{binding['provider_id']}"
    assert (await client.get(api + "/status", params=binding)).json()["authenticated"]
    assert (await client.post(api + "/logout", params=binding)).is_success
    assert not home.exists()
    assert not (await client.get(api + "/status", params=binding)).json()["authenticated"]


@pytest.mark.parametrize(
    ("first", "second", "flow"),
    [("1", None, "test"), ("2", "1", "cloud"), ("2", "2", "advanced")],
)
async def test_agy_arrows_then_absolute_number(client, first, second, flow):
    binding, session = await start(client, "agy")
    path = f"/v1/auth/sessions/{session.id}/input"

    async def send(**payload):
        assert (await client.post(path, params=binding, json=payload)).is_success

    await until(lambda: session.selection == "1. Google OAuth")
    await send(key="escape")
    await send(key="down")
    assert session.selection == "2. Use a Google Cloud project"
    assert "› 2. Use a Google Cloud project" in session.buffer[-1][1].decode()
    await send(text=first)
    if second:
        await until(lambda: session.selection == "1. Continue with Google Cloud")
        await send(key="up")
        assert session.selection == "2. Use advanced SSO config"
        await send(text=second)
    await until(lambda: session.prompt)
    assert session.prompt["url"].endswith("?client_id=" + flow)


async def test_lifetime_capacity_replacement_and_ownership(client, monkeypatch):
    binding, old = await start(client, "codex")
    _, new = await start(client, "codex", old.provider_id)
    assert old.proc.poll() is not None and not old.run.exists()
    path = f"/v1/auth/sessions/{new.id}"
    for method, suffix in [
        ("GET", "/events"),
        ("POST", "/input"),
        ("POST", "/callback"),
        ("DELETE", ""),
    ]:
        result = await client.request(
            method, path + suffix, params={**binding, "provider_id": str(uuid4())}, json={}
        )
        assert result.status_code == 404
    for _ in range(3):
        await start(client, "codex")
    busy = await client.post("/v1/auth/sessions", json={**binding, "provider_id": str(uuid4())})
    assert busy.status_code == 503
    assert (await client.delete(path, params=binding)).is_success
    monkeypatch.setattr(auth_sessions, "TTL", 0.1)
    _, short = await start(client, "codex")
    await until(lambda: short.state == "expired")
    assert short.proc.poll() is not None and not short.run.exists()


async def test_logout_reports_home_removal_failure(client, monkeypatch):
    binding, session = await start(client, "codex")
    remove = shutil.rmtree

    def fail_on_home(path, *args, **kwargs):
        if path == session.home:
            raise PermissionError
        return remove(path, *args, **kwargs)

    path = f"/v1/providers/{session.provider_id}/logout"
    with monkeypatch.context() as patch:
        patch.setattr(shutil, "rmtree", fail_on_home)
        failure = await client.post(path, params=binding)
    assert failure.status_code == 502 and failure.json()["code"] == "CLI_CLEANUP_FAILED"
    assert session.proc.poll() is not None and session.home.is_dir()
    assert (await client.post(path, params=binding)).json() == {"authenticated": False}
    assert not session.home.exists()


async def test_staged_session_ownership_and_orphan_sweep(client):
    provider = uuid4()
    binding, live = await start(client, "codex", provider)
    staged = {**binding, "staged": True}
    created = await client.post("/v1/auth/sessions", json=staged)
    assert created.status_code == 201
    session = sessions.sessions[UUID(created.json()["session_id"])]
    assert session.home != live.home and live.state == "active"
    session_path = f"/v1/auth/sessions/{session.id}"
    assert (await client.delete(session_path, params=binding)).status_code == 404
    root = executor.HOMES / ".staging"
    stale = root / str(uuid4())
    stale.mkdir()
    fresh = root / str(uuid4())
    fresh.mkdir()
    for directory in (stale, session.home):
        os.utime(directory, (1, 1))
    sessions.sweep()
    assert not stale.exists() and session.home.exists() and fresh.exists()
    path = f"/v1/providers/{provider}"
    for route in ("/execute", "/stream"):
        result = await client.post(
            path + route,
            params={"staged": "true"},
            json={"engine": "codex", "model": "fixture", "prompt": "fixture"},
        )
        assert result.status_code == 422
    assert (await client.post(path + "/logout", params=staged)).status_code == 200
    assert live.state == "active" and live.home.exists() and not session.home.exists()
