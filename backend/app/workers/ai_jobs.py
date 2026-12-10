import asyncio
import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from arq import Retry
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.orm import undefer

from app.core.errors import AppError
from app.models.providers import LLMQuotaReservation, LLMUsageLog
from app.models.reader import ArticleEnrichment, ArticleTranslation
from app.models.sources import Article, JobRun, Source
from app.services.ai.embedder import (
    EMBED_SKIP_CODES,
    completed_enrichments,
    embedding_input,
    in_flight_enrichments,
)
from app.services.ai.enricher import active_enrichment_claim, enrich
from app.services.ai.provider import LLMClient, default_provider_query, resolve_embedding_provider
from app.services.ai.queue import (
    EMBED_RETRIES,
    EMBED_TIMEOUT,
    ENRICH_RETRIES,
    ENRICH_TIMEOUT,
    TRANSLATE_RETRIES,
    TRANSLATE_TIMEOUT,
    ai_job_id,
    enqueue_ai,
    enqueue_embeddings,
)
from app.services.ai.quota import Quota
from app.services.ai.translator import translate, translation_allowed
from app.services.clustering_service import cluster_for_subscribers
from app.services.enrichment_batch_service import finish_enrichment_batch_item
from app.services.source_service import article_scope, live_subscription
from app.services.system_settings_service import (
    cancel_pending_auto,
    effective_auto_enrich,
    global_auto_enrich,
)

logger = logging.getLogger(__name__)
RETRIES = {"enrich": ENRICH_RETRIES, "translate": TRANSLATE_RETRIES}
HTTP_TIMEOUTS = {"enrich": 90, "translate": 180}
CLI_TIMEOUTS = {"enrich": ENRICH_TIMEOUT, "translate": TRANSLATE_TIMEOUT}
MODELS = {"enrich": ArticleEnrichment, "translate": ArticleTranslation}
EMBED_JOB = "embed_article"
EMBED_CLAIM_TTL = timedelta(seconds=EMBED_TIMEOUT + 15)


def _running_embeddings(article_id):
    return (
        JobRun.article_id == article_id,
        JobRun.job_type == EMBED_JOB,
        JobRun.status == "running",
    )


def _embeddable_articles():
    return (
        select(Article)
        .join(Source, Source.id == Article.source_id)
        .where(
            Source.deleted_at.is_(None),
            or_(
                and_(
                    Article.visibility == "shared",
                    Source.visibility == "shared",
                    or_(
                        Source.is_pinned_by_admin,
                        live_subscription(Article.source_id).correlate(Article),
                    ),
                ),
                and_(
                    Article.visibility == "private",
                    Source.visibility == "private",
                    Source.owner_user_id == Article.owner_user_id,
                    article_scope(Article.owner_user_id),
                ),
            ),
        )
    )


async def recover_ai_queue_cron(ctx) -> None:
    async with ctx["sessions"]() as db:
        await db.execute(
            delete(LLMQuotaReservation).where(LLMQuotaReservation.expires_at <= func.now())
        )
        # 超出最长单次 CLI 调用（600 秒）和结算宽限仍未结束的记录来自中断的进程。
        await db.execute(
            update(LLMUsageLog)
            .where(
                LLMUsageLog.status == "running",
                LLMUsageLog.created_at < datetime.now(UTC) - timedelta(minutes=12),
            )
            .values(status="error")
        )
        enabled = await global_auto_enrich(db, lock=True)
        disabled_modes = ["disabled"] if enabled else ["disabled", "inherit"]
        await cancel_pending_auto(db, Source.auto_enrich_mode.in_(disabled_modes))
        await db.commit()
        provider = await db.scalar(default_provider_query())
        embeds = []
        embedding = await resolve_embedding_provider(db, provider)
        if embedding:
            running = select(JobRun.id).where(
                *_running_embeddings(Article.id),
                JobRun.started_at > datetime.now(UTC) - EMBED_CLAIM_TTL,
            )
            embeds = (
                await db.scalars(
                    _embeddable_articles()
                    .with_only_columns(Article.id)
                    .where(
                        or_(
                            Article.embedding.is_not(None),
                            completed_enrichments().exists(),
                            ~in_flight_enrichments().exists(),
                        ),
                        or_(
                            Article.embedding_status == "pending",
                            and_(Article.embedding_status == "processing", ~running.exists()),
                            and_(
                                Article.embedding_status == "skipped",
                                Article.embedding_model.is_distinct_from(embedding.embedding_model),
                            ),
                        ),
                    )
                    .order_by(Article.fetched_at.desc(), Article.id.desc())
                    .limit(100)
                )
            ).all()
        due = {}
        for kind, model in MODELS.items():
            active_cli = (
                select(JobRun.id)
                .where(
                    JobRun.article_id == model.article_id,
                    JobRun.job_type == f"{kind}_article",
                    JobRun.status == "running",
                    JobRun.cli_deadline > func.now(),
                )
                .exists()
            )
            if provider is None and model is ArticleTranslation:
                continue
            query = select(model.article_id, model.target_lang)
            if model is ArticleEnrichment:
                query = query.add_columns(model.retry_id)
                if provider is None:
                    query = query.where(
                        or_(model.retry_id.is_not(None), model.status == "processing")
                    )
            expired = datetime.now(UTC) - timedelta(seconds=HTTP_TIMEOUTS[kind] + 15)
            due[kind] = (
                (
                    await db.execute(
                        query.where(
                            or_(
                                model.status == "pending",
                                and_(
                                    model.status == "processing",
                                    model.updated_at <= expired,
                                    ~active_cli,
                                ),
                            )
                        )
                        .order_by(model.updated_at, model.id)
                        .limit(100),
                    )
                )
                .tuples()
                .all()
            )
    for kind, items in due.items():
        await enqueue_ai(ctx["redis"], kind, items)
    await enqueue_embeddings(ctx["redis"], embeds)


async def _start(ctx, kind: str, article_id: UUID, target_lang: str, retry_id: UUID | None):
    model = MODELS[kind]
    job_type = f"{kind}_article"
    key = ai_job_id(kind, article_id, target_lang, retry_id)
    job_id = key if model is ArticleEnrichment else ctx.get("job_id", key)
    query = select(model).where(model.article_id == article_id, model.target_lang == target_lang)
    if model is ArticleEnrichment:
        query = query.where(model.retry_id == retry_id)
    async with ctx["sessions"]() as db:
        # 源策略更新先锁源再清理摘要。认领采用相同顺序，避免写入 JobRun 外键时互等。
        snapshot = (
            await db.execute(
                select(Article, Source.auto_enrich_mode)
                .join(Source, Source.id == Article.source_id)
                .where(Article.id == article_id, Source.deleted_at.is_(None))
                .with_for_update(of=Source, read=True)
            )
        ).one_or_none()
        article, mode = snapshot or (None, None)
        row = await db.scalar(query.with_for_update())
        if row is None or row.status not in {"pending", "processing"}:
            return None
        now = datetime.now(UTC)
        if row.status == "processing" and row.updated_at > now - timedelta(
            seconds=HTTP_TIMEOUTS[kind] + 15
        ):
            return None

        if row.status == "processing" and await db.scalar(
            select(JobRun.id)
            .where(
                JobRun.idempotency_key == job_id,
                JobRun.status == "running",
                JobRun.cli_deadline > now,
            )
            .limit(1)
        ):
            return None
        await db.execute(
            update(JobRun)
            .where(JobRun.idempotency_key == job_id, JobRun.status == "running")
            .values(status="skipped", finished_at=now, error_code="INTERRUPTED")
        )
        if (
            isinstance(row, ArticleEnrichment)
            and row.trigger_mode == "auto"
            and retry_id is None
            and article
        ):
            if not effective_auto_enrich(await global_auto_enrich(db), mode):
                await db.delete(row)
                await db.commit()
                return None
        allowed = article is not None
        if allowed and isinstance(row, ArticleTranslation):
            allowed = await translation_allowed(db, row)
        elif allowed and isinstance(row, ArticleEnrichment) and row.trigger_mode == "manual":
            allowed = (
                row.requested_by_user_id is not None
                and await db.scalar(
                    select(Article.id).where(
                        Article.id == article.id, article_scope(row.requested_by_user_id)
                    )
                )
                is not None
            )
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
            await finish_enrichment_batch_item(
                db, retry_id, "failed", reason_code=row.error_code, reason_message=row.error_message
            )
            await db.commit()
            return None
        provider = await db.scalar(default_provider_query())
        if provider is None:
            if isinstance(row, ArticleTranslation) or retry_id is not None:
                row.status = "failed"
                row.error_code = "PROVIDER_UNAVAILABLE"
                row.error_message = "请管理员先配置并启用默认模型服务。"
                await finish_enrichment_batch_item(
                    db,
                    retry_id,
                    "failed",
                    reason_code=row.error_code,
                    reason_message=row.error_message,
                )
            else:
                row.status = "pending"
            await db.commit()
            return None
        row.status = "processing"
        row.updated_at = now
        if retry_id is None:
            row.error_code = row.error_message = None
        cli_deadline = None
        if provider.cli_engine:
            timeout = max(
                CLI_TIMEOUTS[kind], provider.cli_config_json.get("timeout_seconds", 180) + 60
            )
            cli_deadline = now + timedelta(seconds=timeout + 15)
        run = JobRun(
            cli_deadline=cli_deadline,
            job_type=job_type,
            idempotency_key=job_id,
            article_id=article_id,
            source_id=article.source_id,
            user_id=(
                row.requested_by_user_id
                if isinstance(row, ArticleTranslation) or row.trigger_mode == "manual"
                else article.owner_user_id
            ),
            status="running",
            attempt=ctx.get("job_try", 1),
            started_at=now,
        )
        db.add(run)
        await db.commit()
        return row, run, article, provider


async def _process(
    ctx, kind: str, article_id: str, target_lang: str, retry_id: UUID | None = None
) -> None:
    started = await _start(ctx, kind, UUID(article_id), target_lang, retry_id)
    if started is None:
        return
    row, run, article, provider = started
    quota = Quota(ctx["sessions"], ctx["settings"])
    error = None
    retry = None
    applied = True
    try:
        timeout = (
            (run.cli_deadline - run.started_at).total_seconds() - 15
            if run.cli_deadline
            else HTTP_TIMEOUTS[kind]
        )
        async with asyncio.timeout(timeout - 5):
            client = LLMClient(provider, ctx["settings"], quota)
            if kind == "enrich":
                applied = await enrich(quota, article, row, client, ctx["redis"])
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
        record = None
        if error is not None:
            record = (
                await db.scalar(active_enrichment_claim(row))
                if isinstance(row, ArticleEnrichment)
                else await db.get(ArticleTranslation, row.id)
            )
        log = await db.get(JobRun, run.id, with_for_update=True)
        if log.status != "running":
            return
        now = datetime.now(UTC)
        log.finished_at = now
        log.duration_ms = round((now - run.started_at).total_seconds() * 1000)
        if not applied or (error is not None and kind == "enrich" and record is None):
            log.status = "skipped"
            log.error_code = "INTERRUPTED"
        elif error is None:
            log.status = "succeeded"
        else:
            log.status = "failed"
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
                    await finish_enrichment_batch_item(
                        db, retry_id, "failed", reason_code=error.code, reason_message=error.message
                    )
        await db.commit()
    if retry is not None:
        raise Retry(defer=retry)


async def enrich_article_job(
    ctx, article_id: str, target_lang: str, retry_id: str | None = None
) -> None:
    await _process(ctx, "enrich", article_id, target_lang, UUID(retry_id) if retry_id else None)


async def translate_article_job(ctx, article_id: str, target_lang: str) -> None:
    await _process(ctx, "translate", article_id, target_lang)


async def _start_embedding(ctx, article_id: UUID):
    async with ctx["sessions"]() as db:
        article = await db.scalar(
            _embeddable_articles()
            .where(Article.id == article_id)
            .options(undefer(Article.embedding))
            .with_for_update(of=Article, key_share=True)
        )
        if article is None or article.embedding_status in {"completed", "failed"}:
            return None

        now = datetime.now(UTC)
        running = _running_embeddings(article_id)
        if await db.scalar(
            select(JobRun.id).where(*running, JobRun.started_at > now - EMBED_CLAIM_TTL).limit(1)
        ):
            return None
        provider = await db.scalar(default_provider_query())
        provider = await resolve_embedding_provider(db, provider)
        model = provider.embedding_model if provider else None
        value = None
        if article.embedding is None:
            if article.embedding_status == "skipped" and article.embedding_model == model:
                return None
            if model is None:
                article.embedding_status = "skipped"
                article.embedding_model = None
            else:
                value = await embedding_input(db, article)
                if value is None:
                    if not await db.scalar(
                        select(ArticleEnrichment.id)
                        .where(
                            ArticleEnrichment.article_id == article.id,
                            ArticleEnrichment.status.in_(("pending", "processing", "completed")),
                        )
                        .limit(1)
                    ):
                        article.embedding_status = "skipped"
                        article.embedding_model = model
                        await db.commit()
                    return None
                article.embedding_model = model

        await db.execute(
            update(JobRun)
            .where(*running)
            .values(status="skipped", finished_at=now, error_code="INTERRUPTED")
        )
        if article.embedding is None and model is None:
            await db.commit()
            return None
        article.embedding_status = "processing"
        run = JobRun(
            job_type=EMBED_JOB,
            idempotency_key=ctx.get("job_id", f"embed:{article_id}"),
            article_id=article.id,
            source_id=article.source_id,
            user_id=article.owner_user_id,
            status="running",
            attempt=ctx.get("job_try", 1),
            started_at=now,
        )
        db.add(run)
        await db.commit()
        return article, run, provider, value


async def _store_embedding(ctx, article_id: UUID, run_id: UUID, vector: list[float]) -> None:
    async with ctx["sessions"]() as db:
        article = await db.get(Article, article_id, with_for_update={"key_share": True})
        run = await db.get(JobRun, run_id)
        if article is not None and run.status == "running":
            article.embedding = vector
            article.embedded_at = datetime.now(UTC)
            await db.commit()


async def _finish_embedding(ctx, article_id: UUID, run_id: UUID, error: AppError | None = None):
    async with ctx["sessions"]() as db:
        article = await db.get(
            Article,
            article_id,
            options=[undefer(Article.embedding)],
            with_for_update={"key_share": True},
        )
        run = await db.get(JobRun, run_id)
        if run.status != "running":
            return None
        retry = None
        if article is None:
            error = AppError(404, "NOT_FOUND", "任务关联的文章已不可用。")
        if error is None:
            await cluster_for_subscribers(db, article)
            article.embedding_status = "completed"
            run.status = "succeeded"
        else:
            run.error_code, run.error_summary = error.code, error.message
            run.status = "failed"
            if article is not None:
                if error.code in EMBED_SKIP_CODES:
                    article.embedding_status = "skipped"
                    run.status = "skipped"
                elif (
                    error.status in {502, 503}
                    and error.code != "INVALID_MODEL_OUTPUT"
                    and run.attempt <= len(EMBED_RETRIES)
                ):
                    retry = EMBED_RETRIES[run.attempt - 1]
                    article.embedding_status = "pending"
                else:
                    article.embedding_status = "failed"
        now = datetime.now(UTC)
        run.finished_at = now
        run.duration_ms = round((now - run.started_at).total_seconds() * 1000)
        await db.commit()
        return retry


async def embed_article_job(ctx, article_id: str) -> None:
    started = await _start_embedding(ctx, UUID(article_id))
    if started is None:
        return
    article, run, provider, value = started
    try:
        async with asyncio.timeout(EMBED_TIMEOUT - 5):
            if value is not None:
                client = LLMClient(
                    provider, ctx["settings"], Quota(ctx["sessions"], ctx["settings"])
                )
                vector = await client.embed(
                    value, article.owner_user_id, article.id, source_id=article.source_id
                )
                # 先提交向量。归簇失败重试时复用落库结果，避免再次调用模型。
                await _store_embedding(ctx, article.id, run.id, vector)
            await _finish_embedding(ctx, article.id, run.id)
        return
    except AppError as failure:
        error = failure
    except TimeoutError:
        error = AppError(502, "AI_TIMEOUT", "向量任务超时，可稍后重试。")
    except Exception as failure:
        logger.error("向量任务执行失败", extra={"exception_type": type(failure).__name__})
        error = AppError(502, "AI_FAILED", "向量任务未完成，请重试。")
    retry = await _finish_embedding(ctx, article.id, run.id, error)
    if retry is not None:
        raise Retry(defer=retry)
