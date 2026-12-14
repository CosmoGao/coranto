from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from arq.connections import ArqRedis
from redis.exceptions import RedisError
from sqlalchemy import Boolean, String, and_, case, cast, func, literal, or_, select, union_all
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.errors import AppError
from app.core.security import RATE_LIMIT_SCRIPT
from app.models.accounts import User
from app.models.providers import EmbeddingProvider, LLMProvider
from app.models.reader import (
    ArticleEnrichment,
    ArticleTranslation,
    EnrichmentRetryBatch,
    EnrichmentRetryBatchItem,
)
from app.models.sources import Article, JobRun, Source, Subscription
from app.schemas.processing_queue import (
    ProcessingQueueBatchEntry,
    ProcessingQueueBatchList,
    ProcessingQueueBatchView,
    ProcessingQueueCancelResponse,
    ProcessingQueueItem,
    ProcessingQueueRetryFailedPreview,
    ProcessingQueueRetryFailedResponse,
    ProcessingQueueRetryResponse,
    ProcessingQueueSummary,
    QueueCancelItemResult,
    QueueCLISlotStatus,
    QueueCounts,
    QueueRetryFailedTypeBreakdown,
    QueueRetryItemResult,
    QueueRuntimeStatus,
    QueueState,
    QueueStatusFilter,
    QueueTaskRef,
    QueueTaskType,
    QueueTypeCounts,
)
from app.schemas.reader import EnrichmentBilledScope
from app.schemas.sources import Page
from app.services.ai.cli_runner_client import CLIRunnerClient, parse_max_concurrency
from app.services.ai.cli_slots import clear_job_state, inspect_cli_slots, job_state_key
from app.services.ai.embedder import blocking_enrichments, completed_enrichments
from app.services.ai.embedding_provider import default_embedding_provider
from app.services.ai.language import locale_key
from app.services.ai.provider import default_provider_query
from app.services.ai.queue import ai_job_id, enqueue_ai, enqueue_embeddings
from app.services.ai.quota import Charge, Quota
from app.services.article_service import ARTICLE_UNAVAILABLE, enrichment_billed_scope
from app.services.enrichment_batch_service import finish_enrichment_batch_item
from app.services.source_service import article_scope, source_scope

TASK_TYPES: tuple[QueueTaskType, ...] = ("enrich", "translate", "embed")
QUEUE_STATUSES: tuple[str, ...] = ("pending", "processing", "failed")
RETRY_FAILED_CAP = 500
RETRY_FAILED_RATE_LIMIT = 5
RETRY_FAILED_RATE_WINDOW = 60
WAITING_SLOT_SCAN_LIMIT = 2000

DEFAULT_FAILURE_MESSAGES: dict[QueueTaskType, str] = {
    "enrich": "摘要加工失败。",
    "translate": "全文翻译失败。",
    "embed": "向量化处理失败。",
}


def _queue_articles_base(user: User):
    """构建队列可见文章基础查询。

    管理员可见全站共享文章与本人私有文章，严禁暴露其他成员的私有源与私有文章；
    普通成员严格限定在本人有效订阅的共享源与本人私有源（等价于 visible_articles）。
    """
    sub_join = and_(
        Subscription.user_id == user.id,
        Subscription.source_id == Article.source_id,
        Subscription.deleted_at.is_(None),
    )
    if user.role == "admin":
        scope = or_(
            and_(Article.visibility == "shared", Source.visibility == "shared"),
            and_(
                Article.visibility == "private",
                Source.visibility == "private",
                Article.owner_user_id == user.id,
                Source.owner_user_id == user.id,
            ),
        )
        return (
            select(Article)
            .join(Source, Source.id == Article.source_id)
            .outerjoin(Subscription, sub_join)
            .where(Source.deleted_at.is_(None), scope)
        )
    return (
        select(Article)
        .join(Source, Source.id == Article.source_id)
        .join(Subscription, sub_join)
        .where(article_scope(user.id), source_scope(user.id), Source.deleted_at.is_(None))
    )


def _member_task_filter(model, user: User):
    if user.role == "admin":
        return None
    return or_(
        model.target_lang == locale_key(user.preferred_lang),
        model.requested_by_user_id == user.id,
    )


def _status_values(status_filter: QueueStatusFilter) -> tuple[str, ...]:
    if status_filter == "all":
        return QUEUE_STATUSES
    if status_filter == "active":
        return ("pending", "processing")
    return (status_filter,)


def _parse_pos_int(raw: object) -> int:
    if raw is None:
        return 0
    if isinstance(raw, bytes):
        raw = raw.decode(errors="ignore")
    try:
        return max(0, int(str(raw)))
    except ValueError:
        return 0


def _parse_timestamp(raw: object) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, bytes):
        raw = raw.decode(errors="ignore")
    try:
        value = float(str(raw))
    except ValueError:
        return None
    return value if value > 0 else None


async def _fetch_job_states(
    redis: ArqRedis | None, job_ids: list[str]
) -> dict[str, tuple[int, datetime | None]]:
    """单次 Redis pipeline 批量读取任务槽位退避状态，Redis 异常时安全降级为空。"""
    if redis is None or not job_ids:
        return {}
    try:
        pipe = redis.pipeline(transaction=False)
        for job_id in job_ids:
            pipe.hmget(
                job_state_key(job_id),
                "slot_busy_count",
                "slot_busy_first_at",
                "runner_busy_count",
                "runner_busy_first_at",
            )
        rows = await pipe.execute()
    except RedisError:
        return {}

    states: dict[str, tuple[int, datetime | None]] = {}
    for job_id, values in zip(job_ids, rows, strict=False):
        if not values or len(values) < 4:
            continue
        slot_busy = _parse_pos_int(values[0])
        runner_busy = _parse_pos_int(values[2])
        defer_count = slot_busy + runner_busy
        if defer_count <= 0:
            continue
        timestamps = [
            ts
            for ts in (_parse_timestamp(values[1]), _parse_timestamp(values[3]))
            if ts is not None
        ]
        waiting_since = datetime.fromtimestamp(min(timestamps), tz=UTC) if timestamps else None
        states[job_id] = (defer_count, waiting_since)
    return states


async def _runtime_status(
    db: AsyncSession, redis: ArqRedis | None, runner: CLIRunnerClient | None
) -> tuple[QueueRuntimeStatus, LLMProvider | None, EmbeddingProvider | None]:
    provider = await db.scalar(default_provider_query())
    embedding = await default_embedding_provider(db)
    embedding_configured = embedding is not None
    if provider is None:
        return (
            QueueRuntimeStatus(
                provider_mode="unconfigured",
                embedding_configured=embedding_configured,
                cli_slots=None,
            ),
            None,
            embedding,
        )
    if provider.provider_type != "cli_native":
        return (
            QueueRuntimeStatus(
                provider_mode="openai_compatible",
                embedding_configured=embedding_configured,
                cli_slots=None,
            ),
            provider,
            embedding,
        )

    provider_max = max(1, int((provider.cli_config_json or {}).get("max_concurrency", 1)))
    if runner is None or not runner.url:
        cli_slots = QueueCLISlotStatus(
            available=False,
            provider_limit=provider_max,
            degraded_reason="CLI_RUNNER_DISABLED",
        )
    else:
        try:
            capabilities = await runner.capabilities(ttl=60)
        except AppError as failure:
            cli_slots = QueueCLISlotStatus(
                available=False,
                provider_limit=provider_max,
                degraded_reason=failure.code,
            )
        else:
            global_limit = parse_max_concurrency(capabilities) or 2
            provider_limit = max(1, min(provider_max, global_limit))
            counts = await inspect_cli_slots(redis, runner_url=runner.url, provider_id=provider.id)
            if counts is None:
                cli_slots = QueueCLISlotStatus(
                    available=False,
                    global_limit=global_limit,
                    provider_limit=provider_limit,
                    degraded_reason="REDIS_UNAVAILABLE",
                )
            else:
                global_active, provider_active = counts
                cli_slots = QueueCLISlotStatus(
                    available=True,
                    global_active=global_active,
                    global_limit=global_limit,
                    provider_active=provider_active,
                    provider_limit=provider_limit,
                )
    return (
        QueueRuntimeStatus(
            provider_mode="cli_native",
            embedding_configured=embedding_configured,
            cli_slots=cli_slots,
        ),
        provider,
        embedding,
    )


def _evaluate_task_policy(
    *,
    task_type: QueueTaskType,
    status: str,
    owner_user_id: UUID | None,
    article_accessible: bool,
    trigger_mode: str | None,
    requested_by_user_id: UUID | None,
    user: User,
    can_write: bool,
    llm_configured: bool,
    embedding_configured: bool,
) -> tuple[
    EnrichmentBilledScope,
    EnrichmentBilledScope | None,
    bool,
    bool,
    str | None,
    str | None,
]:
    """统一判定任务的计费归属、可重试/可取消权限、提示文案及不可重试分类。

    返回：(billed_scope, retry_billed_scope, can_retry, can_cancel, action_hint, skip_bucket)
    其中 skip_bucket 仅在 status == 'failed' 且不可重试时用于 preview 归类
    （'permission' / 'unavailable'）。
    """
    is_private = owner_user_id is not None
    is_admin = user.role == "admin"

    if task_type == "enrich":
        billed_scope: EnrichmentBilledScope = (
            "user" if (is_private or trigger_mode == "manual") else "system_shared"
        )
        permitted_retry = False
        retry_scope: EnrichmentBilledScope | None = None
        if is_private and owner_user_id == user.id:
            permitted_retry = True
            retry_scope = "user"
        elif not is_private and is_admin:
            permitted_retry = True
            retry_scope = "system_shared"
        elif not is_private and trigger_mode == "manual" and requested_by_user_id == user.id:
            permitted_retry = True
            retry_scope = "user"

        permitted_cancel = (
            (is_private and owner_user_id == user.id)
            or (not is_private and is_admin)
            or (not is_private and trigger_mode == "manual" and requested_by_user_id == user.id)
        )

        if status == "processing":
            return billed_scope, None, False, False, "执行中的任务不可中止。", None
        if status == "pending":
            can_cancel = can_write and permitted_cancel
            hint = None
            if not permitted_cancel:
                hint = "共享文章摘要任务仅限管理员或发起者取消。"
            return billed_scope, None, False, can_cancel, hint, None

        # status == "failed"
        if not permitted_retry:
            return (
                billed_scope,
                None,
                False,
                False,
                "共享文章摘要由管理员补跑，或在阅读器按需使用个人配额生成。",
                "permission",
            )
        if not llm_configured:
            return (
                billed_scope,
                retry_scope,
                False,
                False,
                "请管理员先配置并启用默认模型服务。",
                "unavailable",
            )
        return billed_scope, retry_scope, can_write, False, None, None

    if task_type == "translate":
        billed_scope = "user"
        retry_scope = "user"
        permitted_cancel = (
            requested_by_user_id == user.id
            or (is_private and owner_user_id == user.id)
            or (not is_private and is_admin)
        )
        if status == "processing":
            return billed_scope, None, False, False, "执行中的任务不可中止。", None
        if status == "pending":
            can_cancel = can_write and permitted_cancel
            hint = None if permitted_cancel else "仅限发起者或管理员取消该翻译任务。"
            return billed_scope, None, False, can_cancel, hint, None

        # status == "failed"
        if not article_accessible:
            return (
                billed_scope,
                None,
                False,
                False,
                "需先订阅该共享信息源后才能以个人配额重试全文翻译。",
                "permission",
            )
        if not llm_configured:
            return (
                billed_scope,
                retry_scope,
                False,
                False,
                "请管理员先配置并启用默认模型服务。",
                "unavailable",
            )
        return billed_scope, retry_scope, can_write, False, None, None

    # task_type == "embed"
    billed_scope = "user" if is_private else "system_shared"
    retry_scope = billed_scope
    permitted = (is_private and owner_user_id == user.id) or (not is_private and is_admin)
    if status == "processing":
        return billed_scope, None, False, False, "执行中的任务不可中止。", None
    if status == "pending":
        can_cancel = can_write and permitted
        hint = None if permitted else "共享文章向量化仅限管理员取消。"
        return billed_scope, None, False, can_cancel, hint, None

    # status == "failed"
    if not permitted:
        return billed_scope, None, False, False, "共享文章向量化仅限管理员重试。", "permission"
    if not embedding_configured:
        return (
            billed_scope,
            retry_scope,
            False,
            False,
            "请管理员先配置并启用默认向量服务。",
            "unavailable",
        )
    return billed_scope, retry_scope, can_write, False, None, None


def _sanitize_failure_reason(
    *,
    task_type: QueueTaskType,
    status: str,
    raw_code: str | None,
    raw_message: str | None,
    requested_by_user_id: UUID | None,
    user: User,
) -> tuple[str | None, str | None]:
    """仅 failed 状态返回脱敏失败原因，且绝不向他人泄露其他用户的个人配额状态。"""
    if status != "failed":
        return None, None
    if requested_by_user_id is not None and requested_by_user_id != user.id:
        if raw_code == "QUOTA_EXCEEDED":
            return "TASK_FAILED", "上次执行未能完成，可按需重试。"
    return raw_code, raw_message or DEFAULT_FAILURE_MESSAGES[task_type]


async def get_processing_queue_summary(
    db: AsyncSession,
    redis: ArqRedis | None,
    runner: CLIRunnerClient | None,
    user: User,
    *,
    can_write: bool,
) -> ProcessingQueueSummary:
    base = _queue_articles_base(user)
    by_type: dict[QueueTaskType, QueueTypeCounts] = {kind: QueueTypeCounts() for kind in TASK_TYPES}

    enrich_q = base.join(ArticleEnrichment, ArticleEnrichment.article_id == Article.id).where(
        ArticleEnrichment.status.in_(QUEUE_STATUSES)
    )
    if (member_filter := _member_task_filter(ArticleEnrichment, user)) is not None:
        enrich_q = enrich_q.where(member_filter)
    for status, count in (
        await db.execute(
            enrich_q.with_only_columns(ArticleEnrichment.status, func.count()).group_by(
                ArticleEnrichment.status
            )
        )
    ).all():
        setattr(by_type["enrich"], status, int(count))

    translate_q = base.join(ArticleTranslation, ArticleTranslation.article_id == Article.id).where(
        ArticleTranslation.status.in_(QUEUE_STATUSES)
    )
    if (member_filter := _member_task_filter(ArticleTranslation, user)) is not None:
        translate_q = translate_q.where(member_filter)
    for status, count in (
        await db.execute(
            translate_q.with_only_columns(ArticleTranslation.status, func.count()).group_by(
                ArticleTranslation.status
            )
        )
    ).all():
        setattr(by_type["translate"], status, int(count))

    embed_q = base.where(Article.embedding_status.in_(QUEUE_STATUSES))
    for status, count in (
        await db.execute(
            embed_q.with_only_columns(Article.embedding_status, func.count()).group_by(
                Article.embedding_status
            )
        )
    ).all():
        setattr(by_type["embed"], status, int(count))

    # 统计排队中的摘要与翻译在 Redis 中的槽位等待态。
    pending_jobs: list[tuple[QueueTaskType, str]] = []
    if by_type["enrich"].pending > 0:
        rows = (
            await db.execute(
                enrich_q.where(ArticleEnrichment.status == "pending")
                .with_only_columns(
                    ArticleEnrichment.article_id,
                    ArticleEnrichment.target_lang,
                    ArticleEnrichment.retry_id,
                )
                .order_by(ArticleEnrichment.updated_at.asc(), ArticleEnrichment.id.asc())
                .limit(WAITING_SLOT_SCAN_LIMIT)
            )
        ).all()
        for article_id, target_lang, retry_id in rows:
            pending_jobs.append(("enrich", ai_job_id("enrich", article_id, target_lang, retry_id)))
    if by_type["translate"].pending > 0:
        rows = (
            await db.execute(
                translate_q.where(ArticleTranslation.status == "pending")
                .with_only_columns(ArticleTranslation.article_id, ArticleTranslation.target_lang)
                .order_by(ArticleTranslation.updated_at.asc(), ArticleTranslation.id.asc())
                .limit(WAITING_SLOT_SCAN_LIMIT)
            )
        ).all()
        for article_id, target_lang in rows:
            pending_jobs.append(("translate", ai_job_id("translate", article_id, target_lang)))

    if pending_jobs:
        states = await _fetch_job_states(redis, [job_id for _, job_id in pending_jobs])
        for kind, job_id in pending_jobs:
            if job_id in states:
                by_type[kind].waiting_slot += 1

    for kind in TASK_TYPES:
        by_type[kind].active = by_type[kind].pending + by_type[kind].processing

    counts = QueueCounts(
        pending=sum(item.pending for item in by_type.values()),
        waiting_slot=sum(item.waiting_slot for item in by_type.values()),
        processing=sum(item.processing for item in by_type.values()),
        failed=sum(item.failed for item in by_type.values()),
        active=sum(item.active for item in by_type.values()),
        by_type=by_type,
    )
    runtime, _, _ = await _runtime_status(db, redis, runner)
    return ProcessingQueueSummary(counts=counts, runtime=runtime, can_write=can_write)


def _items_branch_queries(user: User, task_type: QueueTaskType | None, statuses: tuple[str, ...]):
    base = _queue_articles_base(user)
    source_title_col = func.coalesce(Subscription.custom_title, Source.title).label("source_title")
    accessible_col = (
        cast(Subscription.id.is_not(None), Boolean).label("article_accessible")
        if user.role == "admin"
        else literal(True).label("article_accessible")
    )
    null_uuid = cast(None, PGUUID(as_uuid=True))
    null_lang = cast(None, String(16))
    null_mode = cast(None, String(24))
    null_code = cast(None, String(64))
    null_msg = cast(None, String(512))

    branches = []
    if task_type in (None, "enrich"):
        q = (
            base.join(ArticleEnrichment, ArticleEnrichment.article_id == Article.id)
            .where(ArticleEnrichment.status.in_(statuses))
            .with_only_columns(
                literal("enrich").label("task_type"),
                ArticleEnrichment.id.label("record_id"),
                Article.id.label("article_id"),
                Article.title.label("article_title"),
                source_title_col,
                Article.owner_user_id.label("article_owner_user_id"),
                accessible_col,
                ArticleEnrichment.target_lang.label("target_lang"),
                ArticleEnrichment.status.label("status"),
                ArticleEnrichment.trigger_mode.label("trigger_mode"),
                ArticleEnrichment.requested_by_user_id.label("requested_by_user_id"),
                ArticleEnrichment.retry_id.label("retry_id"),
                ArticleEnrichment.error_code.label("error_code"),
                ArticleEnrichment.error_message.label("error_message"),
                ArticleEnrichment.created_at.label("created_at"),
                ArticleEnrichment.updated_at.label("updated_at"),
            )
        )
        if (member_filter := _member_task_filter(ArticleEnrichment, user)) is not None:
            q = q.where(member_filter)
        branches.append(q)

    if task_type in (None, "translate"):
        q = (
            base.join(ArticleTranslation, ArticleTranslation.article_id == Article.id)
            .where(ArticleTranslation.status.in_(statuses))
            .with_only_columns(
                literal("translate").label("task_type"),
                ArticleTranslation.id.label("record_id"),
                Article.id.label("article_id"),
                Article.title.label("article_title"),
                source_title_col,
                Article.owner_user_id.label("article_owner_user_id"),
                accessible_col,
                ArticleTranslation.target_lang.label("target_lang"),
                ArticleTranslation.status.label("status"),
                ArticleTranslation.trigger_mode.label("trigger_mode"),
                ArticleTranslation.requested_by_user_id.label("requested_by_user_id"),
                null_uuid.label("retry_id"),
                ArticleTranslation.error_code.label("error_code"),
                ArticleTranslation.error_message.label("error_message"),
                ArticleTranslation.created_at.label("created_at"),
                ArticleTranslation.updated_at.label("updated_at"),
            )
        )
        if (member_filter := _member_task_filter(ArticleTranslation, user)) is not None:
            q = q.where(member_filter)
        branches.append(q)

    if task_type in (None, "embed"):
        q = base.where(Article.embedding_status.in_(statuses)).with_only_columns(
            literal("embed").label("task_type"),
            Article.id.label("record_id"),
            Article.id.label("article_id"),
            Article.title.label("article_title"),
            source_title_col,
            Article.owner_user_id.label("article_owner_user_id"),
            accessible_col,
            null_lang.label("target_lang"),
            Article.embedding_status.label("status"),
            null_mode.label("trigger_mode"),
            null_uuid.label("requested_by_user_id"),
            null_uuid.label("retry_id"),
            null_code.label("error_code"),
            null_msg.label("error_message"),
            Article.fetched_at.label("created_at"),
            Article.fetched_at.label("updated_at"),
        )
        branches.append(q)

    return branches[0].subquery() if len(branches) == 1 else union_all(*branches).subquery()


async def list_processing_queue_items(
    db: AsyncSession,
    redis: ArqRedis | None,
    user: User,
    *,
    task_type: QueueTaskType | None,
    status_filter: QueueStatusFilter,
    page: int,
    page_size: int,
    can_write: bool,
) -> Page[ProcessingQueueItem]:
    statuses = _status_values(status_filter)
    combined = _items_branch_queries(user, task_type, statuses)
    total = int(await db.scalar(select(func.count()).select_from(combined)) or 0)

    status_rank = case(
        (combined.c.status == "processing", 0),
        (combined.c.status == "pending", 1),
        else_=2,
    )
    active_time = case((combined.c.status == "failed", None), else_=combined.c.updated_at)
    failed_time = case((combined.c.status == "failed", combined.c.updated_at), else_=None)
    active_id = case((combined.c.status == "failed", None), else_=combined.c.record_id)
    failed_id = case((combined.c.status == "failed", combined.c.record_id), else_=None)

    rows = (
        (
            await db.execute(
                select(combined)
                .order_by(
                    status_rank.asc(),
                    active_time.asc().nulls_last(),
                    failed_time.desc().nulls_last(),
                    active_id.asc().nulls_last(),
                    failed_id.desc().nulls_last(),
                )
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .mappings()
        .all()
    )

    if not rows:
        return Page(items=[], total=total, page=page, page_size=page_size, has_next=False)

    llm_configured = (
        await db.scalar(default_provider_query().with_only_columns(LLMProvider.id)) is not None
    )
    embedding_configured = await default_embedding_provider(db) is not None

    # 1. 对当前页 pending 的摘要/翻译做单次 Redis pipeline 查询槽位等待态。
    job_id_by_key: dict[tuple[str, UUID, str | None], str] = {}
    for row in rows:
        if row["status"] == "pending" and row["task_type"] in ("enrich", "translate"):
            job_id = ai_job_id(
                row["task_type"],
                row["article_id"],
                row["target_lang"],
                row["retry_id"] if row["task_type"] == "enrich" else None,
            )
            job_id_by_key[(row["task_type"], row["article_id"], row["target_lang"])] = job_id
    job_states = await _fetch_job_states(redis, list(job_id_by_key.values()))

    # 2. 对当前页 pending 的向量化标注是否在等待摘要完成。
    pending_embed_ids = [
        row["article_id"]
        for row in rows
        if row["task_type"] == "embed" and row["status"] == "pending"
    ]
    waiting_enrichment_ids: set[UUID] = set()
    if pending_embed_ids:
        waiting_enrichment_ids = set(
            (
                await db.scalars(
                    select(Article.id).where(
                        Article.id.in_(pending_embed_ids),
                        Article.embedding.is_(None),
                        ~completed_enrichments().exists(),
                        blocking_enrichments().exists(),
                    )
                )
            ).all()
        )

    # 3. 对当前页 failed 的向量化批量关联最新失败 JobRun 原因。
    failed_embed_ids = [
        row["article_id"]
        for row in rows
        if row["task_type"] == "embed" and row["status"] == "failed"
    ]
    embed_errors: dict[UUID, tuple[str | None, str | None]] = {}
    if failed_embed_ids:
        error_rows = (
            await db.execute(
                select(JobRun.article_id, JobRun.error_code, JobRun.error_summary)
                .distinct(JobRun.article_id)
                .where(
                    JobRun.job_type == "embed_article",
                    JobRun.status == "failed",
                    JobRun.article_id.in_(failed_embed_ids),
                )
                .order_by(JobRun.article_id, JobRun.created_at.desc(), JobRun.id.desc())
            )
        ).all()
        embed_errors = {
            article_id: (code, summary)
            for article_id, code, summary in error_rows
            if article_id is not None
        }

    items: list[ProcessingQueueItem] = []
    for row in rows:
        kind: QueueTaskType = row["task_type"]
        status: str = row["status"]
        article_id: UUID = row["article_id"]
        target_lang: str | None = row["target_lang"]
        key = (kind, article_id, target_lang)

        waiting_since: datetime | None = None
        defer_count = 0
        if status == "processing":
            queue_state: QueueState = "processing"
        elif status == "failed":
            queue_state = "failed"
        elif kind == "embed":
            queue_state = "waiting_enrichment" if article_id in waiting_enrichment_ids else "queued"
        else:
            job_id = job_id_by_key.get(key)
            if job_id and job_id in job_states:
                defer_count, waiting_since = job_states[job_id]
                queue_state = "waiting_slot"
            else:
                queue_state = "queued"

        (
            billed_scope,
            retry_billed_scope,
            can_retry,
            can_cancel,
            action_hint,
            _,
        ) = _evaluate_task_policy(
            task_type=kind,
            status=status,
            owner_user_id=row["article_owner_user_id"],
            article_accessible=bool(row["article_accessible"]),
            trigger_mode=row["trigger_mode"],
            requested_by_user_id=row["requested_by_user_id"],
            user=user,
            can_write=can_write,
            llm_configured=llm_configured,
            embedding_configured=embedding_configured,
        )

        if kind == "embed":
            raw_code, raw_message = embed_errors.get(article_id, (None, None))
        else:
            raw_code, raw_message = row["error_code"], row["error_message"]
        error_code, error_message = _sanitize_failure_reason(
            task_type=kind,
            status=status,
            raw_code=raw_code,
            raw_message=raw_message,
            requested_by_user_id=row["requested_by_user_id"],
            user=user,
        )
        failure_version = (
            (row["retry_id"] or row["record_id"])
            if kind == "enrich" and status == "failed"
            else None
        )
        items.append(
            ProcessingQueueItem(
                id=f"{kind}:{article_id}:{target_lang or ''}",
                task_type=kind,
                article_id=article_id,
                article_title=row["article_title"],
                source_title=row["source_title"],
                article_accessible=bool(row["article_accessible"]),
                target_lang=target_lang,
                status=status,
                queue_state=queue_state,
                billed_scope=billed_scope,
                retry_billed_scope=retry_billed_scope,
                failure_version=failure_version,
                waiting_since=waiting_since,
                defer_count=defer_count,
                error_code=error_code,
                error_message=error_message,
                can_retry=can_retry,
                can_cancel=can_cancel,
                action_hint=action_hint,
                created_at=row["created_at"],
                updated_at=row["updated_at"],
            )
        )

    return Page(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        has_next=page * page_size < total,
    )


async def list_processing_queue_batches(
    db: AsyncSession, user: User, *, limit: int = 10
) -> ProcessingQueueBatchList:
    batches = (
        await db.scalars(
            select(EnrichmentRetryBatch)
            .where(EnrichmentRetryBatch.user_id == user.id)
            .order_by(EnrichmentRetryBatch.created_at.desc(), EnrichmentRetryBatch.id.desc())
            .limit(limit)
        )
    ).all()
    if not batches:
        return ProcessingQueueBatchList(items=[])

    batch_ids = [batch.id for batch in batches]
    accessible_col = (
        cast(Subscription.id.is_not(None), Boolean).label("article_accessible")
        if user.role == "admin"
        else literal(True).label("article_accessible")
    )
    visible = (
        _queue_articles_base(user)
        .with_only_columns(Article.id, Article.title, Article.owner_user_id, accessible_col)
        .subquery()
    )
    rows = (
        await db.execute(
            select(
                EnrichmentRetryBatchItem,
                EnrichmentRetryBatch.target_lang,
                visible.c.title,
                visible.c.owner_user_id,
                visible.c.article_accessible,
                ArticleEnrichment.status,
            )
            .join(
                EnrichmentRetryBatch,
                EnrichmentRetryBatch.id == EnrichmentRetryBatchItem.batch_id,
            )
            .outerjoin(visible, visible.c.id == EnrichmentRetryBatchItem.article_id)
            .outerjoin(
                ArticleEnrichment,
                and_(
                    EnrichmentRetryBatchItem.outcome.is_(None),
                    ArticleEnrichment.article_id == EnrichmentRetryBatchItem.article_id,
                    ArticleEnrichment.target_lang == EnrichmentRetryBatch.target_lang,
                    ArticleEnrichment.retry_id == EnrichmentRetryBatchItem.retry_id,
                    ArticleEnrichment.status.in_(("pending", "processing")),
                ),
            )
            .where(EnrichmentRetryBatchItem.batch_id.in_(batch_ids))
            .order_by(EnrichmentRetryBatchItem.batch_id, EnrichmentRetryBatchItem.position)
        )
    ).all()

    by_batch: dict[UUID, list] = defaultdict(list)
    for row in rows:
        by_batch[row[0].batch_id].append(row)

    result: list[ProcessingQueueBatchView] = []
    for batch in batches:
        counts: Counter[str] = Counter()
        entries: list[ProcessingQueueBatchEntry] = []
        for item, _, title, owner_user_id, accessible, live_status in by_batch.get(batch.id, []):
            status = item.outcome or live_status or "failed"
            counts[status] += 1
            if title is None:
                entry = ProcessingQueueBatchEntry(
                    position=item.position,
                    reason_code="NOT_FOUND",
                    reason_message=ARTICLE_UNAVAILABLE,
                    article_accessible=False,
                )
            else:
                entry = ProcessingQueueBatchEntry(
                    position=item.position,
                    article_id=item.article_id,
                    title=title,
                    billed_scope=enrichment_billed_scope(owner_user_id),
                    status=status,
                    reason_code=item.reason_code,
                    reason_message=item.reason_message,
                    article_accessible=bool(accessible),
                )
                if item.outcome is None and live_status is None:
                    entry.reason_code, entry.reason_message = "NOT_FOUND", "摘要任务已不可用。"
            entries.append(entry)
        result.append(
            ProcessingQueueBatchView(
                batch_id=batch.id,
                target_lang=batch.target_lang,
                created_at=batch.created_at,
                queued=len(entries) - counts["skipped"],
                remaining=counts["pending"] + counts["processing"],
                succeeded=counts["succeeded"],
                failed=counts["failed"],
                skipped=counts["skipped"],
                cancelled=counts["cancelled"],
                entries=entries,
            )
        )
    return ProcessingQueueBatchList(items=result)


@dataclass
class _RetryDispatch:
    enrich: list[tuple[UUID, str, UUID]]
    translate: list[tuple[UUID, str]]
    embed: list[UUID]
    clear_job_ids: list[str]


async def _load_visible_article_for_update(
    db: AsyncSession, user: User, article_id: UUID, *, lock_article: bool = False
) -> tuple[Article | None, bool]:
    accessible_col = (
        cast(Subscription.id.is_not(None), Boolean).label("article_accessible")
        if user.role == "admin"
        else literal(True).label("article_accessible")
    )
    query = _queue_articles_base(user).add_columns(accessible_col).where(Article.id == article_id)
    if lock_article:
        query = query.with_for_update(of=Article)
    row = (await db.execute(query)).one_or_none()
    if row is None:
        return None, False
    return row[0], bool(row[1])


async def _execute_retry_refs(
    db: AsyncSession,
    user: User,
    quota: Quota,
    refs: list[QueueTaskRef],
) -> tuple[ProcessingQueueRetryResponse, _RetryDispatch]:
    deduped: dict[tuple[QueueTaskType, UUID, str | None], QueueTaskRef] = {}
    order: list[tuple[QueueTaskType, UUID, str | None]] = []
    for ref in refs:
        key = (ref.task_type, ref.article_id, ref.target_lang)
        if key not in deduped:
            deduped[key] = ref
            order.append(key)

    default_llm = await db.scalar(default_provider_query())
    default_emb = await default_embedding_provider(db)
    now = datetime.now(UTC)
    results_map: dict[tuple[QueueTaskType, UUID, str | None], QueueRetryItemResult] = {}
    dispatch = _RetryDispatch(enrich=[], translate=[], embed=[], clear_job_ids=[])
    enrich_by_lang: dict[str, list[tuple[UUID, UUID]]] = defaultdict(list)

    user_billed = 0
    shared_billed = 0
    # 同一请求内缓存当前用户的个人配额检查结果，避免大批量重试重复写入大量 quota_blocked 日志。
    quota_passed: set[str] = set()
    quota_blocked_error: AppError | None = None

    async def check_user_quota(task: str, article_id: UUID) -> AppError | None:
        nonlocal quota_blocked_error
        if quota_blocked_error is not None:
            return quota_blocked_error
        if task in quota_passed:
            return None
        assert default_llm is not None
        try:
            await quota.check(
                Charge(default_llm.id, default_llm.light_model, task, "light", user.id, article_id)
            )
        except AppError as failure:
            if failure.code == "QUOTA_EXCEEDED":
                quota_blocked_error = failure
            return failure
        quota_passed.add(task)
        return None

    # 按确定性顺序逐条加锁，避免并发请求互相死锁。
    for key in sorted(deduped, key=lambda item: (item[0], str(item[1]), item[2] or "")):
        ref = deduped[key]
        kind, article_id, target_lang = key

        if kind == "enrich":
            article, _ = await _load_visible_article_for_update(db, user, article_id)
            if article is None:
                results_map[key] = QueueRetryItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code="NOT_FOUND",
                    reason_message=ARTICLE_UNAVAILABLE,
                )
                continue
            q = (
                select(ArticleEnrichment)
                .where(
                    ArticleEnrichment.article_id == article_id,
                    ArticleEnrichment.target_lang == target_lang,
                )
                .with_for_update()
            )
            if (member_filter := _member_task_filter(ArticleEnrichment, user)) is not None:
                q = q.where(member_filter)
            row = await db.scalar(q)
            if row is None:
                results_map[key] = QueueRetryItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code="NOT_FOUND",
                    reason_message="找不到指定的摘要任务。",
                )
                continue
            if row.status != "failed":
                results_map[key] = QueueRetryItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code="ENRICHMENT_STATE_CHANGED",
                    reason_message="摘要状态已变化，请刷新队列后再试。",
                )
                continue
            if ref.failure_version is not None and (row.retry_id or row.id) != ref.failure_version:
                results_map[key] = QueueRetryItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code="FAILURE_VERSION_CHANGED",
                    reason_message="失败记录已更新，请刷新队列后重试。",
                )
                continue

            is_private = article.owner_user_id is not None
            if is_private and article.owner_user_id == user.id:
                scope: EnrichmentBilledScope = "user"
                next_mode = "auto"
                next_requester = None
                needs_quota = False
            elif not is_private and user.role == "admin":
                scope = "system_shared"
                next_mode = "auto"
                next_requester = None
                needs_quota = False
            elif (
                not is_private
                and row.trigger_mode == "manual"
                and row.requested_by_user_id == user.id
            ):
                scope = "user"
                next_mode = "manual"
                next_requester = user.id
                needs_quota = True
            else:
                results_map[key] = QueueRetryItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code="ENRICHMENT_RETRY_FORBIDDEN",
                    reason_message="共享文章摘要由管理员补跑，或在阅读器按需使用个人配额生成。",
                )
                continue

            if default_llm is None:
                results_map[key] = QueueRetryItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code="PROVIDER_UNAVAILABLE",
                    reason_message="请管理员先配置并启用默认模型服务。",
                )
                continue
            if needs_quota:
                quota_error = await check_user_quota("enrich", article_id)
                if quota_error is not None:
                    results_map[key] = QueueRetryItemResult(
                        task_type=kind,
                        article_id=article_id,
                        target_lang=target_lang,
                        outcome="skipped",
                        reason_code=quota_error.code,
                        reason_message=quota_error.message,
                    )
                    continue

            old_job_id = ai_job_id("enrich", article_id, row.target_lang, row.retry_id)
            new_retry_id = uuid7()
            row.status = "pending"
            row.retry_id = new_retry_id
            row.trigger_mode = next_mode
            row.requested_by_user_id = next_requester
            row.updated_at = now
            dispatch.clear_job_ids.append(old_job_id)
            dispatch.enrich.append((article_id, row.target_lang, new_retry_id))
            enrich_by_lang[row.target_lang].append((article_id, new_retry_id))
            if scope == "user":
                user_billed += 1
            else:
                shared_billed += 1
            results_map[key] = QueueRetryItemResult(
                task_type=kind,
                article_id=article_id,
                target_lang=row.target_lang,
                outcome="queued",
                billed_scope=scope,
            )
            continue

        if kind == "translate":
            article, accessible = await _load_visible_article_for_update(db, user, article_id)
            if article is None:
                results_map[key] = QueueRetryItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code="NOT_FOUND",
                    reason_message=ARTICLE_UNAVAILABLE,
                )
                continue
            q = (
                select(ArticleTranslation)
                .where(
                    ArticleTranslation.article_id == article_id,
                    ArticleTranslation.target_lang == target_lang,
                )
                .with_for_update()
            )
            if (member_filter := _member_task_filter(ArticleTranslation, user)) is not None:
                q = q.where(member_filter)
            row = await db.scalar(q)
            if row is None:
                results_map[key] = QueueRetryItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code="NOT_FOUND",
                    reason_message="找不到指定的全文翻译任务。",
                )
                continue
            if row.status != "failed":
                results_map[key] = QueueRetryItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code="TRANSLATION_STATE_CHANGED",
                    reason_message="翻译状态已变化，请刷新队列后再试。",
                )
                continue
            if not accessible:
                results_map[key] = QueueRetryItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code="TRANSLATION_RETRY_FORBIDDEN",
                    reason_message="需先订阅该共享信息源后才能以个人配额重试全文翻译。",
                )
                continue
            if default_llm is None:
                results_map[key] = QueueRetryItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code="PROVIDER_UNAVAILABLE",
                    reason_message="请管理员先配置并启用默认模型服务。",
                )
                continue
            quota_error = await check_user_quota("translate_full", article_id)
            if quota_error is not None:
                results_map[key] = QueueRetryItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code=quota_error.code,
                    reason_message=quota_error.message,
                )
                continue

            row.status = "pending"
            row.error_code = None
            row.error_message = None
            row.requested_by_user_id = user.id
            row.trigger_mode = "on_demand"
            row.updated_at = now
            dispatch.clear_job_ids.append(ai_job_id("translate", article_id, row.target_lang))
            dispatch.translate.append((article_id, row.target_lang))
            user_billed += 1
            results_map[key] = QueueRetryItemResult(
                task_type=kind,
                article_id=article_id,
                target_lang=row.target_lang,
                outcome="queued",
                billed_scope="user",
            )
            continue

        # kind == "embed"
        article, _ = await _load_visible_article_for_update(db, user, article_id, lock_article=True)
        if article is None:
            results_map[key] = QueueRetryItemResult(
                task_type=kind,
                article_id=article_id,
                outcome="skipped",
                reason_code="NOT_FOUND",
                reason_message=ARTICLE_UNAVAILABLE,
            )
            continue
        if article.embedding_status not in ("failed", "cancelled"):
            results_map[key] = QueueRetryItemResult(
                task_type=kind,
                article_id=article_id,
                outcome="skipped",
                reason_code="EMBEDDING_STATE_CHANGED",
                reason_message="向量化状态已变化，请刷新队列后再试。",
            )
            continue
        is_private = article.owner_user_id is not None
        if not (
            (is_private and article.owner_user_id == user.id)
            or (not is_private and user.role == "admin")
        ):
            results_map[key] = QueueRetryItemResult(
                task_type=kind,
                article_id=article_id,
                outcome="skipped",
                reason_code="EMBEDDING_RETRY_FORBIDDEN",
                reason_message="共享文章向量化仅限管理员重试。",
            )
            continue
        if default_emb is None:
            results_map[key] = QueueRetryItemResult(
                task_type=kind,
                article_id=article_id,
                outcome="skipped",
                reason_code="EMBEDDING_NOT_CONFIGURED",
                reason_message="请管理员先配置并启用默认向量服务。",
            )
            continue

        article.embedding_status = "pending"
        article.embedding_model = None
        dispatch.embed.append(article.id)
        scope = "user" if is_private else "system_shared"
        if scope == "user":
            user_billed += 1
        else:
            shared_billed += 1
        results_map[key] = QueueRetryItemResult(
            task_type=kind,
            article_id=article_id,
            outcome="queued",
            billed_scope=scope,
        )

    # 含摘要重试时按语言创建 EnrichmentRetryBatch 便于在抽屉与阅读器持续追踪。
    batch_ids: list[UUID] = []
    for target_lang, lang_items in sorted(enrich_by_lang.items()):
        batch = EnrichmentRetryBatch(user_id=user.id, target_lang=target_lang)
        db.add(batch)
        await db.flush()
        for position, (article_id, retry_id) in enumerate(lang_items, start=1):
            db.add(
                EnrichmentRetryBatchItem(
                    batch_id=batch.id,
                    position=position,
                    article_id=article_id,
                    retry_id=retry_id,
                )
            )
        batch_ids.append(batch.id)

    ordered_results = [results_map[key] for key in order]
    queued = sum(1 for item in ordered_results if item.outcome == "queued")
    response = ProcessingQueueRetryResponse(
        queued=queued,
        skipped=len(ordered_results) - queued,
        user_billed=user_billed,
        shared_billed=shared_billed,
        batch_ids=batch_ids,
        results=ordered_results,
    )
    return response, dispatch


async def _dispatch_after_commit(redis: ArqRedis | None, dispatch: _RetryDispatch) -> None:
    if redis is None:
        return
    for job_id in dispatch.clear_job_ids:
        await clear_job_state(redis, job_id)
    if dispatch.enrich:
        await enqueue_ai(redis, "enrich", dispatch.enrich)
    if dispatch.translate:
        await enqueue_ai(redis, "translate", dispatch.translate)
    if dispatch.embed:
        await enqueue_embeddings(redis, dispatch.embed)


async def retry_processing_queue_items(
    db: AsyncSession,
    redis: ArqRedis | None,
    user: User,
    quota: Quota,
    items: list[QueueTaskRef],
) -> ProcessingQueueRetryResponse:
    response, dispatch = await _execute_retry_refs(db, user, quota, items)
    await db.commit()
    await _dispatch_after_commit(redis, dispatch)
    return response


async def _scan_failed_candidates(
    db: AsyncSession, user: User, task_type: QueueTaskType | None
) -> tuple[ProcessingQueueRetryFailedPreview, list[QueueTaskRef]]:
    llm_configured = (
        await db.scalar(default_provider_query().with_only_columns(LLMProvider.id)) is not None
    )
    embedding_configured = await default_embedding_provider(db) is not None

    combined = _items_branch_queries(user, task_type, ("failed",))
    rows = (
        (
            await db.execute(
                select(
                    combined.c.task_type,
                    combined.c.record_id,
                    combined.c.article_id,
                    combined.c.article_owner_user_id,
                    combined.c.article_accessible,
                    combined.c.target_lang,
                    combined.c.trigger_mode,
                    combined.c.requested_by_user_id,
                    combined.c.retry_id,
                ).order_by(combined.c.updated_at.desc(), combined.c.record_id.desc())
            )
        )
        .mappings()
        .all()
    )

    by_type: dict[QueueTaskType, QueueRetryFailedTypeBreakdown] = {
        kind: QueueRetryFailedTypeBreakdown() for kind in TASK_TYPES
    }
    eligible_refs: list[QueueTaskRef] = []
    truncated = False

    for row in rows:
        kind: QueueTaskType = row["task_type"]
        bucket = by_type[kind]
        bucket.total_failed += 1
        _, retry_scope, can_retry, _, _, skip_bucket = _evaluate_task_policy(
            task_type=kind,
            status="failed",
            owner_user_id=row["article_owner_user_id"],
            article_accessible=bool(row["article_accessible"]),
            trigger_mode=row["trigger_mode"],
            requested_by_user_id=row["requested_by_user_id"],
            user=user,
            can_write=True,
            llm_configured=llm_configured,
            embedding_configured=embedding_configured,
        )
        if not can_retry:
            if skip_bucket == "unavailable":
                bucket.skipped_unavailable += 1
            else:
                bucket.skipped_permission += 1
            continue
        if len(eligible_refs) >= RETRY_FAILED_CAP:
            truncated = True
            continue
        bucket.eligible += 1
        if retry_scope == "user":
            bucket.user_billed += 1
        else:
            bucket.shared_billed += 1
        eligible_refs.append(
            QueueTaskRef(
                task_type=kind,
                article_id=row["article_id"],
                target_lang=row["target_lang"],
                failure_version=(row["retry_id"] or row["record_id"]) if kind == "enrich" else None,
            )
        )

    preview = ProcessingQueueRetryFailedPreview(
        total_failed=sum(item.total_failed for item in by_type.values()),
        eligible=len(eligible_refs),
        capped_limit=RETRY_FAILED_CAP,
        truncated=truncated,
        user_billed=sum(item.user_billed for item in by_type.values()),
        shared_billed=sum(item.shared_billed for item in by_type.values()),
        skipped_permission=sum(item.skipped_permission for item in by_type.values()),
        skipped_unavailable=sum(item.skipped_unavailable for item in by_type.values()),
        by_type=by_type,
    )
    return preview, eligible_refs


async def preview_retry_failed_items(
    db: AsyncSession, user: User, *, task_type: QueueTaskType | None
) -> ProcessingQueueRetryFailedPreview:
    preview, _ = await _scan_failed_candidates(db, user, task_type)
    return preview


async def retry_all_failed_items(
    db: AsyncSession,
    redis: ArqRedis,
    user: User,
    quota: Quota,
    *,
    task_type: QueueTaskType | None,
) -> ProcessingQueueRetryFailedResponse:
    try:
        count = await redis.eval(
            RATE_LIMIT_SCRIPT,
            1,
            f"coranto:queue-retry-all:{user.id}",
            RETRY_FAILED_RATE_WINDOW,
        )
    except RedisError:
        raise AppError(503, "SERVICE_UNAVAILABLE", "限频服务暂不可用，请稍后重试。") from None
    if count > RETRY_FAILED_RATE_LIMIT:
        raise AppError(
            429,
            "RATE_LIMITED",
            "一键重试全部失败过于频繁，请 1 分钟后再试。",
            headers={"Retry-After": str(RETRY_FAILED_RATE_WINDOW)},
        )

    preview, refs = await _scan_failed_candidates(db, user, task_type)
    if not refs:
        return ProcessingQueueRetryFailedResponse(
            queued=0,
            skipped=preview.skipped_permission + preview.skipped_unavailable,
            skipped_permission=preview.skipped_permission,
            skipped_unavailable=preview.skipped_unavailable,
            skipped_quota=0,
            user_billed=0,
            shared_billed=0,
            capped_limit=RETRY_FAILED_CAP,
            truncated=preview.truncated,
            batch_ids=[],
        )

    result, dispatch = await _execute_retry_refs(db, user, quota, refs)
    await db.commit()
    await _dispatch_after_commit(redis, dispatch)

    skipped_quota = sum(
        1
        for item in result.results
        if item.outcome == "skipped" and item.reason_code == "QUOTA_EXCEEDED"
    )
    extra_skipped = result.skipped
    return ProcessingQueueRetryFailedResponse(
        queued=result.queued,
        skipped=preview.skipped_permission + preview.skipped_unavailable + extra_skipped,
        skipped_permission=preview.skipped_permission,
        skipped_unavailable=preview.skipped_unavailable,
        skipped_quota=skipped_quota,
        user_billed=result.user_billed,
        shared_billed=result.shared_billed,
        capped_limit=RETRY_FAILED_CAP,
        truncated=preview.truncated,
        batch_ids=result.batch_ids,
    )


async def cancel_processing_queue_items(
    db: AsyncSession,
    redis: ArqRedis | None,
    user: User,
    items: list[QueueTaskRef],
) -> ProcessingQueueCancelResponse:
    deduped: dict[tuple[QueueTaskType, UUID, str | None], QueueTaskRef] = {}
    order: list[tuple[QueueTaskType, UUID, str | None]] = []
    for ref in items:
        key = (ref.task_type, ref.article_id, ref.target_lang)
        if key not in deduped:
            deduped[key] = ref
            order.append(key)

    results_map: dict[tuple[QueueTaskType, UUID, str | None], QueueCancelItemResult] = {}
    clear_job_ids: list[str] = []

    for key in sorted(deduped, key=lambda item: (item[0], str(item[1]), item[2] or "")):
        kind, article_id, target_lang = key

        if kind == "enrich":
            article, _ = await _load_visible_article_for_update(db, user, article_id)
            if article is None:
                results_map[key] = QueueCancelItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code="NOT_FOUND",
                    reason_message=ARTICLE_UNAVAILABLE,
                )
                continue
            q = (
                select(ArticleEnrichment)
                .where(
                    ArticleEnrichment.article_id == article_id,
                    ArticleEnrichment.target_lang == target_lang,
                )
                .with_for_update()
            )
            if (member_filter := _member_task_filter(ArticleEnrichment, user)) is not None:
                q = q.where(member_filter)
            row = await db.scalar(q)
            if row is None:
                results_map[key] = QueueCancelItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code="NOT_FOUND",
                    reason_message="找不到指定的摘要任务。",
                )
                continue
            is_private = article.owner_user_id is not None
            permitted = (
                (is_private and article.owner_user_id == user.id)
                or (not is_private and user.role == "admin")
                or (
                    not is_private
                    and row.trigger_mode == "manual"
                    and row.requested_by_user_id == user.id
                )
            )
            if not permitted:
                results_map[key] = QueueCancelItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code="CANCEL_FORBIDDEN",
                    reason_message="你没有取消该摘要任务的权限。",
                )
                continue
            if row.status == "processing":
                results_map[key] = QueueCancelItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code="TASK_PROCESSING",
                    reason_message="任务正在执行中，不可强行中止。",
                )
                continue
            if row.status != "pending":
                results_map[key] = QueueCancelItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code="TASK_NOT_PENDING",
                    reason_message="该任务已不在排队中。",
                )
                continue

            # 先结算关联批次项，确保批次 remaining 立即归零且不误报 NOT_FOUND。
            await finish_enrichment_batch_item(
                db,
                row.retry_id,
                "cancelled",
                reason_code="TASK_CANCELLED",
                reason_message="已在加工队列中取消。",
            )
            clear_job_ids.append(ai_job_id("enrich", article_id, row.target_lang, row.retry_id))
            await db.delete(row)
            results_map[key] = QueueCancelItemResult(
                task_type=kind,
                article_id=article_id,
                target_lang=row.target_lang,
                outcome="cancelled",
            )
            continue

        if kind == "translate":
            article, _ = await _load_visible_article_for_update(db, user, article_id)
            if article is None:
                results_map[key] = QueueCancelItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code="NOT_FOUND",
                    reason_message=ARTICLE_UNAVAILABLE,
                )
                continue
            q = (
                select(ArticleTranslation)
                .where(
                    ArticleTranslation.article_id == article_id,
                    ArticleTranslation.target_lang == target_lang,
                )
                .with_for_update()
            )
            if (member_filter := _member_task_filter(ArticleTranslation, user)) is not None:
                q = q.where(member_filter)
            row = await db.scalar(q)
            if row is None:
                results_map[key] = QueueCancelItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code="NOT_FOUND",
                    reason_message="找不到指定的全文翻译任务。",
                )
                continue
            is_private = article.owner_user_id is not None
            permitted = (
                row.requested_by_user_id == user.id
                or (is_private and article.owner_user_id == user.id)
                or (not is_private and user.role == "admin")
            )
            if not permitted:
                results_map[key] = QueueCancelItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code="CANCEL_FORBIDDEN",
                    reason_message="仅限发起者或管理员取消该翻译任务。",
                )
                continue
            if row.status == "processing":
                results_map[key] = QueueCancelItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code="TASK_PROCESSING",
                    reason_message="任务正在执行中，不可强行中止。",
                )
                continue
            if row.status != "pending":
                results_map[key] = QueueCancelItemResult(
                    task_type=kind,
                    article_id=article_id,
                    target_lang=target_lang,
                    outcome="skipped",
                    reason_code="TASK_NOT_PENDING",
                    reason_message="该任务已不在排队中。",
                )
                continue

            clear_job_ids.append(ai_job_id("translate", article_id, row.target_lang))
            await db.delete(row)
            results_map[key] = QueueCancelItemResult(
                task_type=kind,
                article_id=article_id,
                target_lang=row.target_lang,
                outcome="cancelled",
            )
            continue

        # kind == "embed"
        article, _ = await _load_visible_article_for_update(db, user, article_id, lock_article=True)
        if article is None:
            results_map[key] = QueueCancelItemResult(
                task_type=kind,
                article_id=article_id,
                outcome="skipped",
                reason_code="NOT_FOUND",
                reason_message=ARTICLE_UNAVAILABLE,
            )
            continue
        is_private = article.owner_user_id is not None
        permitted = (is_private and article.owner_user_id == user.id) or (
            not is_private and user.role == "admin"
        )
        if not permitted:
            results_map[key] = QueueCancelItemResult(
                task_type=kind,
                article_id=article_id,
                outcome="skipped",
                reason_code="CANCEL_FORBIDDEN",
                reason_message="共享文章向量化仅限管理员取消。",
            )
            continue
        if article.embedding_status == "processing":
            results_map[key] = QueueCancelItemResult(
                task_type=kind,
                article_id=article_id,
                outcome="skipped",
                reason_code="TASK_PROCESSING",
                reason_message="任务正在执行中，不可强行中止。",
            )
            continue
        if article.embedding_status != "pending":
            results_map[key] = QueueCancelItemResult(
                task_type=kind,
                article_id=article_id,
                outcome="skipped",
                reason_code="TASK_NOT_PENDING",
                reason_message="该任务已不在排队中。",
            )
            continue

        article.embedding_status = "cancelled"
        article.embedding_model = None
        results_map[key] = QueueCancelItemResult(
            task_type=kind,
            article_id=article_id,
            outcome="cancelled",
        )

    await db.commit()
    if redis is not None:
        for job_id in clear_job_ids:
            await clear_job_state(redis, job_id)

    ordered_results = [results_map[key] for key in order]
    cancelled = sum(1 for item in ordered_results if item.outcome == "cancelled")
    return ProcessingQueueCancelResponse(
        cancelled=cancelled,
        skipped=len(ordered_results) - cancelled,
        results=ordered_results,
    )
