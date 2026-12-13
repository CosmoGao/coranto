"""在断网成品镜像里检查登录、账号目录及 Grok 与 CodeBuddy 推理。"""

import asyncio
import base64
import hashlib
import io
import json
import os
import secrets
import shutil
import tarfile
import tempfile
from contextlib import contextmanager
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

import httpx

from app import executor, runtime_upgrade, upgrade_api, upgrade_sources
from app.adapters import ADAPTER_REGISTRY, Command, Execute
from app.catalog import provider_model_names
from app.handoffs import Handoff, Transfer
from app.main import app
from app.output import RunnerError


async def verify_codex_catalog():
    provider = uuid4()
    with executor.workspace(provider, ADAPTER_REGISTRY["codex"]) as (run, home, env):
        config = Path(env["CODEX_HOME"])
        # 断网容器中的合成账号，凭据只供本地目录夹具使用。
        claims = {"https://api.openai.com/auth": {"chatgpt_account_id": "fixture"}}
        payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
        token = f"e30.{payload}.Zg"
        (config / "auth.json").write_text(
            json.dumps(
                {
                    "auth_mode": "chatgpt",
                    "tokens": {
                        "id_token": token,
                        "access_token": token,
                        "refresh_token": "fixture",
                        "account_id": "fixture",
                    },
                    "last_refresh": datetime.now(UTC).isoformat(),
                }
            )
        )
        _, bundled = await executor.capture(
            Command(["codex", "debug", "models", "--bundled"]), run, env
        )
        template = json.loads(bundled)["models"][0]
        visible = ["fixture-fast", "fixture-deep"]

        class Catalog(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path.split("?")[0] != "/models":
                    self.send_error(404)
                    return
                if self.server.reply != 200:
                    self.send_response(self.server.reply)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    if self.server.reply == 401:
                        self.wfile.write(b'{"error":{"code":"token_invalidated"}}')
                    return
                models = [dict(template, slug=slug, visibility="list") for slug in visible]
                models.append(dict(template, slug="fixture-hidden", visibility="hide"))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"models": models}).encode())

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Catalog) as server:
            server.reply = 200
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                with (config / "config.toml").open("a") as stream:
                    stream.write(f'openai_base_url = "http://127.0.0.1:{server.server_port}"\n')
                assert await executor.codex_model_names(run, home, env) == visible
                visible[1] = "fixture-new"
                assert await executor.codex_model_names(run, home, env) == visible
                await verify_codex_switch(config, server)
                server.reply = 401
                try:
                    await executor.codex_model_names(run, home, env)
                except RunnerError as error:
                    assert error.code == "CLI_AUTH_REQUIRED", error.code
                else:
                    raise AssertionError("厂商撤销授权后应要求重新登录")
                rc, _ = await executor.capture(Command(["codex", "login", "status"]), run, env)
                assert rc == 0 and not await executor.is_authenticated("codex", run, home, env)
                # 模拟重新授权后的文件替换，验证旧凭据的拒绝标记不会影响新目录。
                replacement = config / "login-fixture.json"
                replacement.write_bytes((config / "auth.json").read_bytes())
                replacement.replace(config / "auth.json")
                server.reply = 200
                assert await executor.is_authenticated("codex", run, home, env)
                assert await executor.codex_model_names(run, home, env) == visible
            finally:
                server.shutdown()
                thread.join()
        try:
            await executor.codex_model_names(run, home, env)
        except RunnerError as error:
            assert error.code == "CLI_EXECUTION_FAILED", error.code
            assert await executor.is_authenticated("codex", run, home, env)
        else:
            raise AssertionError("断网时不能将 CLI 内置目录返回给管理员")

    return provider


async def verify_codex_switch(selected_config, server):
    # 临时账号沿用刚选模的凭据和缓存，厂商在保存前改变响应。
    target, stage_id = uuid4(), uuid4()
    staged = executor.HOMES / ".staging" / str(stage_id)
    shutil.copytree(selected_config, staged / ".codex")
    with executor.workspace(target, ADAPTER_REGISTRY["grok_build"]) as (_, home, _):
        old = home / ".grok/auth.json"
        old.write_text("original-fixture")
    workspace = executor.workspace

    @contextmanager
    def test_workspace(*args, **kwargs):
        with workspace(*args, **kwargs) as work:
            if "CODEX_HOME" in work[2]:
                with (Path(work[2]["CODEX_HOME"]) / "config.toml").open("a") as config:
                    config.write(f'openai_base_url = "http://127.0.0.1:{server.server_port}"\n')
            yield work

    with patch.object(executor, "workspace", test_workspace):
        transfer = Transfer(
            target,
            Handoff(
                handoff_id=uuid4(),
                staging_id=stage_id,
                engine="codex",
                previous_engine="grok_build",
            ),
        )
        credential = staged / ".codex/auth.json"
        before = credential.read_bytes()
        cache = staged / ".codex/models_cache.json"
        selected = cache.read_bytes()
        for status, expected in [(503, "CLI_EXECUTION_FAILED"), (401, "CLI_AUTH_REQUIRED")]:
            server.reply = status
            try:
                await transfer.prepare()
            except RunnerError as error:
                assert error.code == expected, error.code
            else:
                raise AssertionError("Codex 目录校验失败时应在交接前返回")
            assert old.read_text() == "original-fixture" and credential.read_bytes() == before
            assert cache.read_bytes() == selected
            assert not transfer.record.exists() and not transfer.backup.exists()

        # 模拟重新登录替换凭据，再用同一临时目录保存。
        replacement = credential.with_suffix(".renewed")
        replacement.write_bytes(before)
        replacement.replace(credential)
        server.reply = 200
        await transfer.prepare()
        assert (transfer.backup / ".grok/auth.json").read_text() == "original-fixture"
        await transfer.finish()
        assert not transfer.backup.exists() and not staged.exists()
        with executor.workspace(target, ADAPTER_REGISTRY["codex"]) as work:
            assert await executor.is_authenticated("codex", *work)


async def expect_catalog_error(engine, workspace, code):
    try:
        await provider_model_names(engine, *workspace)
    except RunnerError as error:
        assert error.code == code, error.code
    else:
        raise AssertionError(f"{engine} 应返回 {code}")


async def expect_handoff_error(provider, staging_id, engine, code, **fixture_env):
    transfer = Transfer(
        provider,
        Handoff(
            handoff_id=uuid4(), staging_id=staging_id, engine=engine, previous_engine="codex"
        ),
    )
    original = transfer.live / ".codex/auth.json"
    before = original.read_bytes()
    workspace = executor.workspace

    @contextmanager
    def staged_workspace(*args, **kwargs):
        with workspace(*args, **kwargs) as work:
            work[2].update(fixture_env)
            yield work

    with patch.object(executor, "workspace", staged_workspace):
        try:
            await transfer.prepare()
        except RunnerError as error:
            assert error.code == code, error.code
        else:
            raise AssertionError("目标账号校验失败时应保留原凭据")
    assert (
        transfer.stage.is_dir()
        and not transfer.record.exists()
        and not transfer.backup.exists()
    )
    assert original.read_bytes() == before


async def verify_npm_install():
    package = "@openai/codex"
    version = "9.8.7"
    manifest = {
        "name": package,
        "version": version,
        "bin": {"codex": "bin.js"},
        "scripts": {"postinstall": "exit 1"},
    }
    compressed = io.BytesIO()
    with tarfile.open(fileobj=compressed, mode="w:gz") as tar:
        for name, body in {
            "package.json": json.dumps(manifest).encode(),
            "bin.js": b"#!/usr/bin/env node\nconsole.log('9.8.7')",
        }.items():
            entry = tarfile.TarInfo("package/" + name)
            entry.size = len(body)
            entry.mode = 0o755
            tar.addfile(entry, io.BytesIO(body))
    archive = compressed.getvalue()
    integrity = base64.b64encode(hashlib.sha512(archive).digest()).decode()
    asset = f"/{package}/-/codex-{version}.tgz"

    class Registry(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            if self.path == asset:
                self.wfile.write(archive)
            else:
                data = {**manifest, "dist": {"tarball": base + asset, "integrity": checksum}}
                self.wfile.write(
                    json.dumps(
                        {
                            "name": package,
                            "dist-tags": {"latest": version},
                            "versions": {version: data},
                        }
                    ).encode()
                )

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Registry) as server:
        base = f"http://127.0.0.1:{server.server_port}"
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            with patch.object(upgrade_sources, "NPM_REGISTRY_URL", base):
                for valid in (False, True):
                    checksum = "sha512-" + (integrity if valid else "A" * 86 + "==")
                    with tempfile.TemporaryDirectory(dir=executor.HOMES) as directory:
                        staging = Path(directory)
                        try:
                            await upgrade_sources.install(
                                "codex", upgrade_sources.Target(version), staging
                            )
                        except RunnerError as error:
                            assert (
                                not valid and error.code == "CLI_UPGRADE_CHECKSUM_MISMATCH"
                            ), error
                        else:
                            assert valid and not (staging / "npm-cache").exists()
                            assert (
                                await runtime_upgrade.binary_version(
                                    staging / "install/bin/codex"
                                )
                                == version
                            )
        finally:
            server.shutdown()
            thread.join()


async def verify_grok_upgrade(work):
    # 还原镜像内官方平台包作为环回下载源，断网实测解压、自检与切换。
    binary = Path(shutil.which("grok"))
    version = await runtime_upgrade.binary_version(binary)
    assert version == "1.0.106"
    asset = next(Path("/opt/cli/lib").rglob("grok.br"))
    with tempfile.TemporaryDirectory(dir=executor.HOMES) as directory:
        root = Path(directory)
        old = root / "grok"
        old.write_text(
            "#!/usr/bin/env python3\nimport os, sys\n"
            "if sys.argv[1:] == ['--version']: print('1.0.105')\n"
            f"else: os.execv({str(binary)!r}, sys.argv)\n"
        )
        old.chmod(0o755)
        package = "@xai-official/" + asset.parents[1].name
        path = f"/{package}/-/{asset.parents[1].name}-{version}.tgz"
        tarball = root / "fixture.tgz"
        with tarfile.open(tarball, "w:gz", compresslevel=0) as tar:
            tar.add(asset, arcname="package/bin/grok.br")
        with tarball.open("rb") as stream:
            digest = base64.b64encode(hashlib.file_digest(stream, "sha512").digest()).decode()

        class Registry(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                if self.path == path:
                    with tarball.open("rb") as stream:
                        shutil.copyfileobj(stream, self.wfile)
                else:
                    self.wfile.write(
                        json.dumps(
                            {
                                "version": version,
                                "dist": {
                                    "tarball": base + path,
                                    "integrity": "sha512-" + digest,
                                },
                            }
                        ).encode()
                    )

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Registry) as server:
            base = f"http://127.0.0.1:{server.server_port}"
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                with (
                    patch.dict(os.environ, PATH=str(root) + ":" + os.environ["PATH"]),
                    patch.object(upgrade_sources, "NPM_REGISTRY_URL", base),
                ):
                    credential = work[1] / ".grok/auth.json"
                    before = credential.read_bytes()
                    assert await executor.is_authenticated("grok_build", *work)
                    job = upgrade_api.upgrades.start("grok_build")
                    await upgrade_api.upgrades.tasks["grok_build"]
                    assert job["status"] == "succeeded", job
                    assert (job["previous_version"], job["current_version"]) == (
                        "1.0.105",
                        version,
                    )
                    selected = await runtime_upgrade.resolve_binary("grok_build")
                    assert selected.is_relative_to(executor.HOMES / ".cli-runtime")
                    assert await runtime_upgrade.binary_version(selected) == version
                    assert await provider_model_names("grok_build", *work) == ["fixture-fast"]
                    assert credential.read_bytes() == before
            finally:
                server.shutdown()
                thread.join()


async def verify_grok_catalog(provider):
    status = 200
    name = "fixture-fast"

    class Models(BaseHTTPRequestHandler):
        def do_GET(self):
            assert self.path == "/v1/models"
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps(
                    {
                        "object": "list",
                        "data": [
                            {"id": name, "object": "model", "created": 0, "owned_by": "fixture"}
                        ],
                    }
                ).encode()
            )

        def log_message(self, *args):
            pass

    staged = uuid4()
    with executor.workspace(staged, ADAPTER_REGISTRY["grok_build"], staged=True) as work:
        run, home, env = work
        config = home / ".grok"
        (config / "auth.json").write_text("{}")
        with ThreadingHTTPServer(("127.0.0.1", 0), Models) as server:
            env.update(
                XAI_API_KEY="fixture",
                GROK_MODELS_LIST_URL=f"http://127.0.0.1:{server.server_port}/v1/models",
            )
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                assert await provider_model_names("grok_build", *work) == [name]
                if executor.HOMES.is_relative_to("/data/cli-homes"):
                    await verify_grok_upgrade(work)
                name = "fixture-deep"
                assert await provider_model_names("grok_build", *work) == [name]
                status = 401
                await expect_catalog_error("grok_build", work, "CLI_AUTH_REQUIRED")
                assert not await executor.is_authenticated("grok_build", *work)
                credential = config / "auth.json"
                credential.write_text('{"renewed":true}')
                status = 200
                assert await provider_model_names("grok_build", *work) == [name]
                cached = (config / "models_cache.json").read_bytes()
                for response_status, code in [
                    (500, "CLI_EXECUTION_FAILED"),
                    (401, "CLI_AUTH_REQUIRED"),
                ]:
                    status = response_status
                    await expect_handoff_error(
                        provider,
                        staged,
                        "grok_build",
                        code,
                        XAI_API_KEY="fixture",
                        GROK_MODELS_LIST_URL=env["GROK_MODELS_LIST_URL"],
                    )
                    assert (config / "models_cache.json").read_bytes() == cached
                    assert credential.read_text() == '{"renewed":true}'
                credential.write_text('{"renewed":"again"}')
            finally:
                server.shutdown()
                thread.join()
        previous = (config / "models_cache.json").read_bytes()
        await expect_catalog_error("grok_build", work, "CLI_EXECUTION_FAILED")
        assert (config / "models_cache.json").read_bytes() == previous
        assert await executor.is_authenticated("grok_build", *work)


async def verify_codebuddy_catalog(provider):
    staged = uuid4()
    with executor.workspace(staged, ADAPTER_REGISTRY["codebuddy"], staged=True) as work:
        _, home, env = work
        config = home / ".local/share/CodeBuddyExtension/Data/Public/auth"
        config.mkdir(parents=True)
        credential = config / "test.info"
        credential.write_text("invalid")
        await expect_catalog_error("codebuddy", work, "CLI_AUTH_REQUIRED")
        assert not await executor.is_authenticated("codebuddy", *work)
        credential.write_text("damaged-after-selection")
        await expect_handoff_error(provider, staged, "codebuddy", "CLI_AUTH_REQUIRED")
        assert credential.read_text() == "damaged-after-selection"
        # 合成 API Key 仅传入断网子进程，验证固定版本 ACP 的实际响应形状。
        env["CODEBUDDY_API_KEY"] = "offline-fixture"
        credential.write_text("{}")
        names = await provider_model_names("codebuddy", *work)
        assert {"default-model", "fast-model"} <= set(names)


async def verify_codebuddy_inference():
    provider = uuid4()
    requests = []
    state = {"status": 200, "parts": ["OK"], "error_body": None}

    class CodeBuddyStub(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            if not self.path.endswith("/chat/completions"):
                self.send_error(404)
                return
            requests.append(body)
            if state["status"] != 200:
                self.send_response(state["status"])
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(state["error_body"]).encode())
                return
            usage = {
                "prompt_tokens": 12,
                "prompt_tokens_details": {"cached_tokens": 4},
                "completion_tokens": 5,
                "total_tokens": 17,
            }
            if body.get("stream"):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                chunks = (
                    [{"role": "assistant"}] + [{"content": p} for p in state["parts"]] + [{}]
                )
                for delta in chunks:
                    frame = {
                        "id": "chatcmpl-cb-fixture",
                        "created": 1,
                        "object": "chat.completion.chunk",
                        "model": body.get("model", "default-model"),
                        "choices": [
                            {
                                "index": 0,
                                "delta": delta,
                                "finish_reason": None if delta else "stop",
                            }
                        ],
                    }
                    if not delta:
                        frame["usage"] = usage
                    self.wfile.write(f"data: {json.dumps(frame)}\n\n".encode())
                    self.wfile.flush()
                self.wfile.write(b"data: [DONE]\n\n")
            else:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(
                    json.dumps(
                        {
                            "id": "chatcmpl-cb-fixture",
                            "created": 1,
                            "object": "chat.completion",
                            "model": body.get("model", "default-model"),
                            "choices": [
                                {
                                    "index": 0,
                                    "message": {
                                        "role": "assistant",
                                        "content": "".join(state["parts"]),
                                    },
                                    "finish_reason": "stop",
                                }
                            ],
                            "usage": usage,
                        }
                    ).encode()
                )

        def log_message(self, *args):
            pass

    def system_text(body):
        chunks = []
        for message in body.get("messages", []):
            if message.get("role") != "system":
                continue
            content = message.get("content", "")
            if isinstance(content, str):
                chunks.append(content)
            elif isinstance(content, list):
                chunks.extend(
                    part.get("text", "")
                    for part in content
                    if isinstance(part, dict) and isinstance(part.get("text"), str)
                )
        return "\n".join(chunks)

    workspace = executor.workspace
    with workspace(provider, ADAPTER_REGISTRY["codebuddy"]) as (_, home, _):
        config = home / ".local/share/CodeBuddyExtension/Data/Public/auth"
        config.mkdir(parents=True, exist_ok=True)
        credential = config / "test.info"
        credential.write_text("{}")

    extra_env = {}
    expected_usage = {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17}
    with ThreadingHTTPServer(("127.0.0.1", 0), CodeBuddyStub) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"

            @contextmanager
            def offline_workspace(target, adapter, *args, **kwargs):
                with workspace(target, adapter, *args, **kwargs) as (run, target_home, env):
                    env.update(
                        CODEBUDDY_BASE_URL=url,
                        CODEBUDDY_API_KEY="offline-fixture",
                        **extra_env,
                    )
                    yield run, target_home, env

            probe_req = Execute(
                engine="codebuddy",
                model="default-model",
                prompt="Reply with OK.",
                timeout_seconds=60,
            )
            schema = {
                "type": "object",
                "properties": {"answer": {"type": "string"}},
                "required": ["answer"],
            }
            structured_req = Execute(
                engine="codebuddy",
                model="default-model",
                prompt="Return the structured answer.",
                system="你是信息分析助手",
                output_schema=schema,
                timeout_seconds=60,
            )
            stream_req = Execute(
                engine="codebuddy",
                model="default-model",
                prompt="Stream the fixture.",
                timeout_seconds=60,
            )
            with patch.object(executor, "workspace", offline_workspace):
                # 1. 非流式探针（execute）
                requests.clear()
                state.update(status=200, parts=["OK"], error_body=None)
                (probe_res,) = [
                    event async for event in executor.execute(provider, probe_req, False)
                ]
                assert probe_res["content"] == "OK", probe_res
                assert probe_res["usage"] == expected_usage, probe_res
                assert len(requests) == 1 and not requests[0].get("tools"), requests

                # 2. 结构化输出（带 output_schema）：请求轮次严格为 1，无任何工具，首轮带 Schema
                requests.clear()
                state.update(status=200, parts=['{"answer":"ok"}'], error_body=None)
                (struct_res,) = [
                    event async for event in executor.execute(provider, structured_req, False)
                ]
                assert json.loads(struct_res["content"]) == {"answer": "ok"}, struct_res
                assert struct_res["usage"] == expected_usage, struct_res
                assert len(requests) == 1 and not requests[0].get("tools"), requests
                sys_prompt = system_text(requests[0])
                assert "你是信息分析助手" in sys_prompt, sys_prompt
                assert (
                    json.dumps(schema, ensure_ascii=False, separators=(",", ":")) in sys_prompt
                ), sys_prompt

                # 3. 流式输出（stream）：增量 delta、跨分片脱敏与终态 usage
                requests.clear()
                state.update(status=200, parts=["one ", "sk-fixt", "ure two"], error_body=None)
                stream_events = [
                    event async for event in executor.execute(provider, stream_req, True)
                ]
                assert len(stream_events) >= 2, stream_events
                assert all(e["type"] == "delta" for e in stream_events[:-1]), stream_events
                assert "".join(e["text"] for e in stream_events[:-1]) == "one [已隐藏] two"
                assert stream_events[-1] == {"type": "done", "usage": expected_usage}
                assert len(requests) == 1 and not requests[0].get("tools"), requests

                # 4. 非 401 错误（400/403/500）：映射 CLI_EXECUTION_FAILED 且不污染有效凭据
                for status, error_body, env_override in (
                    (400, {"error": {"message": "Unauthorized bad param", "code": 400}}, {}),
                    (403, {"error": {"message": "Model forbidden", "code": 403}}, {}),
                    (
                        500,
                        {"error": {"message": "Internal failure", "code": 500}},
                        {"CODEBUDDY_MAX_RETRIES": "0"},
                    ),
                ):
                    extra_env.clear()
                    extra_env.update(env_override)
                    requests.clear()
                    state.update(status=status, error_body=error_body)
                    try:
                        [event async for event in executor.execute(provider, probe_req, False)]
                    except RunnerError as error:
                        assert error.code == "CLI_EXECUTION_FAILED", (status, error.code)
                    else:
                        raise AssertionError(
                            f"CodeBuddy 上游 {status} 应返回 CLI_EXECUTION_FAILED"
                        )
                    assert not (config / ".coranto-rejected-auth").exists()
                    with workspace(provider, ADAPTER_REGISTRY["codebuddy"]) as work:
                        assert await executor.is_authenticated("codebuddy", *work)

                # 5. 非流式 401（不含 Unauthorized 字样）：写拒收并拦截下次调用
                extra_env.clear()
                requests.clear()
                state.update(
                    status=401, error_body={"error": {"message": "Token expired", "code": 401}}
                )
                try:
                    [event async for event in executor.execute(provider, probe_req, False)]
                except RunnerError as error:
                    assert error.code == "CLI_AUTH_REQUIRED", error.code
                else:
                    raise AssertionError("CodeBuddy 401 应返回 CLI_AUTH_REQUIRED")
                assert (config / ".coranto-rejected-auth").is_file()
                with workspace(provider, ADAPTER_REGISTRY["codebuddy"]) as work:
                    assert not await executor.is_authenticated("codebuddy", *work)

                requests.clear()
                try:
                    [event async for event in executor.execute(provider, probe_req, False)]
                except RunnerError as error:
                    assert error.code == "CLI_AUTH_REQUIRED", error.code
                else:
                    raise AssertionError("凭据拒收后下一次调用应在本地直接拒绝")
                assert len(requests) == 0, requests

                # 6. 更新凭据后验证流式 401 同样返回 CLI_AUTH_REQUIRED 并标记拒收
                credential.write_text('{"renewed":true}')
                with workspace(provider, ADAPTER_REGISTRY["codebuddy"]) as work:
                    assert await executor.is_authenticated("codebuddy", *work)
                requests.clear()
                try:
                    [event async for event in executor.execute(provider, stream_req, True)]
                except RunnerError as error:
                    assert error.code == "CLI_AUTH_REQUIRED", error.code
                else:
                    raise AssertionError("CodeBuddy 流式 401 应返回 CLI_AUTH_REQUIRED")
                assert (config / ".coranto-rejected-auth").is_file()
                with workspace(provider, ADAPTER_REGISTRY["codebuddy"]) as work:
                    assert not await executor.is_authenticated("codebuddy", *work)
        finally:
            server.shutdown()
            thread.join()

    # 7. 会话不落盘：验证 .codebuddy/projects 下无任何持久化文件
    projects = home / ".codebuddy/projects"
    assert not projects.exists() or not any(p.is_file() for p in projects.rglob("*")), list(
        projects.rglob("*")
    )


async def verify():
    expected = {
        "codex": "0.177.3",
        "agy": "1.5.29",
        "codebuddy": "2.191.0",
        "grok_build": "1.0.106",
    }
    for engine, version in expected.items():
        assert await executor.inspect_binary(ADAPTER_REGISTRY[engine]) == version
    if executor.HOMES.is_relative_to("/data/cli-homes"):
        await verify_npm_install()
    codex = await verify_codex_catalog()
    await verify_grok_catalog(codex)
    await verify_codebuddy_catalog(codex)
    await verify_codebuddy_inference()
    provider = uuid4()
    request = Execute(engine="grok_build", model="grok-build", prompt="Reply with OK.")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://runner",
        headers={"X-CLI-Runner-Token": os.environ["CORANTO_CLI_RUNNER_TOKEN"]},
    ) as client:
        # 使用上面的本地合成账号，直接用固定版本 Codex 检查交接回滚后仍能登录。
        path = f"/v1/providers/{codex}"
        for committed in (False, True):
            op = str(uuid4())
            prepared = await client.post(
                path + "/adopt-staging", json={"previous_engine": "codex", "handoff_id": op}
            )
            assert prepared.is_success, prepared.text
            backup = executor.HOMES / ".handoffs" / (op + ".old")
            assert (backup / ".codex/auth.json").is_file()
            resolved = await client.post(
                f"{path}/handoffs/{op}/resolve", json={"committed": committed}
            )
            assert resolved.is_success and not backup.exists()
            status = await client.get(path + "/status?engine=codex")
            assert status.json()["authenticated"] == (not committed)
        for engine in ADAPTER_REGISTRY:
            response = await client.get(
                f"/v1/providers/{uuid4()}/models", params={"engine": engine}
            )
            assert response.status_code == 401 and response.json() == {
                "code": "CLI_AUTH_REQUIRED"
            }, (engine, response.text)
        for engine, model in (
            ("grok_build", "grok-build"),
            ("codex", "gpt-5.4"),
            ("codebuddy", "default-model"),
        ):
            path = f"/v1/providers/{uuid4()}"
            body = request.model_dump() | {"engine": engine, "model": model}
            async with asyncio.timeout(8):
                response = await client.post(path + "/execute", json=body)
                assert response.status_code == 401, response.text
                assert response.json() == {"code": "CLI_AUTH_REQUIRED"}
                stream = await client.post(path + "/stream", json=body)
                error = json.loads(stream.text)
                assert error["type"] == "error" and error["code"] == "CLI_AUTH_REQUIRED"

    tool_lists = []

    class ModelStub(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path != "/v1/chat/completions" or body.get("model") != "offline":
                self.send_error(404)
                return
            tool_lists.append(body.get("tools", []))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for delta in (
                {"role": "assistant"},
                {"content": "First "},
                {"content": "second."},
                {},
            ):
                frame = {
                    "id": "chatcmpl-fixture",
                    "created": 1,
                    "object": "chat.completion.chunk",
                    "model": "offline",
                    "choices": [
                        {"index": 0, "delta": delta, "finish_reason": None if delta else "stop"}
                    ],
                }
                if not delta:
                    frame["usage"] = {
                        "prompt_tokens": 8,
                        "prompt_tokens_details": {"cached_tokens": 4},
                        "completion_tokens": 3,
                        "total_tokens": 11,
                    }
                self.wfile.write(f"data: {json.dumps(frame)}\n\n".encode())
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")

        def log_message(self, *args):
            pass

    workspace = executor.workspace
    with ThreadingHTTPServer(("127.0.0.1", 0), ModelStub) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"

            @contextmanager
            def offline_workspace(provider, adapter):
                with workspace(provider, adapter) as (run, home, env):
                    (home / ".grok/config.toml").write_text(
                        f'[model.offline]\nmodel="offline"\nbase_url="{url}/v1"\n'
                        'name="Offline"\napi_key="offline-fixture"\n'
                    )
                    # 仅在模拟模型的子进程内设置测试值，容器使用 --network none。
                    env.update(XAI_API_KEY="offline-fixture", GROK_CLI_CHAT_PROXY_BASE_URL=url)
                    yield run, home, env

            local = request.model_copy(update={"model": "offline", "timeout_seconds": 60})
            usage = {"prompt_tokens": 8, "completion_tokens": 3, "total_tokens": 11}
            with patch.object(executor, "workspace", offline_workspace):
                (result,) = [event async for event in executor.execute(provider, local, False)]
                assert result["content"] == "First second." and result["usage"] == usage, result
                assert tool_lists and all(tools == [] for tools in tool_lists), tool_lists
                tool_lists.clear()
                events = [event async for event in executor.execute(provider, local, True)]
                assert events == [
                    {"type": "delta", "text": "First "},
                    {"type": "delta", "text": "second."},
                    {"type": "done", "usage": usage},
                ], events
                assert tool_lists and all(tools == [] for tools in tool_lists), tool_lists
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    os.environ["CORANTO_CLI_RUNNER_TOKEN"] = secrets.token_hex(32)
    volume = executor.HOMES if os.access(executor.HOMES, os.W_OK) else None
    with tempfile.TemporaryDirectory(dir=volume) as homes:
        executor.HOMES = Path(homes)
        asyncio.run(verify())
    print("四款 CLI 目录鉴权、Grok 与 CodeBuddy 推理及 Codex 凭据交接回滚和提交通过。")
