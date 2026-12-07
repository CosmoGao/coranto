from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request
from redis.exceptions import RedisError

from app.core.db import DB
from app.core.errors import AppError
from app.core.security import RATE_LIMIT_SCRIPT, ReadReports, WriteReports
from app.models.schedules import NotificationChannel, ReportSchedule, ReportScheduleRun
from app.schemas.schedules import (
    ChannelCreate,
    ChannelPatch,
    ChannelTestView,
    ChannelView,
    DeliveryStatus,
    DeliveryView,
    ScheduleCreate,
    SchedulePatch,
    ScheduleRunView,
    ScheduleView,
)
from app.schemas.sources import Page
from app.services import schedule_service as service
from app.services.notify.base import NotificationPayload, NotifyFailure

router = APIRouter(tags=["schedules"])


async def _limit(request: Request, user_id: UUID, action: str, maximum: int) -> None:
    key = f"coranto:report-schedules:{action}:{user_id}"
    try:
        count = await request.app.state.redis.eval(RATE_LIMIT_SCRIPT, 1, key, 60)
    except RedisError:
        raise AppError(503, "SERVICE_UNAVAILABLE", "限频服务暂不可用，请稍后重试。") from None
    if count > maximum:
        raise AppError(
            429, "RATE_LIMITED", "操作过于频繁，请稍后重试。", headers={"Retry-After": "60"}
        )


@router.get("/notification-channels")
async def channels(identity: ReadReports, db: DB) -> list[ChannelView]:
    rows = await db.scalars(
        service.channel_query(identity.user.id).order_by(
            NotificationChannel.created_at.desc(),
            NotificationChannel.id.desc(),
        )
    )
    return [service.channel_view(row) for row in rows]


@router.post("/notification-channels", status_code=201)
async def create_channel(
    data: ChannelCreate, identity: WriteReports, db: DB, request: Request
) -> ChannelView:
    return await service.save_channel(db, request.app.state.settings, identity.user.id, data)


@router.get("/notification-channels/{channel_id}")
async def channel(channel_id: UUID, identity: ReadReports, db: DB) -> ChannelView:
    return service.channel_view(await service.get_channel(db, identity.user.id, channel_id))


@router.patch("/notification-channels/{channel_id}")
async def update_channel(
    channel_id: UUID, data: ChannelPatch, identity: WriteReports, db: DB, request: Request
) -> ChannelView:
    return await service.save_channel(
        db, request.app.state.settings, identity.user.id, data, channel_id
    )


@router.delete("/notification-channels/{channel_id}", status_code=204)
async def delete_channel(channel_id: UUID, identity: WriteReports, db: DB) -> None:
    row = await service.get_channel(db, identity.user.id, channel_id, lock=True)
    await db.delete(row)
    await db.commit()


@router.post("/notification-channels/{channel_id}/test")
async def test_channel(
    channel_id: UUID, identity: WriteReports, db: DB, request: Request
) -> ChannelTestView:
    channel = await service.get_channel(db, identity.user.id, channel_id)
    await db.commit()
    await _limit(request, identity.user.id, "test", 5)
    payload = NotificationPayload("邸报推送测试", "这是一条来自邸报 Coranto 的测试消息。")
    try:
        result = await service.dispatch_channel(channel, request.app.state.settings, payload)
    except NotifyFailure as error:
        http_status = 400 if error.code == "SSRF_BLOCKED" else 502
        if error.code == "CREDENTIAL_UNAVAILABLE":
            http_status = 422
        raise AppError(http_status, error.code, error.message) from None
    return ChannelTestView(http_status=result)


@router.get("/report-schedules")
async def schedules(identity: ReadReports, db: DB) -> list[ScheduleView]:
    rows = list(
        await db.scalars(
            service.schedule_query(identity.user.id).order_by(
                ReportSchedule.created_at.desc(),
                ReportSchedule.id.desc(),
            )
        )
    )
    return await service.schedule_views(db, rows)


@router.post("/report-schedules", status_code=201)
async def create_schedule(data: ScheduleCreate, identity: WriteReports, db: DB) -> ScheduleView:
    return await service.save_schedule(db, identity.user.id, data)


@router.get("/report-schedules/{schedule_id}")
async def schedule(schedule_id: UUID, identity: ReadReports, db: DB) -> ScheduleView:
    row = await service.get_schedule(db, identity.user.id, schedule_id)
    return (await service.schedule_views(db, [row]))[0]


@router.patch("/report-schedules/{schedule_id}")
async def update_schedule(
    schedule_id: UUID, data: SchedulePatch, identity: WriteReports, db: DB
) -> ScheduleView:
    return await service.save_schedule(db, identity.user.id, data, schedule_id)


@router.delete("/report-schedules/{schedule_id}", status_code=204)
async def delete_schedule(schedule_id: UUID, identity: WriteReports, db: DB) -> None:
    row = await service.get_schedule(db, identity.user.id, schedule_id, lock=True)
    await db.delete(row)
    await db.commit()


@router.post("/report-schedules/{schedule_id}/run-now", status_code=202)
async def run_now(
    schedule_id: UUID, identity: WriteReports, db: DB, request: Request
) -> ScheduleRunView:
    user_id = identity.user.id
    schedule = await service.get_schedule(db, user_id, schedule_id, lock=True)
    await _limit(request, user_id, "run-now", 2)
    run = ReportScheduleRun(
        schedule_id=schedule.id,
        user_id=user_id,
        trigger_mode="manual",
        scheduled_for=datetime.now(UTC),
        status="queued",
    )
    service.record_run_status(schedule, run)
    db.add(run)
    await db.commit()
    await service.enqueue_run(request.app.state.redis, run.id)
    return ScheduleRunView.model_validate(run)


@router.get("/report-schedules/{schedule_id}/runs")
async def runs(
    schedule_id: UUID,
    identity: ReadReports,
    db: DB,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[ScheduleRunView]:
    return await service.list_runs(db, identity.user.id, schedule_id, limit)


@router.get("/report-deliveries")
async def deliveries(
    identity: ReadReports,
    db: DB,
    page: Annotated[int, Query(ge=1, le=2**31 - 1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    report_id: UUID | None = None,
    schedule_id: UUID | None = None,
    channel_id: UUID | None = None,
    status: DeliveryStatus | None = None,
) -> Page[DeliveryView]:
    return await service.list_deliveries(
        db,
        identity.user.id,
        page,
        page_size,
        report_id=report_id,
        schedule_id=schedule_id,
        channel_id=channel_id,
        status=status,
    )


@router.post("/report-deliveries/{delivery_id}/retry", status_code=202)
async def retry(
    delivery_id: UUID, identity: WriteReports, db: DB, request: Request
) -> DeliveryView:
    row = await service.retry_delivery(db, identity.user.id, delivery_id)
    await service.enqueue_delivery(request.app.state.redis, row.id, row.attempt, row.next_retry_at)
    return DeliveryView.model_validate(row)
