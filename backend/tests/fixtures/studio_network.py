"""本地声明式抓取夹具，复用真实的目标校验与跳转策略。"""

import json
from collections import Counter
from ipaddress import ip_address

import httpx

from app.core import ssrf
from tests.fixtures.source_network import PUBLIC_ADDRESS, rss_xml

BASE = "https://studio.coranto.test"
MODEL = "https://model.coranto.test/v1"
TOKEN = "fixture-capture-token"
COOKIE = "fixture-capture-cookie"
HEADER = "fixture-capture-header"

HTML_SPEC = {
    "mode": "html_list",
    "entry_url": BASE + "/news",
    "list_selector": "main > article:not(.ad)",
    "fields": {
        "title": {"selector": "a", "required": True},
        "link": {"selector": "a", "attr": "href", "required": True},
        "published_at": {"selector": "time", "attr": "datetime"},
        "summary": {"selector": "p", "attr": "html"},
    },
    "detail_fetch": {"enabled": True, "body_selector": "main .article-body"},
}

SANDBOX_SPEC = {
    **HTML_SPEC,
    "mode": "playwright_html",
    "render": {"actions": [{"type": "click", "selector": "button.show-more"}]},
}


class StudioNetwork:
    def __init__(self, monkeypatch):
        self.requests = []
        self.paths = Counter()
        self.prompts = []
        self.spec = HTML_SPEC
        monkeypatch.setattr(ssrf, "_resolve", self.resolve)
        monkeypatch.setattr(ssrf.SafeHttpClient, "_read", self.read)

    async def resolve(self, host, _port):
        if host in {"studio.coranto.test", "model.coranto.test", "outside.coranto.test"}:
            return (PUBLIC_ADDRESS,)
        return (ip_address(host),)

    async def read(self, request, address):
        assert address == PUBLIC_ADDRESS and request.url.host.endswith(".coranto.test")
        self.requests.append(request)
        path = request.url.path
        self.paths[path] += 1
        if request.url.host == "model.coranto.test":
            self.prompts.append(json.loads(request.content))
            choice = {
                "spec": self.spec,
                "summary": "定位观测新闻并保留原始时间",
                "suggested_title": "观测新闻",
                "warnings": [],
            }
            return httpx.Response(
                200,
                request=request,
                json={
                    "choices": [{"message": {"content": json.dumps(choice)}}],
                    "usage": {"prompt_tokens": 14, "completion_tokens": 6, "total_tokens": 20},
                },
            )
        if path == "/rss":
            return httpx.Response(
                200, request=request, text=rss_xml([(BASE + "/detail/1", "观测")])
            )
        if path == "/alternate":
            return httpx.Response(
                200,
                request=request,
                text=(
                    '<html><head><link rel="alternate" type="application/rss+xml" '
                    'href="/rss" title="观测 Feed"></head></html>'
                ),
            )
        if path == "/spa":
            return httpx.Response(
                200, request=request, text='<div id="root"></div><script src="/main.js"></script>'
            )
        if path == "/json":
            return httpx.Response(
                200,
                request=request,
                json={
                    "password": "fixture-sensitive-json-content",
                    "result": [
                        {
                            "entries": [
                                {
                                    "title": "数据公告",
                                    "url": "/detail/1",
                                    "time": 1796083200000,
                                    "body": "<p>数据公告原文</p><script>FIXTURE_SCRIPT</script>",
                                },
                            ]
                        }
                    ],
                },
            )
        if path in {"/redirect-private", "/detail/blocked"}:
            return httpx.Response(
                302, request=request, headers={"location": "http://127.0.0.1/internal"}
            )
        if path == "/detail/outside":
            return httpx.Response(
                302, request=request, headers={"location": "https://outside.coranto.test/final"}
            )
        if path == "/signed-redirect":
            return httpx.Response(
                302, request=request, headers={"location": f"/news?token={TOKEN}"}
            )
        if path.startswith("/detail/") or path == "/final":
            header_value = request.headers.get("x-access", "")
            return httpx.Response(
                200,
                request=request,
                text=f"""
                <main><div class="article-body"><p>正文 {path} {header_value}</p>
                <script>FIXTURE_SCRIPT</script><iframe>FIXTURE_IFRAME</iframe>
                <a onclick="FIXTURE_EVENT" href="javascript:void(0)">标注</a></div></main>
            """,
            )
        if path in {"/news", "/list-blocked", "/detail-redirect", "/outgoing", "/signed-link"}:
            special = {
                "/list-blocked": "http://127.0.0.1/internal",
                "/detail-redirect": "/detail/blocked",
                "/outgoing": "/detail/outside",
                "/signed-link": f"/detail/1?token={TOKEN}",
            }
            token, cookie = request.url.params.get("token", ""), request.headers.get("cookie", "")
            items = []
            for index in range(1, 9 if path == "/news" else 2):
                href = special.get(path, f"/detail/{index}")
                items.append(
                    f'<article class="story"><a href="{href}">观测第{index}篇</a>'
                    f'<time datetime="2026-12-01T00:00:00Z"></time>'
                    f"<p>摘录 {token} {cookie}</p></article>"
                )
            return httpx.Response(200, request=request, text="<main>" + "".join(items) + "</main>")
        raise AssertionError("夹具遇到未定义请求")
