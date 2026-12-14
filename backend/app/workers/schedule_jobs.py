import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from anyio import CancelScope
from arq import Retry
from sqlalchemy import func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.errors import AppError
from app.models.accounts import User
from app.models.reports import Report
from app.models.schedules import (
    NotificationChannel,
    ReportDelivery,
    ReportSchedule,
    ReportScheduleChannel,
    ReportScheduleRun,
)
from app.schemas.reports import ReportCreate
from app.schemas.schedules import ScheduleFilter
from app.services.ai.cli_runner_client import error as cli_runner_error
from app.services.ai.cli_slots import (
    CLISlotLease,
    acquire_cli_slot,
    clear_job_state,
    record_report_slot_busy,
    resolve_cli_slot_limits,
    safe_release_cli_slot,
)
from app.services.ai.provider import default_provider_query
from app.services.ai.quota import Quota
from app.services.notify.base import NotificationPayload, NotifyFailure
from app.services.report_service import (
    CLI_REPORT_GENERATION_TIMEOUT,
    claim_report,
    filtered_material_rows,
    get_template,
    prepare_report,
    snapshots_for_report,
)
from app.services.report_stream import run_report_generation
from app.services.schedule_service import (
    channel_query,
    deliveries_for,
    dispatch_channel,
    enqueue_delivery,
    enqueue_run,
    next_slot,
    record_run_status,
)
from app.workers.ai_jobs import _cli_runner

logger = logging.getLogger(__name__)
SCHEDULE_JOB_TIMEOUT = CLI_REPORT_GENERATION_TIMEOUT + 40
RUN_LEASE = timedelta(seconds=SCHEDULE_JOB_TIMEOUT + 20)
DELIVERY_LEASE = timedelta(seconds=60)
RETRY_DELAYS = (30, 120, 300)
BATCH = 50


async def poll_due_report_schedules_cron(ctx) -> None:
    now = datetime.now(UTC)
    run_ids = []
    async with ctx["sessions"]() as db:
        schedules = list(
            await db.scalars(
                select(ReportSchedule)
                .where(ReportSchedule.is_enabled, ReportSchedule.next_run_at <= now)
                .order_by(ReportSchedule.next_run_at, ReportSchedule.id)
                .limit(BATCH)
                .with_for_update(skip_locked=True)
            )
        )
        for schedule in schedules:
            slot = schedule.next_run_at
            run = await db.scalar(
                insert(ReportScheduleRun)
                .values(
                    id=uuid7(),
                    schedule_id=schedule.id,
                    user_id=schedule.user_id,
                    trigger_mode="scheduled",
                    scheduled_for=slot,
                    status="queued",
                )
                .on_conflict_do_nothing(
                    index_elements=["schedule_id", "scheduled_for"],
                    index_where=text("trigger_mode = 'scheduled'"),
                )
                .returning(ReportScheduleRun)
            )
            schedule.next_run_at = next_slot(
                schedule.schedule_type,
                schedule.schedule_config_json,
                schedule.timezone,
                now,
                previous_slot=slot,
            )
            if run:
                record_run_status(schedule, run)
                run_ids.append(run.id)
        await db.commit()
    for run_id in run_ids:
        await enqueue_run(ctx["redis"], run_id)


async def _lock_run(db: AsyncSession, run_id: UUID):
    identity = (
        await db.execute(
            select(ReportScheduleRun.schedule_id, ReportScheduleRun.user_id).where(
                ReportScheduleRun.id == run_id
            )
        )
    ).one_or_none()
    if identity is None:
        return None
    schedule = await db.scalar(
        select(ReportSchedule)
        .where(
            ReportSchedule.id == identity.schedule_id, ReportSchedule.user_id == identity.user_id
        )
        .with_for_update()
    )
    if schedule is None:
        return None
    run = await db.scalar(
        select(ReportScheduleRun)
        .where(ReportScheduleRun.id == run_id, ReportScheduleRun.user_id == identity.user_id)
        .with_for_update()
    )
    return (run, schedule) if run else None


def _finish_run(
    run: ReportScheduleRun, schedule: ReportSchedule, status: str, error: AppError | None = None
) -> None:
    run.status = status
    run.finished_at = datetime.now(UTC)
    if error:
        run.error_code = error.code
        run.error_summary = error.message
    record_run_status(schedule, run)


async def _prepare_run(db: AsyncSession, run, schedule, user, settings, quota) -> None:
    filters = ScheduleFilter.model_validate(schedule.filter_config_json)
    window = run.scheduled_for - timedelta(hours=schedule.lookback_hours), run.scheduled_for
    rows = await filtered_material_rows(
        db,
        user,
        filters,
        min(schedule.max_articles, settings.coranto_basket_limit),
        date_window=window,
    )
    run.matched_articles = len(rows)
    if not rows and schedule.skip_if_empty:
        _finish_run(run, schedule, "skipped_empty")
        return
    template = (
        await get_template(db, user.id, schedule.template_id, lock=True)
        if schedule.template_id
        else None
    )
    local_date = run.scheduled_for.astimezone(ZoneInfo(schedule.timezone)).date()
    created = await prepare_report(
        db,
        user,
        settings,
        quota,
        ReportCreate(
            title=f"{schedule.name} · {local_date}",
            extra_instructions=schedule.extra_instructions,
            filter_snapshot=filters,
        ),
        rows,
        template,
        schedule_id=schedule.id,
        trigger_mode="scheduled" if run.trigger_mode == "scheduled" else "schedule_manual",
    )
    run.report_id = created.id


async def _claim_run(ctx, run_id: UUID, quota: Quota) -> tuple[User, UUID] | None:
    now = datetime.now(UTC)
    async with ctx["sessions"]() as db:
        locked = await _lock_run(db, run_id)
        if locked is None:
            return None
        run, schedule = locked
        if run.status == "running" and run.started_at > now - RUN_LEASE:
            return None
        if run.status not in {"queued", "running"}:
            return None
        user = await db.get(User, run.user_id)
        try:
            if not user or not user.is_active:
                raise AppError(409, "USER_INACTIVE", "计划所属账号已停用。")
            if run.status == "queued":
                if run.trigger_mode == "scheduled" and not schedule.is_enabled:
                    raise AppError(409, "SCHEDULE_DISABLED", "定时计划已暂停。")
                run.started_at = now
                await _prepare_run(db, run, schedule, user, ctx["settings"], quota)
            elif not run.report_id:
                raise AppError(409, "REPORT_UNAVAILABLE", "报告已被删除或生成已中断。")
        except AppError as error:
            _finish_run(run, schedule, "failed", error)
        if run.status in {"queued", "running"}:
            run.status = "running"
            run.started_at = now
            record_run_status(schedule, run)
        await db.commit()
        return (user, run.report_id) if run.status == "running" else None


async def _archive_run(ctx, run_id: UUID, report_id: UUID) -> None:
    async with ctx["sessions"]() as db:
        locked = await _lock_run(db, run_id)
        if locked is None:
            return
        run, schedule = locked
        if run.status != "running":
            return
        report = await db.scalar(
            select(Report)
            .where(
                Report.id == report_id,
                Report.user_id == run.user_id,
                Report.generation_attempt == 1,
            )
            .with_for_update(read=True, key_share=True)
        )
        deliveries = []
        if report is None or report.status != "completed":
            _finish_run(
                run,
                schedule,
                "failed",
                AppError(
                    409,
                    report.error_code or "REPORT_FAILED" if report else "REPORT_UNAVAILABLE",
                    report.error_message or "报告生成未完成。" if report else "报告已不可用。",
                ),
            )
        else:
            if schedule.is_enabled or run.trigger_mode == "manual":
                channels = list(
                    await db.scalars(
                        channel_query(run.user_id)
                        .join(
                            ReportScheduleChannel,
                            ReportScheduleChannel.channel_id == NotificationChannel.id,
                        )
                        .where(
                            ReportScheduleChannel.schedule_id == run.schedule_id,
                            NotificationChannel.is_enabled,
                        )
                        .order_by(NotificationChannel.id)
                        .with_for_update(of=NotificationChannel, read=True, key_share=True)
                    )
                )
                deliveries = deliveries_for(db, report, channels, run.id)
            _finish_run(run, schedule, "succeeded")
        await db.commit()
    for delivery in deliveries:
        await enqueue_delivery(ctx["redis"], delivery.id, delivery.attempt, delivery.next_retry_at)


async def _fail_run_busy_exhausted(ctx, run_id: UUID) -> None:
    now = datetime.now(UTC)
    busy = cli_runner_error("CLI_RUNNER_BUSY")
    async with ctx["sessions"]() as db:
        locked = await _lock_run(db, run_id)
        if locked is None:
            return
        run, schedule = locked
        if (
            run.status == "running"
            and run.started_at is not None
            and run.started_at > now - RUN_LEASE
        ):
            return
        if run.status not in {"queued", "running"}:
            return
        _finish_run(run, schedule, "failed", busy)
        await db.commit()


async def run_scheduled_report_job(ctx, run_id: str) -> None:
    run_uuid = UUID(run_id)
    redis = ctx.get("redis")
    job_id = f"report-run:{run_uuid}"
    now = datetime.now(UTC)

    async with ctx["sessions"]() as db:
        run_row = (
            await db.execute(
                select(ReportScheduleRun.status, ReportScheduleRun.started_at).where(
                    ReportScheduleRun.id == run_uuid
                )
            )
        ).one_or_none()
        if run_row is None or run_row.status not in {"queued", "running"}:
            await clear_job_state(redis, job_id)
            return
        if (
            run_row.status == "running"
            and run_row.started_at is not None
            and run_row.started_at > now - RUN_LEASE
        ):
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
                logger.info(
                    "CLI 并发槽位已满，定时报告延后重排",
                    extra={
                        "run_id": str(run_uuid),
                        "provider_id": str(provider.id),
                        "slot_busy_count": slot_state.slot_busy_count,
                        "defer_seconds": round(delay, 3),
                        "global_limit": runner_max,
                        "provider_limit": effective_provider_limit,
                    },
                )
                raise Retry(defer=delay)
            await _fail_run_busy_exhausted(ctx, run_uuid)
            await clear_job_state(redis, job_id)
            return
        lease_provider_id = provider.id

    handed_off = False
    try:
        await clear_job_state(redis, job_id)
        quota = Quota(ctx["sessions"], ctx["settings"])
        claimed = await _claim_run(ctx, run_uuid, quota)
        if claimed is None:
            return
        user, report_id = claimed
        async with ctx["sessions"]() as db:
            generation_claim = await claim_report(
                db, user, report_id, ctx["settings"], quota, runner=runner
            )
        if generation_claim is not None:
            report, generation = generation_claim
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
                await run_report_generation(
                    ctx["sessions"],
                    redis,
                    report,
                    generation,
                    initial_lease=initial_lease,
                )
        if lease is not None and not handed_off:
            await safe_release_cli_slot(redis, lease)
            lease = None
        await _archive_run(ctx, run_uuid, report_id)
    finally:
        if lease is not None and not handed_off:
            with CancelScope(shield=True):
                await safe_release_cli_slot(redis, lease)


def _delivery_failure(delivery: ReportDelivery, error: NotifyFailure, now: datetime) -> None:
    delivery.http_status = error.http_status
    delivery.error_code = error.code
    delivery.error_summary = error.message
    delivery.updated_at = now
    if error.retryable and 0 < delivery.attempt < delivery.max_attempts:
        delivery.status = "pending"
        delivery.next_retry_at = now + timedelta(seconds=RETRY_DELAYS[delivery.attempt - 1])
    else:
        delivery.status = "failed"
        delivery.next_retry_at = None


async def _claim_delivery(ctx, delivery_id: UUID):
    now = datetime.now(UTC)
    async with ctx["sessions"]() as db:
        delivery = await db.get(ReportDelivery, delivery_id, with_for_update=True)
        if not delivery or delivery.status != "pending":
            return None
        if delivery.next_retry_at and delivery.next_retry_at > now:
            return None
        user = await db.get(User, delivery.user_id)
        channel = await db.scalar(
            channel_query(delivery.user_id).where(
                NotificationChannel.id == delivery.channel_id, NotificationChannel.is_enabled
            )
        )
        report = await db.scalar(
            select(Report).where(
                Report.id == delivery.report_id,
                Report.user_id == delivery.user_id,
                Report.status == "completed",
            )
        )
        failure = None
        if not user or not user.is_active:
            failure = NotifyFailure("USER_INACTIVE", "报告所属账号已停用。")
        elif channel is None:
            failure = NotifyFailure("CHANNEL_DISABLED", "推送通道已停用或删除。")
        elif report is None:
            failure = NotifyFailure("REPORT_UNAVAILABLE", "报告已不可用。")
        if failure:
            _delivery_failure(delivery, failure, now)
            await db.commit()
            return None
        name = await db.scalar(
            select(ReportSchedule.name).where(
                ReportSchedule.id == report.schedule_id, ReportSchedule.user_id == delivery.user_id
            )
        )
        citations, _ = await snapshots_for_report(db, report)
        payload = NotificationPayload(
            title=report.title,
            content_markdown=report.content_markdown,
            report_id=report.id,
            schedule_name=name,
            created_at=report.created_at,
            citations=citations,
            delivery_id=delivery.id,
        )
        delivery.attempt += 1
        delivery.status = "sending"
        delivery.next_retry_at = None
        delivery.updated_at = now
        await db.commit()
        return delivery.attempt, channel, payload


async def deliver_report_job(ctx, delivery_id: str) -> None:
    delivery_uuid = UUID(delivery_id)
    claimed = await _claim_delivery(ctx, delivery_uuid)
    if claimed is None:
        return
    attempt, channel, payload = claimed
    status, failure = None, None
    try:
        status = await dispatch_channel(channel, ctx["settings"], payload)
    except NotifyFailure as error:
        failure = error
    except Exception as error:
        logger.error("报告推送失败", extra={"exception_type": type(error).__name__})
        failure = NotifyFailure("NOTIFY_FAILED", "推送未能完成，请检查通道配置。")
    async with ctx["sessions"]() as db:
        delivery = await db.get(ReportDelivery, delivery_uuid, with_for_update=True)
        if not delivery or delivery.status != "sending" or delivery.attempt != attempt:
            return
        now = datetime.now(UTC)
        if failure:
            _delivery_failure(delivery, failure, now)
        else:
            delivery.status = "succeeded"
            delivery.error_code = delivery.error_summary = None
            delivery.http_status = status
            delivery.sent_at = delivery.updated_at = now
        await db.commit()
    if delivery.next_retry_at:
        await enqueue_delivery(ctx["redis"], delivery.id, delivery.attempt, delivery.next_retry_at)


async def recover_deliveries_cron(ctx) -> None:
    now = datetime.now(UTC)
    async with ctx["sessions"]() as db:
        run_ids = list(
            await db.scalars(
                select(ReportScheduleRun.id)
                .where(
                    or_(
                        ReportScheduleRun.status == "queued",
                        (ReportScheduleRun.status == "running")
                        & (ReportScheduleRun.started_at <= now - RUN_LEASE),
                    )
                )
                .order_by(ReportScheduleRun.created_at)
                .limit(BATCH)
            )
        )
        stale = list(
            await db.scalars(
                select(ReportDelivery)
                .where(
                    ReportDelivery.status == "sending",
                    ReportDelivery.updated_at <= now - DELIVERY_LEASE,
                )
                .order_by(ReportDelivery.updated_at)
                .limit(BATCH)
                .with_for_update(skip_locked=True)
            )
        )
        for delivery in stale:
            _delivery_failure(
                delivery,
                NotifyFailure(
                    "DELIVERY_INTERRUPTED",
                    "推送中断，接收方状态未知。",
                    retryable=True,
                ),
                now,
            )
        ready = list(
            await db.scalars(
                select(ReportDelivery)
                .where(
                    ReportDelivery.status == "pending",
                    or_(
                        ReportDelivery.next_retry_at.is_(None), ReportDelivery.next_retry_at <= now
                    ),
                )
                .order_by(func.coalesce(ReportDelivery.next_retry_at, ReportDelivery.created_at))
                .limit(BATCH)
            )
        )
        await db.commit()
    for run_id in run_ids:
        await enqueue_run(ctx["redis"], run_id)
    for delivery in [*ready, *(item for item in stale if item.next_retry_at)]:
        await enqueue_delivery(ctx["redis"], delivery.id, delivery.attempt, delivery.next_retry_at)
