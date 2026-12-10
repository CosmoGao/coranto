import asyncio
import os
import socket
import sys
from pathlib import Path

import httpx
import pytest

RUNNER = Path(__file__).resolve().parents[2] / "cli-runner"


@pytest.fixture
async def cli_runner_url(tmp_path, request):
    homes = tmp_path / "homes"
    homes.mkdir()
    for binary in ("codex", "agy", "codebuddy", "grok"):
        path = tmp_path / binary
        path.write_bytes((RUNNER / "tests" / getattr(request, "param", "stub_cli.py")).read_bytes())
        path.chmod(0o755)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        bootstrap = (
            "import sys,uvicorn; from pathlib import Path; from app import executor; "
            "executor.HOMES=Path(sys.argv[1]); "
            "uvicorn.run('app.main:app',fd=int(sys.argv[2]),access_log=False)"
        )
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            bootstrap,
            str(homes),
            str(listener.fileno()),
            pass_fds=(listener.fileno(),),
            cwd=RUNNER,
            env={
                "PATH": str(tmp_path) + os.pathsep + os.defpath,
                "CORANTO_CLI_RUNNER_TOKEN": "fixture",
            },
        )
    try:
        async with httpx.AsyncClient(trust_env=False) as client, asyncio.timeout(10):
            while True:
                try:
                    if (await client.get(url + "/healthz")).is_success:
                        break
                except httpx.ConnectError:
                    pass
                await asyncio.sleep(0.05)
        yield url
    finally:
        if proc.returncode is None:
            proc.terminate()
        await proc.wait()
