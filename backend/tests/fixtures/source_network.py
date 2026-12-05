"""采集验收的网络夹具。应用仍经过真实的 SSRF 网关，只有 DNS 和已校验套接字被替换。"""

import json
from collections import Counter
from ipaddress import ip_address
from sys import argv
from xml.sax.saxutils import escape

import httpx

from app.core import ssrf

PUBLIC_ADDRESS = ip_address("93.184.216.34")
ORIGIN = "https://feed.coranto.test"
KEY = "local-search-fixture-value"
TOKEN = "local-feed-fixture+value"
ARTICLE = """
<!doctype html><html lang="zh"><head><meta charset="utf-8"></head>
<body><main><article>
<h1>轨道观测记录</h1>
<p>独立的观测小组发布了一份新的望远镜观测记录。数据收集从四月开始，主要覆盖了夜间观测窗口。</p>
<p>研究团队将使用不同的校准参照星重复测量，并将在下月提交比对报告。</p>
<ul><li>公开数据与采样记录</li><li>每晚记录气象条件</li></ul>
<script>fixture_untrusted_script()</script>
<iframe src="/untrusted"></iframe>
</article></main></body></html>
"""
SECOND = """
<main><article><h1>新的观测批次</h1>
<p>值班小组完善了设备校准流程，下一批测量会在采集开始前记录镜头温度与参考星位置。</p>
<p>新的复核方法由两个小组独立执行，并且每次记录都会附上对应批次的编号。</p>
</article></main>
"""
ETAG = '"coranto-fixture"'
MODIFIED = "Tue, 01 Dec 2026 12:00:00 GMT"


def rss_xml(entries: list[tuple[str, str]], title: str = "轨道观测通讯") -> str:
    return """<?xml version="1.0" encoding="UTF-8"?>
      <rss version="2.0"><channel><title>{}</title><link>{}</link>
      <description>观测数据</description>
      {}</channel></rss>""".format(
        escape(title),
        ORIGIN,
        "".join(
            f"<item><title>{escape(label)}</title><link>{escape(link)}</link>"
            "<description>简短的 Feed 摘要</description></item>"
            for label, link in entries
        ),
    )


class FixtureNetwork:
    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.seen = Counter()
        self.safe_resolve = ssrf._resolve

    async def resolve(self, host, port):
        if host.endswith(".coranto.test"):
            return (PUBLIC_ADDRESS,)
        return await self.safe_resolve(host, port)

    async def read(self, request, address):
        if address != PUBLIC_ADDRESS or not request.url.host.endswith(".coranto.test"):
            raise AssertionError("夹具只允许已校验的虚拟外网套接字")
        self.requests.append(request)
        path = request.url.path
        self.seen[path] += 1
        if request.url.host == "search.coranto.test":
            return self.provider(request)
        if path == "/":
            return self.response(
                request,
                '<html><head><link rel="alternate" type="application/rss+xml" '
                'href="/feed.xml" title="轨道观测 Feed"></head></html>',
            )
        if path == "/redirect-private":
            return self.response(
                request, status=302, headers={"Location": "http://10.0.0.5/private"}
            )
        if path == "/discovery-private":
            return self.response(
                request,
                '<link rel="alternate" type="application/rss+xml" href="http://127.0.0.1/feed.xml">',
            )
        if path == "/discovery-signed":
            return self.response(
                request,
                '<link rel="alternate" type="application/rss+xml" '
                'href="/private.xml?token=hidden-fixture">',
            )
        if path == "/feed.xml":
            return self.feed(
                request,
                [
                    ("轨道观测记录", ORIGIN + "/article?utm_source=feed#sample"),
                    ("同 URL", ORIGIN + "/article?fbclid=example"),
                    ("同正文", ORIGIN + "/mirror"),
                ],
            )
        if path == "/manual.xml":
            entries = [("轨道观测记录", ORIGIN + "/article")]
            if self.seen[path] > 1:
                entries.append(("新的观测批次", ORIGIN + "/second"))
            return self.response(request, rss_xml(entries))
        if path == "/private.xml":
            token = request.url.params.get("token", "")
            return self.response(
                request,
                rss_xml(
                    [
                        ("私有观测记录 " + token, ORIGIN + "/article"),
                    ],
                    title="私有订阅 " + token,
                ),
            )
        if path == "/blocked.xml":
            target = request.url.params.get("case", "local")
            entry = {
                "local": "http://127.0.0.1/article",
                "private": "http://10.0.0.20/article",
                "metadata": "http://169.254.169.254/article",
                "redirect": ORIGIN + "/redirect-private",
            }[target]
            return self.response(request, rss_xml([("不可访问的正文", entry)]))
        if path == "/atom.xml":
            return self.response(
                request,
                """<feed xmlns="http://www.w3.org/2005/Atom">
              <title>原子观测</title><id>urn:fixture:atom</id>
              <entry><title>新的观测批次</title><id>urn:fixture:second</id>
              <updated>2026-12-01T12:30:00Z</updated><link href="/second"/></entry></feed>""",
            )
        if path in {"/article", "/mirror"}:
            return self.response(
                request,
                ARTICLE + escape(request.headers.get("X-Private-Access", "")),
                headers={"Content-Type": "text/html; charset=UTF-8"},
            )
        if path == "/second":
            return self.response(
                request, SECOND, headers={"Content-Type": "text/html; charset=UTF-8"}
            )
        return self.response(request, status=503)

    def feed(self, request, entries):
        if request.headers.get("If-None-Match") == ETAG:
            return self.response(request, status=304)
        return self.response(
            request, rss_xml(entries), headers={"ETag": ETAG, "Last-Modified": MODIFIED}
        )

    def provider(self, request):
        if request.headers.get("Authorization") != f"Bearer {KEY}":
            return self.response(request, status=401)
        return self.response(
            request,
            json.dumps(
                {
                    "results": [
                        {"title": "新的观测批次 " + KEY, "url": ORIGIN + "/second"},
                        {"title": "同链接", "url": ORIGIN + "/second?utm_source=fixture"},
                    ]
                }
            ),
            headers={"Content-Type": "application/json"},
        )

    @staticmethod
    def response(request, text="", status=200, headers=None):
        return httpx.Response(status, text=text, headers=headers, request=request)


def main():
    fixture = FixtureNetwork()

    async def read(_client, request, address):
        return await fixture.read(request, address)

    ssrf._resolve = fixture.resolve
    ssrf.SafeHttpClient._read = read
    if argv[1] == "api":
        import uvicorn

        uvicorn.run(
            "app.main:create_app",
            factory=True,
            host="127.0.0.1",
            port=int(argv[2]),
            access_log=False,
        )
    elif argv[1] == "worker":
        from arq.worker import run_worker

        from app.workers.main import WorkerSettings

        run_worker(WorkerSettings)
    else:
        raise SystemExit("用法：python -m tests.fixtures.source_network api <port> | worker")


if __name__ == "__main__":
    main()
