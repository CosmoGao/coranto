from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import BaseModel, SecretStr

from app.core.config import Settings
from app.core.errors import AppError
from app.models.providers import LLMProvider
from app.services.ai.provider import LLMClient
from app.services.ai.quota import Tokens


class Answer(BaseModel):
    answer: str


@pytest.mark.parametrize("engine", ["codex", "agy", "codebuddy", "grok_build"])
async def test_cli_round_trip(cli_runner_url, tmp_path, engine):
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
    if engine == "codebuddy":
        home = tmp_path / "homes" / str(provider.id)
        home.mkdir(mode=0o700, exist_ok=True)
        home.chmod(0o700)
        auth = home / ".local/share/CodeBuddyExtension/Data/Public/auth/fixture.info"
        auth.parent.mkdir(parents=True, exist_ok=True)
        auth.write_text("{}")
    settings = Settings.model_construct(coranto_cli_runner_url=cli_runner_url)
    settings.coranto_cli_runner_token = SecretStr("fixture")
    quota = AsyncMock()
    client = LLMClient(provider, settings, quota)
    messages = [{"role": "user", "content": "fixture prompt"}]
    answer = await client.structured(
        client.charge("enrich", None), messages, Answer, max_tokens=100
    )
    assert answer.answer == "ok" and quota.finish.await_count == 2
    if engine == "codebuddy":
        assert quota.finish.await_args.args[2:4] == ("ok", Tokens(8, 2, 10))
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
    if engine == "grok_build":
        assert quota.finish.await_args.args[2:4] == ("ok", Tokens(8, 3, 11))
    elif engine == "codebuddy":
        assert quota.finish.await_args.args[2:4] == ("ok", Tokens(8, 2, 10))
    provider.light_model = "unauth"
    with pytest.raises(AppError) as failure:
        await client.probe(uuid4())
    assert failure.value.code == "CLI_AUTH_REQUIRED"


async def test_codebuddy_unauthenticated_fast_fail(cli_runner_url):
    provider = LLMProvider(
        id=uuid4(),
        base_url="",
        provider_type="cli_native",
        cli_engine="codebuddy",
        cli_config_json={},
        light_model="probe",
        reasoning_model="stream",
    )
    settings = Settings.model_construct(coranto_cli_runner_url=cli_runner_url)
    settings.coranto_cli_runner_token = SecretStr("fixture")
    client = LLMClient(provider, settings, AsyncMock())
    with pytest.raises(AppError) as failure:
        await client.probe(uuid4())
    assert failure.value.code == "CLI_AUTH_REQUIRED"
