import asyncio
import os
import socket
import sys
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from pydantic import BaseModel, SecretStr

from app.core.config import Settings
from app.core.errors import AppError
from app.models.providers import LLMProvider
from app.services.ai.provider import LLMClient

RUNNER = Path(__file__).resolve().parents[3] / "cli-runner"


class Answer(BaseModel):
    answer: str


@pytest.fixture
async def runner(tmp_path):
    homes = tmp_path / "homes"
    homes.mkdir()
    for binary in ("codex", "agy", "codebuddy", "grok"):
        path = tmp_path / binary
        path.write_bytes((RUNNER / "tests/stub_cli.py").read_bytes())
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


@pytest.mark.parametrize("engine", ["codex", "agy", "codebuddy", "grok_build"])
async def test_cli_round_trip(runner, engine):
    provider = LLMProvider(
        id=uuid4(),
        base_url="",
        provider_type="cli_native",
        cli_engine=engine,
        cli_config_json={},
        light_model="repair",
        reasoning_model="stream",
        light_thinking_mode="on",
        light_reasoning_effort="high",
        reasoning_thinking_mode="on",
        reasoning_reasoning_effort="high",
    )
    settings = Settings.model_construct(coranto_cli_runner_url=runner)
    settings.coranto_cli_runner_token = SecretStr("fixture")
    quota = AsyncMock()
    client = LLMClient(provider, settings, quota)
    messages = [{"role": "user", "content": "fixture prompt"}]
    answer = await client.structured(
        client.charge("enrich", None), messages, Answer, max_tokens=100
    )
    assert answer.answer == "ok" and quota.finish.await_count == 2
    provider.light_model = "probe"
    await client.probe(uuid4())
    fragments = [
        part
        async for part in client.stream_text(
            client.charge("report_direct", None, tier="reasoning"),
            messages,
            max_tokens=80,
            prompt_estimate=10,
        )
    ]
    assert len(fragments) >= 2 and "".join(fragments) == "one [已隐藏] two"
    provider.light_model = "unauth"
    with pytest.raises(AppError) as failure:
        await client.probe(uuid4())
    assert failure.value.code == "CLI_AUTH_REQUIRED"
