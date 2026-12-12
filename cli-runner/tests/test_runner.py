import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from app import executor
from app.adapters import ADAPTER_REGISTRY, Command
from app.credentials import credential_dir
from app.main import app
from app.output import Output


@pytest.fixture
async def client(tmp_path, monkeypatch):
    homes = tmp_path / "homes"
    homes.mkdir()
    monkeypatch.setattr(executor, "HOMES", homes)
    monkeypatch.setattr(executor, "capacity", executor.Capacity())
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("CORANTO_CLI_RUNNER_TOKEN", "fixture")
    monkeypatch.setenv("DATABASE_URL", "fixture")
    monkeypatch.setenv("DISPLAY", "fixture")
    for adapter in ADAPTER_REGISTRY.values():
        path = tmp_path / adapter.binary
        path.write_bytes(Path(__file__).with_name("stub_cli.py").read_bytes())
        path.chmod(0o755)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://runner",
        headers={"X-CLI-Runner-Token": "fixture"},
    ) as http:
        yield http


@pytest.mark.parametrize("engine", ADAPTER_REGISTRY)
async def test_native_calls(engine, client):
    provider = uuid4()
    path = f"/v1/providers/{provider}"
    body = {
        "engine": engine,
        "prompt": "fixture prompt",
        "effort": "high",
        "model": "test",
        "output_schema": {"type": "object"},
    }
    result = await client.post(path + "/execute", json=body)
    assert result.status_code == 200, result.text
    data = result.json()
    assert (data["structured_output"] or json.loads(data["content"])) == {"answer": "ok"}
    assert data["usage"]["total_tokens"] == 10
    run = Path((executor.HOMES / str(provider) / "last-run").read_text())
    assert not run.exists()
    result = await client.post(path + "/stream", json={**body, "model": "stream"})
    events = [json.loads(line) for line in result.text.splitlines()]
    assert "".join(e["text"] for e in events[:-1]) == "one [已隐藏] two"
    completion = 3 if engine == "grok_build" else 2
    assert events[-1] == {
        "type": "done",
        "usage": {
            "prompt_tokens": 8,
            "completion_tokens": completion,
            "total_tokens": 8 + completion,
        },
    }
    params = {"engine": engine}
    if engine in {"grok_build", "codebuddy"}:
        assert (await client.get(path + "/models", params=params)).status_code == 401
        config = credential_dir(engine, executor.HOMES / str(provider))
        config.mkdir(parents=True, exist_ok=True)
        (config / ("fixture.info" if engine == "codebuddy" else "auth.json")).write_text("{}")
    assert (await client.get(path + "/models", params=params)).json()["models"]
    async with asyncio.timeout(2):
        failure = await client.post(path + "/execute", json={**body, "model": "unauth"})
    assert failure.status_code == 401 and failure.json() == {"code": "CLI_AUTH_REQUIRED"}
    assert (await client.get(path + "/status", params={"engine": engine})).json()["installed"]
    if engine in {"grok_build", "codebuddy"}:
        assert not (await client.get(path + "/status", params=params)).json()["authenticated"]
        assert (await client.get(path + "/models", params=params)).status_code == 401
    assert (await client.post(path + "/logout", params={"engine": engine})).status_code == 200
    assert not (executor.HOMES / str(provider)).exists()


async def test_internal_contract(client):
    response = await client.get("/v1/capabilities")
    assert response.status_code == 200
    assert {e["version"] for e in response.json()["engines"]} == {"1.2.3"}
    assert (await client.get("/v1/providers/invalid/status?engine=codex")).status_code == 422


@pytest.mark.parametrize(
    ("configured", "supplied", "status"),
    [
        (None, None, 503),
        ("", "", 503),
        ("", "fixture", 503),
        ("   ", "   ", 503),
        ("fixture", None, 403),
        ("fixture", "", 403),
        ("fixture", "incorrect", 403),
    ],
)
async def test_token_required_before_cli_start(
    client, monkeypatch, configured, supplied, status
):
    if configured is None:
        monkeypatch.delenv("CORANTO_CLI_RUNNER_TOKEN")
    else:
        monkeypatch.setenv("CORANTO_CLI_RUNNER_TOKEN", configured)
    del client.headers["X-CLI-Runner-Token"]
    assert (await client.get("/healthz")).json() == {"status": "ok"}
    if supplied is not None:
        client.headers["X-CLI-Runner-Token"] = supplied

    def unexpected_process(*args, **kwargs):
        pytest.fail("鉴权失败时启动了 CLI")

    monkeypatch.setattr(subprocess, "Popen", unexpected_process)
    binding = {"provider_id": str(uuid4()), "engine": "codex"}
    provider = f"/v1/providers/{binding['provider_id']}"
    session = f"/v1/auth/sessions/{uuid4()}"
    inference = {"engine": "codex", "model": "test", "prompt": "fixture"}
    for method, path, body in [
        ("GET", "/v1/capabilities", None),
        ("GET", provider + "/status", None),
        ("GET", provider + "/models", None),
        ("POST", provider + "/execute", inference),
        ("POST", provider + "/stream", inference),
        ("POST", provider + "/logout", None),
        ("POST", "/v1/auth/sessions", binding),
        ("GET", session + "/events", None),
        ("POST", session + "/input", {"key": "enter"}),
        ("POST", session + "/callback", {"callback_url": "http://localhost/"}),
        ("DELETE", session, None),
    ]:
        response = await client.request(method, path, params=binding, json=body)
        assert response.status_code == status, (method, path)
        if status == 503:
            assert response.json() == {"code": "CLI_RUNNER_UNAVAILABLE"}


@pytest.mark.parametrize("format_name", ["snake", "camel", "both"])
def test_grok_cache_read_and_write_usage(format_name):
    snake = {
        "input_tokens": 3,
        "cache_read_input_tokens": 1,
        "cache_creation_input_tokens": 4,
        "output_tokens": 3,
    }
    camel = {"inputTokens": 3, "cacheReadTokens": 1, "cacheWriteTokens": 4, "outputTokens": 3}
    usage = {"snake": snake, "camel": camel, "both": snake | camel}[format_name]
    output = Output("grok_build")
    output.parse({"type": "result", "usage": usage})
    assert output.usage == {"prompt_tokens": 8, "completion_tokens": 3, "total_tokens": 11}


@pytest.mark.parametrize(
    ("diagnostic", "status", "code"),
    [
        ("Not logged in", 401, "CLI_AUTH_REQUIRED"),
        ("Invalid configuration", 502, "CLI_EXECUTION_FAILED"),
    ],
)
async def test_codex_login_status_failure(client, tmp_path, diagnostic, status, code):
    # 推理进程若被启动就留下标记，检查预检失败时两个入口都立即返回。
    marker = tmp_path / "inference-started"
    (tmp_path / "codex").write_text(
        "#!/usr/bin/env python3\nimport sys\nfrom pathlib import Path\n"
        "if sys.argv[1:] == ['login', 'status']:\n"
        f"    print({diagnostic!r}, file=sys.stderr)\n    sys.exit(1)\n"
        f"Path({str(marker)!r}).touch()\n"
    )
    path = f"/v1/providers/{uuid4()}"
    body = {"engine": "codex", "prompt": "fixture prompt", "model": "test"}
    async with asyncio.timeout(2):
        result = await client.post(path + "/execute", json=body)
        assert result.status_code == status and result.json() == {"code": code}
        stream = await client.post(path + "/stream", json=body)
        frame = json.loads(stream.text)
        assert frame["type"] == "error" and frame["code"] == code
    assert not marker.exists()


async def test_timeout_reaps_descendants(tmp_path):
    marker = tmp_path / "finished"
    child = f"import time; time.sleep(0.4); open({str(marker)!r},'w').close()"
    script = "import subprocess,sys; subprocess.Popen([sys.executable,'-c',sys.argv[1]])"
    command = Command([sys.executable, "-c", script, child])
    with pytest.raises(executor.RunnerError, match="CLI_RUNNER_TIMEOUT"):
        await executor.capture(command, tmp_path, {"PATH": os.defpath}, 0.15)
    await asyncio.sleep(0.4)
    assert not marker.exists()


async def test_provider_capacity_is_exclusive_during_logout():
    slots = executor.Capacity()
    provider = uuid4()
    async with slots.slot(provider, 1):
        with pytest.raises(executor.RunnerError, match="CLI_RUNNER_BUSY"):
            async with slots.slot(provider, 8):
                pytest.fail("注销期间不应开始推理")
        async with slots.slot(uuid4(), 1):
            assert slots.total == 2
    assert slots.total == 0


async def test_cancel_stops_child_group(tmp_path):
    started = tmp_path / "started"
    done = tmp_path / "done"
    program = (
        "import sys,time; from pathlib import Path; Path(sys.argv[1]).touch();"
        "time.sleep(0.4); Path(sys.argv[2]).touch()"
    )
    work = asyncio.create_task(
        executor.capture(
            Command([sys.executable, "-c", program, str(started), str(done)]),
            tmp_path,
            {"PATH": os.defpath},
        )
    )
    async with asyncio.timeout(2):
        while not started.exists():
            await asyncio.sleep(0.01)
    work.cancel()
    with pytest.raises(asyncio.CancelledError):
        await work
    await asyncio.sleep(0.45)
    assert not done.exists()


@pytest.mark.parametrize(
    ("message", "status"),
    [
        ("authentication failed: session expired", 401),
        ("Please sign in to view available models.", 401),
        ("upstream unavailable", 502),
        ("timed out waiting for available models", 504),
    ],
)
async def test_agy_stderr(client, message, status):
    provider = uuid4()
    home = executor.HOMES / str(provider)
    home.mkdir(mode=0o700)
    (home / "diagnostic").write_text(message)
    response = await client.get(f"/v1/providers/{provider}/models?engine=agy")
    assert response.status_code == status
    assert message not in response.text


@pytest.mark.parametrize("engine", ["grok_build", "codebuddy"])
async def test_staged_catalog_rejection_and_relogin(client, engine):
    provider = uuid4()
    path = f"/v1/providers/{provider}"
    params = {"engine": engine, "staged": "true"}
    assert (await client.get(path + "/models", params=params)).status_code == 401
    home = executor.HOMES / ".staging" / str(provider)
    config = credential_dir(engine, home)
    config.mkdir(parents=True, exist_ok=True)
    credential = config / ("fixture.info" if engine == "codebuddy" else "auth.json")
    credential.write_text("{}")
    names = ["account-model"] if engine == "codebuddy" else ["fixture-fast", "fixture-deep"]
    assert (await client.get(path + "/models", params=params)).json() == {"models": names}
    if engine == "grok_build":
        cache = config / "models_cache.json"
        old = cache.read_bytes()
        (home / "diagnostic").write_text("Failed to fetch models: 500")
        assert (await client.get(path + "/models", params=params)).status_code == 502
        assert cache.read_bytes() == old
        assert not (config / ".coranto-rejected-auth").exists()
        (home / "diagnostic").write_text("Failed to fetch models: 401")
    else:
        (home / "revoked").touch()
    assert (await client.get(path + "/models", params=params)).status_code == 401
    assert not (await client.get(path + "/status", params=params)).json()["authenticated"]
    (home / "diagnostic").unlink(missing_ok=True)
    (home / "revoked").unlink(missing_ok=True)
    credential.write_text("renewed")
    assert (await client.get(path + "/models", params=params)).json() == {"models": names}
    assert (await client.get(path + "/models", params={"engine": engine})).status_code == 401
    assert (await client.post(path + "/logout", params=params)).status_code == 200
    assert not home.exists() and (executor.HOMES / str(provider)).exists()


@pytest.mark.parametrize("engine", ["grok_build", "codebuddy"])
async def test_handoff_after_temporary_catalog_failure(engine, client):
    provider, staging, op = uuid4(), uuid4(), uuid4()
    stage = executor.HOMES / ".staging" / str(staging)
    live = executor.HOMES / str(provider)
    with executor.workspace(provider, ADAPTER_REGISTRY["codex"]):
        original = live / ".codex/auth.json"
        original.write_text("original")
    with executor.workspace(staging, ADAPTER_REGISTRY[engine], staged=True):
        config = credential_dir(engine, stage)
        config.mkdir(parents=True, exist_ok=True)
        credential = config / ("auth.json" if engine == "grok_build" else "fixture.info")
        credential.write_text("temporary-login")
    diagnostic = stage / "diagnostic"
    diagnostic.write_text("Network(status: 500)")
    path = f"/v1/providers/{provider}"
    body = dict(
        handoff_id=str(op), staging_id=str(staging), engine=engine, previous_engine="codex"
    )
    failed = await client.post(path + "/adopt-staging", json=body)
    assert failed.status_code == 502 and failed.json()["code"] == "CLI_EXECUTION_FAILED"
    assert original.read_text() == "original" and credential.read_text() == "temporary-login"
    assert (await client.get("/v1/handoffs")).json() == {"handoffs": []}

    diagnostic.unlink()
    assert (await client.post(path + "/adopt-staging", json=body)).is_success
    assert (
        await client.post(f"{path}/handoffs/{op}/resolve", json={"committed": True})
    ).is_success
    assert not stage.exists() and not original.exists()
    assert (live / credential.relative_to(stage)).read_text() == "temporary-login"
