from datetime import UTC, datetime, timedelta
from math import fsum, hypot
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import and_, case, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.errors import AppError
from app.models.accounts import User
from app.models.clusters import EventCluster, EventClusterArticle
from app.models.reader import ArticleEnrichment
from app.models.sources import EMBEDDING_DIMENSIONS, Article, Source, Subscription
from app.schemas.clusters import (
    ClusterArticleView,
    ClusterDetail,
    ClusterSummary,
    ClusterView,
    ClusterWindow,
    RelatedArticles,
    RelatedArticleView,
)
from app.schemas.sources import Page
from app.services.article_service import article_rows, item_view, list_item_fields, visible_articles
from app.services.source_service import article_scope, source_scope

CLUSTER_WINDOW_HOURS = 72
CLUSTER_THRESHOLD = 0.80
NEAR_DUP_THRESHOLD = 0.92
RELATED_THRESHOLD = 0.72
WINDOW_HOURS = {"24h": 24, "72h": CLUSTER_WINDOW_HOURS, "7d": 168}
ARTICLE_TIME = func.coalesce(Article.published_at, Article.fetched_at)
MEMBER = EventClusterArticle


def _bounded_similarity(value: float) -> float:
    return min(1.0, max(0.0, value))


def _lead_order(importance, summary, length, time, article_id):
    return (
        importance.desc().nulls_last(),
        summary.is_not(None).desc(),
        length.desc(),
        time,
        article_id,
    )


def _in_window(time: datetime):
    window = timedelta(hours=CLUSTER_WINDOW_HOURS)
    return ARTICLE_TIME.between(time - window, time + window)


def _member_rows(user: User):
    return article_rows(user).join(
        MEMBER, and_(MEMBER.article_id == Article.id, MEMBER.user_id == user.id)
    )


def _visible_members(user_id: UUID):
    return visible_articles(user_id).join(
        MEMBER, and_(MEMBER.article_id == Article.id, MEMBER.user_id == user_id)
    )


async def cluster_article_for_user(db: AsyncSession, user_id: UUID, article: Article) -> None:
    lock_key = f"event_clusters:{user_id}"
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(lock_key, 0))))
    user = await db.scalar(select(User).where(User.id == user_id, User.is_active))
    if user is None or article.embedding is None:
        return
    visible = visible_articles(user_id).with_only_columns(Article.id)
    if not await db.scalar(visible.where(Article.id == article.id).exists().select()):
        return
    if await db.scalar(
        select(MEMBER.cluster_id).where(MEMBER.user_id == user_id, MEMBER.article_id == article.id)
    ):
        return

    article_time = article.published_at or article.fetched_at
    model_filter = Article.embedding_model.is_not_distinct_from(article.embedding_model)
    # 从当前可见成员重算匹配质心，退订的报道即刻退出后续归簇判定。
    centroid = func.avg(Article.embedding, type_=Vector(EMBEDDING_DIMENSIONS))
    distance = centroid.cosine_distance(article.embedding)
    cluster_id = await db.scalar(
        _visible_members(user_id)
        .with_only_columns(MEMBER.cluster_id)
        .where(Article.embedding.is_not(None), model_filter)
        .group_by(MEMBER.cluster_id)
        .having(
            func.max(ARTICLE_TIME).between(
                article_time - timedelta(hours=CLUSTER_WINDOW_HOURS),
                article_time + timedelta(hours=CLUSTER_WINDOW_HOURS),
            ),
            distance <= 1 - CLUSTER_THRESHOLD,
        )
        .order_by(distance, MEMBER.cluster_id)
        .limit(1)
    )
    ids = [article.id]
    if cluster_id is None:
        distance = Article.embedding.cosine_distance(article.embedding)
        candidates = await db.scalars(
            visible.where(
                Article.id != article.id,
                Article.embedding.is_not(None),
                model_filter,
                _in_window(article_time),
                distance <= 1 - CLUSTER_THRESHOLD,
                ~select(MEMBER.article_id)
                .where(MEMBER.user_id == user_id, MEMBER.article_id == Article.id)
                .exists(),
            )
            .order_by(distance, Article.id)
            .limit(5)
        )
        ids.extend(candidates)
        if len(ids) == 1:
            return
        cluster_id = uuid7()
        db.add(
            EventCluster(
                id=cluster_id,
                user_id=user_id,
                centroid=article.embedding,
                title=article.title,
                first_seen_at=article_time,
                last_seen_at=article_time,
            )
        )
        await db.flush()
    await db.execute(
        insert(MEMBER)
        .values(
            [
                {"cluster_id": cluster_id, "user_id": user_id, "article_id": id_, "similarity": 1.0}
                for id_ in ids
            ]
        )
        .on_conflict_do_nothing(index_elements=[MEMBER.user_id, MEMBER.article_id])
    )
    await _refresh_cluster(db, user, cluster_id)


async def _refresh_cluster(db: AsyncSession, user: User, cluster_id: UUID) -> None:
    records = (
        await db.execute(
            _member_rows(user)
            .with_only_columns(
                MEMBER,
                Article.embedding,
                Article.source_id,
                ARTICLE_TIME.label("article_time"),
                func.coalesce(ArticleEnrichment.title_translated, Article.title).label("title"),
                ArticleEnrichment.one_liner,
                ArticleEnrichment.importance_score,
            )
            .where(MEMBER.cluster_id == cluster_id, Article.embedding.is_not(None))
            .order_by(
                *_lead_order(
                    ArticleEnrichment.importance_score,
                    ArticleEnrichment.one_liner,
                    func.length(Article.content_text),
                    ARTICLE_TIME,
                    Article.id,
                )
            )
        )
    ).all()
    cluster = await db.get(EventCluster, cluster_id)
    if not records:
        await db.delete(cluster)
        return
    visible_ids = visible_articles(user.id).with_only_columns(Article.id)
    await db.execute(
        update(MEMBER)
        .where(
            MEMBER.user_id == user.id,
            MEMBER.cluster_id == cluster_id,
            MEMBER.article_id.not_in(visible_ids.where(Article.embedding.is_not(None))),
        )
        .values(is_primary=False, is_near_duplicate=False, similarity=0.0)
    )
    lead = records[0]
    summed = [fsum(values) for values in zip(*(row.embedding for row in records), strict=True)]
    length = hypot(*summed)
    cluster.centroid = [value / length for value in summed] if length else lead.embedding
    cluster.title = lead.title
    cluster.summary = lead.one_liner
    cluster.lead_article_id = lead[0].article_id
    cluster.article_count = len(records)
    cluster.source_count = len({row.source_id for row in records})
    cluster.max_importance = max(row.importance_score or 0 for row in records) or None
    cluster.first_seen_at = min(row.article_time for row in records)
    cluster.last_seen_at = max(row.article_time for row in records)
    lead_length = hypot(*lead.embedding)
    for member, embedding, source_id, *_ in records:
        dot = fsum(float(a) * float(b) for a, b in zip(lead.embedding, embedding, strict=True))
        lengths = lead_length * hypot(*embedding)
        similarity = _bounded_similarity(dot / lengths) if lengths else 0.0
        member.similarity = similarity
        member.is_primary = member.article_id == cluster.lead_article_id
        member.is_near_duplicate = source_id != lead.source_id and similarity >= NEAR_DUP_THRESHOLD


async def cluster_for_subscribers(db: AsyncSession, article: Article) -> None:
    user_ids = await db.scalars(
        select(User.id)
        .join(Subscription, Subscription.user_id == User.id)
        .join(Article, Article.source_id == Subscription.source_id)
        .join(Source, Source.id == Article.source_id)
        .where(
            Article.id == article.id,
            User.is_active,
            Subscription.deleted_at.is_(None),
            Source.deleted_at.is_(None),
            article_scope(User.id),
            source_scope(User.id),
        )
        .order_by(User.id)
    )
    # 按同一顺序获取用户锁，共享源并发归簇也不会交叉持锁。
    for user_id in user_ids:
        await cluster_article_for_user(db, user_id, article)


def _summary_columns(members):
    return (
        members.cluster_id.label("id"),
        func.count().label("article_count"),
        func.count(func.distinct(members.source_id)).label("source_count"),
        case(
            (
                func.bool_or(members.is_primary),
                func.count().filter(members.is_near_duplicate, ~members.is_primary),
            ),
            else_=0,
        ).label("collapsed_duplicates"),
    )


async def cluster_summaries(
    db: AsyncSession, user_id: UUID, article_ids: list[UUID]
) -> dict[UUID, ClusterSummary]:
    if not article_ids:
        return {}
    requested = select(MEMBER.article_id, MEMBER.cluster_id).where(
        MEMBER.user_id == user_id, MEMBER.article_id.in_(article_ids)
    )
    members = (
        _visible_members(user_id)
        .with_only_columns(
            MEMBER.cluster_id, Article.source_id, MEMBER.is_primary, MEMBER.is_near_duplicate
        )
        .where(MEMBER.cluster_id.in_(requested.with_only_columns(MEMBER.cluster_id)))
        .subquery()
    )
    counts = (
        select(*_summary_columns(members.c))
        .group_by(members.c.cluster_id)
        .having(func.count() >= 2)
        .subquery()
    )
    items = requested.subquery()
    rows = await db.execute(
        select(items.c.article_id, counts).join(counts, counts.c.id == items.c.cluster_id)
    )
    return {row.article_id: ClusterSummary.model_validate(row._mapping) for row in rows}


async def list_clusters(
    db: AsyncSession,
    user: User,
    window: ClusterWindow,
    multi_source_only: bool,
    page: int,
    page_size: int,
) -> Page[ClusterView]:
    members = (
        _member_rows(user)
        .with_only_columns(
            MEMBER.cluster_id,
            MEMBER.is_primary,
            MEMBER.is_near_duplicate,
            Article.id.label("article_id"),
            Article.source_id,
            ARTICLE_TIME.label("article_time"),
            func.coalesce(ArticleEnrichment.title_translated, Article.title).label("title"),
            ArticleEnrichment.one_liner.label("summary"),
            ArticleEnrichment.importance_score.label("importance"),
            func.length(Article.content_text).label("length"),
        )
        .cte()
    ).c
    counts = (
        select(
            *_summary_columns(members),
            func.max(members.importance).label("max_importance"),
            func.min(members.article_time).label("first_seen_at"),
            func.max(members.article_time).label("last_seen_at"),
        )
        .group_by(members.cluster_id)
        .having(
            func.count() >= 2,
            func.max(members.article_time)
            >= datetime.now(UTC) - timedelta(hours=WINDOW_HOURS[window]),
        )
    )
    if multi_source_only:
        counts = counts.having(func.count(func.distinct(members.source_id)) >= 2)
    counts = counts.subquery()
    lead = (
        select(members.cluster_id, members.article_id, members.title, members.summary)
        .distinct(members.cluster_id)
        .order_by(
            members.cluster_id,
            members.is_primary.desc(),
            *_lead_order(
                members.importance,
                members.summary,
                members.length,
                members.article_time,
                members.article_id,
            ),
        )
        .subquery()
    )
    rows = await db.execute(
        select(
            counts,
            lead.c.article_id.label("lead_article_id"),
            lead.c.title,
            lead.c.summary,
            func.count().over().label("total"),
        )
        .select_from(counts)
        .join(lead, lead.c.cluster_id == counts.c.id)
        .order_by(counts.c.source_count.desc(), counts.c.last_seen_at.desc(), counts.c.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = rows.mappings().all()
    total = (
        rows[0]["total"]
        if rows
        else (await db.scalar(select(func.count()).select_from(counts)) if page > 1 else 0)
    )
    return Page(
        items=[ClusterView.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
        has_next=page * page_size < total,
    )


async def cluster_detail(db: AsyncSession, user: User, cluster_id: UUID) -> ClusterDetail:
    rows = (
        await db.execute(
            list_item_fields(_member_rows(user).add_columns(MEMBER))
            .where(MEMBER.cluster_id == cluster_id)
            .order_by(
                MEMBER.is_primary.desc(),
                *_lead_order(
                    ArticleEnrichment.importance_score,
                    ArticleEnrichment.one_liner,
                    func.length(Article.content_text),
                    ARTICLE_TIME,
                    Article.id,
                ),
            )
        )
    ).all()
    if len(rows) < 2:
        raise AppError(404, "NOT_FOUND", "找不到该事件。")
    lead = item_view(rows[0][:4], [])
    lead_is_current = rows[0][4].is_primary
    articles = [
        ClusterArticleView(
            **item_view(row[:4], []).model_dump(),
            similarity=row[4].similarity if lead_is_current else None,
            is_primary=index == 0,
            is_near_duplicate=lead_is_current and row[4].is_near_duplicate,
        )
        for index, row in enumerate(rows)
    ]
    times = [item.published_at or item.fetched_at for item in articles]
    return ClusterDetail(
        id=cluster_id,
        title=lead.title_translated or lead.title,
        summary=lead.one_liner,
        lead_article_id=lead.id,
        articles=articles,
        article_count=len(articles),
        source_count=len({article.source_id for article in articles}),
        collapsed_duplicates=sum(article.is_near_duplicate for article in articles),
        max_importance=max((row[2].importance_score or 0 for row in rows if row[2]), default=0)
        or None,
        first_seen_at=min(times),
        last_seen_at=max(times),
    )


async def related_articles(db: AsyncSession, user: User, article_id: UUID) -> RelatedArticles:
    subject = (
        await db.execute(
            visible_articles(user.id)
            .with_only_columns(Article.embedding, Article.embedding_model, ARTICLE_TIME)
            .where(Article.id == article_id)
        )
    ).one_or_none()
    if subject is None:
        raise AppError(404, "NOT_FOUND", "找不到指定文章，请确认信息源仍在订阅中。")
    embedding, model, article_time = subject
    if embedding is None:
        return RelatedArticles(embedding_available=False, items=[])
    distance = Article.embedding.cosine_distance(embedding)
    rows = await db.execute(
        list_item_fields(article_rows(user).add_columns(distance))
        .where(
            Article.id != article_id,
            Article.embedding.is_not(None),
            Article.embedding_model.is_not_distinct_from(model),
            _in_window(article_time),
            distance <= 1 - RELATED_THRESHOLD,
        )
        .order_by(distance, Article.id)
        .limit(6)
    )
    summaries = await cluster_summaries(db, user.id, [article_id])
    return RelatedArticles(
        embedding_available=True,
        cluster=summaries.get(article_id),
        items=[
            RelatedArticleView(
                **item_view(row[:4], []).model_dump(),
                similarity=_bounded_similarity(1 - row[4]),
            )
            for row in rows
        ],
    )
