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
async def test_cli_round_trip(cli_runner_url, engine):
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
    settings = Settings.model_construct(coranto_cli_runner_url=cli_runner_url)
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
    if engine == "grok_build":
        assert quota.finish.await_args.args[2:4] == ("ok", Tokens(8, 3, 11))
    provider.light_model = "unauth"
    with pytest.raises(AppError) as failure:
        await client.probe(uuid4())
    assert failure.value.code == "CLI_AUTH_REQUIRED"
