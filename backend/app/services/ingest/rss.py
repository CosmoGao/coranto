import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from xml.etree import ElementTree as ET

import feedparser
import httpx
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from lxml import etree, html

from app.core.errors import AppError
from app.core.ssrf import SafeHttpClient
from app.schemas.sources import Discovery, FeedCandidate
from app.services.ingest.extractor import feed_body, html_input
from app.services.ingest.urls import (
    SecretRedactor,
    content_url,
    credential_values,
    sensitive_params,
)

FEED_TYPES = {"application/rss+xml": "rss", "application/atom+xml": "atom"}
MAX_OPML_BYTES = 512 * 1024
MAX_OPML_FEEDS = 250


@dataclass(frozen=True)
class FeedEntry:
    url: str
    title: str
    summary_html: str = ""
    full_html: str = ""
    guid: str | None = None
    author: str | None = None
    published_at: datetime | None = None
    language: str | None = None


def parse_feed(response: httpx.Response):
    # feedparser 仅处理已下载的字节。禁用它的 URI 重写，统一用采集网关处理链接。
    return feedparser.parse(response.content, resolve_relative_uris=False)


def _feed_format(parsed):
    version = parsed.version or ""
    if version.startswith("rss"):
        return "rss"
    if version.startswith("atom"):
        return "atom"
    return None


def read_entries(parsed, base: str) -> list[FeedEntry]:
    result = []
    for item in parsed.entries:
        url = item.get("link")
        if not isinstance(url, str):
            continue
        try:
            url = content_url(url, base)
        except AppError:
            continue
        date = item.get("published_parsed") or item.get("updated_parsed")
        title = item.get("title")
        result.append(
            FeedEntry(
                url=url,
                title=title if isinstance(title, str) else "",
                summary_html=item.get("summary") or "",
                full_html=next(
                    (content.value for content in item.get("content", []) if content.value), ""
                ),
                guid=item.get("id"),
                author=item.get("author"),
                published_at=datetime(*date[:6], tzinfo=UTC) if date else None,
                language=item.get("language") or parsed.feed.get("language"),
            )
        )
    return result


def feed_headers(credentials: dict) -> dict[str, str]:
    headers = dict(credentials.get("headers", {}))
    cookies = credentials.get("cookies", {})
    if cookies:
        cookie_header = next((key for key in headers if key.lower() == "cookie"), "Cookie")
        pieces = [f"{name}={value}" for name, value in cookies.items()]
        if original := headers.get(cookie_header):
            pieces.insert(0, original)
        headers[cookie_header] = "; ".join(pieces)
    return headers


def _alternate_links(raw: bytes | str):
    try:
        document = html.fromstring(html_input(raw))
    except (etree.LxmlError, ValueError):
        return []
    return [
        (link.get("href"), link.get("title"), FEED_TYPES[kind])
        for link in document.iter("link")
        if "alternate" in link.get("rel", "").lower().split()
        and (kind := link.get("type", "").lower().split(";", 1)[0].strip()) in FEED_TYPES
        and link.get("href")
    ][:10]


async def discover(url: str, credentials: dict, client: SafeHttpClient) -> Discovery:
    response = await client.get(url, headers=feed_headers(credentials))
    if response.status_code != 200:
        raise AppError(502, "PROVIDER_UNAVAILABLE", "无法读取站点或 Feed。")
    final_url = str(response.request.url)
    secrets = credential_values(credentials) + sensitive_params(url) + sensitive_params(final_url)
    redact = SecretRedactor(secrets)
    parsed = await asyncio.to_thread(parse_feed, response)
    if kind := _feed_format(parsed):
        title = parsed.feed.get("title") or "订阅源"
        safe_title = redact(feed_body(redact(title), final_url).text)[:255] or "订阅源"
        hidden = bool(
            sensitive_params(url) or sensitive_params(final_url) or redact(final_url) != final_url
        )
        return Discovery(
            candidates=[
                FeedCandidate(
                    title=safe_title,
                    format=kind,
                    feed_url=None if hidden else final_url,
                    use_input_url=hidden,
                )
            ]
        )
    candidates, seen, hidden = [], set(), 0
    markup = response.text if response.charset_encoding else response.content
    for href, label, kind in await asyncio.to_thread(_alternate_links, markup):
        try:
            address = content_url(href, final_url)
        except AppError:
            raise AppError(
                400, "SSRF_BLOCKED", "自动发现的 Feed 地址不在允许访问的范围内。"
            ) from None
        if address in seen:
            continue
        seen.add(address)
        # 只返回通过 DNS/IP 检查的候选，实际读取时再次验证并钉扎 IP。
        async with asyncio.timeout(client.total_timeout):
            await client.validate_target(client.validate_url(address))
        if sensitive_params(address) or redact(address) != address:
            hidden += 1
        else:
            candidates.append(
                FeedCandidate(title=redact(label or href)[:255], format=kind, feed_url=address)
            )
    return Discovery(candidates=candidates, hidden_candidates=hidden)


def feed_format(parsed):
    if kind := _feed_format(parsed):
        return kind
    raise AppError(502, "INVALID_FEED", "上游响应不是可识别的 RSS 或 Atom Feed。")


@dataclass(frozen=True)
class OpmlFeed:
    title: str
    feed_url: str
    site_url: str | None
    group: str | None
    private: bool = False


def parse_opml(raw: bytes) -> list[OpmlFeed]:
    if len(raw) > MAX_OPML_BYTES:
        raise AppError(413, "OPML_TOO_LARGE", "OPML 文件最多可上传 512 KiB。")
    try:
        root = ElementTree.fromstring(raw, forbid_dtd=True)
    except (ET.ParseError, DefusedXmlException):
        raise AppError(422, "INVALID_OPML", "无法读取 OPML 文件，请检查文件格式。") from None
    body = root.find("body")
    if root.tag != "opml" or root.get("version") not in {"1.0", "1.1", "2.0"} or body is None:
        raise AppError(422, "INVALID_OPML", "请上传包含订阅列表的 OPML 文件。")
    entries = []
    stack = [(iter(body.findall("outline")), None)]
    while stack:
        children, group = stack[-1]
        outline = next(children, None)
        if outline is None:
            stack.pop()
            continue
        title = outline.get("text") or outline.get("title")
        if feed_url := outline.get("xmlUrl"):
            entries.append(
                OpmlFeed(
                    (title or "RSS / Atom 订阅")[:255],
                    feed_url,
                    outline.get("htmlUrl"),
                    group,
                    outline.get("corantoVisibility") == "private",
                )
            )
            if len(entries) > MAX_OPML_FEEDS:
                raise AppError(422, "OPML_TOO_MANY_FEEDS", "每个文件最多导入 250 条订阅。")
        else:
            stack.append(
                (iter(outline.findall("outline")), (title or group or "").strip()[:128] or None)
            )
    return entries


def build_opml(entries: list[OpmlFeed]) -> bytes:
    root = ET.Element("opml", version="2.0")
    ET.SubElement(ET.SubElement(root, "head"), "title").text = "邸报 Coranto"
    body = ET.SubElement(root, "body")
    groups: dict[str, ET.Element] = {}
    for entry in entries:
        parent = body
        if entry.group:
            if entry.group not in groups:
                groups[entry.group] = ET.SubElement(body, "outline", text=entry.group)
            parent = groups[entry.group]
        attrs = {"text": entry.title, "type": "rss", "xmlUrl": entry.feed_url}
        if entry.site_url:
            attrs["htmlUrl"] = entry.site_url
        if entry.private:
            attrs["corantoVisibility"] = "private"
        ET.SubElement(parent, "outline", attrs)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
