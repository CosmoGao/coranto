"""在断网成品镜像里检查 Codex/Grok 认证以及真实 Grok 的模型请求和响应。"""

import asyncio
import json
import os
import secrets
import tempfile
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

import httpx

from app import executor
from app.adapters import Execute
from app.main import app


async def verify():
    provider = uuid4()
    request = Execute(engine="grok_build", model="grok-build", prompt="Reply with OK.")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://runner",
        headers={"X-CLI-Runner-Token": os.environ["CORANTO_CLI_RUNNER_TOKEN"]},
    ) as client:
        for engine, model in (("grok_build", "grok-build"), ("codex", "gpt-5.4")):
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
    with tempfile.TemporaryDirectory() as homes:
        executor.HOMES = Path(homes)
        asyncio.run(verify())
    print("Codex 和 Grok 认证检查通过；Grok 零工具、流式分片和真实用量检查通过。")
