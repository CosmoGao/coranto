from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import and_, case, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models.accounts import User
from app.models.sources import Article
from app.schemas.reader import (
    ArticleFilter,
    ArticleSearchHit,
    ArticleSearchQuery,
    ArticleSearchResult,
)
from app.services.ai.provider import LLMClient, default_provider_query, resolve_embedding_provider
from app.services.ai.quota import Quota
from app.services.article_service import (
    _filtered,
    article_rows,
    item_view,
    keyword_query,
    keyword_substrings,
    list_item_fields,
)
from app.services.clustering_service import cluster_summaries
from app.services.tag_service import article_tags

RRF_OFFSET = 60


async def _keyword_candidates(
    db: AsyncSession, user: User, query: ArticleSearchQuery
) -> dict[UUID, float]:
    rank = func.coalesce(func.ts_rank_cd(Article.search_tsv, keyword_query(query.q)), 0.0)
    for match, weight in zip(keyword_substrings(query.q), (4.0, 4.0, 2.0, 1.0), strict=True):
        rank = rank + case((match, weight), else_=0.0)
    rows = await db.execute(
        _filtered(user, query)
        .with_only_columns(Article.id, rank, maintain_column_froms=True)
        .order_by(rank.desc(), Article.fetched_at.desc(), Article.id)
        .limit(query.limit * 2)
    )
    return dict(rows.tuples().all())


async def _semantic_candidates(
    db: AsyncSession,
    user: User,
    query: ArticleSearchQuery,
    settings: Settings,
    quota: Quota,
) -> dict[UUID, float]:
    provider = await resolve_embedding_provider(db, await db.scalar(default_provider_query()))
    if provider is None or not provider.embedding_model:
        raise AppError(503, "EMBEDDING_NOT_CONFIGURED", "尚未配置向量模型。")
    # 查询向量期间释放读取连接，模型配额服务通过自己的事务记账。
    await db.commit()
    try:
        vector = await LLMClient(provider, settings, quota).embed(query.q, user.id)
    except AppError as error:
        if error.code == "SSRF_BLOCKED":
            raise AppError(502, "PROVIDER_UNAVAILABLE", "向量模型服务暂不可用。") from None
        raise
    filters = ArticleFilter.model_validate(
        query.model_dump(include=set(ArticleFilter.model_fields) - {"q"})
    )
    distance = Article.embedding.cosine_distance(vector)
    rows = await db.execute(
        _filtered(
            user,
            filters,
            match=and_(
                Article.embedding.is_not(None),
                Article.embedding_model == provider.embedding_model,
                distance <= 1 - query.min_similarity,
            ),
        )
        .with_only_columns(Article.id, 1 - distance, maintain_column_froms=True)
        .order_by(distance, Article.fetched_at.desc(), Article.id)
        .limit(query.limit * 2)
    )
    return dict(rows.tuples().all())


def _fuse(keyword: Iterable[UUID], semantic: Iterable[UUID]) -> dict[UUID, float]:
    scores: dict[UUID, float] = {}
    for candidates in (keyword, semantic):
        for rank, article_id in enumerate(candidates, start=1):
            scores[article_id] = scores.get(article_id, 0.0) + 1 / (RRF_OFFSET + rank)
    return dict(sorted(scores.items(), key=lambda item: (-item[1], item[0])))


async def search_articles(
    db: AsyncSession,
    user: User,
    query: ArticleSearchQuery,
    settings: Settings,
    quota: Quota,
) -> ArticleSearchResult:
    mode = query.mode
    semantic: dict[UUID, float] = {}
    fallback_reason = None
    if mode != "keyword":
        try:
            semantic = await _semantic_candidates(db, user, query, settings, quota)
        except AppError as error:
            if mode != "hybrid" or error.status not in {429, 502, 503}:
                raise
            mode = "keyword"
            fallback_reason = error.code
    keyword = await _keyword_candidates(db, user, query) if mode != "semantic" else {}
    scores = _fuse(keyword, semantic) if mode == "hybrid" else keyword or semantic
    result = ArticleSearchResult(
        items=[],
        mode_used=mode,
        semantic_available=mode != "keyword",
        fallback_reason=fallback_reason,
    )
    ids = list(scores)[: query.limit]
    if not ids:
        return result
    rows = (await db.execute(list_item_fields(article_rows(user).where(Article.id.in_(ids))))).all()
    by_id = {row[0].id: row for row in rows}
    tags = await article_tags(db, user.id, list(by_id))
    clusters = await cluster_summaries(db, user.id, list(by_id))
    for article_id in ids:
        if article_id not in by_id:
            continue
        item = item_view(by_id[article_id], tags.get(article_id, []))
        item.cluster = clusters.get(article_id)
        result.items.append(
            ArticleSearchHit(
                **item.model_dump(),
                match_type=(
                    "hybrid"
                    if article_id in keyword and article_id in semantic
                    else "keyword"
                    if article_id in keyword
                    else "semantic"
                ),
                score=scores[article_id],
                semantic_similarity=semantic.get(article_id),
            )
        )
    return result
