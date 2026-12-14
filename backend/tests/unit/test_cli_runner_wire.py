import asyncio
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import BaseModel, SecretStr

from app.core.config import Settings
from app.core.errors import AppError
from app.models.providers import LLMProvider
from app.services.ai import cli_runner_client
from app.services.ai.cli_runner_client import CLIRunnerClient, error, parse_max_concurrency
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


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({"max_concurrency": 1}, 1),
        ({"max_concurrency": 4, "engines": []}, 4),
        ({"engines": []}, None),
        ({"max_concurrency": None}, None),
        ({"max_concurrency": 0}, None),
        ({"max_concurrency": -2}, None),
        ({"max_concurrency": True}, None),
        ({"max_concurrency": False}, None),
        ({"max_concurrency": "4"}, None),
        ({"max_concurrency": 2.0}, None),
        (None, None),
        ([], None),
        ("4", None),
    ],
)
def test_parse_max_concurrency(payload, expected):
    assert parse_max_concurrency(payload) == expected


async def test_capabilities_single_flight_ttl_and_invalidation(monkeypatch):
    now = 100.0
    monkeypatch.setattr(cli_runner_client, "monotonic", lambda: now)

    settings = Settings.model_construct(coranto_cli_runner_url="http://runner")
    settings.coranto_cli_runner_token = SecretStr("fixture")
    client = CLIRunnerClient(settings)

    started = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def fake_request(path, body=None, *, method=None):
        nonlocal calls
        assert path == "/v1/capabilities"
        calls += 1
        call_no = calls
        if call_no == 1:
            started.set()
            await release.wait()
        return {"max_concurrency": call_no + 1, "engines": []}

    monkeypatch.setattr(client, "request", fake_request)

    # 8 路并发请求命中同一把单飞锁，仅发一次上游 /v1/capabilities。
    tasks = [asyncio.create_task(client.capabilities(ttl=15)) for _ in range(8)]
    await started.wait()
    release.set()
    results = await asyncio.gather(*tasks)
    assert calls == 1
    assert all(item == {"max_concurrency": 2, "engines": []} for item in results)

    # 缓存老化 20s 后，ttl=60 仍命中缓存，ttl=15 触发刷新。
    now = 120.0
    assert await client.capabilities(ttl=60) == {"max_concurrency": 2, "engines": []}
    assert calls == 1
    assert await client.capabilities(ttl=15) == {"max_concurrency": 3, "engines": []}
    assert calls == 2

    # 刷新在途被 invalidate_capabilities() 失效时，丢弃陈旧响应并重拉最新结果。
    in_flight = asyncio.Event()
    finish_stale = asyncio.Event()
    client.invalidate_capabilities()

    async def invalidating_request(path, body=None, *, method=None):
        nonlocal calls
        calls += 1
        if calls == 3:
            in_flight.set()
            await finish_stale.wait()
            return {"max_concurrency": 99, "engines": []}
        return {"max_concurrency": 5, "engines": []}

    monkeypatch.setattr(client, "request", invalidating_request)
    primary = asyncio.create_task(client.capabilities(ttl=15))
    await in_flight.wait()
    waiter = asyncio.create_task(client.capabilities(ttl=15))
    client.invalidate_capabilities()
    finish_stale.set()
    primary_result, waiter_result = await asyncio.gather(primary, waiter)
    assert calls == 4
    assert primary_result == {"max_concurrency": 5, "engines": []}
    assert waiter_result == {"max_concurrency": 5, "engines": []}


async def test_runner_max_concurrency_fallbacks(monkeypatch):
    disabled_settings = Settings.model_construct(coranto_cli_runner_url="")
    disabled_settings.coranto_cli_runner_token = None
    disabled_client = CLIRunnerClient(disabled_settings)
    disabled_request = AsyncMock()
    monkeypatch.setattr(disabled_client, "request", disabled_request)
    assert await disabled_client.runner_max_concurrency(fallback=3) == 3
    disabled_request.assert_not_called()

    settings = Settings.model_construct(coranto_cli_runner_url="http://runner")
    settings.coranto_cli_runner_token = SecretStr("fixture")
    client = CLIRunnerClient(settings)

    request = AsyncMock(return_value={"max_concurrency": 4, "engines": []})
    monkeypatch.setattr(client, "request", request)
    assert await client.runner_max_concurrency(fallback=2, ttl=60) == 4
    assert await client.runner_max_concurrency(fallback=2, ttl=60) == 4
    assert request.await_count == 1

    for bad_payload in (
        {"engines": []},
        {"max_concurrency": 0, "engines": []},
        {"max_concurrency": True, "engines": []},
        {"max_concurrency": "4", "engines": []},
    ):
        client.invalidate_capabilities()
        request.return_value = bad_payload
        assert await client.runner_max_concurrency(fallback=2) == 2

    client.invalidate_capabilities()
    request.side_effect = error("CLI_RUNNER_UNAVAILABLE")
    assert await client.runner_max_concurrency(fallback=2) == 2


async def test_admin_cli_capabilities_route_passthrough(monkeypatch):
    from types import SimpleNamespace

    from app.api.v1.admin import cli_capabilities

    settings = Settings.model_construct(coranto_cli_runner_url="")
    settings.coranto_cli_runner_token = None
    runner = CLIRunnerClient(settings)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(cli_runner=runner)))

    assert await cli_capabilities(request, None) == {
        "enabled": False,
        "healthy": False,
        "max_concurrency": None,
        "engines": [],
    }

    runner.url = "http://runner"
    upstream = AsyncMock(return_value={"max_concurrency": 4, "engines": []})
    monkeypatch.setattr(runner, "request", upstream)
    assert await cli_capabilities(request, None) == {
        "enabled": True,
        "healthy": True,
        "max_concurrency": 4,
        "engines": [],
    }

    runner.invalidate_capabilities()
    upstream.return_value = {"max_concurrency": True, "engines": []}
    assert await cli_capabilities(request, None) == {
        "enabled": True,
        "healthy": True,
        "max_concurrency": None,
        "engines": [],
    }

    runner.invalidate_capabilities()
    upstream.side_effect = error("CLI_RUNNER_UNAVAILABLE")
    assert await cli_capabilities(request, None) == {
        "enabled": True,
        "healthy": False,
        "max_concurrency": None,
        "engines": [],
        "code": "CLI_RUNNER_UNAVAILABLE",
    }
