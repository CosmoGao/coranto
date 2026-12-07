import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from html import escape

import httpx
from lxml import etree, html

from app.core.errors import AppError
from app.core.ssrf import SafeHttpClient
from app.schemas.sources import WechatProviderConfig
from app.services.ingest.extractor import Body, article_body, feed_body, html_input
from app.services.ingest.rss import FeedEntry, feed_format, parse_feed, read_entries
from app.services.ingest.urls import content_url, origin, sensitive_params

WECHAT_BRIDGE = "wechat_bridge"
SINGLE_IMPORT = "single_import"
BRIDGE_TYPES = ("wewe_rss", "rsshub")
CHINA_TIME = timezone(timedelta(hours=8))
PUBLISH_TIMESTAMP = re.compile(
    r"""(?:\bvar\s+(?:ct|publish_time)|\bwindow\.ct)\s*=\s*['"]?(\d{10})\b"""
)
DELETED = ("内容已被发布者删除", "此内容因违规无法查看", "该内容已被删除", "该内容已删除")
RESTRICTED = ("环境异常", "请在微信客户端打开", "完成安全验证", "访问过于频繁")
VERIFY_XPATH = '//*[@id="js_verify" or @id="captcha" or @id="verify-code"]'


def bridge_signatures(url: str) -> list[str]:
    # RSSHub 的 code 与 key 都可作为访问凭据。
    return sensitive_params(url, include_code=True)


def managed_path(config: WechatProviderConfig, provider_type: str) -> str:
    if provider_type == "wewe_rss" and config.feed_identifier and config.route_path is None:
        return f"feeds/{config.feed_identifier}.{config.feed_format or 'atom'}"
    if (
        provider_type == "rsshub"
        and config.route_path
        and config.feed_identifier is None
        and config.feed_format is None
    ):
        return config.route_path
    raise AppError(422, "VALIDATION_ERROR", "请填写与所选桥接服务匹配的 Feed ID 或 RSSHub 路由。")


@dataclass(frozen=True)
class ManagedFeed:
    client: SafeHttpClient
    url: httpx.URL
    auth_headers: dict[str, str]
    secrets: tuple[str, ...]
    allow_json: bool

    async def fetch(self, headers: httpx.Headers) -> httpx.Response:
        headers = headers.copy()
        headers.update(self.auth_headers)
        return await self.client.get(
            str(self.url),
            headers=headers,
            target_allowed=lambda url: origin(url) == origin(self.url),
        )


def _string(item: dict, key: str) -> str:
    value = item.get(key)
    return value if isinstance(value, str) else ""


def _datetime(value: str, default_zone=UTC) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=default_zone)


def _author(item: dict) -> str | None:
    authors = item.get("authors")
    if isinstance(authors, list):
        names = [_string(author, "name") for author in authors if isinstance(author, dict)]
        if names := [name for name in names if name]:
            return "、".join(names)
    author = item.get("author")
    return _string(author, "name") if isinstance(author, dict) else _string(item, "author") or None


def _json_entries(response: httpx.Response, base: str) -> tuple[int, list[FeedEntry]]:
    try:
        feed = response.json()
    except (ValueError, RecursionError):
        feed = None
    if (
        not isinstance(feed, dict)
        or _string(feed, "version").removesuffix("/")
        not in {"https://jsonfeed.org/version/1", "https://jsonfeed.org/version/1.1"}
        or not isinstance(items := feed.get("items"), list)
    ):
        raise AppError(502, "INVALID_FEED", "上游响应不是可识别的 JSON Feed。")
    entries = []
    default_author = _author(feed)
    default_language = _string(feed, "language") or None
    for item in items:
        if not isinstance(item, dict) or not (link := _string(item, "url")):
            continue
        try:
            url = content_url(link, base)
        except AppError:
            continue
        entries.append(
            FeedEntry(
                url=url,
                title=escape(_string(item, "title")),
                summary_html=escape(_string(item, "summary")),
                full_html=_string(item, "content_html") or escape(_string(item, "content_text")),
                guid=_string(item, "id") or None,
                author=_author(item) or default_author,
                published_at=_datetime(_string(item, "date_published")),
                language=_string(item, "language") or default_language,
            )
        )
    return len(items), entries


def read_bridge_feed(
    response: httpx.Response, base: str, *, allow_json: bool
) -> tuple[int, list[FeedEntry]]:
    if allow_json and (
        "json" in response.headers.get("content-type", "").lower()
        or response.content.lstrip().startswith(b"{")
    ):
        return _json_entries(response, base)
    feed = parse_feed(response)
    feed_format(feed)
    return len(feed.entries), read_entries(feed, base)


@dataclass(frozen=True)
class WechatArticle:
    title: str
    author: str | None
    published_at: datetime | None
    body: Body


def extract_wechat_article(raw: bytes | str, final_url: str) -> WechatArticle:
    try:
        document = html.document_fromstring(html_input(raw))
    except (etree.LxmlError, ValueError):
        raise AppError(502, "ARTICLE_UNAVAILABLE", "微信页面未返回可读取的正文。") from None
    body_nodes = document.xpath('//*[@id="js_content"]')
    has_body = bool(body_nodes and body_nodes[0].text_content().strip())
    page_title = document.xpath("normalize-space(string(//title))")
    status_text = page_title if has_body else document.text_content()
    if any(marker in status_text for marker in DELETED):
        raise AppError(404, "ARTICLE_DELETED", "这篇公众号文章已删除或无法查看。")
    if any(marker in status_text for marker in RESTRICTED) or (
        not has_body and document.xpath(VERIFY_XPATH)
    ):
        raise AppError(403, "WECHAT_ACCESS_RESTRICTED", "微信要求进行访问验证，文章暂时无法导入。")

    title = document.xpath('normalize-space(string(//*[@id="activity-name"]))')
    if not title:
        title = document.xpath('normalize-space(string(//meta[@property="og:title"]/@content))')
    author = document.xpath('normalize-space(string(//*[@id="js_name"]))') or None
    date_text = document.xpath('normalize-space(string(//*[@id="publish_time"]))')
    published_at = _datetime(date_text, CHINA_TIME)
    if not published_at:
        for script in document.xpath("//script/text()"):
            if match := PUBLISH_TIMESTAMP.search(script):
                published_at = datetime.fromtimestamp(int(match[1]), UTC)
                break
    if has_body:
        markup = html.tostring(body_nodes[0], encoding="unicode", with_tail=False)
        body = feed_body(markup, final_url)
    else:
        body = article_body(raw, final_url)
    if not title or not body.text:
        raise AppError(502, "ARTICLE_UNAVAILABLE", "微信页面未返回可读取的标题和正文。")
    return WechatArticle(title, author, published_at, body)
