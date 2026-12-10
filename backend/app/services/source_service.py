import asyncio
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.config import Settings
from app.core.crypto import CredentialCipher, CredentialDecryptionError, credential_aad
from app.core.errors import AppError
from app.core.security import Identity
from app.core.ssrf import SafeHttpClient
from app.models.accounts import User
from app.models.sources import (
    ACTIVE_DRIFT_STATUSES,
    Article,
    JobRun,
    Source,
    SourceDriftAlert,
    Subscription,
    SubscriptionGroup,
    UserArticleState,
)
from app.schemas.scraper import SCRAPER_TIERS
from app.schemas.sources import (
    DriftAlertSummary,
    Health,
    SourceCreate,
    SourcePatch,
    SourceType,
    SourceView,
    SubscriptionView,
    WechatConfig,
    WechatProviderConfig,
)
from app.services.ingest.urls import (
    SecretRedactor,
    content_url,
    credential_values,
    digest,
    normalized_url,
    sensitive_params,
)
from app.services.ingest.wechat import SINGLE_IMPORT, WECHAT_BRIDGE, bridge_signatures, managed_path
from app.services.search_provider_service import PROVIDER_LOCK, enabled_provider
from app.services.system_settings_service import effective_auto_enrich
from app.services.wechat_bridge_service import BRIDGE_LOCK, enabled_bridge

SHARED_INDEX = text("visibility = 'shared' AND deleted_at IS NULL")
PRIVATE_INDEX = text("visibility = 'private' AND deleted_at IS NULL")
LIVE_SUB = Subscription.deleted_at.is_(None)
SOURCE_TYPES = ("rss", "search", *SCRAPER_TIERS, WECHAT_BRIDGE)
FETCH_JOB_TYPES = tuple(f"fetch_{kind}" for kind in SOURCE_TYPES)


def public_pack_source():
    return and_(
        Source.visibility == "shared",
        Source.owner_user_id.is_(None),
        Source.encrypted_credentials.is_(None),
        Source.deleted_at.is_(None),
        Source.source_type.in_(SOURCE_TYPES),
        Source.config_json["mode"].astext.is_distinct_from(SINGLE_IMPORT),
    )


def _aad(source_id: UUID) -> bytes:
    return credential_aad("sources", source_id, "encrypted_credentials")


def source_credentials(source: Source, settings: Settings) -> dict:
    if not source.encrypted_credentials:
        return {}
    try:
        decoded = CredentialCipher.from_settings(settings).decrypt(
            source.encrypted_credentials, aad=_aad(source.id)
        )
        return json.loads(decoded)
    except (CredentialDecryptionError, ValueError):
        raise AppError(502, "CREDENTIAL_UNAVAILABLE", "无法读取信息源凭据，请重新配置。") from None


def _seal(settings: Settings, source_id: UUID, credentials: dict) -> str | None:
    return (
        CredentialCipher.from_settings(settings).encrypt(
            json.dumps(credentials, ensure_ascii=False).encode(), aad=_aad(source_id)
        )
        if credentials
        else None
    )


def _source_parameters(
    user_id: UUID,
    kind: str,
    visibility: str,
    title: str,
    config: dict,
    urls: dict[str, str | None],
    credentials: dict,
) -> tuple[dict, dict]:
    stored_credentials = dict(credentials)
    display_urls = {}
    for key, raw in urls.items():
        url = content_url(raw) if raw is not None else None
        display_urls[key] = url
        if url and (bridge_signatures(url) if kind == WECHAT_BRIDGE else sensitive_params(url)):
            stored_credentials[key] = url
            display_urls[key] = None
    if kind == WECHAT_BRIDGE and config.get("mode") == "provider":
        if any(urls.values()) or credentials:
            raise AppError(422, "VALIDATION_ERROR", "托管桥接源使用管理员配置的地址和凭据。")
        target = config.get("route_path") or f"{config['feed_identifier']}.{config['feed_format']}"
        locator = f"wechat:provider:{config['bridge_provider_id']}:{target}"
    elif kind in ("rss", WECHAT_BRIDGE):
        feed_url = stored_credentials.get("feed_url") or display_urls.get("feed_url")
        if not feed_url or (kind == "rss" and config):
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "请填写 Feed 地址。",
                details={"fields": {"feed_url": "请填写有效的 Feed 地址。"}},
            )
        # 专用签名 URL 的参数顺序和追踪字段也可能参与签名。
        locator = feed_url if "feed_url" in stored_credentials else normalized_url(feed_url)
    else:
        if not config or urls["feed_url"] is not None or credentials:
            raise AppError(
                422, "VALIDATION_ERROR", "请填写搜索关键词，搜索服务凭据在系统管理中配置。"
            )
        locator = "query:" + digest(json.dumps(config, sort_keys=True, ensure_ascii=False))
    private = visibility == "private" or bool(stored_credentials)
    if private:
        locator = "sha256:" + digest(locator)
    if len(locator) > 2048:
        raise AppError(422, "VALIDATION_ERROR", "规范化后的 Feed 地址过长。")
    redact = SecretRedactor(credential_values(stored_credentials))
    if any(value and redact(value) != value for value in display_urls.values()):
        raise AppError(422, "VALIDATION_ERROR", "请将认证信息放在凭据字段或 Feed 签名查询中。")
    return (
        {
            **display_urls,
            "title": redact(title)[:255],
            "config_json": config,
            "visibility": "private" if private else "shared",
            "owner_user_id": user_id if private else None,
            "canonical_locator": locator,
        },
        stored_credentials,
    )


async def _prepare_wechat_config(db: AsyncSession, config: WechatConfig | None) -> dict:
    if config is None:
        raise AppError(422, "VALIDATION_ERROR", "请选择公众号桥接接入方式。")
    if isinstance(config, WechatProviderConfig):
        provider = await enabled_bridge(db, config.bridge_provider_id)
        if provider.provider_type == "wewe_rss" and config.feed_format is None:
            config = config.model_copy(
                update={"feed_format": provider.config_json.get("feed_format", "atom")}
            )
        managed_path(config, provider.provider_type)
    return config.model_dump(mode="json", exclude_none=True)


async def _validate_direct_bridge(url: str) -> None:
    client = SafeHttpClient()
    target = client.validate_url(url)
    if target.scheme != "https":
        raise AppError(400, "SSRF_BLOCKED", "直填公众号桥接地址须使用公网 HTTPS。")
    try:
        async with asyncio.timeout(client.total_timeout):
            await client.validate_target(target)
    except TimeoutError:
        raise AppError(502, "PROVIDER_UNAVAILABLE", "验证桥接地址时解析超时。") from None


def live_subscription(source_id, user_id: UUID | None = None):
    query = select(Subscription.id).where(Subscription.source_id == source_id, LIVE_SUB)
    if user_id is not None:
        query = query.where(Subscription.user_id == user_id)
    return query.exists()


def source_scope(user_id: UUID):
    return or_(
        Source.visibility == "shared",
        and_(Source.visibility == "private", Source.owner_user_id == user_id),
    )


def article_scope(user_id: UUID):
    return and_(
        live_subscription(Article.source_id, user_id).correlate(Article, User),
        or_(
            Article.visibility == "shared",
            and_(Article.visibility == "private", Article.owner_user_id == user_id),
        ),
    )


def source_rows(user_id: UUID):
    return (
        select(Source, Subscription)
        .join(Subscription, Subscription.source_id == Source.id)
        .where(
            Subscription.user_id == user_id,
            LIVE_SUB,
            Source.deleted_at.is_(None),
            Source.source_type.in_(SOURCE_TYPES),
            source_scope(user_id),
        )
    )


def filtered_source_rows(
    user_id: UUID, q: str, source_type: SourceType | None, health_status: Health | None
):
    query = source_rows(user_id)
    if term := q.strip():
        query = query.where(
            or_(
                func.coalesce(Subscription.custom_title, Source.title).icontains(
                    term, autoescape=True
                ),
                Source.feed_url.icontains(term, autoescape=True),
                (Source.source_type.in_(SCRAPER_TIERS))
                & Source.site_url.icontains(term, autoescape=True),
            )
        )
    if source_type is not None:
        query = query.where(Source.source_type == source_type)
    if health_status is not None:
        query = query.where(Source.health_status == health_status)
    return query


async def require_source(
    db: AsyncSession,
    user_id: UUID,
    source_id: UUID,
    *,
    lock: bool = False,
) -> tuple[Source, Subscription]:
    query = source_rows(user_id).where(Source.id == source_id)
    if lock:
        query = query.with_for_update()
    row = (await db.execute(query)).one_or_none()
    if row is None:
        raise AppError(404, "NOT_FOUND", "找不到该信息源。")
    return row[0], row[1]


async def require_subscription(
    db: AsyncSession,
    user_id: UUID,
    subscription_id: UUID,
) -> tuple[Source, Subscription]:
    row = (
        await db.execute(
            source_rows(user_id).where(Subscription.id == subscription_id).with_for_update()
        )
    ).one_or_none()
    if row is None:
        raise AppError(404, "NOT_FOUND", "找不到该订阅。")
    return row[0], row[1]


async def require_group(
    db: AsyncSession,
    user_id: UUID,
    group_id: UUID,
    *,
    lock: bool = False,
) -> SubscriptionGroup:
    query = select(SubscriptionGroup).where(
        SubscriptionGroup.id == group_id, SubscriptionGroup.user_id == user_id
    )
    if lock:
        query = query.with_for_update()
    group = await db.scalar(query)
    if group is None:
        raise AppError(404, "NOT_FOUND", "找不到该订阅分组。")
    return group


async def article_counts(
    db: AsyncSession, user_id: UUID, source_ids: list[UUID]
) -> dict[UUID, tuple[int, int]]:
    if not source_ids:
        return {}
    rows = await db.execute(
        select(
            Article.source_id,
            func.count(),
            func.count().filter(UserArticleState.is_read.is_not(True)),
        )
        .outerjoin(
            UserArticleState,
            and_(UserArticleState.article_id == Article.id, UserArticleState.user_id == user_id),
        )
        .where(Article.source_id.in_(source_ids), article_scope(user_id))
        .group_by(Article.source_id)
    )
    return {source_id: (total, unread) for source_id, total, unread in rows}


def source_view(
    source: Source,
    subscription: Subscription,
    global_enabled: bool,
    counts=(0, 0),
    alert: DriftAlertSummary | None = None,
) -> SourceView:
    return SourceView(
        auto_enrich_mode=source.auto_enrich_mode,
        effective_auto_enrich=effective_auto_enrich(global_enabled, source.auto_enrich_mode),
        id=source.id,
        source_type=source.source_type,
        visibility=source.visibility,
        title=source.title,
        site_url=source.site_url,
        feed_url=source.feed_url,
        config_json=source.config_json,
        fetch_interval_minutes=source.fetch_interval_minutes,
        health_status=source.health_status,
        consecutive_failures=source.consecutive_failures,
        consecutive_empty_runs=source.consecutive_empty_runs,
        drift_state=source.drift_state,
        last_parse_rate=source.last_parse_rate,
        active_alert=alert,
        last_error_summary=source.last_error_summary,
        last_fetched_at=source.last_fetched_at,
        last_success_at=source.last_success_at,
        next_fetch_at=source.next_fetch_at,
        credential_configured=bool(source.encrypted_credentials),
        credential_updated_at=source.credential_updated_at,
        subscription=SubscriptionView.model_validate(subscription),
        article_count=counts[0],
        unread_count=counts[1],
    )


async def active_drift_summaries(
    db: AsyncSession, source_ids: list[UUID]
) -> dict[UUID, DriftAlertSummary]:
    if not source_ids:
        return {}
    rows = await db.execute(
        select(
            SourceDriftAlert.source_id,
            SourceDriftAlert.id,
            SourceDriftAlert.signal_type,
            SourceDriftAlert.severity,
            SourceDriftAlert.status,
        ).where(
            SourceDriftAlert.source_id.in_(source_ids),
            SourceDriftAlert.status.in_(ACTIVE_DRIFT_STATUSES),
        )
    )
    return {row.source_id: DriftAlertSummary.model_validate(row) for row in rows}


async def recent_runs(db: AsyncSession, source_id: UUID, limit: int = 10) -> list[JobRun]:
    return list(
        await db.scalars(
            select(JobRun)
            .where(JobRun.source_id == source_id, JobRun.job_type.in_(FETCH_JOB_TYPES))
            .order_by(JobRun.created_at.desc(), JobRun.id.desc())
            .limit(limit)
        )
    )


def health_for_failures(failures: int) -> str:
    if failures >= 3:
        return "failing"
    return "degraded" if failures else "healthy"


async def _insert_source(
    db: AsyncSession,
    user_id: UUID,
    settings: Settings,
    kind: str,
    values: dict,
    credentials: dict,
    interval: int,
    *,
    source_id: UUID | None = None,
    paused: bool = False,
) -> tuple[Source, bool]:
    private = values["visibility"] == "private"
    now = datetime.now(UTC)
    source_id = source_id or uuid7()
    keys = ["source_type", "canonical_locator"]
    if private:
        keys.insert(0, "owner_user_id")
    created = await db.scalar(
        insert(Source)
        .values(
            **values,
            id=source_id,
            source_type=kind,
            created_by_user_id=user_id,
            fetch_interval_minutes=interval,
            health_status="paused" if paused else "healthy",
            next_fetch_at=None if paused else now,
            encrypted_credentials=_seal(settings, source_id, credentials),
            credential_updated_at=now if credentials else None,
        )
        .on_conflict_do_nothing(
            index_elements=keys, index_where=PRIVATE_INDEX if private else SHARED_INDEX
        )
        .returning(Source)
    )
    if created is not None:
        return created, True
    source = await db.scalar(
        select(Source)
        .where(
            Source.source_type == kind,
            Source.canonical_locator == values["canonical_locator"],
            PRIVATE_INDEX if private else SHARED_INDEX,
            Source.owner_user_id == (user_id if private else None),
        )
        .with_for_update()
    )
    if source is None:
        # 复用目标在冲突检查后已被并发退订软删除。下一次请求可直接建源。
        raise AppError(409, "CONFLICT", "信息源已变更，请重试。")
    return source, False


async def subscribe_source(
    db: AsyncSession, user_id: UUID, settings: Settings, data: SourceCreate
) -> tuple[Source, Subscription, bool]:
    """订阅冲突仅复用现有记录。公共源的标题和抓取配置由管理员统一维护。"""
    if data.group_id:
        await require_group(db, user_id, data.group_id)
    if data.wechat_config is not None and data.source_type != WECHAT_BRIDGE:
        raise AppError(422, "VALIDATION_ERROR", "公众号桥接配置仅用于微信公众号源。")
    config = {}
    if data.config_json is not None:
        if data.source_type != "search":
            raise AppError(422, "VALIDATION_ERROR", "搜索配置仅用于网页搜索源。")
        await db.execute(PROVIDER_LOCK)
        await enabled_provider(db, data.config_json.search_provider_id)
        config = data.config_json.model_dump(mode="json")
    if data.source_type == WECHAT_BRIDGE:
        if isinstance(data.wechat_config, WechatProviderConfig):
            await db.execute(BRIDGE_LOCK)
        config = await _prepare_wechat_config(db, data.wechat_config)
    values, credentials = _source_parameters(
        user_id,
        data.source_type,
        data.visibility,
        data.title,
        config,
        {"feed_url": data.feed_url, "site_url": data.site_url},
        data.credentials.values_for_storage() if data.credentials else {},
    )
    if config.get("mode") == "direct_url":
        await _validate_direct_bridge(credentials.get("feed_url") or values["feed_url"])
    source, _ = await _insert_source(
        db, user_id, settings, data.source_type, values, credentials, data.fetch_interval_minutes
    )
    subscription, created = await subscribe_existing_source(
        db, user_id, source, values["title"], data.group_id
    )
    return source, subscription, created


async def subscribe_existing_source(
    db: AsyncSession, user_id: UUID, source: Source, title: str, group_id: UUID | None
) -> tuple[Subscription, bool]:
    subscription = await db.scalar(
        insert(Subscription)
        .values(
            id=uuid7(),
            user_id=user_id,
            source_id=source.id,
            group_id=group_id,
            custom_title=title if title != source.title else None,
        )
        .on_conflict_do_nothing(index_elements=["user_id", "source_id"], index_where=LIVE_SUB)
        .returning(Subscription)
    )
    if subscription is not None:
        return subscription, True
    existing = await db.scalar(
        select(Subscription).where(
            Subscription.source_id == source.id,
            Subscription.user_id == user_id,
            LIVE_SUB,
        )
    )
    if existing is None:
        raise AppError(409, "CONFLICT", "订阅已变更，请重试。")
    return existing, False


async def patch_source(
    db: AsyncSession, identity: Identity, settings: Settings, source_id: UUID, data: SourcePatch
) -> tuple[Source, Subscription]:
    # Provider 的删除与搜索源写入按固定顺序取锁。
    if data.config_json is not None:
        await db.execute(PROVIDER_LOCK)
    if isinstance(data.wechat_config, WechatProviderConfig):
        await db.execute(BRIDGE_LOCK)
    user = identity.user
    source, subscription = await require_source(db, user.id, source_id, lock=True)
    if data.auto_enrich_mode is not None and source.visibility == "shared" and user.role != "admin":
        raise AppError(403, "FORBIDDEN", "共享信息源的摘要策略由管理员维护。")
    wechat = source.source_type == WECHAT_BRIDGE
    if not wechat and data.wechat_config is not None:
        raise AppError(422, "VALIDATION_ERROR", "公众号桥接配置仅用于微信公众号源。")
    if data.auto_enrich_mode is not None and data.model_fields_set == {"auto_enrich_mode"}:
        return source, subscription
    if wechat and source.config_json.get("mode") == SINGLE_IMPORT:
        raise AppError(409, "CONFLICT", "单篇导入源可在订阅设置中管理分组和全文翻译。")
    if wechat and source.visibility == "shared" and user.role != "admin":
        raise AppError(403, "FORBIDDEN", "公共信息源的采集设置由管理员维护。")
    if source.source_type in SCRAPER_TIERS:
        _patch_scraper(source, subscription, user, settings, data)
        return source, subscription
    if data.config_json is not None and source.source_type != "search":
        raise AppError(422, "VALIDATION_ERROR", "搜索配置仅用于网页搜索源。")
    current = source_credentials(source, settings)
    if data.clear_credentials and data.credentials:
        raise AppError(422, "VALIDATION_ERROR", "请在替换和清空凭据中选择一项。")
    credentials = {key: current[key] for key in ("headers", "cookies") if key in current}
    if data.clear_credentials:
        credentials = {}
    elif data.credentials is not None and data.credentials.values_for_storage():
        credentials = data.credentials.values_for_storage()
    urls = {
        "feed_url": data.feed_url or current.get("feed_url") or source.feed_url,
        "site_url": (
            data.site_url
            if "site_url" in data.model_fields_set
            else current.get("site_url") or source.site_url
        ),
    }
    config = source.config_json
    if data.config_json is not None:
        config = data.config_json.model_dump(mode="json")
    if data.wechat_config is not None:
        config = await _prepare_wechat_config(db, data.wechat_config)
    if config.get("mode") == "provider":
        # 切换为托管模式时清除旧直填地址与凭据。新输入仍按托管模式校验。
        urls = {"feed_url": data.feed_url, "site_url": data.site_url}
        credentials = data.credentials.values_for_storage() if data.credentials else {}
    values, credentials = _source_parameters(
        user.id,
        source.source_type,
        "private" if source.visibility == "private" else data.visibility or source.visibility,
        data.title or source.title,
        config,
        urls,
        credentials,
    )
    if config.get("mode") == "direct_url":
        old_url = current.get("feed_url") or source.feed_url
        direct_url = credentials.get("feed_url") or values["feed_url"]
        if old_url != direct_url:
            await _validate_direct_bridge(direct_url)
    interval = data.fetch_interval_minutes or source.fetch_interval_minutes
    if source.visibility == "shared" and values["visibility"] == "shared" and user.role != "admin":
        raise AppError(403, "FORBIDDEN", "公共信息源的采集设置由管理员维护。")
    if data.config_json is not None:
        await enabled_provider(db, data.config_json.search_provider_id)
    if subscription.custom_title and credentials:
        redact = SecretRedactor(credential_values(credentials))
        subscription.custom_title = redact(subscription.custom_title)[:255]
    if source.visibility == "shared":
        if values["visibility"] == "private":
            # 共享源切换为私有时仅迁移本人的订阅。其他订阅者仍使用同一公共源。
            private, created = await _insert_source(
                db, user.id, settings, source.source_type, values, credentials, interval
            )
            if not created:
                raise AppError(409, "CONFLICT", "你已有相同的私有源，请修改现有订阅。")
            subscription.source_id = private.id
            if data.paused:
                private.health_status = "paused"
                private.next_fetch_at = None
            return private, subscription

    changed_capture = (
        credentials != current
        or values["canonical_locator"] != source.canonical_locator
        or values["feed_url"] != source.feed_url
        or values["site_url"] != source.site_url
    )
    now = datetime.now(UTC)
    if credentials != current:
        source.encrypted_credentials = _seal(settings, source.id, credentials)
        source.credential_updated_at = now
    for field, value in values.items():
        setattr(source, field, value)
    _update_schedule(source, data, interval, changed_capture, now)
    return source, subscription


def _update_schedule(
    source: Source, data: SourcePatch, interval: int, changed_capture: bool, now: datetime
) -> None:
    if changed_capture:
        source.etag = source.last_modified = None
    if data.paused is True:
        source.health_status = "paused"
        source.next_fetch_at = None
    elif data.paused is False and source.health_status == "paused":
        source.health_status = health_for_failures(source.consecutive_failures)
        source.next_fetch_at = now
    elif source.health_status != "paused":
        if changed_capture:
            source.next_fetch_at = now
        elif data.fetch_interval_minutes is not None and interval != source.fetch_interval_minutes:
            source.next_fetch_at = (source.last_success_at or now) + timedelta(minutes=interval)
    source.fetch_interval_minutes = interval


def _patch_scraper(
    source: Source, subscription: Subscription, user: User, settings: Settings, data: SourcePatch
) -> None:
    if source.visibility == "shared" and user.role != "admin":
        raise AppError(403, "FORBIDDEN", "公共信息源的采集设置由管理员维护。")
    if (
        data.visibility not in (None, source.visibility)
        or {"site_url", "feed_url", "config_json"} & data.model_fields_set
    ):
        raise AppError(422, "VALIDATION_ERROR", "请在抓取器工作室为新地址或可见性创建信息源。")
    replacement = data.credentials.values_for_storage() if data.credentials else {}
    if data.clear_credentials and replacement:
        raise AppError(422, "VALIDATION_ERROR", "请在替换和清空凭据中选择一项。")
    if replacement and source.visibility == "shared":
        raise AppError(422, "VALIDATION_ERROR", "含凭据的抓取器必须使用私有信息源。")
    current = source_credentials(source, settings)
    credentials = current
    if data.clear_credentials or replacement:
        credentials = {
            **{key: value for key, value in current.items() if key not in {"headers", "cookies"}},
            **replacement,
        }
    redact = SecretRedactor(credential_values(credentials))
    if source.site_url and redact(source.site_url) != source.site_url:
        raise AppError(422, "VALIDATION_ERROR", "访问凭据不能出现在已保存的目标地址中。")
    now = datetime.now(UTC)
    changed = credentials != current
    if changed:
        source.encrypted_credentials = _seal(settings, source.id, credentials)
        source.credential_updated_at = now
    source.title = redact(data.title or source.title)[:255]
    if subscription.custom_title:
        subscription.custom_title = redact(subscription.custom_title)[:255]
    _update_schedule(
        source, data, data.fetch_interval_minutes or source.fetch_interval_minutes, changed, now
    )


async def commit_conflict(db: AsyncSession, message: str) -> None:
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise AppError(409, "CONFLICT", message) from None
