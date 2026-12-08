import json
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from pydantic import BaseModel

from app.core.errors import AppError
from app.core.logging import JsonFormatter
from app.core.ssrf import SafeHttpClient
from app.models.providers import LLMProvider
from app.services.ai.provider import LLMClient
from app.services.ai.quota import Tokens
from app.services.ingest.urls import SecretRedactor

PROMPTS = [{"role": "user", "content": "fixture"}]
KEY = "fixture-model-secret"


class Contract(BaseModel):
    answer: str


@pytest.fixture
def make_client(monkeypatch):
    network = AsyncMock(spec=SafeHttpClient)
    network.max_bytes = SafeHttpClient.max_bytes
    monkeypatch.setattr(SafeHttpClient, "for_provider", lambda _: network)
    quota = AsyncMock()

    def make(host="api.openai.com", **settings):
        provider = LLMProvider(
            id=uuid4(),
            base_url=f"https://{host}/v1/",
            light_model="fixture-light",
            reasoning_model="fixture-reasoning",
            max_context_tokens=16000,
            **settings,
        )
        return LLMClient(provider, None, quota), network, quota

    return make


def complete(content=None, **message):
    return httpx.Response(200, json={"choices": [{"message": {"content": content, **message}}]})


def request_bodies(network):
    return [call.kwargs["json"] for call in network.request.await_args_list]


@pytest.mark.parametrize(
    "message",
    [
        {"reasoning_content": "思考过程"},
        {
            "content": [
                {"type": "image_url"},
                {"type": "text", "text": "O"},
                {"type": "text", "text": "K"},
            ]
        },
    ],
)
async def test_probe_accepts_reasoning_only_and_text_blocks(make_client, message):
    client, network, quota = make_client(light_thinking_mode="on", light_reasoning_effort="high")
    network.request.return_value = complete(**message)
    await client.probe(uuid4())
    body = request_bodies(network)[0]
    assert body["model"] == "fixture-light"
    assert body["reasoning_effort"] == "high"
    assert body["max_tokens"] > 4096
    assert quota.finish.await_args.args[2] == "ok"


@pytest.mark.parametrize("status", [400, 422])
async def test_probe_retries_thinking_and_token_parameters(make_client, status):
    client, network, quota = make_client("token-plan-cn.xiaomimimo.com", light_thinking_mode="off")
    network.request.side_effect = [httpx.Response(status), httpx.Response(422), complete("OK")]
    await client.probe(uuid4())
    first, second, third = request_bodies(network)
    assert first["thinking"] == {"type": "disabled"} and "reasoning_effort" not in first
    assert second == {key: value for key, value in first.items() if key != "thinking"}
    assert third["max_completion_tokens"] == first["max_tokens"] and "max_tokens" not in third
    assert [call.args[2] for call in quota.finish.await_args_list] == ["error", "error", "ok"]


@pytest.mark.parametrize(
    ("host", "light", "reasoning"),
    [
        ("api.openai.com", {"reasoning_effort": "none"}, {"reasoning_effort": "low"}),
        ("groq.fixture.test", {"reasoning_effort": "none"}, {"reasoning_effort": "low"}),
        (
            "dashscope.aliyuncs.com",
            {"enable_thinking": False},
            {"enable_thinking": True, "thinking_budget": 1024},
        ),
        (
            "api.siliconflow.cn",
            {"enable_thinking": False},
            {"enable_thinking": True, "thinking_budget": 1024},
        ),
        (
            "api.xiaomimimo.com",
            {"thinking": {"type": "disabled"}},
            {"thinking": {"type": "enabled"}},
        ),
        ("open.bigmodel.cn", {"thinking": {"type": "disabled"}}, {"thinking": {"type": "enabled"}}),
        (
            "ark.cn-beijing.volces.com",
            {"thinking": {"type": "disabled"}},
            {"thinking": {"type": "enabled"}, "reasoning_effort": "low"},
        ),
    ],
)
def test_thinking_options_follow_tier_and_endpoint(make_client, host, light, reasoning):
    client, _, _ = make_client(
        host,
        light_thinking_mode="off",
        reasoning_thinking_mode="on",
        reasoning_reasoning_effort="low",
    )
    light_charge = client.charge("enrich", None)
    reasoning_charge = client.charge("scraper_generate", None, tier="reasoning")
    assert client._thinking_fields(light_charge) == light
    assert client._thinking_fields(reasoning_charge) == reasoning
    client.provider.light_thinking_mode = "default"
    assert client._thinking_fields(light_charge) == {}


async def test_bigmodel_effort_uses_the_model_supported_levels(make_client):
    client, network, _ = make_client("open.bigmodel.cn", light_thinking_mode="on")
    client.provider.light_model = "glm-5.3-flash"
    network.request.return_value = complete("OK")
    await client.probe(uuid4())
    assert request_bodies(network)[0]["reasoning_effort"] == "high"
    client.provider.light_reasoning_effort = "high"
    await client.probe(uuid4())
    assert request_bodies(network)[1]["reasoning_effort"] == "max"


async def test_structured_output_handles_format_levels_and_text_blocks(make_client):
    client, network, quota = make_client()
    content = [
        {"type": "text", "text": '<think>\n{"answer":"不要输出"}\n</think>\n以下是结果\n```json\n'},
        {"type": "text", "text": '{"answer":"保留 <think> 标签、} 和 \\" 引号"}'},
        {"type": "text", "text": '\n```\n{"answer":"后续 JSON"}'},
    ]
    network.request.side_effect = [httpx.Response(400), httpx.Response(422), complete(content)]
    result = await client.structured(
        client.charge("enrich", None), PROMPTS, Contract, max_tokens=700
    )
    assert result.answer == '保留 <think> 标签、} 和 " 引号'
    strict, obj, plain = request_bodies(network)
    assert strict["response_format"]["json_schema"]["strict"] is True
    assert obj["response_format"] == {"type": "json_object"}
    assert "response_format" not in plain
    assert (
        plain["messages"][0]["role"] == "system"
        and "JSON Schema" in plain["messages"][0]["content"]
    )
    assert all(
        body["max_tokens"] == 700 and "reasoning_effort" not in body
        for body in (strict, obj, plain)
    )
    assert quota.finish.await_count == 3


async def test_structured_swaps_token_parameter_with_reasoning_budget(make_client):
    client, network, _ = make_client(reasoning_thinking_mode="on")
    network.request.side_effect = [httpx.Response(422)] * 6 + [complete('{"answer":"ok"}')]
    charge = client.charge("report_map", None, tier="reasoning")
    result = await client.structured(charge, PROMPTS, Contract, max_tokens=600)
    assert result.answer == "ok"
    first, second, *_, last = request_bodies(network)
    assert first["max_completion_tokens"] == 600 + 2048 and first["reasoning_effort"] == "medium"
    assert second == {key: value for key, value in first.items() if key != "reasoning_effort"}
    assert (
        last["max_tokens"] == first["max_completion_tokens"] and "max_completion_tokens" not in last
    )
    assert last["response_format"]["type"] == "json_schema"


async def test_probe_reports_non_json_and_logs_only_safe_diagnostics(make_client, caplog):
    client, network, quota = make_client()
    client.provider.light_model = "test-" + KEY
    client.redact = SecretRedactor([KEY])
    network.request.return_value = httpx.Response(200, html=f"<html>private article {KEY}</html>")
    with pytest.raises(AppError) as raised:
        await client.probe(uuid4())
    assert raised.value.code == "INVALID_MODEL_OUTPUT" and "API Base URL" in str(raised.value)
    record = next(item for item in caplog.records if getattr(item, "stage", "") == "response_json")
    payload = json.loads(JsonFormatter().format(record))
    assert payload["task_type"] == "health_check"
    assert payload["model_name"] == "test-[已隐藏]" and payload["status_code"] == 200
    assert "private article" not in caplog.text + str(payload)
    assert KEY not in caplog.text + str(raised.value) + str(payload)
    assert quota.finish.await_args.args[2] == "error"


def stream_frames(network, frames, rejected=None):
    sent = []

    @asynccontextmanager
    async def stream(_method, _url, *, json, **_options):
        sent.append(json)
        if rejected and len(sent) == 1:
            yield httpx.Response(rejected)
        else:
            payload = "".join(f"data: {frame}\r\n\r\n" for frame in frames).encode()
            yield httpx.Response(200, stream=httpx.ByteStream(payload))

    network.stream = stream
    return sent


@pytest.mark.parametrize(("rejected", "reason"), [(400, "STOP"), (422, None)])
async def test_report_stream_accepts_missing_usage_and_compatible_end(
    make_client, rejected, reason
):
    client, network, quota = make_client(
        "api.xiaomimimo.com", light_thinking_mode="off", reasoning_thinking_mode="on"
    )
    client.redact = SecretRedactor([KEY])
    frames = [
        "",
        json.dumps({"usage": {"completion_tokens": None}, "choices": []}),
        json.dumps(
            {
                "choices": [
                    {
                        "delta": {
                            "content": [
                                {"type": "text", "text": "报告 "},
                                {"type": "text", "text": KEY[:9]},
                            ]
                        }
                    }
                ]
            }
        ),
        json.dumps({"choices": [{"delta": {"content": KEY[9:]}, "finish_reason": reason}]}),
        json.dumps({"usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20}}),
        json.dumps({"usage": {"prompt_tokens": None}}),
    ]
    if reason is None:
        frames[-2] = json.dumps({"usage": {"prompt_tokens": 12}})
        frames.append("[DONE]")
    sent = stream_frames(network, frames, rejected)
    charge = client.charge("report_direct", uuid4(), tier="reasoning")
    output = [
        piece
        async for piece in client.stream_text(charge, PROMPTS, prompt_estimate=20, max_tokens=512)
    ]
    assert "".join(output) == "报告 [已隐藏]"
    first, second = sent
    assert first["thinking"] == {"type": "enabled"}
    assert first["max_completion_tokens"] > 512
    assert second == {key: value for key, value in first.items() if key != "thinking"}
    assert quota.finish.await_args.args[2] == "ok"
    tokens = quota.finish.await_args.args[3]
    if reason is not None:
        assert tokens == Tokens(12, 8, 20)
    else:
        assert tokens.prompt == 20 and tokens.completion > 0


@pytest.mark.parametrize(
    ("frames", "error"),
    [
        (['{"choices":[{"delta":{"content":"已生成"}}]}'], "INVALID_MODEL_OUTPUT"),
        (
            ['{"choices":[{"delta":{"reasoning_content":"思考"}}]}', "[DONE]"],
            "INVALID_MODEL_OUTPUT",
        ),
        (
            ['{"choices":[{"delta":{"content":"截断"},"finish_reason":"LENGTH"}]}', "[DONE]"],
            "INCOMPLETE_REPORT",
        ),
    ],
)
async def test_report_stream_requires_text_and_normal_end(make_client, frames, error):
    client, network, quota = make_client()
    sent = stream_frames(network, frames)
    charge = client.charge("report_direct", uuid4(), tier="reasoning")
    with pytest.raises(AppError) as raised:
        async for _ in client.stream_text(charge, PROMPTS, prompt_estimate=20, max_tokens=512):
            pass
    assert raised.value.code == error
    assert len(sent) == 1 and quota.finish.await_args.args[2] == "error"
