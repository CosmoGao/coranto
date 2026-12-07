import json
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.errors import AppError
from app.core.ssrf import SafeHttpClient
from app.schemas.scraper import SandboxExtractorSpec, SandboxRenderConfig
from app.services.ingest.declarative import validate_spec_safety
from app.services.ingest.sandbox_client import SandboxClient
from app.services.ingest.sandbox_extractor import extract_sandbox
from tests.fixtures.studio_network import BASE, SANDBOX_SPEC


@pytest.fixture
def settings():
    return Settings(
        database_url="postgresql+asyncpg://coranto:fixture@postgres/coranto",
        coranto_secret_key="a" * 32,
        coranto_sandbox_url="http://sandbox:8090",
        coranto_sandbox_token="sandbox-fixture-token",
        _env_file=None,
    )


@pytest.mark.parametrize(
    "updates",
    [
        {"actions": [{"type": "click", "selector": "button", "javascript": "fixture"}]},
        {"actions": [{"type": "wait_ms", "ms": 3001}]},
        {"actions": [{"type": "scroll", "times": 6}]},
        {"actions": [{"type": "wait_ms", "ms": 1}] * 9},
        {"extra_wait_ms": 5001},
        {"timeout_ms": 25001},
    ],
)
def test_render_action_limits(updates):
    with pytest.raises(ValidationError):
        SandboxExtractorSpec.model_validate({**SANDBOX_SPEC, "render": updates})


@pytest.mark.parametrize(
    "updates",
    [
        {"wait_for_selector": "main:has(article)"},
        {"actions": [{"type": "click", "selector": "xpath=//article"}]},
        {"xhr_url_pattern": r"(a+)+$"},
        {"xhr_url_pattern": r"(x)\1"},
    ],
)
def test_render_config_uses_safe_css_and_regex_subset(updates):
    spec = SandboxExtractorSpec.model_validate({**SANDBOX_SPEC, "render": updates})
    with pytest.raises(AppError) as error:
        validate_spec_safety(spec)
    assert error.value.code == "SPEC_INVALID"


async def test_xhr_extraction_uses_existing_markdown_cleanup(settings, monkeypatch):
    spec = SandboxExtractorSpec.model_validate(
        {
            "entry_url": BASE + "/news",
            "mode": "playwright_xhr_json",
            "render": {"xhr_url_pattern": r"/items$"},
            "json_items_path": "entries",
            "fields": {
                "title": {"json_path": "title"},
                "link": {"json_path": "url"},
                "content": {"json_path": "body"},
            },
            "detail_fetch": {"enabled": False},
        }
    )

    def reply(request):
        assert request.headers["x-sandbox-token"] == "sandbox-fixture-token"
        body = json.loads(request.content)
        assert body["capture_xhr"] and body["xhr_url_pattern"] == r"/items$"
        assert "detail_render" not in body
        return httpx.Response(
            200,
            json={
                "final_url": BASE + "/news",
                "status_code": 200,
                "html": "",
                "xhr": [
                    {
                        "url": BASE + "/items",
                        "body": json.dumps(
                            {
                                "entries": [
                                    {
                                        "title": "渲染公告",
                                        "url": "/detail/1",
                                        "body": "<p><b>正文</b></p><script>FIXTURE_SCRIPT</script>",
                                    }
                                ]
                            }
                        ),
                    }
                ],
            },
        )

    monkeypatch.setattr(SafeHttpClient, "validate_target", AsyncMock())
    batch = await extract_sandbox(
        spec,
        SandboxClient(settings, transport=httpx.MockTransport(reply)),
        SafeHttpClient(),
        {},
        shared=True,
    )
    assert batch.items_matched == batch.items_parsed == 1
    ((entry, link),) = batch.entries
    assert link == BASE + "/detail/1"
    assert entry.body.markdown == "**正文**"


async def test_detail_render_preview_and_queue_bounds(settings, monkeypatch):
    spec = SandboxExtractorSpec.model_validate(
        {
            **SANDBOX_SPEC,
            "render": {"detail_render": True},
        }
    )
    requested = []

    def reply(request):
        data = json.loads(request.content)
        url = data["url"]
        requested.append(url)
        if url.endswith("/news"):
            html = (
                "<main>"
                + "".join(
                    f'<article><a href="/detail/{index}">公告 {index}</a></article>'
                    for index in range(15)
                )
                + "</main>"
            )
        else:
            assert data["actions"] == []
            html = "<main><div class='article-body'><p>详情正文</p></div></main>"
        return httpx.Response(200, json={"final_url": url, "status_code": 200, "html": html})

    monkeypatch.setattr(SafeHttpClient, "validate_target", AsyncMock())
    sandbox = SandboxClient(settings, transport=httpx.MockTransport(reply))
    for preview, maximum in [(True, 2), (False, 10)]:
        requested.clear()
        batch = await extract_sandbox(
            spec, sandbox, SafeHttpClient(), {}, preview=preview, shared=True
        )
        assert len(requested) == maximum + 1 and batch.items_parsed == maximum


async def test_capabilities_cache_and_render_error_cannot_echo_service_body(settings):
    seen = []

    def reply(request):
        seen.append(request.url.path)
        if request.url.path == "/healthz":
            return httpx.Response(200)
        return httpx.Response(503, json={"code": "SANDBOX_BUSY", "secret": "fixture-redact"})

    sandbox = SandboxClient(settings, transport=httpx.MockTransport(reply))
    assert (await sandbox.capabilities()).sandbox_healthy
    assert (await sandbox.capabilities()).sandbox_healthy
    assert seen == ["/healthz"]
    with pytest.raises(AppError) as error:
        await sandbox.render(BASE, SandboxRenderConfig(), {})
    assert error.value.code == "SANDBOX_BUSY"
    assert "fixture-redact" not in error.value.message
