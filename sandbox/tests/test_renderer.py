import asyncio
import json
import socket
from ipaddress import ip_address
from unittest.mock import AsyncMock
from urllib.parse import urlsplit

import httpx
import pytest
from pydantic import ValidationError

from app import egress, renderer
from app.config import Settings
from app.main import create_app
from app.renderer import Renderer, RenderFailure
from app.schemas import RenderRequest, RenderResponse

SITE = "http://news.example.test"
OTHER = "http://static.example.test"
FIXTURE_SECRET = "mock-session-89d4"
FIXTURE_COOKIE = "mock-cookie-96aa"
SIGNED = "fixture-signed-782c"

DYNAMIC = b"""<!doctype html><html><body>
<main id="app"></main><button id="more">More</button>
<img src="/image.png"><script>
fetch('/items').then(r => r.json()).then(items => {
    document.querySelector('main').textContent = items[0].title;
});
fetch('http://127.0.0.1/forbidden').catch(() => {});
document.querySelector('button').onclick = () => {
    document.querySelector('main').insertAdjacentHTML('beforeend', '<h2>Loaded</h2>');
};
</script></body></html>"""


@pytest.fixture
async def site(monkeypatch):
    requests = []

    async def serve(reader, writer):
        try:
            raw = (await reader.readuntil(b"\r\n\r\n")).decode("ascii")
            request_line, *lines = raw.strip().split("\r\n")
            path = urlsplit(request_line.split(" ")[1]).path
            headers = {
                name.lower(): value.strip()
                for name, value in (line.split(":", 1) for line in lines)
            }
            requests.append((path, headers))
            status, content_type, body, extra = "200 OK", "text/html", b"fixture", ""
            if path == "/":
                body = DYNAMIC
            elif path == "/redirect":
                status, extra = "302 Found", "Location: http://127.0.0.1/forbidden\r\n"
            elif path == "/signed-redirect":
                status, extra = "302 Found", f"Location: /signed?token={SIGNED}\r\n"
            elif path == "/signed":
                body = f"<main>Fixture {SIGNED}</main>".encode()
            elif path == "/items":
                content_type, body = "application/json", b'[{"title":"Dynamic item"}]'
            elif path == "/big":
                body = b"<article>" + b"x" * 4096 + b"</article>"
            elif path == "/private":
                body = (
                    "<main>"
                    + headers.get("authorization", "")
                    + headers.get("cookie", "")
                    + f"</main><script src='{OTHER}/script.js'></script>"
                ).encode()
                extra = "Set-Cookie: session=issued-fixture; Domain=.example.test; Path=/\r\n"
            elif path == "/private-redirect":
                status, extra = "302 Found", f"Location: {OTHER}/public\r\n"
            elif path == "/private-same":
                status, extra = "302 Found", "Location: /private\r\n"
            elif path == "/script.js":
                content_type, body = "text/javascript", b"document.body.dataset.script = 'ok'"
            elif path == "/many":
                body = b"""<script>
                  for (let i=0; i<130; ++i) fetch('/items?q=' + i).catch(() => {});
                </script>"""
            writer.write(
                (
                    f"HTTP/1.1 {status}\r\nContent-Type: {content_type}; charset=utf-8\r\n"
                    f"Content-Length: {len(body)}\r\nConnection: close\r\n{extra}\r\n"
                ).encode()
                + body
            )
            await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()
            await writer.wait_closed()

    async with await asyncio.start_server(serve, "127.0.0.1", 0) as fixture:

        async def resolve(host, port, **_options):
            if host not in {"news.example.test.", "static.example.test."}:
                raise socket.gaierror(socket.EAI_NONAME)
            return [
                (
                    socket.AF_INET,
                    socket.SOCK_STREAM,
                    socket.IPPROTO_TCP,
                    "",
                    ("93.184.216.34", port),
                )
            ]

        async def dial(ip, port):
            assert (ip, port) == (ip_address("93.184.216.34"), 80)
            return await asyncio.open_connection(
                "127.0.0.1", fixture.sockets[0].getsockname()[1]
            )

        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
        monkeypatch.setattr(egress, "_dial", dial)
        yield requests


@pytest.mark.parametrize(
    "invalid",
    [
        {"actions": [{"type": "script", "code": "return 1"}]},
        {"actions": [{"type": "click", "selector": "button", "code": "return 1"}]},
        {"actions": [{"type": "click", "selector": "xpath=//div"}]},
        {"actions": [{"type": "wait_ms", "ms": 3001}]},
        {"actions": [{"type": "scroll", "times": 6}]},
        {"actions": [{"type": "scroll"}] * 9},
        {"wait_for_selector": "a >> text=b"},
        {"wait_for_selector": "main:has(article)"},
        {"wait_for_selector": "main:nth-child(1001)"},
        {"timeout_ms": 25001},
    ],
)
def test_render_schema_rejects_unbounded_or_non_declarative_input(invalid):
    with pytest.raises(ValidationError):
        RenderRequest.model_validate({"url": SITE, **invalid})


async def test_real_chromium_renders_dom_and_xhr_through_proxy(site):
    result = await Renderer(1).render(
        RenderRequest.model_validate(
            {
                "url": SITE,
                "wait_until": "networkidle",
                "capture_xhr": True,
                "xhr_url_pattern": "/items$",
                "actions": [
                    {"type": "wait_selector", "selector": "main"},
                    {"type": "scroll", "times": 1},
                    {"type": "click", "selector": "button#more"},
                    {"type": "wait_ms", "ms": 10},
                ],
            }
        )
    )
    assert "Dynamic item" in result.html and "<h2>Loaded</h2>" in result.html
    assert json.loads(result.xhr[0].body) == [{"title": "Dynamic item"}]
    assert {path for path, _ in site} >= {"/", "/items"}
    assert not {path for path, _ in site} & {"/forbidden", "/image.png"}


async def test_real_chromium_redirect_is_validated_by_proxy(site):
    with pytest.raises(RenderFailure, match="SSRF_BLOCKED"):
        await Renderer(1).render(RenderRequest(url=SITE + "/redirect"))
    assert [path for path, _ in site] == ["/redirect"]


async def test_real_chromium_redacts_new_signed_redirect_parameters(site):
    result = await Renderer(1).render(RenderRequest(url=SITE + "/signed-redirect"))
    assert result.final_url == SITE + "/signed" and result.sensitive_url
    assert SIGNED not in result.model_dump_json()
    assert "已隐藏" in result.html


async def test_real_chromium_private_credentials_are_origin_bound_and_hidden(site):
    runner = Renderer(1)
    credentials = {
        "headers": {"Authorization": f"Bearer {FIXTURE_SECRET}"},
        "cookies": {"private": FIXTURE_COOKIE},
    }
    result = await runner.render(
        RenderRequest.model_validate(
            {
                "url": SITE + "/private-same",
                "credentials": credentials,
                "wait_until": "networkidle",
            }
        )
    )
    seen = {path: headers for path, headers in site}
    assert seen["/private-same"]["authorization"] == "Bearer " + FIXTURE_SECRET
    assert seen["/private"]["authorization"] == "Bearer " + FIXTURE_SECRET
    assert FIXTURE_COOKIE in seen["/private"]["cookie"]
    assert "authorization" not in seen["/script.js"] and "cookie" not in seen["/script.js"]
    assert FIXTURE_SECRET not in result.model_dump_json()
    assert FIXTURE_COOKIE not in result.model_dump_json()
    assert "issued-fixture" not in result.model_dump_json()
    assert "已隐藏" in result.html

    await runner.render(
        RenderRequest.model_validate(
            {
                "url": SITE + "/private-redirect",
                "credentials": credentials,
            }
        )
    )
    before = len(site)
    await runner.render(RenderRequest(url=SITE + "/private"))
    assert all(
        "authorization" not in headers and "cookie" not in headers
        for path, headers in site
        if path == "/public"
    )
    headers = next(headers for path, headers in site[before:] if path == "/private")
    assert "authorization" not in headers and "cookie" not in headers


async def test_real_chromium_enforces_render_size_and_request_count(site, monkeypatch):
    runner = Renderer(1)
    monkeypatch.setattr(renderer, "MAX_BYTES", 1024)
    with pytest.raises(RenderFailure, match="RESPONSE_TOO_LARGE"):
        await runner.render(RenderRequest(url=SITE + "/big"))
    monkeypatch.setattr(renderer, "MAX_BYTES", 5 * 1024 * 1024)
    with pytest.raises(RenderFailure, match="RESPONSE_TOO_LARGE"):
        await runner.render(RenderRequest(url=SITE + "/many", wait_until="networkidle"))


async def test_queue_timeout_and_retry_releases_slot(monkeypatch):
    entered, release = asyncio.Event(), asyncio.Event()
    result = RenderResponse(final_url=SITE, status_code=200, html="")
    rendered = 0

    async def render(_request):
        nonlocal rendered
        rendered += 1
        entered.set()
        await release.wait()
        return result

    monkeypatch.setattr(renderer, "render_in_browser", render)
    monkeypatch.setattr(renderer, "QUEUE_TIMEOUT", 0.01)
    runner = Renderer(1)
    request = RenderRequest(url=SITE)
    first = asyncio.create_task(runner.render(request))
    await entered.wait()
    with pytest.raises(RenderFailure, match="SANDBOX_BUSY"):
        await runner.render(request)
    assert rendered == 1

    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    release.set()
    assert await runner.render(request) == result


async def test_hard_timeout_cancels_render_and_releases_slot(monkeypatch):
    stopped = asyncio.Event()

    async def stalled(_request):
        try:
            await asyncio.sleep(60)
        finally:
            stopped.set()

    monkeypatch.setattr(renderer, "render_in_browser", stalled)
    runner = Renderer(1)
    request = RenderRequest(url=SITE, timeout_ms=3000)
    with pytest.raises(RenderFailure, match="SANDBOX_TIMEOUT"):
        await asyncio.wait_for(runner.render(request), 4)
    assert stopped.is_set()

    result = RenderResponse(final_url=SITE, status_code=200, html="")
    monkeypatch.setattr(renderer, "render_in_browser", AsyncMock(return_value=result))
    assert await runner.render(request) == result


async def test_endpoint_errors_never_echo_request_token_or_validation_input(caplog):
    app = create_app(Settings(coranto_sandbox_token=FIXTURE_SECRET))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://fixture"
    ) as client:
        assert (await client.get("/healthz")).json() == {"status": "ok"}
        denied = await client.post("/v1/render", json={"url": SITE})
        assert denied.status_code == 403
        invalid = await client.post(
            "/v1/render",
            headers={"X-Sandbox-Token": FIXTURE_SECRET},
            json={"url": SITE, "code": FIXTURE_COOKIE},
        )
    assert invalid.json() == {"code": "SPEC_INVALID"}
    assert FIXTURE_SECRET not in invalid.text + caplog.text
    assert FIXTURE_COOKIE not in invalid.text + caplog.text
