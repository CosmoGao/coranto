import asyncio
import json
import re
from contextlib import suppress
from functools import cached_property
from html import escape
from urllib.parse import parse_qsl, quote, quote_plus

import httpx
import regex
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeout
from playwright.async_api import async_playwright

from app.config import MAX_BYTES, MAX_SUBREQUESTS, MAX_XHR, QUEUE_TIMEOUT
from app.egress import MAX_POST, BlockedTarget, EgressProxy, http_url
from app.schemas import (
    HOP_HEADERS,
    CapturedXHR,
    Click,
    RenderRequest,
    RenderResponse,
    Scroll,
    Wait,
    WaitSelector,
)

SENSITIVE_QUERY = re.compile(r"token|key|secret|auth|sig|pass|cookie|session|credential", re.I)
MAX_REDIRECTS = 5
BLOCKED_RESOURCES = {"image", "media", "font"}
BODY_HEADERS = {"content-encoding", "content-length", "set-cookie"}
REQUEST_HEADERS = {"host", "content-length", "accept-encoding", "referer"}


class RenderFailure(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status = status
        self.code = code


def _blocked() -> RenderFailure:
    return RenderFailure(403, "SSRF_BLOCKED")


def _too_large() -> RenderFailure:
    return RenderFailure(422, "RESPONSE_TOO_LARGE")


def _origin(url: str) -> tuple[str, str, int]:
    parsed = http_url(url)
    return (
        parsed.scheme,
        parsed.hostname,
        parsed.port or (443 if parsed.scheme == "https" else 80),
    )


def _query_secrets(url: str) -> list[str]:
    return [
        value
        for key, value in parse_qsl(http_url(url).query, keep_blank_values=True)
        if SENSITIVE_QUERY.search(key)
    ]


class Redaction:
    def __init__(self, headers: dict[str, str]):
        self.secrets: set[str] = set(headers.values())
        if " " in headers.get("authorization", ""):
            self.secrets.add(headers["authorization"].split(" ", 1)[1])
        self.secrets.update(
            part.partition("=")[2].strip()
            for part in headers.get("cookie", "").split(";")
            if "=" in part
        )

    def remember(self, values) -> None:
        if not self.secrets.issuperset(values := set(values)):
            self.secrets.update(values)
            self.__dict__.pop("pattern", None)

    @cached_property
    def pattern(self) -> re.Pattern | None:
        variants = {
            encoded
            for value in self.secrets
            if value
            for encoded in (
                value,
                escape(value),
                quote(value, safe=""),
                quote_plus(value),
                json.dumps(value, ensure_ascii=True)[1:-1],
            )
        }
        if variants:
            return re.compile(
                "|".join(re.escape(v) for v in sorted(variants, key=len, reverse=True))
            )
        return None

    def clean(self, text: str) -> str:
        return self.pattern.sub("[已隐藏]", text) if self.pattern else text

    def url(self, raw: str) -> tuple[str, bool]:
        url = http_url(raw)
        safe = url._replace(fragment="")
        sensitive = bool(_query_secrets(raw)) or self.clean(raw) != raw
        if sensitive:
            safe = safe._replace(query="")
            if self.clean(safe.path) != safe.path:
                safe = safe._replace(path="/")
        if self.clean(safe.geturl()) != safe.geturl():
            raise _blocked()
        return safe.geturl(), sensitive


async def _perform_actions(page, request: RenderRequest, navigation) -> None:
    if request.wait_for_selector:
        await page.locator(f"css={request.wait_for_selector}").first.wait_for(state="attached")
    for action in request.actions:
        if isinstance(action, WaitSelector):
            await page.locator(f"css={action.selector}").first.wait_for(state="attached")
        elif isinstance(action, Click):
            try:
                await page.locator(f"css={action.selector}").first.click()
            except PlaywrightError:
                if navigation.target is None:
                    raise
            if navigation.target is not None:
                target, navigation.target = navigation.target, None
                await navigation.go(target)
            await asyncio.sleep(action.wait_after_ms / 1000)
        elif isinstance(action, Scroll):
            for _ in range(action.times):
                await page.mouse.wheel(0, 900)
                await asyncio.sleep(action.delay_ms / 1000)
        elif isinstance(action, Wait):
            await asyncio.sleep(action.ms / 1000)
    await asyncio.sleep(request.extra_wait_ms / 1000)


class Navigation:
    def __init__(self, page, wait_until: str):
        self.page = page
        self.wait_until = wait_until
        self.target: str | None = None
        self.redirects = 0

    def redirect(self, target: str) -> None:
        self.target = target
        self.redirects += 1

    async def go(self, url: str):
        while True:
            try:
                return await self.page.goto(url, wait_until=self.wait_until)
            except PlaywrightError:
                if self.target is None:
                    raise
                if self.redirects > MAX_REDIRECTS:
                    raise RenderFailure(502, "SANDBOX_RENDER_FAILED") from None
                url, self.target = self.target, None


async def _reply(route, response, redaction, proxy, location: str | None) -> None:
    safe_headers = {
        name: redaction.clean(value) if name != "location" else location
        for name, value in response.headers.items()
        if name not in HOP_HEADERS | BODY_HEADERS and (name != "location" or location)
    }
    safe_headers["referrer-policy"] = "no-referrer"
    data = bytearray()
    async for part in response.aiter_bytes(chunk_size=64 * 1024):
        if len(data) + len(part) > MAX_BYTES:
            proxy.limit_exceeded.set()
            await route.abort()
            return
        data.extend(part)
    content_type = response.headers.get("content-type", "").lower()
    if any(kind in content_type for kind in ("text/", "json", "javascript", "xml")):
        encoding = response.encoding or "utf-8"
        try:
            decoded = data.decode(encoding, errors="replace")
        except (LookupError, UnicodeError):
            decoded = data.decode("utf-8", errors="replace")
        data = redaction.clean(decoded).encode("utf-8")
        safe_headers["content-type"] = content_type.split(";", 1)[0] + "; charset=utf-8"
    if len(data) > MAX_BYTES:
        proxy.limit_exceeded.set()
        await route.abort()
        return
    await route.fulfill(status=response.status_code, headers=safe_headers, body=bytes(data))


async def _credentialed_request(route, client, headers, redaction, proxy, navigation, xhr_urls):
    # Chromium 原始请求无私有认证头。代理单独转发并复验每一跳的来源。
    request = route.request
    outbound = {
        name: value
        for name, value in (await request.all_headers()).items()
        if name not in HOP_HEADERS | REQUEST_HEADERS | {"cookie"}
    }
    outbound.update(headers)
    outbound["accept-encoding"] = "identity"
    initial_origin = _origin(request.url)
    url, method, body = request.url, request.method, request.post_data_buffer
    if body and len(body) > MAX_POST:
        proxy.limit_exceeded.set()
        await route.abort()
        return

    try:
        for _ in range(MAX_REDIRECTS + 1):
            # 上一次同源响应签发的会话 Cookie 只由同源转发器持有。
            cookie = client.build_request("GET", url).headers.get("cookie")
            cookies = "; ".join(filter(None, (headers.get("cookie"), cookie)))
            if cookies:
                outbound["cookie"] = cookies
            async with client.stream(method, url, headers=outbound, content=body) as response:
                redaction.remember(cookie.value for cookie in client.cookies.jar)
                if response.headers.get("content-encoding", "identity").lower() != "identity":
                    break
                location = response.headers.get("location")
                redirect = response.next_request
                if not redirect:
                    if url != request.url and request.resource_type in {"xhr", "fetch"}:
                        xhr_urls[request] = url
                    await _reply(route, response, redaction, proxy, location)
                    return
                target = str(redirect.url)
                if _origin(target) != initial_origin:
                    if redaction.clean(target) != target:
                        raise BlockedTarget()
                    await _reply(route, response, redaction, proxy, target)
                    return
                redaction.remember(_query_secrets(target))
                if (
                    redirect.method == "GET"
                    and request.is_navigation_request()
                    and request.frame == navigation.page.main_frame
                ):
                    # Playwright 跳过重定向后的 route 回调。主文档以新导航
                    # 重新进入同源转发器，使页面看到真实 URL 并能解析相对路径。
                    navigation.redirect(target)
                    await route.abort("aborted")
                    return
                url, method, body = target, redirect.method, redirect.content
                if method in {"GET", "HEAD"}:
                    outbound.pop("content-type", None)
        await route.abort("failed")
    except BlockedTarget:
        proxy.blocked = True
        await route.abort("blockedbyclient")
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, PlaywrightError):
        await route.abort("failed")


async def _capture_xhr(
    responses, remaining: int, redaction: Redaction, xhr_urls
) -> list[CapturedXHR]:
    captures = []
    for response in responses:
        if not response.ok or "json" not in response.headers.get("content-type", "").lower():
            continue
        try:
            if (await response.request.sizes())["responseBodySize"] > remaining:
                raise _too_large()
            raw = await response.body()
            if len(raw) > remaining:
                raise _too_large()
            body = redaction.clean(raw.decode("utf-8-sig"))
            json.loads(body)
            size = len(body.encode())
            if size > remaining:
                raise _too_large()
            remaining -= size
        except (ValueError, RecursionError, PlaywrightError):
            continue
        url, _ = redaction.url(xhr_urls.get(response.request, response.url))
        captures.append(CapturedXHR(url=url, body=body))
    return captures


async def _read_page(
    navigation, request, responses, redaction, proxy, xhr_urls
) -> RenderResponse:
    page = navigation.page
    response = await navigation.go(request.url)
    if response is None:
        raise RenderFailure(502, "SANDBOX_RENDER_FAILED")
    if proxy.blocked and response.status == 403:
        raise _blocked()
    if response.status >= 400:
        final, sensitive = redaction.url(page.url)
        return RenderResponse(
            final_url=final, sensitive_url=sensitive, status_code=response.status, html=""
        )
    await _perform_actions(page, request, navigation)
    redaction.remember(_query_secrets(page.url))
    final, sensitive = redaction.url(page.url)
    markup = redaction.clean(await page.content())
    size = len(markup.encode())
    if size > MAX_BYTES:
        raise _too_large()
    xhr = await _capture_xhr(responses, MAX_BYTES - size, redaction, xhr_urls)
    return RenderResponse(
        final_url=final,
        sensitive_url=sensitive,
        status_code=response.status,
        html=markup,
        xhr=xhr,
    )


async def _render_page(browser, proxy: EgressProxy, request: RenderRequest) -> RenderResponse:
    site = _origin(request.url)
    credentials = request.credentials.request_headers()
    redaction = Redaction(credentials)
    signed_entry = _query_secrets(request.url)
    redaction.remember(signed_entry)
    extra = {"Accept-Language": request.accept_language} if request.accept_language else None
    context = await browser.new_context(
        accept_downloads=False,
        service_workers="block",
        extra_http_headers=extra,
    )
    requests = 0
    responses = []
    xhr_urls = {}
    pattern = (
        regex.compile(request.xhr_url_pattern, regex.VERSION0)
        if request.xhr_url_pattern
        else None
    )

    def request_started(outbound_request):
        nonlocal requests
        requests += 1
        if requests > MAX_SUBREQUESTS:
            proxy.limit_exceeded.set()
        else:
            with suppress(BlockedTarget):
                redaction.remember(_query_secrets(outbound_request.url))

    def saw_response(response):
        if len(responses) == MAX_XHR or response.request.resource_type not in {"xhr", "fetch"}:
            return
        if "json" not in response.headers.get("content-type", "").lower():
            return
        try:
            if not pattern or pattern.search(
                xhr_urls.get(response.request, response.url)[:2048], timeout=0.02
            ):
                responses.append(response)
        except TimeoutError:
            proxy.limit_exceeded.set()

    async def route_request(route):
        item = route.request
        try:
            target = _origin(item.url)
        except BlockedTarget:
            await route.abort("blockedbyclient")
            return
        if item.resource_type in BLOCKED_RESOURCES or proxy.limit_exceeded.is_set():
            await route.abort("blockedbyclient")
        elif target == site and (credentials or signed_entry):
            await _credentialed_request(
                route, client, credentials, redaction, proxy, navigation, xhr_urls
            )
        else:
            referrer = (
                (await item.all_headers()).get("referer", "") if redaction.secrets else ""
            )
            if target != site and redaction.clean(referrer) != referrer:
                await route.abort("blockedbyclient")
            else:
                await route.continue_()

    async def close_websocket(websocket):
        await websocket.close()

    try:
        async with httpx.AsyncClient(
            proxy=proxy.url, trust_env=False, follow_redirects=False
        ) as client:
            page = await context.new_page()
            navigation = Navigation(page, request.wait_until)
            await context.route("**/*", route_request)
            await context.route_web_socket("**/*", close_websocket)
            context.on("request", request_started)
            if request.capture_xhr:
                context.on("response", saw_response)
            render = asyncio.create_task(
                _read_page(navigation, request, responses, redaction, proxy, xhr_urls)
            )
            limit = asyncio.create_task(proxy.limit_exceeded.wait())
            try:
                await asyncio.wait((render, limit), return_when=asyncio.FIRST_COMPLETED)
                if proxy.limit_exceeded.is_set():
                    raise _too_large()
                return await render
            finally:
                for task in (render, limit):
                    task.cancel()
                await asyncio.gather(render, limit, return_exceptions=True)
    finally:
        with suppress(PlaywrightError, TimeoutError):
            async with asyncio.timeout(1):
                await context.close()


async def render_in_browser(request: RenderRequest) -> RenderResponse:
    _origin(request.url)
    async with EgressProxy() as proxy, async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(
                args=[
                    f"--proxy-server={proxy.url}",
                    "--proxy-bypass-list=<-loopback>",
                    "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1",
                    "--disable-quic",
                    "--disable-http2",
                    "--webrtc-ip-handling-policy=disable_non_proxied_udp",
                    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                ],
                timeout=request.timeout_ms,
            )
            try:
                return await _render_page(browser, proxy, request)
            finally:
                with suppress(PlaywrightError, TimeoutError):
                    async with asyncio.timeout(1):
                        await browser.close()
        except PlaywrightTimeout:
            raise RenderFailure(504, "SANDBOX_TIMEOUT") from None
        except PlaywrightError:
            if proxy.limit_exceeded.is_set():
                raise _too_large() from None
            if proxy.blocked:
                raise _blocked() from None
            raise RenderFailure(502, "SANDBOX_RENDER_FAILED") from None


class Renderer:
    def __init__(self, concurrency: int):
        self.slots = asyncio.BoundedSemaphore(concurrency)

    async def render(self, request: RenderRequest) -> RenderResponse:
        try:
            async with asyncio.timeout(QUEUE_TIMEOUT):
                await self.slots.acquire()
        except TimeoutError:
            raise RenderFailure(503, "SANDBOX_BUSY") from None
        try:
            async with asyncio.timeout(request.timeout_ms / 1000):
                return await render_in_browser(request)
        except TimeoutError:
            raise RenderFailure(504, "SANDBOX_TIMEOUT") from None
        except BlockedTarget:
            raise _blocked() from None
        finally:
            self.slots.release()
