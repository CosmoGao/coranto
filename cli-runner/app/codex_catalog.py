"""Codex 目录失败时区分本地登录记录与厂商实际接受的凭据。"""

import asyncio
import json
import os
import re
import signal
from contextlib import suppress
from pathlib import Path

from app.output import RunnerError

# 固定版 CLI 请求事件中的状态码。只检查已携带认证头的 /models 请求。
STATUS = re.compile(
    rb'event\.name="codex\.api_request" duration_ms=\d+ http\.response\.status_code=(\d+) '
)


def auth_revision(config: Path) -> str | None:
    try:
        info = (config / "auth.json").stat()
    except FileNotFoundError:
        return None
    return f"{info.st_ino}:{info.st_size}:{info.st_mtime_ns}"


def rejected_auth(config: Path) -> bool:
    try:
        revision = (config / ".coranto-rejected-auth").read_text()
    except FileNotFoundError:
        return False
    return revision == auth_revision(config)


async def retry_catalog(run, env, max_bytes):
    # debug models 会吞掉 HTTP 错误并输出内置目录。用同一 CLI 的 model/list
    # 重试，通过请求事件区分 401 与断网。凭据读取和令牌续期始终由 CLI 负责。
    config = Path(env["CODEX_HOME"])
    revision = auth_revision(config)
    proc = await asyncio.create_subprocess_exec(
        "codex",
        "app-server",
        cwd=run,
        env={**env, "RUST_LOG": "off,codex_otel.log_only=info", "CODEX_SQLITE_HOME": str(run)},
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
        umask=0o077,
        limit=max_bytes,
    )
    received = 0

    async def lines(pipe):
        nonlocal received
        async for line in pipe:
            received += len(line)
            if received > max_bytes:
                raise RunnerError("CLI_EXECUTION_FAILED")
            yield line

    async def requests():
        for request_id, method, params in (
            (1, "initialize", {"clientInfo": {"name": "coranto", "version": "1"}}),
            (2, "model/list", {"limit": 1}),
        ):
            message = {"id": request_id, "method": method, "params": params}
            proc.stdin.write(json.dumps(message).encode() + b"\n")
            await proc.stdin.drain()
            async for line in lines(proc.stdout):
                reply = json.loads(line)
                if isinstance(reply, dict) and reply.get("id") == request_id:
                    if "result" not in reply:
                        raise RunnerError("CLI_EXECUTION_FAILED")
                    break
            else:
                raise RunnerError("CLI_EXECUTION_FAILED")
        proc.stdin.close()

    async def response_status():
        status = None
        async for line in lines(proc.stderr):
            if b' endpoint="/models" auth.header_attached=true ' in line:
                match = STATUS.search(line)
                status = int(match[1]) if match else None
        return status

    tasks = [asyncio.create_task(requests()), asyncio.create_task(response_status())]
    try:
        async with asyncio.timeout(15):
            _, status = await asyncio.gather(*tasks)
            await proc.wait()
    except TimeoutError:
        raise RunnerError("CLI_RUNNER_TIMEOUT") from None
    finally:
        with suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.gather(proc.stdout.read(), proc.stderr.read(), proc.wait())
    if status == 401 and revision is not None and revision == auth_revision(config):
        (config / ".coranto-rejected-auth").write_text(revision)
        raise RunnerError("CLI_AUTH_REQUIRED")
