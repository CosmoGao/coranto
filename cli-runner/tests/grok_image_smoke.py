"""在断网的成品镜像里检查真实 Grok 的认证错误和发给模型的工具列表。"""

import asyncio
import json
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from uuid import uuid4

import httpx

from app import executor
from app.adapters import ADAPTER_REGISTRY, Execute
from app.main import app


async def verify():
    provider = uuid4()
    request = Execute(engine="grok_build", model="grok-build", prompt="Reply with OK.")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://runner"
    ) as client:
        response = await client.post(
            f"/v1/providers/{provider}/execute", json=request.model_dump()
        )
        assert response.status_code == 401, response.text
        assert response.json() == {"code": "CLI_AUTH_REQUIRED"}

    tool_lists = []

    class ModelStub(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/v1/chat/completions" and body.get("model") == "offline":
                tool_lists.append(body.get("tools", []))
            self.send_error(401)

        def log_message(self, *args):
            pass

    adapter = ADAPTER_REGISTRY[request.engine]
    with ThreadingHTTPServer(("127.0.0.1", 0), ModelStub) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            for stream in (False, True):
                with executor.workspace(provider, adapter) as (run, home, env):
                    (home / ".grok/config.toml").write_text(
                        f'[model.offline]\nmodel="offline"\nbase_url="{url}/v1"\n'
                        'name="Offline"\napi_key="offline-fixture"\n'
                    )
                    # 仅在模拟模型的子进程内设置测试值，容器使用 --network none。
                    env.update(XAI_API_KEY="offline-fixture", GROK_CLI_CHAT_PROXY_BASE_URL=url)
                    local = request.model_copy(update={"model": "offline"})
                    command = adapter.command(local, run, stream, 60)
                    tool_lists.clear()
                    await executor.capture(command, run, env, timeout=60)
                    assert tool_lists and all(tools == [] for tools in tool_lists), tool_lists
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as homes:
        executor.HOMES = Path(homes)
        asyncio.run(verify())
    print("Grok 未登录返回 401 CLI_AUTH_REQUIRED，两种输出模式的模型请求均无工具。")
