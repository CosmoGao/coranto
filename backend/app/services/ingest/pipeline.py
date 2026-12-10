import asyncio
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.config import Settings
from app.core.errors import AppError
from app.core.ssrf import SafeHttpClient
from app.models.accounts import User
from app.models.reader import ArticleEnrichment
from app.models.sources import Article, Source, Subscription
from app.schemas.scraper import SCRAPER_TIERS, SandboxExtractorSpec, ScraperSpec
from app.schemas.sources import SearchSourceConfig
from app.services.ai.language import DEFAULT_LANG, locale_key
from app.services.ingest.declarative import extract, invalid_spec
from app.services.ingest.extractor import (
    article_body,
    complete_feed_body,
    feed_body,
    plain_markdown,
)
from app.services.ingest.rss import FeedEntry, feed_format, feed_headers, parse_feed, read_entries
from app.services.ingest.sandbox_client import SandboxClient
from app.services.ingest.sandbox_extractor import extract_sandbox
from app.services.ingest.search import SearchProviderAdapter, host_matches
from app.services.ingest.urls import (
    SecretRedactor,
    content_url,
    credential_values,
    digest,
    normalized_url,
    public_target,
    sensitive_params,
)
from app.services.ingest.wechat import (
    WECHAT_BRIDGE,
    ManagedFeed,
    bridge_signatures,
    read_bridge_feed,
)
from app.services.system_settings_service import effective_auto_enrich, global_auto_enrich

RSS_BATCH_SIZE = 100
PARALLEL_ARTICLES = 6


@dataclass
class Capture:
    items_fetched: int = 0
    items_matched: int = 0
    items_parsed: int = 0
    articles: list[dict] = field(default_factory=list)
    etag: str | None = None
    last_modified: str | None = None
    not_modified: bool = False
    error: AppError | None = None


def _validator(response: httpx.Response, name: str, redact: SecretRedactor) -> str | None:
    value = response.headers.get(name)
    return (
        value
        if value and len(value) <= 512 and value.isascii() and redact(value) == value
        else None
    )


async def _article(
    entry: FeedEntry,
    url: str,
    client: SafeHttpClient,
    *,
    credentials: dict,
    feed_url: str | None,
    secrets: list[str],
    domains: list[str],
    shared: bool,
    wechat: bool,
) -> dict | None:
    def allowed(target: httpx.URL) -> bool:
        return host_matches(target, domains) and (
            not shared
            or not (bridge_signatures(str(target)) if wechat else sensitive_params(target))
        )

    # 同站的私有文章可复用 Feed 认证头。跨站链接及跳转不继承凭据。
    headers = None
    if feed_url and httpx.URL(url).copy_with(path="/", query=None) == httpx.URL(feed_url).copy_with(
        path="/", query=None
    ):
        headers = feed_headers(credentials)

    summary = await asyncio.to_thread(feed_body, entry.full_html or entry.summary_html, url)
    fallback = False
    if feed_url and complete_feed_body(summary):
        target = client.validate_url(url)
        if not allowed(target):
            raise AppError(400, "SSRF_BLOCKED", "正文链接超出允许访问的范围。")
        await client.validate_target(target)
        body = summary
    else:
        try:
            # 签名地址需保持原样。其余正文先按去除追踪参数的规范 URL 请求。
            target = url if sensitive_params(url) else normalized_url(url)
            response = await client.get(target, headers=headers, target_allowed=allowed)
            if response.status_code == 404 and target != url:
                response = await client.get(url, headers=headers, target_allowed=allowed)
            if response.status_code != 200:
                raise AppError(502, "ARTICLE_UNAVAILABLE", "无法读取文章正文。")
            final_url = str(response.request.url)
            secrets = [
                *secrets,
                *(bridge_signatures(final_url) if wechat else sensitive_params(final_url)),
            ]
            html_content = response.text if response.charset_encoding else response.content
            body = await asyncio.to_thread(article_body, html_content, final_url)
        except AppError as error:
            if error.code == "SSRF_BLOCKED" or not summary.text:
                raise
            body = summary
            fallback = True
        if not body.text and summary.text:
            body, fallback = summary, True
    if not body.text:
        return None

    redact = SecretRedactor([*secrets, *sensitive_params(entry.url)])
    markdown = redact(body.markdown)
    plain = redact(plain_markdown(markdown))
    if not plain:
        return None
    canonical = normalized_url(entry.url, omit_sensitive=True)
    if redact(canonical) != canonical or len(canonical) > 2048:
        return None
    original = (
        urlsplit(entry.url)._replace(query="", fragment="").geturl()
        if sensitive_params(entry.url)
        else entry.url
    )
    if redact(original) != original:
        original = canonical
    return {
        "original_url": original,
        "canonical_url": canonical,
        "canonical_url_hash": digest(canonical),
        "external_guid": redact(entry.guid)[:1024]
        if entry.guid and not sensitive_params(entry.guid)
        else None,
        "title": await asyncio.to_thread(_article_label, entry.title, url, redact),
        "author": redact(entry.author)[:255] if entry.author else None,
        "published_at": entry.published_at,
        "language": redact(entry.language)[:16] if entry.language else None,
        "content_markdown": markdown,
        "content_text": plain,
        "content_hash": digest(plain),
        "word_count": len(plain.split()),
        "raw_metadata": {"extraction_fallback": True} if fallback else {},
    }


def _article_label(title: str, url: str, redact: SecretRedactor) -> str:
    return redact(feed_body(redact(title), url).text)[:1024] or "无标题"


async def capture_source(
    source: Source,
    credentials: dict,
    existing_urls: set[str],
    client: SafeHttpClient,
    adapter: SearchProviderAdapter | None,
    provider_key: str | None,
    *,
    spec: ScraperSpec | None = None,
    settings: Settings | None = None,
    bridge: ManagedFeed | None = None,
) -> Capture:
    feed_url = None
    sites = []
    shared = source.visibility == "shared"
    secrets = credential_values(credentials)
    captured = Capture()
    wechat = source.source_type == WECHAT_BRIDGE
    is_feed = source.source_type == "rss" or wechat
    if source.source_type in SCRAPER_TIERS:
        if spec is None:
            raise invalid_spec()
        if isinstance(spec, SandboxExtractorSpec):
            if settings is None or source.source_type != "ai_sandbox":
                raise invalid_spec()
            batch = await extract_sandbox(
                spec,
                SandboxClient(settings),
                client,
                credentials,
                shared=shared,
                existing_urls=existing_urls,
            )
        else:
            if source.source_type != "ai_declarative":
                raise invalid_spec()
            batch = await extract(
                spec, client, credentials, shared=shared, existing_urls=existing_urls
            )
        return Capture(
            items_fetched=batch.items_matched,
            items_matched=batch.items_matched,
            items_parsed=batch.items_parsed,
            not_modified=batch.not_modified,
            error=AppError(502, "EXTRACTION_EMPTY", "页面未返回符合抓取规范的条目或正文。")
            if batch.items_matched and not batch.items_parsed
            else None,
            articles=[
                {
                    "original_url": link,
                    "canonical_url": link,
                    "canonical_url_hash": digest(link),
                    "title": entry.title,
                    "author": entry.author,
                    "published_at": entry.published_at,
                    "content_markdown": entry.body.markdown,
                    "content_text": entry.body.text,
                    "content_hash": digest(entry.body.text),
                    "word_count": len(entry.body.text.split()),
                }
                for entry, link in batch.entries
            ],
        )
    if is_feed:
        feed_url = str(bridge.url) if bridge else credentials.get("feed_url") or source.feed_url
        if not feed_url:
            raise AppError(422, "INVALID_FEED", "信息源缺少 Feed 地址。")
        headers = httpx.Headers(feed_headers(credentials))
        if source.etag:
            headers["If-None-Match"] = source.etag
        if source.last_modified:
            headers["If-Modified-Since"] = source.last_modified
        if bridge:
            secrets.extend(bridge.secrets)
            response = await bridge.fetch(headers)
        else:
            policy = None
            if shared:
                policy = _public_bridge_target if wechat else public_target
            response = await client.get(feed_url, headers=headers, target_allowed=policy)
        if response.status_code == 304:
            return Capture(not_modified=True)
        if response.status_code != 200:
            raise AppError(502, "FEED_UNAVAILABLE", "无法读取 Feed，请检查地址或凭据。")
        effective = str(response.request.url)
        secrets.extend(bridge_signatures(effective) if wechat else sensitive_params(effective))
        redact = SecretRedactor(secrets)
        captured.etag = _validator(response, "etag", redact)
        captured.last_modified = _validator(response, "last-modified", redact)
        if wechat:
            captured.items_matched, entries = await asyncio.to_thread(
                read_bridge_feed,
                response,
                effective,
                allow_json=bridge is None or bridge.allow_json,
            )
        else:
            parsed = await asyncio.to_thread(parse_feed, response)
            feed_format(parsed)
            captured.items_matched = len(parsed.entries)
            entries = read_entries(parsed, effective)
        limit = RSS_BATCH_SIZE
    else:
        assert adapter is not None
        config = SearchSourceConfig.model_validate(source.config_json)
        sites = config.site_domains
        limit = config.max_results_per_run
        if provider_key:
            secrets.append(provider_key)
        results = await adapter.search_batch(config)
        captured.items_matched = results.items_matched
        entries = [FeedEntry(item.url, item.title) for item in results.results]

    captured.items_fetched = len(entries)
    seen = set(existing_urls)
    candidates = []
    valid_fields = []
    remaining = False
    redact_url = SecretRedactor(secrets) if wechat else None
    for entry in entries:
        try:
            original = content_url(entry.url)
        except AppError:
            continue
        if redact_url is not None and redact_url(original) != original:
            # 上游 Feed 可能把自己的签名或访问凭据包含在条目链接中。
            continue
        canonical = normalized_url(original, omit_sensitive=True)
        if len(canonical) > 2048:
            continue
        key = digest(canonical)
        target = httpx.URL(original)
        if (
            entry.title.strip()
            and host_matches(target, sites)
            and (not shared or (_public_bridge_target if wechat else public_target)(target))
        ):
            valid_fields.append(key)
        if key not in seen:
            if len(candidates) == limit:
                remaining = True
            else:
                seen.add(key)
                candidates.append((entry, original))

    issues = []
    # 每批保留来源顺序，URL 与正文重复时稳定选择首条。
    for offset in range(0, len(candidates), PARALLEL_ARTICLES):
        results = await asyncio.gather(
            *(
                _article(
                    entry,
                    url,
                    client,
                    credentials={} if wechat else credentials,
                    feed_url=feed_url,
                    secrets=secrets,
                    domains=sites,
                    shared=shared,
                    wechat=wechat,
                )
                for entry, url in candidates[offset : offset + PARALLEL_ARTICLES]
            ),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, AppError):
                issues.append(result)
            elif isinstance(result, BaseException):
                raise result
            elif result:
                captured.articles.append(result)
    valid_urls = existing_urls.union(item["canonical_url_hash"] for item in captured.articles)
    captured.items_parsed = sum(key in valid_urls for key in valid_fields)
    if candidates and not captured.articles:
        captured.error = (
            issues[0]
            if issues
            else AppError(502, "ARTICLE_UNAVAILABLE", "上游未返回可提取的正文。")
        )
    if is_feed and (issues or remaining):
        # 下一轮重新检查尚未入库的条目，不因部分失败或批次上限提前发送条件请求。
        captured.etag = captured.last_modified = None
    return captured


def _public_bridge_target(target: httpx.URL) -> bool:
    return not bridge_signatures(str(target))


@dataclass
class SavedArticles:
    article_ids: list[UUID] = field(default_factory=list)
    pending_enrichments: list[tuple[UUID, str]] = field(default_factory=list)


async def save_articles(
    db: AsyncSession,
    source: Source,
    captured: Capture,
) -> SavedArticles:
    if not captured.articles:
        return SavedArticles()
    hashes = {article["content_hash"] for article in captured.articles}
    seen = set(
        await db.scalars(
            select(Article.content_hash).where(
                Article.source_id == source.id, Article.content_hash.in_(hashes)
            )
        )
    )
    new = []
    for data in captured.articles:
        if data["content_hash"] in seen:
            continue
        article = Article(
            id=uuid7(),
            **data,
            source_id=source.id,
            visibility=source.visibility,
            owner_user_id=source.owner_user_id,
        )
        db.add(article)
        seen.add(data["content_hash"])
        new.append(article.id)

    if not new:
        return SavedArticles()
    await db.flush()
    if not effective_auto_enrich(await global_auto_enrich(db, lock=True), source.auto_enrich_mode):
        return SavedArticles(new)
    subscribers = select(User.preferred_lang).join(Subscription, Subscription.user_id == User.id)
    subscribers = subscribers.where(
        User.is_active, Subscription.source_id == source.id, Subscription.deleted_at.is_(None)
    )
    if source.owner_user_id is not None:
        subscribers = subscribers.where(User.id == source.owner_user_id)
    languages = sorted({locale_key(lang) for lang in await db.scalars(subscribers)})

    pending = [(article_id, lang) for article_id in new for lang in (languages or [DEFAULT_LANG])]
    db.add_all(
        ArticleEnrichment(article_id=article_id, target_lang=lang) for article_id, lang in pending
    )
    return SavedArticles(new, pending)
