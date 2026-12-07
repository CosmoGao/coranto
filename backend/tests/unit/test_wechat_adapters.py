from ipaddress import ip_address
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import ValidationError

from app.core import ssrf
from app.core.config import Settings
from app.core.errors import AppError
from app.schemas.sources import WechatProviderConfig
from app.services.ingest.wechat import extract_wechat_article, managed_path, read_bridge_feed
from app.services.wechat_import_service import normalize_wechat_article_url

BASE = "https://mp.weixin.qq.com"
ARTICLE_FIXTURE = """
<html><head><title>气象观测刊</title><meta property="og:title" content="次选标题"></head>
<body><h1 id="activity-name">观测台周记</h1><a id="js_name">气象观测刊</a>
<em id="publish_time">2025-09-10 14:35</em>
<div id="js_content"><p onclick="ignored()">值班小组记录了观测台本周的气候与降水。</p>
<p><a href="javascript:ignored()">笔记</a> <strong>复核数据</strong></p>
<script>ignored()</script><iframe src="https://fixture.test/frame"></iframe></div>
<article>正文区域外的推荐内容</article></body></html>
"""


def test_share_link_normalization_keeps_only_article_identity():
    assert normalize_wechat_article_url(BASE + "/s/demo_id?utm_medium=fixture&scene=1#end") == (
        BASE + "/s/demo_id"
    )
    assert normalize_wechat_article_url(
        "http://mp.weixin.qq.com:80/s?idx=1&sn=test123&mid=100&__biz=demo%3D&sessionid=fixture"
    ) == (BASE + "/s?__biz=demo%3D&idx=1&mid=100&sn=test123")


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1/s/demo",
        "https://mp.weixin.qq.com.example.test/s/demo",
        "https://mp.weixin.qq.com:8080/s/demo",
        BASE + "/",
        BASE + "/s?mid=1&__biz=demo&idx=2",
        BASE + "/s?mid=1&__biz=demo&idx=2&sn=test&idx=3",
    ],
)
def test_share_link_requires_supported_wechat_article_shape(url):
    with pytest.raises(AppError):
        normalize_wechat_article_url(url)


def test_article_extraction_prefers_wechat_dom_and_cleans_body():
    article = extract_wechat_article(ARTICLE_FIXTURE, BASE + "/s/demo")
    assert article.title == "观测台周记"
    assert article.author == "气象观测刊"
    assert article.published_at.isoformat() == "2025-09-10T14:35:00+08:00"
    assert "笔记 **复核数据**" in article.body.markdown
    for text in ("推荐内容", "javascript:", "<iframe", "<script", "onclick", "ignored"):
        assert text not in article.body.markdown
    fallback = extract_wechat_article(
        ARTICLE_FIXTURE.replace('id="activity-name"', "")
        .replace('id="publish_time"', "")
        .replace("</head>", "<script>var ct = '1757486100';</script></head>"),
        BASE + "/s/demo",
    )
    assert fallback.title == "次选标题" and fallback.published_at.timestamp() == 1757486100


@pytest.mark.parametrize(
    ("markup", "code"),
    [
        ('<h1>访问验证</h1><div id="captcha">继续</div>', "WECHAT_ACCESS_RESTRICTED"),
        (
            '<title>微信公众平台</title><div id="js_content"></div><p>环境异常</p>',
            "WECHAT_ACCESS_RESTRICTED",
        ),
        ("<title>内容已被发布者删除</title>", "ARTICLE_DELETED"),
        ("<h1>普通登录页</h1>", "ARTICLE_UNAVAILABLE"),
    ],
)
def test_unavailable_wechat_pages_are_identified(markup, code):
    with pytest.raises(AppError) as error:
        extract_wechat_article(markup, BASE + "/s/demo")
    assert error.value.code == code


@pytest.mark.parametrize("route", ["../rss", "wechat//rss", "wechat/rss?key=1", "wechat/rss#end"])
def test_managed_route_is_a_relative_path_only(route):
    with pytest.raises(ValidationError):
        WechatProviderConfig(
            mode="provider",
            bridge_provider_id="00000000-0000-0000-0000-000000000001",
            route_path=route,
        )


def test_managed_path_uses_provider_specific_fields():
    values = {"mode": "provider", "bridge_provider_id": "00000000-0000-0000-0000-000000000001"}
    with pytest.raises(ValidationError):
        WechatProviderConfig(**values, feed_identifier="not/a/feed")
    config = WechatProviderConfig(**values, route_path="/wechat/mp/album")
    assert managed_path(config, "rsshub") == "wechat/mp/album"
    with pytest.raises(AppError):
        managed_path(config, "wewe_rss")


def test_json_feed_uses_item_metadata_and_counts_skipped_entries():
    response = httpx.Response(
        200,
        json={
            "version": "https://jsonfeed.org/version/1.1",
            "authors": [{"name": "来源作者"}],
            "language": "zh-CN",
            "items": [
                {
                    "id": "1",
                    "url": BASE + "/s/demo",
                    "title": "观测 <日志>",
                    "date_published": "2025-12-01T03:20:00+08:00",
                    "content_html": "<p>样例</p>",
                    "authors": [{"name": "观测组"}],
                },
                {"id": "2", "url": "/s/relative", "title": "天气", "content_text": "<公开资料>"},
                {"id": "3", "title": "缺少链接"},
            ],
        },
    )
    count, (first, second) = read_bridge_feed(response, BASE, allow_json=True)
    assert count == 3 and first.author == "观测组" and first.language == "zh-CN"
    assert first.title == "观测 &lt;日志&gt;" and first.full_html == "<p>样例</p>"
    assert first.published_at.isoformat() == "2025-12-01T03:20:00+08:00"
    assert second.author == "来源作者" and second.url == BASE + "/s/relative"
    assert second.full_html == "&lt;公开资料&gt;"
    with pytest.raises(AppError, match="RSS 或 Atom"):
        read_bridge_feed(response, BASE, allow_json=False)


@pytest.fixture
def bridge_settings():
    return Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://localhost/fixture",
        coranto_secret_key="fixture-only-key-with-32-bytes-length",
        coranto_provider_host_allowlist="search.test",
        coranto_bridge_host_allowlist="Bridge.TEST",
    )


async def test_bridge_and_search_policies_use_independent_exact_hostnames(
    monkeypatch, bridge_settings
):
    monkeypatch.setattr(ssrf, "_resolve", AsyncMock(return_value=(ip_address("10.0.0.8"),)))
    dial = AsyncMock(return_value=httpx.Response(200))
    monkeypatch.setattr(ssrf.SafeHttpClient, "_dial", dial)
    bridge = ssrf.SafeHttpClient.for_bridge(bridge_settings)
    for client, url in [
        (bridge, "https://child.bridge.test/feed"),
        (bridge, "https://search.test/feed"),
        (ssrf.SafeHttpClient.for_provider(bridge_settings), "https://bridge.test/feed"),
        (ssrf.SafeHttpClient(), "https://bridge.test/feed"),
    ]:
        with pytest.raises(AppError) as error:
            await client.get(url)
        assert error.value.code == "SSRF_BLOCKED"
    assert (await bridge.get("http://bridge.test:4000/feed")).status_code == 200
    dial.assert_awaited_once()


@pytest.mark.parametrize(
    "address", ["169.254.169.254", "fe80::1", "fd00:ec2::254", "::ffff:169.254.169.254"]
)
async def test_bridge_allowlist_never_grants_metadata_or_link_local(
    monkeypatch, bridge_settings, address
):
    monkeypatch.setattr(ssrf, "_resolve", AsyncMock(return_value=(ip_address(address),)))
    dial = AsyncMock()
    monkeypatch.setattr(ssrf.SafeHttpClient, "_dial", dial)
    with pytest.raises(AppError) as error:
        await ssrf.SafeHttpClient.for_bridge(bridge_settings).get("http://bridge.test:4000/feed")
    assert error.value.code == "SSRF_BLOCKED"
    dial.assert_not_awaited()
