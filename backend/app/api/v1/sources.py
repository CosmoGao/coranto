import asyncio
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, File, Query, Request, Response, UploadFile
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from uuid6 import uuid7

from app.core.db import DB
from app.core.errors import AppError
from app.core.security import ReadSources, WriteSources
from app.core.ssrf import SafeHttpClient
from app.models.providers import SearchProvider
from app.models.sources import Article, Source, Subscription, SubscriptionGroup
from app.schemas.sources import (
    ArticlePreview,
    DiscoverRequest,
    Discovery,
    GroupCreate,
    GroupPatch,
    GroupView,
    Health,
    JobRunView,
    OpmlReport,
    Page,
    ProviderChoice,
    SourceCreate,
    SourceDetail,
    SourcePatch,
    SourceType,
    SourceView,
    SubscriptionPatch,
    SubscriptionView,
)
from app.schemas.wechat import WechatBridgeChoice
from app.services import wechat_bridge_service as bridges
from app.services.ingest import rss
from app.services.ingest.search import ADAPTERS
from app.services.ingest.urls import SecretRedactor, credential_values
from app.services.source_service import (
    active_drift_summaries,
    article_counts,
    article_scope,
    commit_conflict,
    filtered_source_rows,
    patch_source,
    public_pack_source,
    recent_runs,
    require_group,
    require_source,
    require_subscription,
    source_credentials,
    source_rows,
    source_view,
    subscribe_source,
)
from app.services.system_settings_service import global_auto_enrich, set_source_mode
from app.workers.jobs import enqueue_due, enqueue_fetch

router = APIRouter(tags=["sources"])
PageNumber = Annotated[int, Query(ge=1, le=2**31 - 1)]
PageSize = Annotated[int, Query(ge=1, le=100)]


def _page_size(value: int) -> None:
    if value not in (20, 50, 100):
        raise AppError(422, "VALIDATION_ERROR", "每页条数须为 20、50 或 100。")


@router.post("/sources/discover")
async def discover_feed(data: DiscoverRequest, _identity: WriteSources) -> Discovery:
    credentials = data.credentials.values_for_storage() if data.credentials else {}
    try:
        async with asyncio.timeout(SafeHttpClient.total_timeout):
            return await rss.discover(data.url, credentials, SafeHttpClient())
    except TimeoutError:
        raise AppError(502, "PROVIDER_UNAVAILABLE", "发现 Feed 超时，请稍后重试。") from None


@router.get("/sources/search-providers")
async def source_providers(_identity: ReadSources, db: DB) -> list[ProviderChoice]:
    return [
        ProviderChoice.model_validate(provider)
        for provider in await db.scalars(
            select(SearchProvider)
            .where(SearchProvider.is_enabled.is_(True), SearchProvider.provider_type.in_(ADAPTERS))
            .order_by(SearchProvider.is_default.desc(), SearchProvider.name)
        )
    ]


@router.get("/sources/wechat-bridges")
async def source_wechat_bridges(_identity: ReadSources, db: DB) -> list[WechatBridgeChoice]:
    return [
        WechatBridgeChoice.model_validate(provider)
        for provider in await db.scalars(bridges.bridge_providers(enabled_only=True))
    ]


@router.get("/sources")
async def list_sources(
    identity: ReadSources,
    db: DB,
    page: PageNumber = 1,
    page_size: PageSize = 20,
    q: Annotated[str, Query(max_length=255)] = "",
    source_type: SourceType | None = None,
    health_status: Health | None = None,
    group_id: UUID | None = None,
    drift_only: bool = False,
    sort: Literal["name_asc", "name_desc", "created_desc"] = "created_desc",
    pack_eligible: bool = False,
) -> Page[SourceView]:
    _page_size(page_size)
    user_id = identity.user.id
    query = filtered_source_rows(user_id, q, source_type, health_status)
    if pack_eligible:
        query = query.where(public_pack_source())
    if group_id is not None:
        query = query.where(Subscription.group_id == group_id)
    if drift_only:
        query = query.where(Source.drift_state != "none")
    name = func.lower(func.coalesce(Subscription.custom_title, Source.title))
    order = {
        "name_asc": name.asc(),
        "name_desc": name.desc(),
        "created_desc": Subscription.created_at.desc(),
    }
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (
        await db.execute(
            query.order_by(order[sort], Source.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    global_enabled = await global_auto_enrich(db)
    ids = [source.id for source, _ in rows]
    counts = await article_counts(db, user_id, ids)
    alerts = await active_drift_summaries(db, ids)
    return Page(
        items=[
            source_view(
                source, sub, global_enabled, counts.get(source.id, (0, 0)), alerts.get(source.id)
            )
            for source, sub in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
        has_next=page * page_size < total,
    )


@router.post("/sources", status_code=201)
async def create_source(
    data: SourceCreate, identity: WriteSources, db: DB, request: Request
) -> SourceView:
    user_id = identity.user.id
    source, sub, _ = await subscribe_source(db, user_id, request.app.state.settings, data)
    if data.auto_enrich_mode is not None:
        await set_source_mode(db, source, identity.user, data.auto_enrich_mode)
    await commit_conflict(db, "信息源或订阅分组已变更，请重试。")
    await enqueue_due(request.app.state.redis, [source])
    counts = await article_counts(db, user_id, [source.id])
    alerts = await active_drift_summaries(db, [source.id])
    return source_view(
        source,
        sub,
        await global_auto_enrich(db),
        counts.get(source.id, (0, 0)),
        alerts.get(source.id),
    )


@router.post("/sources/opml/import")
async def import_opml(
    identity: WriteSources, db: DB, request: Request, file: Annotated[UploadFile, File()]
) -> OpmlReport:
    raw = await file.read(rss.MAX_OPML_BYTES + 1)
    entries = await asyncio.to_thread(rss.parse_opml, raw)
    report = OpmlReport()
    user_id = identity.user.id
    groups = {}
    queued = {}
    for entry in entries:
        try:
            async with db.begin_nested():
                if entry.group and entry.group not in groups:
                    await db.execute(
                        insert(SubscriptionGroup)
                        .values(id=uuid7(), user_id=user_id, name=entry.group)
                        .on_conflict_do_nothing(index_elements=["user_id", "name"])
                    )
                    group_id = await db.scalar(
                        select(SubscriptionGroup.id).where(
                            SubscriptionGroup.user_id == user_id,
                            SubscriptionGroup.name == entry.group,
                        )
                    )
                else:
                    group_id = groups.get(entry.group)
                data = SourceCreate(
                    source_type="rss",
                    visibility="private" if entry.private else "shared",
                    title=entry.title,
                    feed_url=entry.feed_url,
                    site_url=entry.site_url,
                    group_id=group_id,
                )
                source, _, created = await subscribe_source(
                    db, user_id, request.app.state.settings, data
                )
            if entry.group:
                groups[entry.group] = group_id
            if created:
                report.subscribed += 1
                queued[source.id] = source
            else:
                report.existing += 1
        except (AppError, ValidationError):
            report.skipped += 1
    await commit_conflict(db, "订阅数据已变更，请重新导入。")
    await enqueue_due(request.app.state.redis, list(queued.values()))
    return report


@router.get("/sources/opml/export")
async def export_opml(identity: WriteSources, db: DB) -> Response:
    rows = await db.execute(
        source_rows(identity.user.id)
        .add_columns(SubscriptionGroup.name)
        .outerjoin(
            SubscriptionGroup,
            (SubscriptionGroup.id == Subscription.group_id)
            & (SubscriptionGroup.user_id == identity.user.id),
        )
        .where(Source.source_type == "rss", Source.feed_url.is_not(None))
        .order_by(SubscriptionGroup.sort_order, SubscriptionGroup.name, Source.title)
    )
    return Response(
        rss.build_opml(
            [
                rss.OpmlFeed(
                    subscription.custom_title or source.title,
                    source.feed_url,
                    source.site_url,
                    group,
                    source.visibility == "private",
                )
                for source, subscription, group in rows
            ]
        ),
        media_type="application/xml",
        headers={"Content-Disposition": 'attachment; filename="coranto-subscriptions.opml"'},
    )


@router.get("/sources/{source_id}")
async def get_source(source_id: UUID, identity: ReadSources, db: DB) -> SourceDetail:
    user_id = identity.user.id
    source, subscription = await require_source(db, user_id, source_id)
    counts = await article_counts(db, user_id, [source_id])
    alerts = await active_drift_summaries(db, [source_id])
    return SourceDetail(
        **source_view(
            source,
            subscription,
            await global_auto_enrich(db),
            counts.get(source_id, (0, 0)),
            alerts.get(source_id),
        ).model_dump(),
        job_runs=[JobRunView.model_validate(run) for run in await recent_runs(db, source_id)],
    )


@router.patch("/sources/{source_id}")
async def update_source(
    source_id: UUID,
    data: SourcePatch,
    identity: WriteSources,
    db: DB,
    request: Request,
) -> SourceView:
    source, subscription = await patch_source(
        db,
        identity,
        request.app.state.settings,
        source_id,
        data,
    )
    if data.auto_enrich_mode is not None:
        await set_source_mode(db, source, identity.user, data.auto_enrich_mode)
    await commit_conflict(db, "已有相同信息源，请修改地址或搜索配置。")
    await enqueue_due(request.app.state.redis, [source])
    counts = await article_counts(db, identity.user.id, [source.id])
    alerts = await active_drift_summaries(db, [source.id])
    return source_view(
        source,
        subscription,
        await global_auto_enrich(db),
        counts.get(source.id, (0, 0)),
        alerts.get(source.id),
    )


@router.post("/sources/{source_id}/fetch", status_code=202)
async def fetch_now(source_id: UUID, identity: WriteSources, db: DB, request: Request) -> dict:
    source, _ = await require_source(db, identity.user.id, source_id)
    if source.health_status == "paused":
        raise AppError(409, "SOURCE_PAUSED", "请先恢复该信息源的采集。")
    last_fetched_at = source.last_fetched_at
    if last_fetched_at and last_fetched_at > datetime.now(UTC) - timedelta(seconds=60):
        recent = await recent_runs(db, source.id, limit=1)
        if recent and recent[0].idempotency_key:
            return {"job_id": recent[0].idempotency_key, "coalesced": True}
    return {
        "job_id": await enqueue_fetch(request.app.state.redis, source.id, manual=True),
        "coalesced": False,
    }


@router.get("/sources/{source_id}/articles")
async def list_article_previews(
    source_id: UUID,
    identity: ReadSources,
    db: DB,
    page: PageNumber = 1,
    page_size: PageSize = 20,
) -> Page[ArticlePreview]:
    _page_size(page_size)
    user_id = identity.user.id
    await require_source(db, user_id, source_id)
    filters = [Article.source_id == source_id, article_scope(user_id)]
    total = await db.scalar(select(func.count()).select_from(Article).where(*filters)) or 0
    rows = (
        await db.execute(
            select(
                Article.id,
                Article.title,
                Article.fetched_at,
                Article.published_at,
                func.left(Article.content_text, 1600).label("preview"),
            )
            .where(*filters)
            .order_by(Article.fetched_at.desc(), Article.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).mappings()
    return Page(
        items=[ArticlePreview.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
        has_next=page * page_size < total,
    )


@router.get("/subscription-groups")
async def list_groups(identity: ReadSources, db: DB) -> list[GroupView]:
    groups = await db.scalars(
        select(SubscriptionGroup)
        .where(SubscriptionGroup.user_id == identity.user.id)
        .order_by(SubscriptionGroup.sort_order, SubscriptionGroup.name)
    )
    return [GroupView.model_validate(group) for group in groups]


@router.post("/subscription-groups", status_code=201)
async def create_group(data: GroupCreate, identity: WriteSources, db: DB) -> GroupView:
    group = SubscriptionGroup(user_id=identity.user.id, **data.model_dump())
    db.add(group)
    await commit_conflict(db, "分组名称已存在。")
    return GroupView.model_validate(group)


@router.get("/subscription-groups/{group_id}")
async def get_group(group_id: UUID, identity: ReadSources, db: DB) -> GroupView:
    return GroupView.model_validate(await require_group(db, identity.user.id, group_id))


@router.patch("/subscription-groups/{group_id}")
async def update_group(
    group_id: UUID, data: GroupPatch, identity: WriteSources, db: DB
) -> GroupView:
    group = await require_group(db, identity.user.id, group_id, lock=True)
    for field, value in data.model_dump(exclude_none=True).items():
        setattr(group, field, value)
    await commit_conflict(db, "分组名称已存在。")
    return GroupView.model_validate(group)


@router.delete("/subscription-groups/{group_id}", status_code=204)
async def delete_group(group_id: UUID, identity: WriteSources, db: DB) -> None:
    group = await require_group(db, identity.user.id, group_id, lock=True)
    await db.delete(group)
    await db.commit()


@router.patch("/subscriptions/{subscription_id}")
async def update_subscription(
    subscription_id: UUID,
    data: SubscriptionPatch,
    identity: WriteSources,
    db: DB,
    request: Request,
) -> SubscriptionView:
    user_id = identity.user.id
    source, sub = await require_subscription(db, user_id, subscription_id)
    if "group_id" in data.model_fields_set and data.group_id is not None:
        await require_group(db, user_id, data.group_id)
    if data.auto_enrich_mode is not None:
        await set_source_mode(db, source, identity.user, data.auto_enrich_mode)
    for field, value in data.model_dump(exclude_unset=True, exclude={"auto_enrich_mode"}).items():
        if field == "custom_title" and value and source.encrypted_credentials:
            credentials = source_credentials(source, request.app.state.settings)
            value = SecretRedactor(credential_values(credentials))(value)[:255]
        if value is not None or field in {"group_id", "custom_title"}:
            setattr(sub, field, value)
    await commit_conflict(db, "订阅分组已变更，请重试。")
    return SubscriptionView.model_validate(sub)


@router.delete("/subscriptions/{subscription_id}", status_code=204)
async def unsubscribe(subscription_id: UUID, identity: WriteSources, db: DB) -> None:
    source, sub = await require_subscription(db, identity.user.id, subscription_id)
    now = datetime.now(UTC)
    sub.deleted_at = now
    if source.visibility == "private":
        source.deleted_at = now
        source.next_fetch_at = None
    await db.commit()
