from collections import Counter
from typing import Literal
from uuid import UUID

from sqlalchemy import and_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.accounts import User
from app.models.reader import ArticleEnrichment, EnrichmentRetryBatch, EnrichmentRetryBatchItem
from app.models.sources import Article
from app.schemas.reader import (
    EnrichmentBatchEntry,
    EnrichmentBatchProgress,
    EnrichmentBatchReceipt,
    EnrichmentBatchSelection,
)
from app.services.ai.language import locale_key
from app.services.article_service import (
    ARTICLE_UNAVAILABLE,
    enrichment_billed_scope,
    request_enrichment_retry,
    visible_articles,
)

Batch = EnrichmentRetryBatch
Item = EnrichmentRetryBatchItem
SKIP_REASONS = {
    "completed": ("ALREADY_COMPLETED", "摘要已完成。"),
    "pending": ("ALREADY_PENDING", "摘要已在排队。"),
    "processing": ("ALREADY_PROCESSING", "摘要正在加工。"),
    "failed": ("FAILURE_VERSION_CHANGED", "失败记录已更新，请重新勾选。"),
    "not_requested": ("ENRICHMENT_NOT_REQUESTED", "当前语言没有可补跑的摘要。"),
}


async def submit_enrichment_batch(
    db: AsyncSession, user: User, articles: list[EnrichmentBatchSelection]
) -> tuple[EnrichmentBatchReceipt, list[tuple[UUID, str, UUID]]]:
    batch = Batch(user_id=user.id, target_lang=locale_key(user.preferred_lang))
    db.add(batch)
    await db.flush()

    selected: dict[UUID, UUID] = {}
    for article in articles:
        selected.setdefault(article.article_id, article.failure_version)
    positions = {article_id: position for position, article_id in enumerate(selected, start=1)}

    dispatch = []
    # 各批次按同一顺序认领行，展示时沿用提交顺序。
    for article_id in sorted(selected):
        item = Item(batch_id=batch.id, position=positions[article_id], article_id=article_id)
        try:
            result = await request_enrichment_retry(db, user, article_id, selected[article_id])
        except AppError as error:
            item.outcome = "skipped"
            item.reason_code, item.reason_message = error.code, error.message
            if error.code == "NOT_FOUND":
                item.article_id = None
            elif error.code == "ENRICHMENT_STATE_CHANGED":
                item.reason_code, item.reason_message = SKIP_REASONS[error.details["status"]]
            elif error.code != "ENRICHMENT_RETRY_FORBIDDEN":
                raise
        else:
            item.retry_id = result.retry_id
            dispatch.append((article_id, batch.target_lang, result.retry_id))
        db.add(item)

    receipt = EnrichmentBatchReceipt(
        batch_id=batch.id, queued=len(dispatch), skipped=len(selected) - len(dispatch)
    )
    return receipt, dispatch


async def enrichment_batch_progress(
    db: AsyncSession, user: User, batch_id: UUID
) -> EnrichmentBatchProgress:
    visible = (
        visible_articles(user.id)
        .with_only_columns(Article.id, Article.title, Article.owner_user_id)
        .subquery()
    )
    rows = (
        await db.execute(
            select(
                Batch.target_lang,
                Item,
                visible.c.title,
                visible.c.owner_user_id,
                ArticleEnrichment.status,
            )
            .join(Item, Item.batch_id == Batch.id)
            .outerjoin(visible, visible.c.id == Item.article_id)
            .outerjoin(
                ArticleEnrichment,
                and_(
                    Item.outcome.is_(None),
                    ArticleEnrichment.article_id == Item.article_id,
                    ArticleEnrichment.target_lang == Batch.target_lang,
                    ArticleEnrichment.retry_id == Item.retry_id,
                    ArticleEnrichment.status.in_(("pending", "processing")),
                ),
            )
            .where(Batch.id == batch_id, Batch.user_id == user.id)
            .order_by(Item.position)
        )
    ).all()
    if not rows:
        raise AppError(404, "NOT_FOUND", "找不到指定的摘要补跑批次。")

    counts: Counter[str] = Counter()
    entries = []
    for _, item, title, owner_user_id, live_status in rows:
        status = item.outcome or live_status or "failed"
        counts[status] += 1
        if title is None:
            entry = EnrichmentBatchEntry(
                position=item.position, reason_code="NOT_FOUND", reason_message=ARTICLE_UNAVAILABLE
            )
        else:
            entry = EnrichmentBatchEntry(
                position=item.position,
                article_id=item.article_id,
                title=title,
                billed_scope=enrichment_billed_scope(owner_user_id),
                status=status,
                reason_code=item.reason_code,
                reason_message=item.reason_message,
            )
            if item.outcome is None and live_status is None:
                # 硬删除可能级联移除待处理摘要，避免批次永久停在进行中。
                entry.reason_code, entry.reason_message = "NOT_FOUND", "摘要任务已不可用。"
        entries.append(entry)

    return EnrichmentBatchProgress(
        batch_id=batch_id,
        target_lang=rows[0].target_lang,
        queued=len(entries) - counts["skipped"],
        remaining=counts["pending"] + counts["processing"],
        succeeded=counts["succeeded"],
        failed=counts["failed"],
        skipped=counts["skipped"],
        cancelled=counts["cancelled"],
        entries=entries,
    )


async def finish_enrichment_batch_item(
    db: AsyncSession,
    retry_id: UUID | None,
    outcome: Literal["succeeded", "failed", "cancelled"],
    *,
    reason_code: str | None = None,
    reason_message: str | None = None,
) -> None:
    if retry_id is not None:
        await db.execute(
            update(Item)
            .where(Item.retry_id == retry_id, Item.outcome.is_(None))
            .values(outcome=outcome, reason_code=reason_code, reason_message=reason_message)
        )
