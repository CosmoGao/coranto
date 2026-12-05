import asyncio
import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from arq import Retry
from sqlalchemy import and_, delete, func, or_, select, update

from app.core.errors import AppError
from app.models.providers import LLMQuotaReservation
from app.models.reader import ArticleEnrichment, ArticleTranslation
from app.models.sources import Article, JobRun, Source
from app.services.ai.enricher import enrich
from app.services.ai.provider import LLMClient, default_provider_query
from app.services.ai.queue import (
    ENRICH_RETRIES,
    ENRICH_TIMEOUT,
    TRANSLATE_RETRIES,
    TRANSLATE_TIMEOUT,
    enqueue_ai,
)
from app.services.ai.quota import Quota
from app.services.ai.translator import translate, translation_allowed
from app.services.source_service import article_scope, live_subscription

logger = logging.getLogger(__name__)
RETRIES = {"enrich": ENRICH_RETRIES, "translate": TRANSLATE_RETRIES}
TIMEOUTS = {"enrich": ENRICH_TIMEOUT, "translate": TRANSLATE_TIMEOUT}
MODELS = {"enrich": ArticleEnrichment, "translate": ArticleTranslation}


async def recover_ai_queue_cron(ctx) -> None:
    async with ctx["sessions"]() as db:
        await db.execute(
            delete(LLMQuotaReservation).where(LLMQuotaReservation.expires_at <= func.now())
        )
        await db.commit()
        if await db.scalar(default_provider_query().exists().select()) is not True:
            return
        due = {}
        for kind, model in MODELS.items():
            expired = datetime.now(UTC) - timedelta(seconds=TIMEOUTS[kind] + 15)
            due[kind] = (
                await db.execute(
                    select(model.article_id, model.target_lang)
                    .where(
                        or_(
                            model.status == "pending",
                            and_(model.status == "processing", model.updated_at <= expired),
                        )
                    )
                    .order_by(model.updated_at, model.id)
                    .limit(100),
                )
            ).all()
    for kind, items in due.items():
        await enqueue_ai(ctx["redis"], kind, items)


async def _start(ctx, kind: str, article_id: UUID, target_lang: str):
    model = MODELS[kind]
    now = datetime.now(UTC)
    job_type = f"{kind}_article"
    job_id = ctx.get("job_id", f"{kind}:{article_id}:{target_lang}")
    async with ctx["sessions"]() as db:
        row = await db.scalar(
            select(model)
            .where(model.article_id == article_id, model.target_lang == target_lang)
            .with_for_update()
        )
        if row is None or row.status not in {"pending", "processing"}:
            return None
        if row.status == "processing" and row.updated_at > now - timedelta(
            seconds=TIMEOUTS[kind] + 15
        ):
            return None

        article = await db.scalar(
            select(Article)
            .join(Source, Source.id == Article.source_id)
            .where(
                Article.id == article_id,
                Source.deleted_at.is_(None),
            )
        )
        allowed = article is not None
        if allowed and isinstance(row, ArticleTranslation):
            allowed = await translation_allowed(db, row)
        elif allowed and article.owner_user_id:
            allowed = (
                await db.scalar(
                    select(Article.id).where(
                        Article.id == article_id,
                        article_scope(article.owner_user_id),
                    )
                )
                is not None
            )
        elif allowed:
            allowed = (
                await db.scalar(
                    select(Source.id).where(
                        Source.id == article.source_id,
                        or_(Source.is_pinned_by_admin, live_subscription(Source.id)),
                    )
                )
                is not None
            )
        if not allowed:
            row.status = "failed"
            row.error_code = "NOT_FOUND"
            row.error_message = "任务关联的文章或订阅已不可用。"
            await db.commit()
            return None
        provider = await db.scalar(default_provider_query())
        if provider is None:
            if isinstance(row, ArticleTranslation):
                row.status = "failed"
                row.error_code = "PROVIDER_UNAVAILABLE"
                row.error_message = "请管理员先配置并启用默认模型服务。"
                await db.commit()
            return None
        await db.execute(
            update(JobRun)
            .where(
                JobRun.idempotency_key == job_id,
                JobRun.status == "running",
            )
            .values(status="skipped", finished_at=now, error_code="INTERRUPTED")
        )
        row.status = "processing"
        row.error_code = row.error_message = None
        run = JobRun(
            job_type=job_type,
            idempotency_key=job_id,
            article_id=article_id,
            source_id=article.source_id,
            user_id=(
                row.requested_by_user_id
                if isinstance(row, ArticleTranslation)
                else article.owner_user_id
            ),
            status="running",
            attempt=ctx.get("job_try", 1),
            started_at=now,
        )
        db.add(run)
        await db.commit()
        return row, run, article, provider


async def _process(ctx, kind: str, article_id: str, target_lang: str) -> None:
    started = await _start(ctx, kind, UUID(article_id), target_lang)
    if started is None:
        return
    row, run, article, provider = started
    quota = Quota(ctx["sessions"], ctx["settings"])
    error = None
    retry = None
    try:
        async with asyncio.timeout(TIMEOUTS[kind] - 5):
            client = LLMClient(provider, ctx["settings"], quota)
            if kind == "enrich":
                await enrich(quota, article, row, client, ctx["redis"])
            else:
                await translate(quota, article, row, client)
    except AppError as failure:
        error = failure
    except TimeoutError:
        error = AppError(502, "AI_TIMEOUT", "模型任务超时，可稍后重试。")
    except Exception as failure:
        # 异常对象可能包含响应、用户正文或凭据。
        logger.error("模型任务执行失败", extra={"exception_type": type(failure).__name__})
        error = AppError(502, "AI_FAILED", "模型任务未完成，请重试。")

    async with ctx["sessions"]() as db:
        record = await db.get(MODELS[kind], row.id)
        log = await db.get(JobRun, run.id)
        now = datetime.now(UTC)
        log.finished_at = now
        log.duration_ms = round((now - run.started_at).total_seconds() * 1000)
        log.status = "succeeded" if error is None else "failed"
        if error is not None:
            log.error_code, log.error_summary = error.code, error.message
            if (
                error.status in {502, 503}
                and error.code != "INVALID_MODEL_OUTPUT"
                and run.attempt <= len(RETRIES[kind])
            ):
                retry = RETRIES[kind][run.attempt - 1]
            if record is not None and record.status != "completed":
                record.status = "pending" if retry is not None else "failed"
                if retry is None:
                    record.error_code, record.error_message = error.code, error.message
        await db.commit()
    if retry is not None:
        raise Retry(defer=retry)


async def enrich_article_job(ctx, article_id: str, target_lang: str) -> None:
    await _process(ctx, "enrich", article_id, target_lang)


async def translate_article_job(ctx, article_id: str, target_lang: str) -> None:
    await _process(ctx, "translate", article_id, target_lang)
