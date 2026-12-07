import asyncio

import pytest
from pydantic import ValidationError

from app.core.errors import AppError
from app.core.ssrf import SafeHttpClient
from app.schemas.scraper import ExtractorSpec
from app.services.ingest import declarative
from app.services.ingest.declarative import extract, run_preview, validate_spec_safety
from app.services.ingest.prober import probe_page
from tests.fixtures.studio_network import BASE, HEADER, HTML_SPEC, TOKEN, StudioNetwork


@pytest.fixture
def network(monkeypatch):
    return StudioNetwork(monkeypatch)


async def test_html_preview_caps_and_cleaning(network):
    preview = await run_preview(
        ExtractorSpec.model_validate(HTML_SPEC), SafeHttpClient(), {}, shared=True
    )
    assert preview.diagnostics.items_matched == 8
    assert len(preview.samples) == 5
    assert sum(count for path, count in network.paths.items() if path.startswith("/detail/")) == 3
    assert preview.samples[0].link == BASE + "/detail/1"
    assert preview.samples[0].published_at.isoformat() == "2026-12-01T00:00:00+00:00"
    assert "正文" in preview.samples[0].body_excerpt
    assert "摘录" in preview.samples[3].body_excerpt

    result = await extract(
        ExtractorSpec.model_validate(HTML_SPEC), SafeHttpClient(), {}, shared=True
    )
    assert len(result.entries) == 8
    body = result.entries[0][0].body.markdown
    assert "正文" in body and "标注" in body
    for value in ("FIXTURE_SCRIPT", "FIXTURE_IFRAME", "FIXTURE_EVENT", "javascript:"):
        assert value not in body


async def test_json_nested_path_and_millisecond_date(network):
    spec = ExtractorSpec.model_validate(
        {
            "mode": "json_api",
            "entry_url": BASE + "/json",
            "json_items_path": "result[0].entries",
            "fields": {
                "title": {"json_path": "title"},
                "link": {"json_path": "url"},
                "published_at": {"json_path": "time"},
                "content": {"json_path": "body"},
            },
            "detail_fetch": {"enabled": False},
        }
    )
    result = await run_preview(spec, SafeHttpClient(), {}, shared=True)
    assert result.diagnostics.items_matched == result.diagnostics.items_parsed == 1
    assert result.samples[0].title == "数据公告"
    assert result.samples[0].published_at.year == 2026
    assert result.samples[0].body_excerpt == "数据公告原文"


def test_strict_schema_rejects_code_and_unknown_nested_fields():
    with pytest.raises(ValidationError):
        ExtractorSpec.model_validate({**HTML_SPEC, "script": "fixture-unsupported"})
    with pytest.raises(ValidationError):
        ExtractorSpec.model_validate({**HTML_SPEC, "http": {"headers": {}}})
    with pytest.raises(ValidationError):
        ExtractorSpec.model_validate({**HTML_SPEC, "max_items": 51})


@pytest.mark.parametrize(
    "selector",
    [
        "article:has(a)",
        "article:contains('样本')",
        "article:empty",
        "main::before",
        "article:not(a:first-child)",
        "article[onclick]",
        "article:nth-child(10000)",
        "main " + "div " * 12 + "article",
    ],
)
def test_css_whitelist(selector):
    spec = ExtractorSpec.model_validate({**HTML_SPEC, "list_selector": selector})
    with pytest.raises(AppError, match="抓取规范") as error:
        validate_spec_safety(spec)
    assert error.value.code == "SPEC_INVALID"


@pytest.mark.parametrize(
    "pattern", [r"(.+)+", r"(a|aa)+$", r"(\w*)*", r"(a)\1", r"(?=x)", r"a{99999}"]
)
def test_regex_whitelist(pattern):
    spec = ExtractorSpec.model_validate({**HTML_SPEC, "url_filters": {"include_regex": pattern}})
    with pytest.raises(AppError) as error:
        validate_spec_safety(spec)
    assert error.value.code == "SPEC_INVALID"


def test_json_path_does_not_accept_expressions():
    config = {
        "mode": "json_api",
        "entry_url": BASE + "/json",
        "json_items_path": "data[?(@.id)]",
        "fields": {"title": {"json_path": "title"}, "link": {"json_path": "url"}},
    }
    with pytest.raises(AppError) as error:
        validate_spec_safety(ExtractorSpec.model_validate(config))
    assert error.value.code == "SPEC_INVALID"


async def test_combinations_and_filter_apply_to_normalized_links(network):
    config = {
        **HTML_SPEC,
        "list_selector": "main > article.story:first-child + article:nth-child(2)",
        "url_filters": {
            "include_regex": r"/detail/\d+$",
            "exclude_regex": "/(tag|category|about)/",
        },
    }
    preview = await run_preview(
        ExtractorSpec.model_validate(config), SafeHttpClient(), {}, shared=True
    )
    assert [sample.title for sample in preview.samples] == ["观测第2篇"]


@pytest.mark.parametrize(
    ("path", "kind"),
    [
        ("/rss", "rss_available"),
        ("/alternate", "rss_available"),
        ("/json", "json_api"),
        ("/news", "html_dom"),
        ("/spa", "js_render_likely"),
    ],
)
async def test_probe_modes(network, path, kind):
    probe = await probe_page(BASE + path, {}, SafeHttpClient())
    assert probe.result.detected_kind == kind
    assert "fixture-sensitive-json-content" not in probe.result.structure
    if kind == "rss_available":
        assert probe.result.discovery.candidates[0].feed_url == BASE + "/rss"


@pytest.mark.parametrize("path", ["/list-blocked", "/detail-redirect", "/signed-link"])
async def test_article_links_and_redirects_use_zero_allowlist(network, path):
    spec = ExtractorSpec.model_validate(
        {**HTML_SPEC, "entry_url": BASE + path, "url_filters": {"same_domain_only": False}}
    )
    with pytest.raises(AppError) as error:
        await run_preview(spec, SafeHttpClient(), {}, shared=True)
    assert error.value.code == "SSRF_BLOCKED"
    assert all(request.url.host == "studio.coranto.test" for request in network.requests)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1",
        "http://10.0.0.1",
        "http://172.16.0.1",
        "http://192.168.1.1",
        "http://169.254.169.254",
        "http://[::1]",
        "http://[::ffff:127.0.0.1]",
        "http://metadata.google.internal",
        BASE + ":9443",
        BASE + "/redirect-private",
    ],
)
async def test_probe_blocks_local_network_and_unsafe_redirect(network, url):
    with pytest.raises(AppError) as error:
        await probe_page(url, {}, SafeHttpClient())
    assert error.value.code == "SSRF_BLOCKED"


async def test_probe_detects_sensitive_redirect_and_private_detail_drops_headers(network):
    probe = await probe_page(BASE + "/signed-redirect", {}, SafeHttpClient())
    assert probe.display_url is None and probe.credentials["entry_url"].endswith(TOKEN)
    assert TOKEN not in probe.result.model_dump_json()
    spec = ExtractorSpec.model_validate(
        {
            **HTML_SPEC,
            "entry_url": BASE + "/outgoing",
            "url_filters": {"same_domain_only": False},
        }
    )
    await run_preview(spec, SafeHttpClient(), {"headers": {"X-Access": HEADER}}, shared=False)
    assert HEADER == network.requests[-2].headers["x-access"]
    assert network.requests[-1].url.host == "outside.coranto.test"
    assert "x-access" not in network.requests[-1].headers


async def test_total_preview_timeout_is_bounded(monkeypatch, network):
    async def slow_read(*_args, **_kwargs):
        await asyncio.sleep(10)

    monkeypatch.setattr(SafeHttpClient, "_read", slow_read)
    monkeypatch.setattr(declarative, "PREVIEW_TIMEOUT", 0.01)
    with pytest.raises(AppError) as error:
        await run_preview(
            ExtractorSpec.model_validate(HTML_SPEC), SafeHttpClient(), {}, shared=True
        )
    assert error.value.code == "FETCH_TIMEOUT"
