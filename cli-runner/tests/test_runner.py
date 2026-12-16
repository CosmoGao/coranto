import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from app import codex_catalog, credentials, executor, handoffs
from app.adapters import ADAPTER_REGISTRY, Command, Execute
from app.credentials import credential_dir
from app.main import app
from app.output import Output, RunnerError


@pytest.fixture
async def client(tmp_path, monkeypatch):
    homes = tmp_path / "homes"
    homes.mkdir()
    monkeypatch.setattr(executor, "HOMES", homes)
    cap = executor.Capacity()
    monkeypatch.setattr(executor, "capacity", cap)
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
    await cap.close()


@pytest.mark.parametrize("engine", ADAPTER_REGISTRY)
async def test_native_calls(engine, client):
    provider = uuid4()
    path = f"/v1/providers/{provider}"
    params = {"engine": engine}
    body = {
        "engine": engine,
        "prompt": "fixture prompt",
        "effort": "high",
        "model": "test",
        "output_schema": {"type": "object"},
    }
    if engine == "codebuddy":
        async with asyncio.timeout(2):
            missing = await client.post(path + "/execute", json=body)
            assert missing.status_code == 401 and missing.json() == {
                "code": "CLI_AUTH_REQUIRED"
            }
            missing_stream = await client.post(
                path + "/stream", json={**body, "model": "stream"}
            )
            error_frame = json.loads(missing_stream.text)
            assert error_frame["type"] == "error" and error_frame["code"] == "CLI_AUTH_REQUIRED"
        assert (await client.get(path + "/models", params=params)).status_code == 401
        config = credential_dir(engine, executor.HOMES / str(provider))
        config.mkdir(parents=True, exist_ok=True)
        (config / "fixture.info").write_text("{}")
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
    if engine == "grok_build":
        assert (await client.get(path + "/models", params=params)).status_code == 401
        config = credential_dir(engine, executor.HOMES / str(provider))
        config.mkdir(parents=True, exist_ok=True)
        (config / "auth.json").write_text("{}")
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


async def test_internal_contract(client, monkeypatch):
    monkeypatch.delenv("CORANTO_CLI_RUNNER_MAX_CONCURRENCY", raising=False)
    response = await client.get("/v1/capabilities")
    assert response.status_code == 200
    body = response.json()
    assert body["max_concurrency"] == executor.DEFAULT_MAX_CONCURRENCY
    assert {e["version"] for e in body["engines"]} == {"1.2.3"}
    assert (await client.get("/v1/providers/invalid/status?engine=codex")).status_code == 422


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, 2),
        ("", 2),
        ("   ", 2),
        ("abc", 2),
        ("2.5", 2),
        ("true", 2),
        ("0", 2),
        ("-1", 2),
        ("-10", 2),
        ("1", 1),
        ("4", 4),
        ("  6  ", 6),
    ],
)
async def test_max_concurrency_parsing_and_capabilities(client, monkeypatch, raw, expected):
    if raw is None:
        monkeypatch.delenv("CORANTO_CLI_RUNNER_MAX_CONCURRENCY", raising=False)
    else:
        monkeypatch.setenv("CORANTO_CLI_RUNNER_MAX_CONCURRENCY", raw)
    assert executor.max_concurrency() == expected
    response = await client.get("/v1/capabilities")
    assert response.status_code == 200
    assert response.json()["max_concurrency"] == expected


async def test_capacity_slot_matches_max_concurrency(monkeypatch):
    # 非法或非正配置不抛出 ValueError，也不退化为 0 阻塞全部请求，统一回退默认 2。
    for bad in ("", "   ", "invalid", "0", "-3"):
        monkeypatch.setenv("CORANTO_CLI_RUNNER_MAX_CONCURRENCY", bad)
        slots = executor.Capacity()
        async with slots.slot(uuid4(), 8), slots.slot(uuid4(), 8):
            assert slots.total == 2
        assert slots.total == 0

    monkeypatch.setenv("CORANTO_CLI_RUNNER_MAX_CONCURRENCY", "invalid")
    fallback_slots = executor.Capacity()
    async with fallback_slots.slot(uuid4(), 8), fallback_slots.slot(uuid4(), 8):
        with pytest.raises(executor.RunnerError, match="CLI_RUNNER_BUSY"):
            async with fallback_slots.slot(uuid4(), 8):
                pytest.fail("超过回退上限 2 后不应获得槽位")

    monkeypatch.setenv("CORANTO_CLI_RUNNER_MAX_CONCURRENCY", "3")
    custom_slots = executor.Capacity()
    async with (
        custom_slots.slot(uuid4(), 8),
        custom_slots.slot(uuid4(), 8),
        custom_slots.slot(uuid4(), 8),
    ):
        assert custom_slots.total == 3
        with pytest.raises(executor.RunnerError, match="CLI_RUNNER_BUSY"):
            async with custom_slots.slot(uuid4(), 8):
                pytest.fail("超过配置上限 3 后不应获得槽位")
    assert custom_slots.total == 0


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


def test_codebuddy_command_system_prompt_file(tmp_path):
    adapter = ADAPTER_REGISTRY["codebuddy"]
    schema = {
        "type": "object",
        "properties": {"title": {"type": "string"}},
        "required": ["title"],
    }
    request = Execute(
        engine="codebuddy",
        model="default-model",
        prompt="hello",
        system="你是新闻编辑",
        output_schema=schema,
        effort="none",
    )
    command = adapter.command(request, tmp_path, stream=False, timeout=60)
    assert "--output-format" in command.argv
    assert command.argv[command.argv.index("--output-format") + 1] == "stream-json"
    assert "--no-session-persistence" in command.argv
    assert "--strict-mcp-config" in command.argv
    assert "--include-partial-messages" not in command.argv
    assert "--json-schema" not in command.argv
    assert "--system-prompt" not in command.argv
    assert command.argv[command.argv.index("--effort") + 1] == "minimal"
    prompt_file = Path(command.argv[command.argv.index("--system-prompt-file") + 1])
    assert prompt_file == tmp_path / "system.txt"
    content = prompt_file.read_text()
    assert content.startswith("你是新闻编辑\n\n")
    expected_schema = json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
    assert expected_schema in content


def test_codebuddy_usage_does_not_double_count_cache():
    output = Output("codebuddy")
    output.parse(
        {
            "type": "result",
            "is_error": False,
            "result": "OK",
            "usage": {
                "input_tokens": 12,
                "cache_read_input_tokens": 4,
                "cache_creation_input_tokens": 0,
                "output_tokens": 5,
            },
            "modelUsage": {
                "default-model": {
                    "inputTokens": 8,
                    "cacheReadInputTokens": 4,
                    "cacheCreationInputTokens": 0,
                    "outputTokens": 5,
                }
            },
        }
    )
    assert output.saw_result
    assert output.usage == {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17}

    multi = Output("codebuddy")
    multi.parse(
        {
            "type": "result",
            "is_error": False,
            "result": "OK",
            "modelUsage": {
                "m1": {
                    "inputTokens": 6,
                    "cacheReadInputTokens": 2,
                    "cacheCreationInputTokens": 1,
                    "outputTokens": 3,
                },
                "m2": {
                    "inputTokens": 4,
                    "cacheReadInputTokens": 0,
                    "cacheCreationInputTokens": 0,
                    "outputTokens": 2,
                },
            },
        }
    )
    assert multi.usage == {"prompt_tokens": 13, "completion_tokens": 5, "total_tokens": 18}

    usage_only = Output("codebuddy")
    usage_only.parse(
        {
            "type": "result",
            "is_error": False,
            "result": "OK",
            "usage": {
                "input_tokens": 12,
                "cache_read_input_tokens": 4,
                "cache_creation_input_tokens": 2,
                "output_tokens": 5,
            },
        }
    )
    assert usage_only.usage == {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17}

    fallback = Output("codebuddy")
    fallback.parse(
        {
            "type": "result",
            "is_error": False,
            "result": "OK",
            "modelUsage": {"bad": {"inputTokens": True, "outputTokens": 1}},
            "usage": {
                "input_tokens": 2,
                "cache_read_input_tokens": 5,
                "output_tokens": 3,
            },
        }
    )
    assert fallback.usage == {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8}

    zero = Output("codebuddy")
    zero.parse(
        {
            "type": "result",
            "is_error": False,
            "result": "OK",
            "modelUsage": {"m1": {"inputTokens": 0, "outputTokens": 0}},
        }
    )
    assert zero.usage is None


@pytest.mark.parametrize(
    ("frame", "expected"),
    [
        (
            {
                "type": "result",
                "is_error": True,
                "errors": ["401 Token expired"],
                "errors_info": [{"status": 401, "category": "custom_model_auth"}],
            },
            "CLI_AUTH_REQUIRED",
        ),
        (
            {
                "type": "result",
                "is_error": True,
                "errors": ["Session expired"],
                "errors_info": [{"category": "auth"}],
            },
            "CLI_AUTH_REQUIRED",
        ),
        (
            {
                "type": "result",
                "is_error": True,
                "errors": ["  401 Invalid API key provided"],
            },
            "CLI_AUTH_REQUIRED",
        ),
        (
            {
                "type": "result",
                "is_error": True,
                "errors": ["400 Unauthorized field"],
                "errors_info": [{"status": 400, "category": "api_error"}],
            },
            "CLI_EXECUTION_FAILED",
        ),
        (
            {
                "type": "result",
                "is_error": True,
                "errors": ["403 Unauthorized for model"],
                "errors_info": [{"status": 403, "category": "custom_model_auth"}],
            },
            "CLI_EXECUTION_FAILED",
        ),
        (
            {
                "type": "result",
                "is_error": True,
                "errors": ["500 Upstream error"],
                "errors_info": [{"status": 500, "category": "server_error"}],
            },
            "CLI_EXECUTION_FAILED",
        ),
    ],
)
def test_codebuddy_error_mapping(frame, expected):
    output = Output("codebuddy")
    with pytest.raises(RunnerError) as failure:
        output.parse(frame)
    assert failure.value.code == expected


async def test_codebuddy_http_error_boundaries_and_truncation(client, tmp_path):
    provider = uuid4()
    path = f"/v1/providers/{provider}"
    home = executor.HOMES / str(provider)
    home.mkdir(mode=0o700, exist_ok=True)
    config = credential_dir("codebuddy", home)
    config.mkdir(parents=True, exist_ok=True)
    credential = config / "fixture.info"
    credential.write_text("{}")

    def payload(model):
        return {"engine": "codebuddy", "prompt": "fixture prompt", "model": model}

    # 非 401 错误（含 400 消息中含 unauthorized、403 custom_model_auth、500）不污染凭据。
    for model in ("err400", "err403", "err500"):
        response = await client.post(path + "/execute", json=payload(model))
        assert response.status_code == 502 and response.json() == {
            "code": "CLI_EXECUTION_FAILED"
        }
        assert not (config / ".coranto-rejected-auth").exists()
        assert (await client.get(path + "/status", params={"engine": "codebuddy"})).json()[
            "authenticated"
        ]

    # 缺少终态 result 帧的截断流在非流式与流式下均应报错。
    truncated = await client.post(path + "/execute", json=payload("truncated"))
    assert truncated.status_code == 502 and truncated.json() == {"code": "CLI_EXECUTION_FAILED"}
    truncated_stream = await client.post(path + "/stream", json=payload("truncated"))
    stream_events = [json.loads(line) for line in truncated_stream.text.splitlines()]
    assert (
        stream_events[-1]["type"] == "error"
        and stream_events[-1]["code"] == "CLI_EXECUTION_FAILED"
    )
    assert not (config / ".coranto-rejected-auth").exists()

    # 防御性 JSON 数组展开应能正常解析。
    array_ok = await client.post(path + "/execute", json=payload("array"))
    assert array_ok.status_code == 200, array_ok.text
    assert json.loads(array_ok.json()["content"]) == {"answer": "ok"}
    assert array_ok.json()["usage"] == {
        "prompt_tokens": 8,
        "completion_tokens": 2,
        "total_tokens": 10,
    }

    # 401（不含 Unauthorized 字样）准确映射 CLI_AUTH_REQUIRED 并写入 .coranto-rejected-auth。
    err401 = await client.post(path + "/execute", json=payload("err401"))
    assert err401.status_code == 401 and err401.json() == {"code": "CLI_AUTH_REQUIRED"}
    assert (config / ".coranto-rejected-auth").is_file()
    assert not (await client.get(path + "/status", params={"engine": "codebuddy"})).json()[
        "authenticated"
    ]

    # 凭据更新后恢复可用；验证非 dict 数组元素被拒绝为 CLI_EXECUTION_FAILED。
    credential.write_text('{"renewed":true}')
    assert (await client.get(path + "/status", params={"engine": "codebuddy"})).json()[
        "authenticated"
    ]
    bad_cli = tmp_path / "codebuddy"
    bad_cli.write_text(
        "#!/usr/bin/env python3\nimport sys\n"
        "print('fixture 1.2.3' if sys.argv[1:] == ['--version'] else '[123]')\n"
    )
    bad_cli.chmod(0o755)
    malformed = await client.post(path + "/execute", json=payload("test"))
    assert malformed.status_code == 502 and malformed.json() == {"code": "CLI_EXECUTION_FAILED"}
    assert (await client.get(path + "/status", params={"engine": "codebuddy"})).json()[
        "authenticated"
    ]


def _seed_credentials(engine: str, provider_id, *, staged: bool = False) -> Path:
    root = executor.HOMES / ".staging" if staged else executor.HOMES
    home = root / str(provider_id)
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    if engine == "codebuddy":
        config = credential_dir(engine, home)
        config.mkdir(parents=True, exist_ok=True)
        (config / "fixture.info").write_text("{}")
    elif engine in {"codex", "grok_build"}:
        config = credential_dir(engine, home)
        config.mkdir(parents=True, exist_ok=True)
        (config / "auth.json").write_text("{}")
    return home


@pytest.mark.parametrize("engine", list(ADAPTER_REGISTRY))
async def test_status_decoupled_from_saturated_inference(client, monkeypatch, engine):
    # 满载单并发（max_concurrency=1）与多并发（max_concurrency=2）推理期间，
    # 目标服务、其他空闲服务和 staged=true 服务的 /status 均返回 200 且不占 capacity.total。
    target, other, staged_id = uuid4(), uuid4(), uuid4()
    target_home = _seed_credentials(engine, target)
    _seed_credentials(engine, other)
    _seed_credentials(engine, staged_id, staged=True)

    monkeypatch.setenv("CORANTO_CLI_RUNNER_MAX_CONCURRENCY", "1")
    inference_entered = asyncio.Event()
    release_inference = asyncio.Event()
    real_process = executor.process

    async def gated_process(command, run, env, timeout, *, check=True, stderr=None):
        is_inference = (
            "--model" in command.argv
            and command.argv[1:] != ["--version"]
            and command.argv[1:] != ["login", "status"]
            and command.argv[1:] != ["models"]
        )
        if is_inference:
            inference_entered.set()
            await release_inference.wait()
        async for item in real_process(command, run, env, timeout, check=check, stderr=stderr):
            yield item

    monkeypatch.setattr(executor, "process", gated_process)
    body = {
        "engine": engine,
        "prompt": "fixture prompt",
        "effort": "high",
        "model": "test",
        "output_schema": {"type": "object"},
        "max_concurrency": 1,
    }
    exec_task = asyncio.create_task(client.post(f"/v1/providers/{target}/execute", json=body))
    await asyncio.wait_for(inference_entered.wait(), timeout=5)
    assert executor.capacity.total == 1

    try:
        own, idle, staged = await asyncio.gather(
            client.get(f"/v1/providers/{target}/status", params={"engine": engine}),
            client.get(f"/v1/providers/{other}/status", params={"engine": engine}),
            client.get(
                f"/v1/providers/{staged_id}/status",
                params={"engine": engine, "staged": "true"},
            ),
        )
        assert own.status_code == 200 and own.json()["authenticated"] is True
        assert idle.status_code == 200 and idle.json()["authenticated"] is True
        assert staged.status_code == 200 and staged.json()["authenticated"] is True
        assert executor.capacity.total == 1
        if engine == "codex":
            assert (target_home / ".codex" / "config.toml").read_text() == (
                'cli_auth_credentials_store = "file"\n'
            )
    finally:
        release_inference.set()

    exec_resp = await exec_task
    assert exec_resp.status_code == 200, exec_resp.text
    assert executor.capacity.total == 0

    # 多并发全局满载（CORANTO_CLI_RUNNER_MAX_CONCURRENCY=2）下同理不阻塞 /status。
    monkeypatch.setenv("CORANTO_CLI_RUNNER_MAX_CONCURRENCY", "2")
    monkeypatch.setattr(executor, "process", real_process)
    async with (
        executor.capacity.slot(target, 2),
        executor.capacity.slot(target, 2),
    ):
        assert executor.capacity.total == 2
        res_target, res_other, res_staged = await asyncio.gather(
            client.get(f"/v1/providers/{target}/status", params={"engine": engine}),
            client.get(f"/v1/providers/{other}/status", params={"engine": engine}),
            client.get(
                f"/v1/providers/{staged_id}/status",
                params={"engine": engine, "staged": "true"},
            ),
        )
        assert res_target.status_code == 200 and res_target.json()["authenticated"] is True
        assert res_other.status_code == 200 and res_other.json()["authenticated"] is True
        assert res_staged.status_code == 200 and res_staged.json()["authenticated"] is True
        assert executor.capacity.total == 2
    assert executor.capacity.total == 0


async def test_status_waits_and_yields_to_exclusive_write_operations(client, monkeypatch):
    provider, other = uuid4(), uuid4()
    _seed_credentials("codex", provider)
    _seed_credentials("codex", other)

    # 1. 独占写操作（logout / models）长持槽期间，同服务 /status 2s 超时返回 503，
    # 其他服务 /status 正常返回 200。
    async with executor.capacity.slot(provider, 1, exclusive=True):
        blocked, unaffected = await asyncio.gather(
            client.get(f"/v1/providers/{provider}/status", params={"engine": "codex"}),
            client.get(f"/v1/providers/{other}/status", params={"engine": "codex"}),
        )
        assert blocked.status_code == 503 and blocked.json() == {"code": "CLI_RUNNER_BUSY"}
        assert unaffected.status_code == 200 and unaffected.json()["authenticated"] is True

    # 2. 在途 /status 期间 logout 等待其完成后再删目录，写者优先阻止新 /status 插队。
    probe_entered = asyncio.Event()
    release_probe = asyncio.Event()
    order: list[str] = []
    real_is_auth = executor.is_authenticated
    real_rmtree = shutil.rmtree
    provider_home = executor.HOMES / str(provider)

    def tracking_rmtree(path, *args, **kwargs):
        if Path(path) == provider_home:
            order.append("logout_rmtree")
        return real_rmtree(path, *args, **kwargs)

    async def gated_is_auth(engine, run, home, env):
        if engine == "codex":
            order.append("probe1_start")
            probe_entered.set()
            await release_probe.wait()
            order.append("probe1_end")
            return await real_is_auth(engine, run, home, env)
        order.append("probe2_start")
        return await real_is_auth(engine, run, home, env)

    monkeypatch.setattr(executor, "is_authenticated", gated_is_auth)
    monkeypatch.setattr(shutil, "rmtree", tracking_rmtree)
    probe1 = asyncio.create_task(
        client.get(f"/v1/providers/{provider}/status", params={"engine": "codex"})
    )
    await asyncio.wait_for(probe_entered.wait(), timeout=5)

    logout_task = asyncio.create_task(
        client.post(f"/v1/providers/{provider}/logout", params={"engine": "codex"})
    )
    async with asyncio.timeout(2):
        while executor.capacity.exclusive_waiters.get((False, provider), 0) == 0:
            await asyncio.sleep(0.01)
    assert provider_home.exists()

    # 不同引擎绕过单飞键，验证新 /status 被 exclusive_waiters 拦在 logout 之后。
    probe2 = asyncio.create_task(
        client.get(f"/v1/providers/{provider}/status", params={"engine": "codebuddy"})
    )
    await asyncio.sleep(0.05)
    assert "probe2_start" not in order

    release_probe.set()
    r_probe1, r_logout, r_probe2 = await asyncio.gather(probe1, logout_task, probe2)
    assert r_probe1.status_code == 200 and r_probe1.json()["authenticated"] is True
    assert r_logout.status_code == 200 and r_logout.json() == {"authenticated": False}
    assert r_probe2.status_code == 200 and r_probe2.json()["authenticated"] is False
    assert order == ["probe1_start", "probe1_end", "logout_rmtree", "probe2_start"]
    assert not (provider_home / ".codex").exists()
    assert not executor.capacity.probes
    assert not executor.capacity.exclusive
    assert not executor.capacity.exclusive_waiters


async def test_exclusive_timeout_releases_waiter_and_unblocks_probe():
    slots = executor.Capacity()
    provider = uuid4()
    async with slots.slot(provider, 1):

        async def doomed_writer():
            with pytest.raises(RunnerError, match="CLI_RUNNER_BUSY"):
                async with slots.slot(provider, 1, exclusive=True):
                    pytest.fail("推理占用期间独占写不应进入")

        writer = asyncio.create_task(doomed_writer())
        async with asyncio.timeout(2):
            while slots.exclusive_waiters.get((False, provider), 0) == 0:
                await asyncio.sleep(0.01)
        # 写者超时退出时务必清理 exclusive_waiters 并唤醒等待中的 probe。
        await asyncio.sleep(0.1)

        async def waiting_probe():
            async with slots.probe(provider):
                return True

        probe_task = asyncio.create_task(waiting_probe())
        await writer
        assert await asyncio.wait_for(probe_task, timeout=1) is True
        assert not slots.exclusive_waiters
        assert not slots.probes


async def test_models_and_handoff_mutex_with_status(client, monkeypatch):
    provider, staging, op = uuid4(), uuid4(), uuid4()
    _seed_credentials("codex", provider)
    _seed_credentials("grok_build", staging, staged=True)

    # 1. /models（exclusive=True）与 /status 保持互斥。
    models_entered = asyncio.Event()
    release_models = asyncio.Event()
    from app import main as runner_main

    real_models = runner_main.provider_model_names

    async def gated_models(engine, run, home, env):
        models_entered.set()
        await release_models.wait()
        return await real_models(engine, run, home, env)

    monkeypatch.setattr(runner_main, "provider_model_names", gated_models)
    models_task = asyncio.create_task(
        client.get(f"/v1/providers/{provider}/models", params={"engine": "codex"})
    )
    await asyncio.wait_for(models_entered.wait(), timeout=5)
    try:
        blocked = await client.get(
            f"/v1/providers/{provider}/status", params={"engine": "codex"}
        )
        assert blocked.status_code == 503 and blocked.json() == {"code": "CLI_RUNNER_BUSY"}
    finally:
        release_models.set()
    assert (await models_task).status_code == 200
    monkeypatch.setattr(runner_main, "provider_model_names", real_models)

    # 2. adopt-staging 独占期间与待决 handoff 期间，live 与 staged 的 /status 均互斥返回 503。
    adopt_entered = asyncio.Event()
    release_adopt = asyncio.Event()
    real_handoff_models = handoffs.provider_model_names

    async def gated_handoff_models(engine, run, home, env):
        adopt_entered.set()
        await release_adopt.wait()
        return await real_handoff_models(engine, run, home, env)

    monkeypatch.setattr(handoffs, "provider_model_names", gated_handoff_models)
    body = {
        "handoff_id": str(op),
        "staging_id": str(staging),
        "engine": "grok_build",
        "previous_engine": "codex",
    }
    adopt_task = asyncio.create_task(
        client.post(f"/v1/providers/{provider}/adopt-staging", json=body)
    )
    await asyncio.wait_for(adopt_entered.wait(), timeout=5)
    try:
        live_busy, staged_busy = await asyncio.gather(
            client.get(f"/v1/providers/{provider}/status", params={"engine": "codex"}),
            client.get(
                f"/v1/providers/{staging}/status",
                params={"engine": "grok_build", "staged": "true"},
            ),
        )
        assert live_busy.status_code == 503 and live_busy.json() == {"code": "CLI_RUNNER_BUSY"}
        assert staged_busy.status_code == 503 and staged_busy.json() == {
            "code": "CLI_RUNNER_BUSY"
        }
    finally:
        release_adopt.set()
    assert (await adopt_task).status_code == 200

    # 待决 handoff（.handoffs/<provider>.json 存在）期间，live 与 staged /status 均返回 503。
    pending_live = await client.get(
        f"/v1/providers/{provider}/status", params={"engine": "grok_build"}
    )
    pending_staged = await client.get(
        f"/v1/providers/{staging}/status",
        params={"engine": "grok_build", "staged": "true"},
    )
    assert pending_live.status_code == 503 and pending_live.json() == {
        "code": "CLI_RUNNER_BUSY"
    }
    assert pending_staged.status_code == 503 and pending_staged.json() == {
        "code": "CLI_RUNNER_BUSY"
    }

    # resolve-handoff 独占期间互斥，收口后 /status 恢复 200。
    resolve_entered = asyncio.Event()
    release_resolve = asyncio.Event()
    real_finish = handoffs.Transfer.finish

    async def gated_finish(self):
        resolve_entered.set()
        await release_resolve.wait()
        return await real_finish(self)

    monkeypatch.setattr(handoffs.Transfer, "finish", gated_finish)
    resolve_task = asyncio.create_task(
        client.post(f"/v1/providers/{provider}/handoffs/{op}/resolve", json={"committed": True})
    )
    await asyncio.wait_for(resolve_entered.wait(), timeout=5)
    try:
        resolving = await client.get(
            f"/v1/providers/{provider}/status", params={"engine": "grok_build"}
        )
        assert resolving.status_code == 503 and resolving.json() == {"code": "CLI_RUNNER_BUSY"}
    finally:
        release_resolve.set()
    assert (await resolve_task).status_code == 200
    settled = await client.get(
        f"/v1/providers/{provider}/status", params={"engine": "grok_build"}
    )
    assert settled.status_code == 200 and settled.json()["authenticated"] is True


async def test_sweep_stale_staging_and_reserved_staging_race(tmp_path, monkeypatch):
    homes = tmp_path / "homes"
    homes.mkdir()
    monkeypatch.setattr(executor, "HOMES", homes)
    cap = executor.Capacity()
    monkeypatch.setattr(executor, "capacity", cap)

    probing_id, stale_id = uuid4(), uuid4()
    staging_root = homes / ".staging"
    probing_dir = staging_root / str(probing_id)
    stale_dir = staging_root / str(stale_id)
    probing_dir.mkdir(parents=True)
    stale_dir.mkdir(parents=True)
    os.utime(probing_dir, (1, 1))
    os.utime(stale_dir, (1, 1))

    async with cap.probe(probing_id, staged=True):
        executor.sweep_stale_staging(set())
        assert probing_dir.exists()
        assert not stale_dir.exists()

    assert not cap.probes
    executor.sweep_stale_staging(set())
    assert not probing_dir.exists()

    # reserved_staging 遇到并发收口删除的 .handoffs/*.json（FileNotFoundError）应安全跳过。
    handoffs_dir = homes / ".handoffs"
    handoffs_dir.mkdir(parents=True)
    vanished = handoffs_dir / f"{uuid4()}.json"
    kept = handoffs_dir / f"{uuid4()}.json"
    kept_staging = str(uuid4())
    vanished.write_text(json.dumps({"staging_id": str(uuid4())}))
    kept.write_text(json.dumps({"staging_id": kept_staging}))

    real_read_bytes = Path.read_bytes

    def flaky_read_bytes(self):
        if self == vanished:
            raise FileNotFoundError(self)
        return real_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", flaky_read_bytes)
    assert executor.reserved_staging() == {kept_staging}


async def test_status_probe_single_flight_and_cancellation(client, tmp_path, monkeypatch):
    provider = uuid4()
    _seed_credentials("codex", provider)

    # 1. 同目标高频并发 /status 命中单飞合并，底层探测仅执行一次。
    calls = 0
    started = asyncio.Event()
    release = asyncio.Event()
    real_is_auth = executor.is_authenticated

    async def counting_is_auth(engine, run, home, env):
        nonlocal calls
        calls += 1
        started.set()
        await release.wait()
        return await real_is_auth(engine, run, home, env)

    monkeypatch.setattr(executor, "is_authenticated", counting_is_auth)
    tasks = [
        asyncio.create_task(
            client.get(f"/v1/providers/{provider}/status", params={"engine": "codex"})
        )
        for _ in range(6)
    ]
    await asyncio.wait_for(started.wait(), timeout=5)
    release.set()
    responses = await asyncio.gather(*tasks)
    assert calls == 1
    assert all(r.status_code == 200 and r.json()["authenticated"] is True for r in responses)

    # 单飞完成后再次请求会发起新探测，不返回陈旧缓存。
    fresh = await client.get(f"/v1/providers/{provider}/status", params={"engine": "codex"})
    assert fresh.status_code == 200 and calls == 2

    # 2. 单个调用方取消不影响其他并发等待者。
    started.clear()
    release.clear()
    waiter_a = asyncio.create_task(
        client.get(f"/v1/providers/{provider}/status", params={"engine": "codex"})
    )
    waiter_b = asyncio.create_task(
        client.get(f"/v1/providers/{provider}/status", params={"engine": "codex"})
    )
    await asyncio.wait_for(started.wait(), timeout=5)
    waiter_a.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter_a
    release.set()
    resp_b = await waiter_b
    assert resp_b.status_code == 200 and resp_b.json()["authenticated"] is True
    assert calls == 3

    # 3. 全部等待者取消时立即移除单飞映射并回收真实子进程。
    monkeypatch.setattr(executor, "is_authenticated", real_is_auth)
    sub_started = tmp_path / "probe-started"
    sub_done = tmp_path / "probe-done"
    slow_codex = tmp_path / "codex"
    slow_codex.write_text(
        "#!/usr/bin/env python3\n"
        "import sys, time\n"
        "from pathlib import Path\n"
        "if sys.argv[1:] == ['--version']:\n"
        "    print('fixture 1.2.3')\n"
        "    sys.exit(0)\n"
        "if sys.argv[1:] == ['login', 'status']:\n"
        f"    Path({str(sub_started)!r}).touch()\n"
        "    time.sleep(0.5)\n"
        f"    Path({str(sub_done)!r}).touch()\n"
        "    sys.exit(0)\n"
    )
    slow_codex.chmod(0o755)

    p1 = asyncio.create_task(
        client.get(f"/v1/providers/{provider}/status", params={"engine": "codex"})
    )
    p2 = asyncio.create_task(
        client.get(f"/v1/providers/{provider}/status", params={"engine": "codex"})
    )
    async with asyncio.timeout(3):
        while not sub_started.exists():
            await asyncio.sleep(0.01)
    p1.cancel()
    with pytest.raises(asyncio.CancelledError):
        await p1
    p2.cancel()
    with pytest.raises(asyncio.CancelledError):
        await p2
    assert not executor.capacity.status_probes
    assert not executor.capacity.probes
    assert executor.capacity.probe_running == 0
    await asyncio.sleep(0.6)
    assert not sub_done.exists()

    # 4. capacity.close() 回收在途探测任务。
    sub_started.unlink(missing_ok=True)
    sub_done.unlink(missing_ok=True)
    p3 = asyncio.create_task(
        client.get(f"/v1/providers/{provider}/status", params={"engine": "codex"})
    )
    async with asyncio.timeout(3):
        while not sub_started.exists():
            await asyncio.sleep(0.01)
    await executor.capacity.close()
    with pytest.raises(asyncio.CancelledError):
        await p3
    assert not executor.capacity.status_probes
    assert not executor.capacity.probes
    assert executor.capacity.probe_running == 0
    await asyncio.sleep(0.6)
    assert not sub_done.exists()


async def test_status_probe_bounded_concurrency_isolated_from_inference(client, monkeypatch):
    cap = executor.Capacity(probe_concurrency=2, probe_wait_timeout=0.15)
    monkeypatch.setattr(executor, "capacity", cap)
    p1, p2, p3 = uuid4(), uuid4(), uuid4()
    for pid in (p1, p2, p3):
        _seed_credentials("codex", pid)

    entered = 0
    two_running = asyncio.Event()
    release = asyncio.Event()
    real_is_auth = executor.is_authenticated

    async def slow_is_auth(engine, run, home, env):
        nonlocal entered
        entered += 1
        if entered >= 2:
            two_running.set()
        await release.wait()
        return await real_is_auth(engine, run, home, env)

    monkeypatch.setattr(executor, "is_authenticated", slow_is_auth)
    t1 = asyncio.create_task(
        client.get(f"/v1/providers/{p1}/status", params={"engine": "codex"})
    )
    t2 = asyncio.create_task(
        client.get(f"/v1/providers/{p2}/status", params={"engine": "codex"})
    )
    await asyncio.wait_for(two_running.wait(), timeout=5)
    assert cap.probe_running == 2
    assert cap.total == 0

    # 第 3 个不同目标超限时返回 503 CLI_RUNNER_BUSY；同目标重复请求命中单飞不受并发上限阻断。
    t1_dup = asyncio.create_task(
        client.get(f"/v1/providers/{p1}/status", params={"engine": "codex"})
    )
    overflow = await client.get(f"/v1/providers/{p3}/status", params={"engine": "codex"})
    assert overflow.status_code == 503 and overflow.json() == {"code": "CLI_RUNNER_BUSY"}

    # 独立探测并发打满时，推理请求完全不受阻塞。
    infer = await client.post(
        f"/v1/providers/{p3}/execute",
        json={
            "engine": "codex",
            "prompt": "fixture prompt",
            "effort": "high",
            "model": "test",
            "output_schema": {"type": "object"},
        },
    )
    assert infer.status_code == 200, infer.text

    release.set()
    r1, r2, r1_dup = await asyncio.gather(t1, t2, t1_dup)
    assert r1.status_code == 200 and r2.status_code == 200 and r1_dup.status_code == 200
    assert entered == 2
    assert cap.probe_running == 0
    await cap.close()

    # 同样支持通过模块常量覆盖独立探测并发上限与等待超时。
    monkeypatch.setattr(executor, "STATUS_PROBE_MAX_CONCURRENCY", 1)
    monkeypatch.setattr(executor, "STATUS_PROBE_WAIT_TIMEOUT", 0.1)
    default_cap = executor.Capacity()
    monkeypatch.setattr(executor, "capacity", default_cap)
    one_running = asyncio.Event()
    release_one = asyncio.Event()

    async def hold_once(engine, run, home, env):
        one_running.set()
        await release_one.wait()
        return await real_is_auth(engine, run, home, env)

    monkeypatch.setattr(executor, "is_authenticated", hold_once)
    first = asyncio.create_task(
        client.get(f"/v1/providers/{p1}/status", params={"engine": "codex"})
    )
    await asyncio.wait_for(one_running.wait(), timeout=5)
    try:
        second = await client.get(f"/v1/providers/{p2}/status", params={"engine": "codex"})
        assert second.status_code == 503 and second.json() == {"code": "CLI_RUNNER_BUSY"}
    finally:
        release_one.set()
    assert (await first).status_code == 200
    assert default_cap.probe_running == 0
    await default_cap.close()


def test_codex_prepare_home_readonly_fast_path_and_atomic_write(tmp_path, monkeypatch):
    adapter = ADAPTER_REGISTRY["codex"]
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    env = adapter.prepare_home(home)
    config = Path(env["CODEX_HOME"])
    target = config / "config.toml"
    assert target.read_text(encoding="utf-8") == 'cli_auth_credentials_store = "file"\n'
    assert target.stat().st_mode & 0o777 == 0o600
    assert [p.name for p in config.iterdir()] == ["config.toml"]

    # 内容已匹配时走只读快速路径，不触发写入或 os.replace。
    before = target.stat()

    def forbid_replace(*args, **kwargs):
        pytest.fail("只读快速路径不应调用 os.replace")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", forbid_replace)
        adapter.prepare_home(home)
    after = target.stat()
    assert (after.st_ino, after.st_mtime_ns) == (before.st_ino, before.st_mtime_ns)

    # 内容被篡改或包含非法 UTF-8 时，原子替换为正确 0o600 内容且不残留临时文件。
    target.write_bytes(b"\xff\xfe")
    adapter.prepare_home(home)
    assert target.read_text(encoding="utf-8") == 'cli_auth_credentials_store = "file"\n'
    assert target.stat().st_mode & 0o777 == 0o600
    assert [p.name for p in config.iterdir()] == ["config.toml"]

    # os.replace 失败时清理临时文件。
    target.write_text("stale = true\n")

    def fail_replace(*args, **kwargs):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_replace)
        with pytest.raises(OSError, match="disk full"):
            adapter.prepare_home(home)
    assert [p.name for p in config.iterdir()] == ["config.toml"]


async def test_credentials_race_and_atomic_mark_rejected(tmp_path, monkeypatch):
    # 1. account_files 跳过并发删除导致的 FileNotFoundError。
    auth_dir = tmp_path / "auth"
    auth_dir.mkdir(mode=0o700)
    vanished = auth_dir / "a.info"
    surviving = auth_dir / "b.info"
    vanished.write_text("{}")
    surviving.write_text("{}")

    real_stat = Path.stat

    def flaky_stat(self, *args, **kwargs):
        if self == vanished:
            raise FileNotFoundError(self)
        return real_stat(self, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "stat", flaky_stat)
        assert credentials.account_files(auth_dir) == [surviving]

    # 2. mark_rejected 采用同目录临时文件 (0o600) + os.replace 原子写入并在异常时清理。
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir(mode=0o700)
    (codex_dir / "auth.json").write_text("{}")
    revision = credentials.auth_revision(codex_dir, "codex")
    assert revision is not None

    def fail_replace(*args, **kwargs):
        raise OSError("replace failed")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_replace)
        with pytest.raises(OSError, match="replace failed"):
            credentials.mark_rejected(codex_dir, "codex", revision)
    assert sorted(p.name for p in codex_dir.iterdir()) == ["auth.json"]

    credentials.mark_rejected(codex_dir, "codex", revision)
    marker = codex_dir / ".coranto-rejected-auth"
    assert marker.read_text(encoding="utf-8") == revision
    assert marker.stat().st_mode & 0o777 == 0o600
    assert sorted(p.name for p in codex_dir.iterdir()) == [
        ".coranto-rejected-auth",
        "auth.json",
    ]

    # 3. codex_catalog.retry_catalog 401 时复用 mark_rejected(config, "codex", revision)。
    marker.unlink()
    fake_codex = tmp_path / "codex-app-server"
    fake_codex.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys\n"
        "for line in sys.stdin:\n"
        "    req = json.loads(line)\n"
        "    if req['method'] == 'model/list':\n"
        "        sys.stderr.write(\n"
        "            'event.name=\"codex.api_request\" duration_ms=10 '\n"
        "            'http.response.status_code=401 endpoint=\"/models\" '\n"
        "            'auth.header_attached=true \\n'\n"
        "        )\n"
        "        sys.stderr.flush()\n"
        "    print(json.dumps({'id': req['id'], 'result': {}}), flush=True)\n"
    )
    fake_codex.chmod(0o755)
    called = []
    real_mark_rejected = codex_catalog.mark_rejected

    def spy_mark_rejected(config, engine, rev):
        called.append((config, engine, rev))
        return real_mark_rejected(config, engine, rev)

    async def resolve_fake(_engine):
        return str(fake_codex)

    monkeypatch.setattr(codex_catalog, "resolve_binary", resolve_fake)
    monkeypatch.setattr(codex_catalog, "mark_rejected", spy_mark_rejected)
    with pytest.raises(RunnerError, match="CLI_AUTH_REQUIRED"):
        await codex_catalog.retry_catalog(
            tmp_path, {"PATH": os.defpath, "CODEX_HOME": str(codex_dir)}, 1024 * 1024
        )
    assert called == [(codex_dir, "codex", revision)]
    assert marker.read_text(encoding="utf-8") == revision
    assert marker.stat().st_mode & 0o777 == 0o600
