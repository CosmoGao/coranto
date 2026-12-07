import asyncio
import json
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import islice
from urllib.parse import urlsplit

import httpx
from lxml import etree, html

from app.core.errors import AppError
from app.core.logging import redact as redact_labeled_secrets
from app.core.ssrf import SafeHttpClient
from app.schemas.scraper import ProbeResult
from app.schemas.sources import Discovery, FeedCandidate
from app.services.ingest.extractor import DISCARD, html_input
from app.services.ingest.rss import _alternate_links, _feed_format, feed_headers, parse_feed
from app.services.ingest.urls import (
    SENSITIVE_QUERY,
    SecretRedactor,
    content_url,
    credential_values,
    normalized_url,
    origin,
    public_target,
    sensitive_params,
)

SKIP_TAGS = DISCARD | {"noscript"}
LOCATOR_ATTRIBUTES = {"id", "class", "href", "datetime", "role", "aria-label", "itemprop"}
SPA_MOUNTS = {"root", "app", "__next"}


@dataclass(frozen=True)
class Probe:
    result: ProbeResult
    display_url: str | None
    credentials: dict


def response_markup(response: httpx.Response) -> bytes | str:
    return response.text if response.charset_encoding else response.content


def cleaned_text(value: str, redact: SecretRedactor) -> str:
    return redact_labeled_secrets(redact(value)).encode("utf-8", errors="replace").decode("utf-8")


def display_url(url: str, redact: SecretRedactor, *, canonical: bool = False) -> str | None:
    if canonical:
        url = normalized_url(url, omit_sensitive=True)
    elif sensitive_params(url):
        url = urlsplit(url)._replace(query="", fragment="").geturl()
    if redact(url) != url:
        return None
    return url


def _limit_utf8(value: str, size: int) -> str:
    return value.encode("utf-8", errors="replace")[:size].decode("utf-8", errors="ignore")


def _json_outline(value, redact: SecretRedactor, budget: Iterator[int], depth=0):
    if depth == 6 or next(budget, None) is None:
        return type(value).__name__
    if isinstance(value, dict):
        return {
            cleaned_text(key, redact)[:120]: _json_outline(item, redact, budget, depth + 1)
            for key, item in islice(value.items(), 8)
            if not SENSITIVE_QUERY.search(key)
        }
    if isinstance(value, list):
        return {
            "length": len(value),
            "examples": [_json_outline(item, redact, budget, depth + 1) for item in value[:2]],
        }
    if isinstance(value, str):
        return {"type": "string", "example": cleaned_text(value[:4096], redact)[:240]}
    return {"type": type(value).__name__}


def _safe_attr(name: str, value: str, redact: SecretRedactor) -> str | None:
    if SENSITIVE_QUERY.search(name):
        return None
    if name == "href":
        try:
            if sensitive_params(value):
                value = urlsplit(value)._replace(query="", fragment="").geturl()
        except ValueError:
            return None
    return cleaned_text(value, redact)[:180]


def _html_outline(document: html.HtmlElement, redact: SecretRedactor) -> str:
    parts = []

    def walk(node: html.HtmlElement, depth: int) -> None:
        if not isinstance(node.tag, str) or node.tag in SKIP_TAGS:
            return
        if depth == 12 or len(parts) >= 160:
            return
        attrs = {}
        for name, value in islice(node.attrib.items(), 20):
            if name in LOCATOR_ATTRIBUTES or name.startswith("data-"):
                if (sample := _safe_attr(name, value, redact)) is not None:
                    attrs[cleaned_text(name, redact)] = sample
        label = cleaned_text(" ".join((node.text or "")[:4096].split()), redact)[:100]
        parts.append(
            {
                "depth": depth,
                "tag": cleaned_text(node.tag, redact),
                "attributes": attrs,
                "text": label,
            }
        )
        counts: dict[str, int] = {}
        for child in node:
            if len(parts) >= 160:
                break
            if isinstance(child.tag, str) and child.tag not in SKIP_TAGS:
                counts[child.tag] = counts.get(child.tag, 0) + 1
                if counts[child.tag] <= 5:
                    walk(child, depth + 1)

    walk(document, 0)
    return _limit_utf8(json.dumps(parts, ensure_ascii=False), 16 * 1024)


def _page_structure(response: httpx.Response, redact: SecretRedactor):
    markup = response_markup(response)
    parsed = parse_feed(response)
    if kind := _feed_format(parsed):
        title = cleaned_text(str(parsed.feed.get("title") or "订阅源"), redact)[:255]
        return "rss_available", title, kind, []
    try:
        data = response.json()
    except (ValueError, RecursionError):
        data = None
    if isinstance(data, dict | list):
        outline = json.dumps(_json_outline(data, redact, iter(range(128))), ensure_ascii=False)
        return "json_api", _limit_utf8(outline, 12 * 1024), None, []
    if "json" in response.headers.get("content-type", "").lower():
        return "json_api", "响应声明为 JSON，但没有可读取的对象或数组。", None, []

    try:
        document = html.fromstring(html_input(markup))
    except (etree.LxmlError, ValueError):
        return "html_dom", "", None, []
    has_scripts = next(document.iter("script"), None) is not None
    for node in list(document.iter()):
        if not isinstance(node.tag, str) or node.tag in SKIP_TAGS:
            if node.getparent() is not None:
                node.drop_tree() if isinstance(node.tag, str) else node.getparent().remove(node)
    spa = has_scripts and any(
        len(" ".join(node.text_content().split())) < 120
        and len(list(islice(node.iter("a"), 3))) < 3
        for node in document.iter()
        if node.get("id") in SPA_MOUNTS
    )
    kind = "js_render_likely" if spa else "html_dom"
    return kind, _html_outline(document, redact), None, _alternate_links(markup)


async def _discover(
    client: SafeHttpClient, alternate_links, base: str, redact: SecretRedactor
) -> Discovery:
    candidates: list[FeedCandidate] = []
    seen: set[str] = set()
    hidden = 0
    for href, title, kind in alternate_links:
        try:
            address = content_url(href, base)
            if address in seen:
                continue
            seen.add(address)
            await client.validate_target(client.validate_url(address))
        except AppError:
            continue
        if sensitive_params(address) or redact(address) != address:
            hidden += 1
        else:
            candidates.append(
                FeedCandidate(
                    title=cleaned_text(title or address, redact)[:255],
                    format=kind,
                    feed_url=address,
                )
            )
    return Discovery(candidates=candidates, hidden_candidates=hidden)


async def probe_page(
    url: str,
    credentials: dict,
    client: SafeHttpClient,
    *,
    same_entry_origin: bool = False,
    shared: bool = False,
) -> Probe:
    url = content_url(url)
    secrets = set(sensitive_params(url))
    start_origin = origin(url)
    signed_input = bool(secrets)

    def allow(target: httpx.URL) -> bool:
        secrets.update(sensitive_params(target))
        return (not shared or public_target(target)) and (
            not (credentials or signed_input or same_entry_origin) or origin(target) == start_origin
        )

    try:
        async with asyncio.timeout(client.total_timeout):
            response = await client.get(
                url, headers=feed_headers(credentials), target_allowed=allow
            )
            if response.status_code != 200:
                raise AppError(502, "PROVIDER_UNAVAILABLE", "无法读取目标页面，请检查地址或凭据。")
            effective = content_url(str(response.request.url))
            secrets.update(sensitive_params(effective))
            redact = SecretRedactor([*credential_values(credentials), *secrets])
            kind, structure, feed_kind, alternates = await asyncio.to_thread(
                _page_structure, response, redact
            )
            discovery = await _discover(client, alternates, effective, redact)
    except TimeoutError:
        raise AppError(502, "PROVIDER_UNAVAILABLE", "页面嗅探超时，请稍后重试。") from None

    # 保留需由原始签名地址完成的跳转。完整地址和跳转参数仅进入加密字段。
    entry = url if signed_input else effective
    private_target = bool(secrets) or redact(entry) != entry
    access = dict(credentials)
    if private_target:
        access.update(entry_url=entry, redirect_secrets=sorted(secrets))
    if feed_kind:
        discovery.candidates.append(
            FeedCandidate(title=structure, format=feed_kind, feed_url=None if access else effective)
        )
    if discovery.candidates or discovery.hidden_candidates:
        kind = "rss_available"
    return Probe(
        ProbeResult(
            detected_kind=kind,
            status_code=response.status_code,
            discovery=discovery,
            structure=structure,
        ),
        None if private_target else entry,
        access,
    )
