from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import case, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.accounts import User
from app.models.reader import ArticleEnrichment, ArticleTag, BasketItem, Tag
from app.models.sources import Article, JobRun, Source, Subscription, UserArticleState
from app.schemas.clusters import ClusterWindow
from app.schemas.wall import (
    GroupBy,
    MetricKey,
    SourceHealth,
    StreamCursor,
    TimeWindow,
    TrendingTag,
    TrendWindow,
    WallCard,
    WallClusters,
    WallColumn,
    WallColumns,
    WallFeed,
    WallFeedQuery,
    WallOverview,
    WallStream,
    WallTrends,
)
from app.services.article_service import (
    article_rows,
    article_tags_match,
    item_view,
    list_item_fields,
    visible_articles,
)
from app.services.clustering_service import list_clusters
from app.services.ingest.sandbox_client import SANDBOX_ERRORS
from app.services.source_service import FETCH_JOB_TYPES, active_drift_summaries, source_rows
from app.services.tag_service import article_tags

HIGH_IMPORTANCE = 4
UNHEALTHY = ("degraded", "failing")
DEFINITIONS: dict[MetricKey, str] = {
    "ingested_24h": "有效订阅中按入库时间计",
    "high_importance_24h": "新入库且重要度评分 ≥ 4",
    "unread_total": "有效订阅中的全部未读文章",
    "unhealthy_sources_count": "采集不稳定或失败的订阅源",
}
HEALTH_ORDER = {"failing": 0, "degraded": 1, "paused": 2, "healthy": 3}
FETCH_MESSAGES = {
    **SANDBOX_ERRORS,
    "FETCH_TIMEOUT": "采集超时，可稍后重试。",
    "SSRF_BLOCKED": "采集地址超出允许访问的范围。",
    "INVALID_FEED": "无法解析 Feed，请检查格式。",
    "FEED_UNAVAILABLE": "无法读取 Feed，请检查地址或凭据。",
    "BRIDGE_UNAVAILABLE": "公众号桥接服务暂不可用，请检查启用状态。",
    "CREDENTIAL_UNAVAILABLE": "无法读取凭据，请重新配置。",
    "PROVIDER_UNAVAILABLE": "搜索服务暂不可用，请检查配置。",
    "INVALID_SEARCH_QUERY": "无法执行搜索，请检查查询配置。",
    "ARTICLE_UNAVAILABLE": "上游未返回可提取的正文。",
    "TOO_MANY_REDIRECTS": "采集地址重定向次数过多。",
    "RESPONSE_TOO_LARGE": "上游响应超过采集大小限制。",
    "SPEC_INVALID": "抓取规范无效，请检查已启用的版本。",
    "EXTRACTION_EMPTY": "页面未返回符合抓取规范的条目。",
}


def trend_periods(window: TrendWindow, now: datetime) -> tuple[TimeWindow, TimeWindow]:
    duration = timedelta(hours=24) if window == "24h" else timedelta(days=7)
    start = now - duration
    return TimeWindow(start=start, end=now), TimeWindow(start=start - duration, end=start)


async def clusters(
    db: AsyncSession, user: User, window: ClusterWindow, limit: int, multi_source_only: bool
) -> WallClusters:
    page = await list_clusters(db, user, window, multi_source_only, 1, limit)
    return WallClusters(window=window, items=page.items)


async def overview(db: AsyncSession, user: User) -> WallOverview:
    window, _ = trend_periods("24h", datetime.now(UTC))
    in_window = (Article.fetched_at >= window.start) & (Article.fetched_at < window.end)
    counts = (
        await db.execute(
            article_rows(user).with_only_columns(
                func.count().filter(in_window),
                func.count().filter(
                    in_window, ArticleEnrichment.importance_score >= HIGH_IMPORTANCE
                ),
                func.count().filter(UserArticleState.is_read.is_not(True)),
                maintain_column_froms=True,
            )
        )
    ).one()
    unhealthy = await db.scalar(
        source_rows(user.id)
        .with_only_columns(func.count(), maintain_column_froms=True)
        .where(Source.health_status.in_(UNHEALTHY))
    )
    return WallOverview(
        ingested_24h=counts[0],
        high_importance_24h=counts[1],
        unread_total=counts[2],
        unhealthy_sources_count=unhealthy or 0,
        window_24h=window,
        definitions=DEFINITIONS,
    )


def _tagged(query, user_id: UUID):
    return (
        query.join(ArticleTag, ArticleTag.article_id == Article.id)
        .join(Tag, Tag.id == ArticleTag.tag_id)
        .where(ArticleTag.user_id == user_id, Tag.user_id == user_id)
    )


def _card_rows(user: User):
    in_basket = (
        select(BasketItem.id)
        .where(BasketItem.user_id == user.id, BasketItem.article_id == Article.id)
        .correlate(Article)
        .exists()
    )
    return list_item_fields(article_rows(user).add_columns(in_basket.label("in_basket")))


async def _cards(db: AsyncSession, user_id: UUID, rows) -> list[WallCard]:
    tags = await article_tags(db, user_id, list({row[0].id for row in rows}))
    return [
        WallCard(
            **item_view(row[:4], tags.get(row[0].id, [])).model_dump(),
            in_basket=row.in_basket,
        )
        for row in rows
    ]


async def feed(db: AsyncSession, user: User, options: WallFeedQuery) -> WallFeed:
    query = _card_rows(user)
    if options.tag_ids:
        query = query.where(article_tags_match(user.id, options.tag_ids, options.tag_mode))
    if options.source_ids:
        query = query.where(Article.source_id.in_(options.source_ids))
    if options.min_importance is not None:
        query = query.where(ArticleEnrichment.importance_score >= options.min_importance)
    rows = (
        await db.execute(
            query.order_by(Article.fetched_at.desc(), Article.id.desc()).limit(options.limit)
        )
    ).all()
    return WallFeed(items=await _cards(db, user.id, rows))


async def columns(
    db: AsyncSession, user: User, group_by: GroupBy, limit_per_col: int
) -> WallColumns:
    query = article_rows(user)
    if group_by == "tag":
        query = _tagged(query, user.id)
        key, title, order = Tag.id, Tag.name, Tag.sort_order
    else:
        key = Article.source_id
        title = order = func.coalesce(Subscription.custom_title, Source.title)

    ranked = query.with_only_columns(
        Article.id.label("article_id"),
        key.label("column_id"),
        title.label("column_title"),
        order.label("column_order"),
        func.row_number()
        .over(
            partition_by=key,
            order_by=(
                case((ArticleEnrichment.importance_score >= HIGH_IMPORTANCE, 0), else_=1),
                Article.fetched_at.desc(),
                Article.id.desc(),
            ),
        )
        .label("position"),
        maintain_column_froms=True,
    ).subquery()
    rows = (
        await db.execute(
            _card_rows(user)
            .join(ranked, ranked.c.article_id == Article.id)
            .add_columns(ranked.c.column_id, ranked.c.column_title)
            .where(ranked.c.position <= limit_per_col)
            .order_by(
                ranked.c.column_order, ranked.c.column_title, ranked.c.column_id, ranked.c.position
            )
        )
    ).all()
    groups: dict[UUID, WallColumn] = {}
    for row, card in zip(rows, await _cards(db, user.id, rows), strict=True):
        if row.column_id not in groups:
            groups[row.column_id] = WallColumn(id=row.column_id, title=row.column_title, items=[])
        groups[row.column_id].items.append(card)
    return WallColumns(group_by=group_by, columns=list(groups.values()))


async def stream(
    db: AsyncSession,
    user: User,
    since: datetime | None,
    since_id: UUID | None,
    before: StreamCursor | None,
    limit: int,
) -> WallStream:
    query = _card_rows(user).where(Subscription.is_muted.is_(False))
    position = tuple_(Article.fetched_at, Article.id)
    if since is not None:
        # 无 ID 时保持 RFC3339 时间游标的严格大于语义。
        query = query.where(
            position > (since, since_id) if since_id is not None else Article.fetched_at > since
        )
    if before is not None:
        query = query.where(position < (before.fetched_at, before.id))
    rows = (
        await db.execute(
            query.order_by(Article.fetched_at.desc(), Article.id.desc()).limit(limit + 1)
        )
    ).all()
    items = await _cards(db, user.id, rows[:limit])
    head = items[0] if items else None
    tail = items[-1] if len(rows) > limit else None
    return WallStream(
        items=items,
        next_since=StreamCursor(fetched_at=head.fetched_at, id=head.id) if head else None,
        next_before=StreamCursor(fetched_at=tail.fetched_at, id=tail.id) if tail else None,
    )


async def trending_tags(db: AsyncSession, user_id: UUID, window: TrendWindow) -> WallTrends:
    current, previous = trend_periods(window, datetime.now(UTC))
    tagged_at = ArticleTag.created_at
    count = func.count().filter(tagged_at >= current.start)
    earlier = func.count().filter(tagged_at < current.start)
    ranked = (
        _tagged(visible_articles(user_id), user_id)
        .with_only_columns(Tag.id, Tag.name, count, earlier, maintain_column_froms=True)
        .where(tagged_at >= previous.start, tagged_at < current.end)
        .group_by(Tag.id, Tag.name)
        .having(count > 0)
        .order_by(count.desc(), Tag.name, Tag.id)
    )
    rows = await db.execute(ranked)
    return WallTrends(
        window=window,
        current=current,
        previous=previous,
        items=[
            TrendingTag(
                tag_id=tag_id,
                name=name,
                article_count=total,
                previous_count=last,
                change=total - last,
            )
            for tag_id, name, total, last in rows
        ],
    )


def health_error_summary(has_error: bool, code: str | None) -> str | None:
    if not has_error:
        return None
    # 只按内部错误码生成说明，历史报错正文可能包含上游地址或凭据。
    return FETCH_MESSAGES.get(code, "采集失败，请检查信息源配置。")


async def source_health(
    db: AsyncSession, user_id: UUID, limit: int | None = None, unhealthy_only: bool = False
) -> list[SourceHealth]:
    title = func.coalesce(Subscription.custom_title, Source.title)
    latest_error = (
        select(JobRun.error_code)
        .where(
            JobRun.source_id == Source.id,
            JobRun.job_type.in_(FETCH_JOB_TYPES),
            JobRun.status == "failed",
        )
        .order_by(JobRun.created_at.desc(), JobRun.id.desc())
        .limit(1)
        .correlate(Source)
        .scalar_subquery()
    )
    has_error = Source.last_error_summary.is_not(None)
    query = source_rows(user_id)
    if unhealthy_only:
        query = query.where(Source.health_status.in_(UNHEALTHY))
    rows = (
        await db.execute(
            query.with_only_columns(
                Source.id.label("source_id"),
                Source.source_type,
                title.label("title"),
                Source.health_status,
                Source.last_success_at,
                Source.consecutive_failures,
                Source.drift_state,
                Source.last_parse_rate,
                has_error.label("has_error"),
                case((has_error, latest_error)).label("error_code"),
                maintain_column_froms=True,
            )
            .order_by(
                (Source.drift_state != "none").desc(),
                case(HEALTH_ORDER, value=Source.health_status),
                title,
                Source.id,
            )
            .limit(limit)
        )
    ).all()
    alerts = await active_drift_summaries(db, [row.source_id for row in rows])
    return [
        SourceHealth(
            source_id=row.source_id,
            source_type=row.source_type,
            title=row.title,
            health_status=row.health_status,
            last_success_at=row.last_success_at,
            consecutive_failures=row.consecutive_failures,
            last_error_summary=health_error_summary(row.has_error, row.error_code),
            drift_state=row.drift_state,
            last_parse_rate=row.last_parse_rate,
            active_alert=alerts.get(row.source_id),
        )
        for row in rows
    ]
