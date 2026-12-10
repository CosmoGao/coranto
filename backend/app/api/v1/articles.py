from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from pydantic import Field

from app.core.db import DB
from app.core.errors import AppError
from app.core.security import ReadArticles, WriteArticles
from app.models.sources import UserArticleState
from app.schemas.clusters import RelatedArticles
from app.schemas.reader import (
    ArticleDetail,
    ArticleFilter,
    ArticleListItem,
    ArticleSearchQuery,
    ArticleSearchResult,
    ArticleSort,
    ArticleState,
    ArticleStatePatch,
    ArticleTagPatch,
    ArticleTagView,
    BatchStatePatch,
    EnrichmentBatchProgress,
    EnrichmentBatchReceipt,
    EnrichmentBatchRequest,
    EnrichmentRetry,
    EnrichmentView,
    TranslationView,
)
from app.schemas.sources import Page
from app.services.ai.language import locale_key
from app.services.ai.queue import enqueue_ai
from app.services.ai.quota import Quota
from app.services.ai.translator import get_translation, request_translation, translation_view
from app.services.article_service import (
    article_row,
    enrichment_view,
    item_view,
    list_articles,
    request_enrichment_retry,
    request_manual_enrichment,
    write_states,
)
from app.services.clustering_service import cluster_summaries, related_articles
from app.services.enrichment_batch_service import enrichment_batch_progress, submit_enrichment_batch
from app.services.search_service import search_articles
from app.services.tag_service import article_tags, replace_article_tags

router = APIRouter(prefix="/articles", tags=["articles"])


class ArticleQuery(ArticleFilter):
    sort: ArticleSort = "published_desc"
    page: Annotated[int, Field(ge=1, le=2**31 - 1)] = 1
    page_size: Annotated[int, Field(ge=1, le=100)] = 20


@router.get("")
async def list_items(
    filters: Annotated[ArticleQuery, Query()],
    identity: ReadArticles,
    db: DB,
) -> Page[ArticleListItem]:
    if filters.page_size not in (20, 50, 100):
        raise AppError(422, "VALIDATION_ERROR", "每页条数须为 20、50 或 100。")
    page = await list_articles(
        db,
        identity.user,
        filters,
        filters.sort,
        filters.page,
        filters.page_size,
        can_write=identity.auth_type == "session" or "write:articles" in identity.scopes,
    )
    summaries = await cluster_summaries(db, identity.user.id, [item.id for item in page.items])
    for item in page.items:
        item.cluster = summaries.get(item.id)
    return page


@router.post("/batch-state")
async def batch_state(data: BatchStatePatch, identity: WriteArticles, db: DB) -> dict[str, int]:
    count = await write_states(
        db,
        identity.user,
        data,
        article_ids=data.article_ids,
        filters=data.filters,
    )
    return {"updated": count}


@router.post("/enrichment/retry-batches", status_code=202)
async def retry_enrichment_batch(
    data: EnrichmentBatchRequest, identity: WriteArticles, db: DB, request: Request
) -> EnrichmentBatchReceipt:
    receipt, dispatch = await submit_enrichment_batch(db, identity.user, data.articles)
    await db.commit()
    await enqueue_ai(request.app.state.redis, "enrich", dispatch)
    return receipt


@router.get("/enrichment/retry-batches/{batch_id}")
async def retry_enrichment_batch_progress(
    batch_id: UUID, identity: ReadArticles, db: DB
) -> EnrichmentBatchProgress:
    return await enrichment_batch_progress(db, identity.user, batch_id)


@router.get("/search")
async def search(
    filters: Annotated[ArticleSearchQuery, Query()],
    identity: ReadArticles,
    db: DB,
    request: Request,
) -> ArticleSearchResult:
    state = request.app.state
    return await search_articles(
        db, identity.user, filters, state.settings, Quota(state.sessions, state.settings)
    )


@router.get("/{article_id}")
async def detail(article_id: UUID, identity: ReadArticles, db: DB) -> ArticleDetail:
    row = await article_row(db, identity.user, article_id)
    article, _, enrichment, _ = row
    lang = locale_key(identity.user.preferred_lang)
    translation = await get_translation(db, article_id, lang)
    tags = await article_tags(db, identity.user.id, [article_id])
    summaries = await cluster_summaries(db, identity.user.id, [article_id])
    item = item_view(row, tags.get(article_id, []))
    item.cluster = summaries.get(article_id)
    return ArticleDetail(
        **item.model_dump(),
        original_url=article.original_url,
        author=article.author,
        language=article.language,
        content_markdown=article.content_markdown,
        can_generate_enrichment=(
            identity.auth_type == "session" or "write:articles" in identity.scopes
        )
        and (enrichment is None or enrichment.status == "failed"),
        enrichment=(
            enrichment_view(
                enrichment,
                article.owner_user_id,
                identity.user,
                can_write=identity.auth_type == "session" or "write:articles" in identity.scopes,
            )
            if enrichment
            else None
        ),
        translation=translation_view(article, lang, translation),
    )


@router.post("/{article_id}/enrichment", responses={202: {"model": EnrichmentView}})
async def generate_enrichment(
    article_id: UUID, identity: WriteArticles, db: DB, request: Request, response: Response
) -> EnrichmentView:
    state = request.app.state
    result, dispatch = await request_manual_enrichment(
        db, identity.user, article_id, Quota(state.sessions, state.settings), state.redis
    )
    await db.commit()
    if dispatch:
        await enqueue_ai(state.redis, "enrich", [(article_id, result.target_lang, result.retry_id)])
    if result.status != "completed":
        response.status_code = 202
    return result


@router.post("/{article_id}/enrichment/retry", status_code=202)
async def retry_enrichment(
    article_id: UUID,
    data: EnrichmentRetry,
    identity: WriteArticles,
    db: DB,
    request: Request,
) -> EnrichmentView:
    result = await request_enrichment_retry(db, identity.user, article_id, data.failure_version)
    await db.commit()
    await enqueue_ai(
        request.app.state.redis, "enrich", [(article_id, result.target_lang, result.retry_id)]
    )
    return result


@router.get("/{article_id}/related")
async def related(article_id: UUID, identity: ReadArticles, db: DB) -> RelatedArticles:
    return await related_articles(db, identity.user, article_id)


@router.patch("/{article_id}/state")
async def update_state(
    article_id: UUID,
    data: ArticleStatePatch,
    identity: WriteArticles,
    db: DB,
) -> ArticleState:
    if await write_states(db, identity.user, data, article_ids=[article_id]) == 0:
        raise AppError(404, "NOT_FOUND", "找不到指定文章。")
    state = await db.get(UserArticleState, (identity.user.id, article_id))
    return ArticleState.model_validate(state)


@router.put("/{article_id}/tags")
async def edit_tags(
    article_id: UUID,
    data: ArticleTagPatch,
    identity: WriteArticles,
    db: DB,
) -> list[ArticleTagView]:
    _, _, enrichment, _ = await article_row(db, identity.user, article_id)
    suggestions = enrichment.suggested_tags if enrichment else []
    return await replace_article_tags(db, identity.user.id, article_id, data, suggestions)


@router.post("/{article_id}/translate", responses={202: {"model": TranslationView}})
async def translate_request(
    article_id: UUID,
    identity: WriteArticles,
    db: DB,
    request: Request,
    response: Response,
) -> TranslationView:
    article, *_ = await article_row(db, identity.user, article_id)
    state = request.app.state
    result, dispatch = await request_translation(
        db, article, identity.user, Quota(state.sessions, state.settings)
    )
    await db.commit()
    if dispatch:
        await enqueue_ai(state.redis, "translate", [(article_id, result.target_lang)])
    if result.status in {"pending", "processing"}:
        response.status_code = 202
    return result


@router.get("/{article_id}/translation")
async def translation_status(article_id: UUID, identity: ReadArticles, db: DB) -> TranslationView:
    article, *_ = await article_row(db, identity.user, article_id)
    lang = locale_key(identity.user.preferred_lang)
    return translation_view(article, lang, await get_translation(db, article_id, lang))
