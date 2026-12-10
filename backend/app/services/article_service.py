from datetime import datetime
from uuid import UUID

from arq.connections import ArqRedis
from redis.exceptions import RedisError
from sqlalchemy import (
    Boolean,
    DateTime,
    Text,
    and_,
    func,
    literal,
    literal_column,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, load_only
from sqlalchemy.sql import ColumnElement
from uuid6 import uuid7

from app.core.errors import AppError
from app.core.security import RATE_LIMIT_SCRIPT
from app.models.accounts import User
from app.models.clusters import EventClusterArticle
from app.models.reader import ArticleEnrichment, ArticleTag, BasketItem, Tag
from app.models.sources import Article, Source, Subscription, UserArticleState
from app.schemas.reader import (
    ArticleFilter,
    ArticleListItem,
    ArticleSort,
    ArticleState,
    ArticleStatePatch,
    EnrichmentBilledScope,
    EnrichmentSummary,
    EnrichmentView,
    date_boundary,
)
from app.schemas.sources import Page
from app.services.ai.language import locale_key
from app.services.ai.provider import default_provider
from app.services.ai.quota import Charge, Quota
from app.services.source_service import article_scope, source_scope
from app.services.tag_service import article_tags

S = UserArticleState
ARTICLE_UNAVAILABLE = "找不到指定文章，请确认信息源仍在订阅中。"


def _not_found() -> AppError:
    return AppError(404, "NOT_FOUND", ARTICLE_UNAVAILABLE)


def visible_articles(user_id: UUID):
    return (
        select(Article)
        .join(Source, Source.id == Article.source_id)
        .join(
            Subscription,
            and_(
                Subscription.user_id == user_id,
                Subscription.source_id == Article.source_id,
                Subscription.deleted_at.is_(None),
            ),
        )
        .where(article_scope(user_id), source_scope(user_id), Source.deleted_at.is_(None))
    )


def article_rows(user: User):
    return (
        visible_articles(user.id)
        .add_columns(
            func.coalesce(Subscription.custom_title, Source.title).label("source_title"),
            ArticleEnrichment,
            S,
        )
        .outerjoin(
            ArticleEnrichment,
            and_(
                ArticleEnrichment.article_id == Article.id,
                ArticleEnrichment.target_lang == locale_key(user.preferred_lang),
            ),
        )
        .outerjoin(S, and_(S.user_id == user.id, S.article_id == Article.id))
    )


def list_item_fields(query):
    return query.options(
        load_only(
            Article.id,
            Article.source_id,
            Article.title,
            Article.published_at,
            Article.fetched_at,
        )
    )


def _article_tag_ids(user_id: UUID):
    return (
        select(ArticleTag.tag_id)
        .join(Tag, Tag.id == ArticleTag.tag_id)
        .where(
            ArticleTag.article_id == Article.id,
            ArticleTag.user_id == user_id,
            Tag.user_id == user_id,
        )
        .correlate(Article)
    )


def article_tags_match(user_id: UUID, tag_ids: list[UUID], tag_mode: str):
    included_ids = set(tag_ids)
    matching = _article_tag_ids(user_id).where(Tag.id.in_(included_ids))
    if tag_mode == "and":
        count = matching.with_only_columns(func.count(), maintain_column_froms=True)
        return count.scalar_subquery() == len(included_ids)
    return matching.exists()


def keyword_query(term: str):
    return func.plainto_tsquery(literal_column("'simple'::regconfig"), term)


def keyword_substrings(term: str):
    return tuple(
        column.icontains(term, autoescape=True)
        for column in (
            Article.title,
            ArticleEnrichment.title_translated,
            ArticleEnrichment.one_liner,
            Article.content_text,
        )
    )


def _filtered(
    user: User,
    filters: ArticleFilter,
    *,
    date_window: tuple[datetime, datetime] | None = None,
    match: ColumnElement[bool] | None = None,
):
    query = article_rows(user)
    if filters.source_id:
        query = query.where(Article.source_id.in_(filters.source_id))
    if filters.group_id:
        query = query.where(Subscription.group_id == filters.group_id)
    if filters.tag_ids:
        query = query.where(article_tags_match(user.id, filters.tag_ids, filters.tag_mode))
    if filters.exclude_tag_ids:
        tagged = _article_tag_ids(user.id)
        query = query.where(~tagged.where(Tag.id.in_(filters.exclude_tag_ids)).exists())
    date_column = (
        Article.published_at if filters.date_field == "published_at" else Article.fetched_at
    )
    if date_window is not None:
        query = query.where(date_column.between(*date_window))
    if filters.date_from:
        query = query.where(date_column >= date_boundary(filters.date_from))
    if filters.date_to:
        query = query.where(date_column <= date_boundary(filters.date_to, end=True))
    if filters.is_read is not None:
        query = query.where(S.is_read.is_(True) if filters.is_read else S.is_read.is_not(True))
    if filters.is_starred is not None:
        query = query.where(
            S.is_starred.is_(True) if filters.is_starred else S.is_starred.is_not(True)
        )
    if filters.min_importance is not None:
        query = query.where(ArticleEnrichment.importance_score >= filters.min_importance)
    if filters.enrichment_status is not None:
        query = query.where(ArticleEnrichment.status == filters.enrichment_status)
    if filters.in_basket is not None:
        in_basket = (
            select(BasketItem.id)
            .where(BasketItem.article_id == Article.id, BasketItem.user_id == user.id)
            .exists()
        )
        query = query.where(in_basket if filters.in_basket else ~in_basket)
    if term := filters.q.strip():
        query = query.where(
            or_(Article.search_tsv.op("@@")(keyword_query(term)), *keyword_substrings(term))
        )
    if match is not None:
        query = query.where(match)
    if filters.dedupe_clusters:
        matches = query.with_only_columns(Article.id).cte()
        duplicate = EventClusterArticle
        primary = aliased(EventClusterArticle)
        # 仅当主报道仍在筛选结果中，才折叠其近重报道。
        query = query.where(
            ~select(duplicate.article_id)
            .join(
                primary,
                and_(
                    primary.cluster_id == duplicate.cluster_id,
                    primary.user_id == duplicate.user_id,
                    primary.is_primary,
                ),
            )
            .where(
                duplicate.user_id == user.id,
                duplicate.article_id == Article.id,
                duplicate.is_near_duplicate,
                ~duplicate.is_primary,
                primary.article_id.in_(select(matches.c.id)),
            )
            .exists()
        )
    return query


async def article_row(db: AsyncSession, user: User, article_id: UUID):
    row = (await db.execute(article_rows(user).where(Article.id == article_id))).one_or_none()
    if row is None:
        raise _not_found()
    return row


def _can_retry_enrichment(owner_user_id: UUID | None, user: User) -> bool:
    if owner_user_id is not None:
        return owner_user_id == user.id
    return user.role == "admin"


def enrichment_billed_scope(owner_user_id: UUID | None) -> EnrichmentBilledScope:
    return "user" if owner_user_id is not None else "system_shared"


def _enrichment_summary(
    row: ArticleEnrichment, owner_user_id: UUID | None, user: User, *, can_write: bool
) -> EnrichmentSummary:
    failed = row.status == "failed"
    retry_scope = enrichment_billed_scope(owner_user_id)
    billed_scope = "user" if row.trigger_mode == "manual" else retry_scope
    return EnrichmentSummary(
        status=row.status,
        billed_scope=billed_scope,
        retry_billed_scope=retry_scope if failed and billed_scope != retry_scope else None,
        failure_version=(row.retry_id or row.id) if failed else None,
        can_retry=failed and can_write and _can_retry_enrichment(owner_user_id, user),
    )


def enrichment_view(
    row: ArticleEnrichment, owner_user_id: UUID | None, user: User, *, can_write: bool = True
) -> EnrichmentView:
    failed = row.status == "failed"
    retry_in_progress = row.retry_id is not None and row.status in {"pending", "processing"}
    message = row.error_message or "摘要加工失败。"
    summary = _enrichment_summary(row, owner_user_id, user, can_write=can_write)
    return EnrichmentView(
        **summary.model_dump(),
        target_lang=row.target_lang,
        title_translated=row.title_translated,
        one_liner=row.one_liner,
        key_points=row.key_points,
        suggested_tags=row.suggested_tags,
        importance_score=row.importance_score,
        error_code=row.error_code if failed else None,
        error_message=message if failed else None,
        previous_error_message=row.error_message if retry_in_progress else None,
        retry_id=row.retry_id,
    )


async def request_manual_enrichment(
    db: AsyncSession, user: User, article_id: UUID, quota: Quota, redis: ArqRedis
) -> tuple[EnrichmentView, bool]:
    article = await db.scalar(visible_articles(user.id).where(Article.id == article_id))
    if article is None:
        raise _not_found()
    lang = locale_key(user.preferred_lang)
    retry_id = uuid7()
    while True:
        inserted = await db.scalar(
            insert(ArticleEnrichment)
            .values(
                article_id=article_id,
                target_lang=lang,
                status="pending",
                trigger_mode="manual",
                retry_id=retry_id,
                requested_by_user_id=user.id,
            )
            .on_conflict_do_nothing(index_elements=["article_id", "target_lang"])
            .returning(ArticleEnrichment)
        )
        if inserted is not None:
            row = inserted
            break
        row = await db.scalar(
            select(ArticleEnrichment)
            .where(
                ArticleEnrichment.article_id == article_id,
                ArticleEnrichment.target_lang == lang,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        # 与自动队列清理竞争时，冲突行可能已被删除，可以重新插入。
        if row is not None:
            if row.status != "failed":
                return enrichment_view(row, article.owner_user_id, user), False
            break
    provider = await default_provider(db)
    await quota.check(
        Charge(provider.id, provider.light_model, "enrich", "light", user.id, article_id)
    )
    try:
        count = await redis.eval(RATE_LIMIT_SCRIPT, 1, f"coranto:manual-enrich:{user.id}", 60)
    except RedisError:
        raise AppError(503, "SERVICE_UNAVAILABLE", "限频服务暂不可用，请稍后重试。") from None
    if count > 20:
        raise AppError(
            429, "RATE_LIMITED", "生成请求过于频繁，请稍后再试。", headers={"Retry-After": "60"}
        )
    row.status = "pending"
    row.trigger_mode = "manual"
    row.requested_by_user_id = user.id
    row.retry_id = retry_id
    return enrichment_view(row, article.owner_user_id, user), True


async def request_enrichment_retry(
    db: AsyncSession, user: User, article_id: UUID, failure_version: UUID
) -> EnrichmentView:
    # 写入时仍需满足当前可见性与归属。失败版本沿用行 ID，直至首次显式重试。
    allowed = Article.owner_user_id == user.id
    if user.role == "admin":
        allowed = or_(allowed, Article.owner_user_id.is_(None))
    visible = (
        visible_articles(user.id)
        .where(Article.id == article_id, allowed)
        .with_only_columns(Article.id, Article.owner_user_id)
        .subquery()
    )
    accepted = (
        await db.execute(
            update(ArticleEnrichment)
            .where(
                ArticleEnrichment.article_id == visible.c.id,
                ArticleEnrichment.target_lang == locale_key(user.preferred_lang),
                ArticleEnrichment.status == "failed",
                func.coalesce(ArticleEnrichment.retry_id, ArticleEnrichment.id) == failure_version,
            )
            .values(
                status="pending", retry_id=uuid7(), trigger_mode="auto", requested_by_user_id=None
            )
            .returning(ArticleEnrichment, visible.c.owner_user_id)
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    if accepted is not None:
        row, owner_user_id = accepted
        return enrichment_view(row, owner_user_id, user)
    current = (
        await db.execute(
            article_rows(user)
            .where(Article.id == article_id)
            .with_only_columns(Article.owner_user_id, ArticleEnrichment.status)
        )
    ).one_or_none()
    if current is None:
        raise _not_found()
    owner_user_id, status = current
    if not _can_retry_enrichment(owner_user_id, user):
        raise AppError(403, "ENRICHMENT_RETRY_FORBIDDEN", "你没有重试这篇文章摘要的权限。")
    raise AppError(
        409,
        "ENRICHMENT_STATE_CHANGED",
        "摘要状态已变化，请查看当前状态后再试。",
        details={"status": status or "not_requested"},
    )


def item_view(row, tags) -> ArticleListItem:
    article, source_title, enriched, state = row
    return ArticleListItem(
        id=article.id,
        source_id=article.source_id,
        source_title=source_title,
        title=article.title,
        title_translated=enriched.title_translated if enriched else None,
        one_liner=enriched.one_liner if enriched else None,
        importance_score=enriched.importance_score if enriched else None,
        published_at=article.published_at,
        fetched_at=article.fetched_at,
        state=ArticleState.model_validate(state) if state else ArticleState(),
        tags=tags,
    )


async def list_articles(
    db: AsyncSession,
    user: User,
    filters: ArticleFilter,
    sort: ArticleSort,
    page: int,
    page_size: int,
    *,
    can_write: bool = False,
) -> Page[ArticleListItem]:
    query = _filtered(user, filters)
    published = func.coalesce(Article.published_at, Article.fetched_at).desc()
    orders = {
        "published_desc": (published,),
        "fetched_desc": (Article.fetched_at.desc(),),
        "importance_desc": (ArticleEnrichment.importance_score.desc().nulls_last(), published),
    }
    total = await db.scalar(query.with_only_columns(func.count(), maintain_column_froms=True)) or 0
    rows = (
        await db.execute(
            list_item_fields(query)
            .options(load_only(Article.owner_user_id))
            .order_by(*orders[sort], Article.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    tags = await article_tags(db, user.id, [article.id for article, *_ in rows])
    items = []
    for row in rows:
        article, _, enriched, _ = row
        item = item_view(row, tags.get(article.id, []))
        if enriched is not None:
            item.enrichment_summary = _enrichment_summary(
                enriched, article.owner_user_id, user, can_write=can_write
            )
        items.append(item)
    return Page(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        has_next=page * page_size < total,
    )


def _state_write(user_id: UUID, ids, data: ArticleStatePatch):
    fields = ["user_id", "article_id", "updated_at"]
    values = [literal(user_id), Article.id, func.now()]
    changes = {"updated_at": func.now()}
    if data.is_read is not None:
        fields.extend(("is_read", "read_at"))
        values.extend(
            (
                literal(data.is_read, Boolean),
                func.now() if data.is_read else literal(None, DateTime),
            )
        )
        changes["is_read"] = data.is_read
        if data.is_read:
            changes["read_at"] = func.coalesce(S.read_at, func.now())
    if data.is_starred is not None:
        fields.extend(("is_starred", "starred_at"))
        values.extend(
            (
                literal(data.is_starred, Boolean),
                func.now() if data.is_starred else literal(None, DateTime),
            )
        )
        changes["is_starred"] = data.is_starred
        changes["starred_at"] = func.coalesce(S.starred_at, func.now()) if data.is_starred else None
    if "note" in data.model_fields_set:
        fields.append("note")
        values.append(literal(data.note, Text))
        changes["note"] = data.note
    return (
        insert(S)
        .from_select(fields, ids.with_only_columns(*values).order_by(Article.id))
        .on_conflict_do_update(
            index_elements=["user_id", "article_id"],
            set_=changes,
        )
    )


async def write_states(
    db: AsyncSession,
    user: User,
    data: ArticleStatePatch,
    *,
    article_ids: list[UUID] | None = None,
    filters: ArticleFilter | None = None,
) -> int:
    ids = _filtered(user, filters or ArticleFilter())
    if article_ids is not None:
        selections = set(article_ids)
        ids = ids.where(Article.id.in_(selections))
        found = await db.scalar(ids.with_only_columns(func.count(), maintain_column_froms=True))
        if found != len(selections):
            raise _not_found()
    # 一次只写当前查询可见的文章，且只更新调用方明确修改的阅读态字段。
    result = await db.execute(_state_write(user.id, ids, data))
    await db.commit()
    return result.rowcount
