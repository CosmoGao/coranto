import asyncio
import json
from time import perf_counter

import httpx

from app.core.errors import AppError
from app.core.ssrf import SafeHttpClient
from app.schemas.scraper import (
    PreviewResult,
    ProbeResult,
    SandboxExtractorSpec,
    SandboxRenderConfig,
    ScraperSpec,
)
from app.services.ingest import declarative
from app.services.ingest.prober import (
    Probe,
    _json_outline,
    _limit_utf8,
    _page_structure,
    display_url,
)
from app.services.ingest.sandbox_client import RenderedPage, SandboxClient, sandbox_error
from app.services.ingest.urls import (
    SecretRedactor,
    content_url,
    credential_values,
    origin,
    sensitive_params,
)

PREVIEW_TIMEOUT = 25


def _page_url(page: RenderedPage, *, shared: bool) -> str:
    url = content_url(page.final_url)
    if shared and (page.sensitive_url or sensitive_params(url)):
        raise AppError(400, "SSRF_BLOCKED", "公共信息源不能使用带凭据的跳转地址。")
    return url


def _response(page: RenderedPage, url: str, *, body: str | None = None) -> httpx.Response:
    return httpx.Response(
        page.status_code,
        content=page.html if body is None else body,
        headers={
            "content-type": "text/html; charset=utf-8" if body is None else "application/json"
        },
        request=httpx.Request("GET", url),
    )


def _outline(page: RenderedPage, url: str, redact: SecretRedactor) -> tuple[str, str | None]:
    _, structure, _, _ = _page_structure(_response(page, url), redact)
    captures = []
    budget = iter(range(128))
    for capture in page.xhr:
        try:
            target = display_url(content_url(capture.url), redact)
            data = json.loads(capture.body)
        except (AppError, ValueError, RecursionError):
            continue
        if target is not None and isinstance(data, (dict, list)):
            captures.append({"url": target, "structure": _json_outline(data, redact, budget)})
    xhr_structure = _limit_utf8(json.dumps(captures, ensure_ascii=False), 12 * 1024)
    return structure, xhr_structure if captures else None


async def probe_sandbox(
    sandbox: SandboxClient,
    url: str,
    credentials: dict,
    *,
    shared: bool = False,
    same_entry_origin: bool = False,
) -> Probe:
    entry = content_url(url)
    secrets = sensitive_params(entry)
    page = await sandbox.render(
        entry, SandboxRenderConfig(extra_wait_ms=800), credentials, capture_xhr=True
    )
    effective = _page_url(page, shared=shared)
    if (credentials or secrets or same_entry_origin) and origin(effective) != origin(entry):
        raise AppError(400, "SSRF_BLOCKED", "渲染页面跳转超出允许的来源。")
    if page.status_code != 200:
        raise sandbox_error("SANDBOX_RENDER_FAILED")

    access = dict(credentials)
    redact = SecretRedactor([*credential_values(credentials), *secrets])
    private_target = (
        bool(secrets) or page.sensitive_url or display_url(effective, redact) != effective
    )
    if private_target:
        access["entry_url"] = entry
        access["redirect_secrets"] = sorted(set([*access.get("redirect_secrets", []), *secrets]))
    structure, xhr_structure = await asyncio.to_thread(_outline, page, effective, redact)
    return Probe(
        ProbeResult(
            detected_kind="html_dom",
            status_code=page.status_code,
            structure=structure,
            xhr_structure=xhr_structure,
        ),
        None if private_target else effective,
        access,
    )


async def extract_sandbox(
    spec: SandboxExtractorSpec,
    sandbox: SandboxClient,
    client: SafeHttpClient,
    credentials: dict,
    *,
    shared: bool,
    preview: bool = False,
    existing_urls: set[str] | None = None,
    same_entry_origin: bool = False,
) -> declarative.Extraction:
    access_origin = origin(content_url(credentials.get("entry_url") or spec.entry_url))

    async def load_list(url: str) -> httpx.Response:
        page = await sandbox.render(
            url,
            spec.render,
            credentials,
            accept_language=spec.http.accept_language,
            capture_xhr=not spec.is_html,
        )
        final = _page_url(page, shared=shared)
        if page.status_code != 200:
            raise sandbox_error("SANDBOX_RENDER_FAILED")
        if spec.is_html:
            return _response(page, final)
        if not page.xhr:
            raise AppError(502, "EXTRACTION_EMPTY", "渲染期间没有捕获到符合规则的 JSON 请求。")
        return _response(page, final, body=page.xhr[0].body)

    async def load_detail(url: str) -> httpx.Response:
        page = await sandbox.render(
            url,
            SandboxRenderConfig(
                wait_until=spec.render.wait_until, timeout_ms=spec.render.timeout_ms
            ),
            credentials if origin(url) == access_origin else {},
            accept_language=spec.http.accept_language,
        )
        return _response(page, _page_url(page, shared=shared))

    return await declarative.extract(
        spec,
        client,
        credentials,
        shared=shared,
        preview=preview,
        existing_urls=existing_urls,
        same_entry_origin=same_entry_origin,
        load_list=load_list,
        load_detail=load_detail if spec.render.detail_render else None,
    )


async def run_preview(
    spec: ScraperSpec,
    client: SafeHttpClient,
    credentials: dict,
    *,
    sandbox: SandboxClient,
    shared: bool,
    same_entry_origin: bool = False,
) -> PreviewResult:
    if not isinstance(spec, SandboxExtractorSpec):
        return await declarative.run_preview(
            spec,
            client,
            credentials,
            shared=shared,
            same_entry_origin=same_entry_origin,
        )
    started = perf_counter()
    try:
        async with asyncio.timeout(PREVIEW_TIMEOUT):
            result = await extract_sandbox(
                spec,
                sandbox,
                client,
                credentials,
                shared=shared,
                preview=True,
                same_entry_origin=same_entry_origin,
            )
    except TimeoutError:
        raise sandbox_error("SANDBOX_TIMEOUT") from None
    return result.preview(round((perf_counter() - started) * 1000))
