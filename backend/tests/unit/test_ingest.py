import json

import httpx
import pytest

from app.core.errors import AppError
from app.schemas.sources import ProviderOptions, SearchSourceConfig
from app.services.ingest import extractor
from app.services.ingest.rss import OpmlFeed, build_opml, parse_opml
from app.services.ingest.search import BraveSearchAdapter, SearXNGAdapter, TavilyAdapter
from app.services.ingest.urls import normalized_url
from tests.fixtures.source_network import ARTICLE, KEY, ORIGIN


@pytest.mark.parametrize(
    ("adapter", "endpoint", "verb", "auth_header", "data"),
    [
        (SearXNGAdapter, "/search", "GET", "Authorization", {"results": []}),
        (TavilyAdapter, "/search", "POST", "Authorization", {"results": []}),
        (
            BraveSearchAdapter,
            "/res/v1/web/search",
            "GET",
            "X-Subscription-Token",
            {"web": {"results": []}},
        ),
    ],
)
async def test_adapter_api_contract(adapter, endpoint, verb, auth_header, data):
    calls = []

    class Client:
        def validate_url(self, url):
            return httpx.URL(url)

        async def get(self, url, *, headers):
            return await self.request("GET", url, headers=headers)

        async def request(self, method, url, *, headers, json=None):
            calls.append(httpx.Request(method, url, headers=headers, json=json))
            return httpx.Response(200, json=data)

    instance = adapter(Client(), "https://search.coranto.test", KEY, ProviderOptions())
    assert (
        await instance.search(
            SearchSourceConfig(keywords="新闻", site_domains=["feed.coranto.test"])
        )
        == []
    )
    [call] = calls
    assert call.method == verb
    assert call.url.path == endpoint
    assert call.headers[auth_header] == (KEY if adapter is BraveSearchAdapter else f"Bearer {KEY}")
    if adapter is TavilyAdapter:
        assert json.loads(call.content) == {
            "query": "新闻",
            "max_results": 10,
            "include_domains": ["feed.coranto.test"],
        }
    else:
        assert call.url.params["q"] == "新闻 (site:feed.coranto.test)"
        assert call.url.params.get("format" if adapter is SearXNGAdapter else "count")


def test_markdown_preferred_and_readability_fallback(monkeypatch):
    with monkeypatch.context() as patch:

        def no_fallback(_cleaned):
            pytest.fail("完整的文章应由 trafilatura 提取")

        patch.setattr(extractor, "Document", no_fallback)
        primary = extractor.article_body(ARTICLE.encode(), ORIGIN)
    assert "观测记录" in primary.text
    assert "# " in primary.markdown
    assert "fixture_untrusted_script" not in primary.markdown
    monkeypatch.setattr(extractor.trafilatura, "extract", lambda *args, **kwargs: None)
    backup = extractor.article_body(ARTICLE.encode(), ORIGIN)
    assert "观测记录" in backup.text
    assert "fixture_untrusted_script" not in backup.markdown
    assert (
        normalized_url("https://EXAMPLE.org:443/path/?utm_source=feed&b=1&a=2&fbclid=3#section")
        == "https://example.org/path?a=2&b=1"
    )


def test_opml_round_trips_groups_and_rejects_dtd():
    entries = [
        OpmlFeed("观测台", ORIGIN + "/feed.xml", ORIGIN, "新闻"),
        OpmlFeed(
            "私有台",
            ORIGIN + "/atom.xml",
            None,
            None,
            True,
        ),
    ]
    assert parse_opml(build_opml(entries)) == entries
    with pytest.raises(AppError, match="无法读取"):
        parse_opml(
            b'<!DOCTYPE opml SYSTEM "file:///not-allowed"><opml version="2.0"><body/></opml>'
        )
