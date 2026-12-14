import asyncio
import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from anyio import CancelScope
from arq import Retry
from arq.connections import ArqRedis
from redis.exceptions import LockNotOwnedError, RedisError
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.ssrf import SafeHttpClient
from app.models.accounts import User
from app.models.reports import Report
from app.models.sources import Article, JobRun, Source
from app.schemas.scraper import SCRAPER_TIERS
from app.schemas.sources import SearchSourceConfig, WechatProviderConfig
from app.services.ai.cli_runner_client import error as cli_runner_error
from app.services.ai.cli_slots import (
    CLISlotLease,
    acquire_cli_slot,
    clear_job_state,
    record_report_slot_busy,
    resolve_cli_slot_limits,
    safe_release_cli_slot,
)
from app.services.ai.embedding_provider import default_embedding_provider_query
from app.services.ai.provider import default_provider_query
from app.services.ai.queue import enqueue_ai, enqueue_embeddings
from app.services.ai.quota import Quota
from app.services.drift_service import observe_capture
from app.services.ingest.declarative import invalid_spec, stored_spec
from app.services.ingest.pipeline import Capture, SavedArticles, capture_source, save_articles
from app.services.ingest.sandbox_client import SANDBOX_ERRORS
from app.services.ingest.wechat import SINGLE_IMPORT, WECHAT_BRIDGE
from app.services.report_service import (
    CLI_REPORT_GENERATION_TIMEOUT,
    claim_report,
    enqueue_report_generation,
    error_report,
    expire_reports,
    report_job_id,
    worker_report,
)
from app.services.report_stream import run_report_generation, write_report_progress
from app.services.scraper_studio_service import (
    active_spec_query,
    cleanup_expired_studio_sessions,
)
from app.services.search_provider_service import adapter_for, enabled_provider
from app.services.source_service import (
    FETCH_JOB_TYPES,
    SOURCE_TYPES,
    live_subscription,
    recent_runs,
    source_credentials,
)
from app.services.wechat_bridge_service import bridge_feed, enabled_bridge
from app.services.wechat_import_service import (
    fail_import,
    fetch_import,
    finish_import,
    start_import,
)
from app.workers.ai_jobs import _cli_runner
from app.workers.ai_jobs import enrich_article_job as enrich_article_job
from app.workers.ai_jobs import translate_article_job as translate_article_job

logger = logging.getLogger(__name__)
RETRY_DELAYS = (30, 120, 300)
FETCH_TIMEOUT = 90
WECHAT_IMPORT_TIMEOUT = 60
REPORT_JOB_TIMEOUT = CLI_REPORT_GENERATION_TIMEOUT + 40
RECOVERY_LEASE = timedelta(seconds=FETCH_TIMEOUT + 15)
FETCH_ERRORS = {
    *SANDBOX_ERRORS,
    "SSRF_BLOCKED",
    "PROVIDER_UNAVAILABLE",
    "INVALID_SEARCH_QUERY",
    "INVALID_FEED",
    "FEED_UNAVAILABLE",
    "ARTICLE_UNAVAILABLE",
    "CREDENTIAL_UNAVAILABLE",
    "TOO_MANY_REDIRECTS",
    "RESPONSE_TOO_LARGE",
    "SPEC_INVALID",
    "EXTRACTION_EMPTY",
    "BRIDGE_UNAVAILABLE",
}


async def recover_pending_reports_cron(ctx) -> None:
    async with ctx["sessions"]() as db:
        await expire_reports(db)
        pending = await db.execute(
            select(Report.id, Report.generation_attempt)
            .where(worker_report(), Report.status == "pending")
            .order_by(Report.created_at, Report.id)
            .limit(50)
        )
        await db.commit()
    for report_id, attempt in pending:
        await enqueue_report_generation(ctx["redis"], report_id, attempt)


async def _fail_report_busy_exhausted(
    sessions,
    report_id: UUID,
    attempt: int,
    job_id: str,
    started: datetime,
) -> None:
    busy = cli_runner_error("CLI_RUNNER_BUSY")
    async with sessions() as db:
        report = await db.scalar(
            select(Report)
            .where(
                Report.id == report_id,
                worker_report(),
                Report.generation_attempt == attempt,
                Report.status == "pending",
            )
            .with_for_update()
        )
        if report is None:
            return
        error_report(report, busy.code, busy.message)
        finished = datetime.now(UTC)
        db.add(
            JobRun(
                job_type="generate_report",
                idempotency_key=job_id,
                attempt=attempt,
                user_id=report.user_id,
                status="failed",
                error_code=busy.code,
                error_summary=busy.message,
                duration_ms=round((finished - started).total_seconds() * 1000),
                started_at=started,
                finished_at=finished,
            )
        )
        await db.commit()


async def generate_report_job(ctx, report_id: str, attempt: int = 1) -> None:
    report_uuid = UUID(report_id)
    sessions, settings = ctx["sessions"], ctx["settings"]
    redis = ctx.get("redis")
    job_id = report_job_id(report_uuid, attempt)
    started = datetime.now(UTC)

    async with sessions() as db:
        row = (
            await db.execute(
                select(Report.status, Report.generation_attempt)
                .join(User, User.id == Report.user_id)
                .where(Report.id == report_uuid, worker_report())
            )
        ).one_or_none()
        if row is None or row.generation_attempt != attempt or row.status != "pending":
            is_active = (
                row is not None and row.generation_attempt == attempt and row.status == "streaming"
            )
            if not is_active:
                await clear_job_state(redis, job_id)
            return
        provider = await db.scalar(default_provider_query())

    runner = _cli_runner(ctx)
    lease: CLISlotLease | None = None
    lease_provider_id: UUID | None = None
    if provider is not None and provider.provider_type == "cli_native" and runner.url:
        runner_max, effective_provider_limit = await resolve_cli_slot_limits(provider, runner)
        acquired, lease = await acquire_cli_slot(
            redis,
            runner_url=runner.url,
            provider_id=provider.id,
            global_limit=runner_max,
            provider_limit=effective_provider_limit,
        )
        if not acquired:
            delay, slot_state = await record_report_slot_busy(
                redis, job_id, arq_try=ctx.get("job_try", 1)
            )
            if delay is not None:
                await write_report_progress(
                    redis,
                    report_uuid,
                    attempt,
                    {
                        "stage": "queue",
                        "message": "CLI Runner 槽位已满，报告正在排队等待执行…",
                    },
                )
                logger.info(
                    "CLI 并发槽位已满，报告延后重排",
                    extra={
                        "report_id": str(report_uuid),
                        "attempt": attempt,
                        "provider_id": str(provider.id),
                        "slot_busy_count": slot_state.slot_busy_count,
                        "defer_seconds": round(delay, 3),
                        "global_limit": runner_max,
                        "provider_limit": effective_provider_limit,
                    },
                )
                raise Retry(defer=delay)
            await _fail_report_busy_exhausted(sessions, report_uuid, attempt, job_id, started)
            await clear_job_state(redis, job_id)
            return
        lease_provider_id = provider.id

    handed_off = False
    try:
        await clear_job_state(redis, job_id)
        async with sessions() as db:
            user = await db.scalar(
                select(User)
                .join(Report, Report.user_id == User.id)
                .where(
                    Report.id == report_uuid,
                    worker_report(),
                    Report.generation_attempt == attempt,
                    Report.status == "pending",
                )
            )
            if user is None:
                return
            claimed = await claim_report(
                db,
                user,
                report_uuid,
                settings,
                Quota(sessions, settings),
                attempt,
                runner=runner,
            )
        if claimed is None:
            return
        report, generation = claimed
        if generation:
            llm = generation[0]
            initial_lease = (
                lease
                if lease is not None
                and llm.runner is not None
                and llm.provider.id == lease_provider_id
                else None
            )
            if initial_lease is None and lease is not None:
                await safe_release_cli_slot(redis, lease)
                lease = None
            else:
                handed_off = initial_lease is not None
            final = await run_report_generation(
                sessions, redis, report, generation, initial_lease=initial_lease
            )
        else:
            if lease is not None:
                await safe_release_cli_slot(redis, lease)
                lease = None
            final = report
    finally:
        if lease is not None and not handed_off:
            with CancelScope(shield=True):
                await safe_release_cli_slot(redis, lease)
    if final is None:
        return

    async with sessions() as db:
        finished = datetime.now(UTC)
        status = {"completed": "succeeded", "cancelled": "skipped"}.get(final.status, "failed")
        db.add(
            JobRun(
                job_type="generate_report",
                idempotency_key=job_id,
                attempt=attempt,
                user_id=final.user_id,
                status=status,
                error_code=final.error_code,
                error_summary=final.error_message,
                duration_ms=round((finished - started).total_seconds() * 1000),
                started_at=started,
                finished_at=finished,
            )
        )
        await db.commit()


def _active_sources():
    return (
        Source.source_type.in_(SOURCE_TYPES),
        Source.deleted_at.is_(None),
        Source.config_json["mode"].astext.is_distinct_from(SINGLE_IMPORT),
        or_(
            Source.health_status != "paused",
            # 暂停源只有显式回滚才会写入一次验证的调度时间。
            (Source.source_type.in_(SCRAPER_TIERS)) & Source.next_fetch_at.is_not(None),
        ),
        or_(live_subscription(Source.id), Source.is_pinned_by_admin.is_(True)),
    )


async def enqueue_fetch(
    redis: ArqRedis, source_id: UUID, *, manual=False, spec_version: int | None = None
) -> str:
    bucket = int(datetime.now(UTC).timestamp()) // 60
    job_id = f"fetch:{source_id}:{bucket}"
    if spec_version is not None:
        job_id = f"fetch:{source_id}:spec:{spec_version}"
    try:
        await redis.enqueue_job("fetch_source_job", str(source_id), manual, _job_id=job_id)
    except RedisError:
        raise AppError(503, "QUEUE_UNAVAILABLE", "采集队列暂不可用，请稍后重试。") from None
    return job_id


async def enqueue_due(
    redis: ArqRedis, sources: list[Source], *, spec_version: int | None = None
) -> None:
    now = datetime.now(UTC)
    for source in sources:
        if (
            (source.health_status == "paused" and spec_version is None)
            or not source.next_fetch_at
            or source.next_fetch_at > now
        ):
            continue
        try:
            await enqueue_fetch(redis, source.id, spec_version=spec_version)
        except AppError:
            # 已提交的到期记录由下次 Cron 扫描重新入队。
            break


async def poll_due_sources_cron(ctx) -> int:
    async with ctx["sessions"]() as db:
        due = list(
            await db.scalars(
                select(Source.id)
                .where(*_active_sources(), Source.next_fetch_at <= func.now())
                .order_by(Source.next_fetch_at, Source.id)
                .limit(100)
            )
        )
    for source_id in due:
        await enqueue_fetch(ctx["redis"], source_id)
    return len(due)


async def cleanup_expired_studio_sessions_cron(ctx) -> int:
    async with ctx["sessions"]() as db:
        count = await cleanup_expired_studio_sessions(db)
        await db.commit()
    return count


async def _start(
    db: AsyncSession, source_id: UUID, job_id: str, attempt: int, manual: bool
) -> tuple[Source, JobRun] | None:
    source = await db.scalar(
        select(Source).where(Source.id == source_id, *_active_sources()).with_for_update()
    )
    if source is None:
        return None
    now = datetime.now(UTC)
    recent = await recent_runs(db, source_id, limit=1)
    previous = recent[0] if recent else None
    if (
        previous
        and previous.idempotency_key == job_id
        and previous.status in {"succeeded", "skipped"}
    ):
        return None
    if attempt > 1:
        if not previous or previous.idempotency_key != job_id:
            return None
    elif not manual and (source.next_fetch_at is None or source.next_fetch_at > now):
        return None
    elif manual and source.last_fetched_at and source.last_fetched_at > now - timedelta(seconds=60):
        return None

    await db.execute(
        update(JobRun)
        .where(
            JobRun.source_id == source_id,
            JobRun.status == "running",
            JobRun.job_type.in_(FETCH_JOB_TYPES),
        )
        .values(
            status="skipped",
            finished_at=now,
            error_code="INTERRUPTED",
            error_summary="上次采集已中断。",
        )
    )
    start = JobRun(
        source_id=source_id,
        job_type=f"fetch_{source.source_type}",
        idempotency_key=job_id,
        status="running",
        attempt=attempt,
        started_at=now,
    )
    source.last_fetched_at = now
    source.next_fetch_at = now + RECOVERY_LEASE
    db.add(start)
    await db.commit()
    return source, start


async def _capture(ctx, source: Source) -> Capture:
    settings = ctx["settings"]
    credentials = source_credentials(source, settings)
    adapter = key = None
    spec = None
    bridge = None
    async with ctx["sessions"]() as db:
        existing_urls = set(
            await db.scalars(
                select(Article.canonical_url_hash).where(Article.source_id == source.id)
            )
        )
        if source.source_type == "search":
            config = SearchSourceConfig.model_validate(source.config_json)
            adapter, key = adapter_for(
                await enabled_provider(db, config.search_provider_id), settings
            )
        if tier := SCRAPER_TIERS.get(source.source_type):
            version = await db.scalar(active_spec_query(source.id, tier))
            if version is None:
                raise invalid_spec()
            spec = stored_spec(version.spec_json, tier)
        if source.source_type == WECHAT_BRIDGE and source.config_json.get("mode") == "provider":
            config = WechatProviderConfig.model_validate(source.config_json)
            provider = await enabled_bridge(db, config.bridge_provider_id)
            bridge = bridge_feed(provider, settings, config)
    return await capture_source(
        source,
        credentials,
        existing_urls,
        SafeHttpClient(),
        adapter,
        key,
        spec=spec,
        bridge=bridge,
        settings=settings,
    )


async def _finish(
    db: AsyncSession, snapshot: Source, run: JobRun, captured: Capture, error: AppError | None
) -> tuple[int | None, SavedArticles]:
    run = await db.get(JobRun, run.id)
    now = datetime.now(UTC)
    run.finished_at = now
    run.duration_ms = round((now - run.started_at).total_seconds() * 1000)
    source = await db.scalar(
        select(Source).where(Source.id == snapshot.id, *_active_sources()).with_for_update()
    )
    if source is None or source.updated_at != snapshot.updated_at:
        if source is not None:
            # 采集期间修改了配置，使用最新配置重新投递。
            source.next_fetch_at = min(source.next_fetch_at or now, now)
        run.error_code = "SOURCE_CHANGED" if source is not None else "SOURCE_INACTIVE"
        run.status = "skipped"
        await db.commit()
        return None, SavedArticles()

    retry = None
    saved = SavedArticles()
    verify_paused = source.health_status == "paused"
    interval = timedelta(minutes=source.fetch_interval_minutes)
    run.items_fetched = captured.items_fetched
    run.items_matched = captured.items_matched
    run.items_parsed = captured.items_parsed
    if captured.items_matched:
        run.parse_rate = captured.items_parsed / captured.items_matched
    elif error is None and not captured.not_modified:
        run.parse_rate = 0.0
    if error is not None:
        run.status = "failed"
        run.error_code, run.error_summary = error.code, error.message
        source.last_error_summary = error.message
    elif captured.not_modified:
        run.status = "skipped"
        source.last_success_at = now
    else:
        run.status = "succeeded"
        saved = await save_articles(db, source, captured)
        run.items_new = len(saved.article_ids)
        source.last_success_at = now
        source.last_error_summary = None
        source.etag, source.last_modified = captured.etag, captured.last_modified

    await observe_capture(db, source, run)
    if error is not None:
        if source.consecutive_failures >= 3:
            interval = min(
                timedelta(hours=6), interval * 2 ** min(source.consecutive_failures - 3, 6)
            )
        if (
            not verify_paused
            and error.code != "SANDBOX_DISABLED"
            and run.attempt <= len(RETRY_DELAYS)
        ):
            retry = RETRY_DELAYS[run.attempt - 1]
    source.next_fetch_at = now + (
        interval if retry is None else timedelta(seconds=retry) + RECOVERY_LEASE
    )
    if verify_paused:
        source.health_status = "paused"
        source.next_fetch_at = None
    await db.commit()
    return retry, saved


async def _enqueue_saved(ctx, saved: SavedArticles) -> None:
    if not saved.article_ids:
        return
    async with ctx["sessions"]() as db:
        chat, embedding = (
            await db.execute(
                select(
                    default_provider_query().exists(), default_embedding_provider_query().exists()
                )
            )
        ).one()
        if not embedding:
            await db.execute(
                update(Article)
                .where(
                    Article.id.in_(saved.article_ids),
                    Article.embedding_status == "pending",
                    Article.embedding.is_(None),
                )
                .values(embedding_status="skipped", embedding_model=None)
            )
            await db.commit()
    if chat and saved.pending_enrichments:
        await enqueue_ai(ctx["redis"], "enrich", saved.pending_enrichments)
    elif embedding:
        await enqueue_embeddings(ctx["redis"], saved.article_ids)


async def fetch_source_job(ctx, source_id: str, manual: bool = False) -> None:
    source_id = UUID(source_id)
    lock = ctx["redis"].lock(
        f"coranto:fetch-lock:{source_id}", timeout=FETCH_TIMEOUT + 30, blocking=False
    )
    if not await lock.acquire():
        return
    try:
        async with ctx["sessions"]() as db:
            started = await _start(db, source_id, ctx["job_id"], ctx["job_try"], manual)
        if started is None:
            return
        source, run = started
        captured = Capture()
        error = None
        try:
            async with asyncio.timeout(FETCH_TIMEOUT - 8):
                captured = await _capture(ctx, source)
                if captured.error is not None:
                    raise captured.error
        except TimeoutError:
            error = AppError(502, "FETCH_TIMEOUT", "采集超时，请稍后重试。")
        except AppError as failure:
            error = (
                failure
                if failure.code in FETCH_ERRORS
                else AppError(502, "FETCH_FAILED", "采集失败，请检查信息源配置。")
            )
        except Exception:
            # 上游库的错误可能含正文、请求 URL 或凭据值。
            error = AppError(502, "FETCH_FAILED", "处理上游数据时发生错误。")
        async with ctx["sessions"]() as db:
            retry, saved = await _finish(db, source, run, captured, error)
        await _enqueue_saved(ctx, saved)
        if retry is not None:
            raise Retry(defer=retry)
    finally:
        try:
            await lock.release()
        except LockNotOwnedError:
            pass


async def import_wechat_article_job(ctx, job_run_id: str, user_id: str, url: str) -> None:
    async with ctx["sessions"]() as db:
        run = await start_import(db, UUID(job_run_id), UUID(user_id), url, ctx["job_try"])
    if run is None:
        return
    error = None
    try:
        async with asyncio.timeout(WECHAT_IMPORT_TIMEOUT - 5):
            article = await fetch_import(url)
    except TimeoutError:
        error = AppError(502, "FETCH_TIMEOUT", "公众号文章导入超时，可重新提交链接。")
    except AppError as failure:
        error = failure
    except Exception:
        error = AppError(502, "FETCH_FAILED", "处理公众号文章时发生错误，可重新提交链接。")
    async with ctx["sessions"]() as db:
        if error is not None:
            retry = error.code in {"PROVIDER_UNAVAILABLE", "FETCH_TIMEOUT"} and run.attempt <= len(
                RETRY_DELAYS
            )
            await fail_import(db, run, error, will_retry=retry)
            if retry:
                raise Retry(defer=RETRY_DELAYS[run.attempt - 1])
            return
        saved = await finish_import(db, run, article)
    await _enqueue_saved(ctx, saved)
