import json
from contextlib import asynccontextmanager
from ipaddress import ip_address

import httpx
import pytest

from app.core import ssrf
from tests.integration.test_api_keys import auth_header, error, make_key
from tests.integration.test_reader import PROVIDERS
from tests.integration.test_sources import accounts

PRESETS = PROVIDERS + "/presets"
MODELS = PROVIDERS + "/models"
BASE_URL = "https://provider.coranto.test/v1"
KEY = "fixture-provider-key"
NEXT_KEY = "fixture-replacement-key"


@pytest.fixture
def upstream(monkeypatch):
    requests = []

    async def resolve(host, _port):
        if host in {"private.coranto.test", "other-private.coranto.test", "127.0.0.1"}:
            return (ip_address("127.0.0.1"),)
        if host == "169.254.169.254":
            return (ip_address(host),)
        assert host.endswith(".coranto.test")
        return (ip_address("93.184.216.34"),)

    @asynccontextmanager
    async def respond(client, request, address):
        requests.append((request, address))
        assert request.method == "GET"
        assert client.max_redirects == 0
        prefix = request.url.path.removesuffix("/models")
        echoed_key = request.headers.get("authorization", "").removeprefix("Bearer ")
        values = ["deep-chat", "bge-large", "  Z-chat  ", "deep-chat", "", "bad\tname", echoed_key]
        headers = {}
        status = 200
        if prefix == "/v1":
            data = {"data": [{"id": item} for item in values] + [{"name": "missing-id"}]}
        elif prefix == "/variants":
            data = {"models": [*values, {"id": "embed-v2"}, {"id": "bad\u200bname"}]}
        elif prefix == "/array":
            data = values
        elif prefix == "/many":
            data = [f"model-{index:03}" for index in reversed(range(520))]
        elif prefix == "/big":
            data = ["x" * (client.max_bytes + 1)]
        elif prefix == "/redirect":
            status, data = 302, {}
            headers["Location"] = "https://other.coranto.test/v1/models"
        elif prefix == "/timeout":
            raise httpx.ReadTimeout(echoed_key)
        else:
            status, data = int(prefix[1:]), {"error": {"message": echoed_key}}
        yield httpx.Response(
            status, headers=headers, stream=httpx.ByteStream(json.dumps(data).encode())
        )

    monkeypatch.setattr(ssrf, "_resolve", resolve)
    monkeypatch.setattr(ssrf.SafeHttpClient, "_pinned_response", respond)
    return requests


async def test_provider_presets_and_models_require_admin_browser_session(new_client, upstream):
    async with new_client() as admin, new_client() as member, new_client() as anonymous:
        await accounts(admin, member)
        _, bearer = await make_key(admin, "read:reports")
        for session, headers, status in (
            (anonymous, {}, 401),
            (member, {}, 403),
            (admin, auth_header(bearer), 403),
        ):
            assert (await session.get(PRESETS, headers=headers)).status_code == status
            refused = await session.post(MODELS, json={"base_url": BASE_URL}, headers=headers)
            assert refused.status_code == status
            assert refused.headers["cache-control"] == "no-store"
        assert not upstream
        response = await admin.get(PRESETS)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        presets = {row["id"]: row["base_url"] for row in response.json()}
        assert len(presets) == 17
        assert presets["custom"] == ""
        assert presets["mimo"] == "https://api.xiaomimimo.com/v1"
        assert presets["mimo-token-plan-cn"] == "https://token-plan-cn.xiaomimimo.com/v1"
        assert presets["gemini"] == "https://generativelanguage.googleapis.com/v1beta/openai"


async def test_model_lists_normalize_and_bound_results(new_client, upstream):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        for path, expected in (
            ("/v1", ["bge-large", "deep-chat", "Z-chat"]),
            ("/variants", ["bge-large", "deep-chat", "embed-v2", "Z-chat"]),
            ("/array", ["bge-large", "deep-chat", "Z-chat"]),
        ):
            response = await admin.post(
                MODELS,
                json={"base_url": "https://provider.coranto.test" + path + "/", "api_key": KEY},
            )
            assert response.status_code == 200
            assert response.headers["cache-control"] == "no-store"
            assert response.json() == {"models": expected}
            assert upstream[-1][0].url.path == path + "/models"
            assert upstream[-1][0].headers["authorization"] == f"Bearer {KEY}"
        limited = await admin.post(MODELS, json={"base_url": "https://provider.coranto.test/many"})
        assert limited.json()["models"] == [f"model-{index:03}" for index in range(500)]
        oversized = await admin.post(MODELS, json={"base_url": "https://provider.coranto.test/big"})
        error(oversized, 502, "RESPONSE_TOO_LARGE")


async def test_model_list_checks_network_boundaries_and_errors(app, new_client, upstream, caplog):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        app.state.settings.coranto_provider_host_allowlist = "private.coranto.test,169.254.169.254"
        for url in (
            "http://127.0.0.1",
            "http://169.254.169.254",
            "http://other-private.coranto.test",
        ):
            error(
                await admin.post(MODELS, json={"base_url": url, "api_key": KEY}),
                400,
                "SSRF_BLOCKED",
            )
        for url in (BASE_URL + "?", BASE_URL + "#"):
            error(await admin.post(MODELS, json={"base_url": url}), 422, "VALIDATION_ERROR")
        assert not upstream
        allowed = await admin.post(MODELS, json={"base_url": "http://private.coranto.test:8089/v1"})
        assert allowed.status_code == 200
        assert upstream[-1][1] == ip_address("127.0.0.1")

        for path, code, message in (
            ("404", "MODEL_LIST_UNSUPPORTED", "可手工输入"),
            ("405", "MODEL_LIST_UNSUPPORTED", "可手工输入"),
            ("501", "MODEL_LIST_UNSUPPORTED", "可手工输入"),
            ("401", "MODEL_LIST_AUTH_FAILED", "鉴权失败"),
            ("403", "MODEL_LIST_AUTH_FAILED", "鉴权失败"),
            ("timeout", "PROVIDER_UNAVAILABLE", "超时"),
            ("redirect", "TOO_MANY_REDIRECTS", "跳转"),
        ):
            previous_count = len(upstream)
            response = await admin.post(
                MODELS, json={"base_url": f"https://provider.coranto.test/{path}", "api_key": KEY}
            )
            error(response, 502, code)
            assert len(upstream) == previous_count + 1
            assert KEY not in response.text
            assert message in response.json()["error"]["message"]
        assert KEY not in caplog.text


async def test_model_discovery_and_save_keep_credential_bound_to_address(new_client, upstream):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        saved = await admin.post(
            PROVIDERS,
            json={
                "name": "测试模型服务",
                "base_url": BASE_URL,
                "light_model": "light",
                "reasoning_model": "reasoning",
                "api_key": KEY,
            },
        )
        assert saved.status_code == 201
        provider = saved.json()
        url = f"{PROVIDERS}/{provider['id']}"
        request = {"provider_id": provider["id"], "api_key": "", "base_url": BASE_URL}
        normalized = await admin.post(
            MODELS, json={**request, "base_url": "https://PROVIDER.coranto.test:443/v1/"}
        )
        assert normalized.status_code == 200 and KEY not in normalized.text
        assert upstream[-1][0].headers["authorization"] == f"Bearer {KEY}"

        for target in ("https://other.coranto.test/v1", BASE_URL + "/different-path"):
            denied = await admin.post(MODELS, json={**request, "base_url": target})
            error(denied, 422, "MODEL_LIST_KEY_REQUIRED")
            refused_save = await admin.patch(url, json={"base_url": target})
            error(refused_save, 422, "VALIDATION_ERROR")
            assert KEY not in denied.text + refused_save.text
        assert len(upstream) == 1
        assert (await admin.get(url)).json()["base_url"] == BASE_URL

        target = "https://other.coranto.test/v1"
        result = await admin.post(MODELS, json={**request, "api_key": NEXT_KEY, "base_url": target})
        assert result.status_code == 200 and NEXT_KEY not in result.text
        assert upstream[-1][0].headers["authorization"] == f"Bearer {NEXT_KEY}"
        assert (
            await admin.patch(url, json={"base_url": target, "clear_credentials": True})
        ).status_code == 200
        assert (await admin.post(MODELS, json={**request, "base_url": target})).status_code == 200
        assert "authorization" not in upstream[-1][0].headers


async def test_thinking_settings_are_normalized_with_partial_updates(new_client):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        created = await admin.post(
            PROVIDERS,
            json={
                "name": "独立思考配置",
                "base_url": BASE_URL,
                "light_model": "lighter",
                "reasoning_model": "reasoner",
                "light_thinking_mode": "off",
                "light_reasoning_effort": "high",
                "reasoning_thinking_mode": "on",
            },
        )
        assert created.status_code == 201
        provider = created.json()
        url = f"{PROVIDERS}/{provider['id']}"
        assert (
            provider["light_thinking_mode"] == "off" and provider["light_reasoning_effort"] is None
        )
        assert (
            provider["reasoning_thinking_mode"] == "on"
            and provider["reasoning_reasoning_effort"] == "medium"
        )
        assert (
            await admin.patch(url, json={"reasoning_reasoning_effort": "high"})
        ).status_code == 200
        assert (await admin.patch(url, json={"light_thinking_mode": "on"})).status_code == 200
        provider = (await admin.get(url)).json()
        assert (
            provider["light_thinking_mode"] == "on"
            and provider["light_reasoning_effort"] == "medium"
        )
        assert (
            provider["reasoning_thinking_mode"] == "on"
            and provider["reasoning_reasoning_effort"] == "high"
        )
        modified = await admin.patch(url, json={"reasoning_thinking_mode": "default"})
        assert modified.json()["reasoning_reasoning_effort"] is None
        invalid = await admin.patch(url, json={"light_reasoning_effort": "max"})
        error(invalid, 422, "VALIDATION_ERROR")
