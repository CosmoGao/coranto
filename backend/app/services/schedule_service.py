import json
import re
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from arq.connections import ArqRedis
from croniter import CroniterError, croniter
from pydantic import ValidationError
from redis.exceptions import RedisError
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.config import Settings
from app.core.crypto import CredentialCipher, CredentialDecryptionError, credential_aad
from app.core.errors import AppError
from app.core.ssrf import validate_http_url
from app.models.reports import Report
from app.models.schedules import (
    NotificationChannel,
    ReportDelivery,
    ReportSchedule,
    ReportScheduleChannel,
    ReportScheduleRun,
)
from app.schemas.schedules import (
    ChannelCreate,
    ChannelPatch,
    ChannelView,
    CronConfig,
    DailyConfig,
    DeliveryStatus,
    DeliveryView,
    ScheduleCreate,
    ScheduleFilter,
    SchedulePatch,
    ScheduleRunView,
    ScheduleView,
    WeeklyConfig,
)
from app.schemas.sources import Page
from app.services.notify import CONFIG_MODELS, send_notification
from app.services.notify.base import NotificationPayload, NotifyFailure, unavailable_credentials
from app.services.notify.webhook import validate_headers
from app.services.report_service import get_report, get_template
from app.services.source_service import commit_conflict

SCHEDULE_CONFIGS = {"daily": DailyConfig, "weekly": WeeklyConfig, "cron": CronConfig}
CREDENTIAL_FIELDS = {
    "feishu_webhook": {"webhook_url", "signing_secret"},
    "generic_webhook": {"webhook_url", "signing_secret", "headers"},
    "email_smtp": {"username", "password"},
}


def invalid(field: str, message: str) -> AppError:
    return AppError(422, "VALIDATION_ERROR", message, details={"fields": {field: message}})


def _missing() -> AppError:
    return AppError(404, "NOT_FOUND", "找不到指定记录。")


def channel_query(user_id: UUID):
    return select(NotificationChannel).where(NotificationChannel.user_id == user_id)


async def get_channel(
    db: AsyncSession, user_id: UUID, channel_id: UUID, *, lock: bool = False
) -> NotificationChannel:
    query = channel_query(user_id).where(NotificationChannel.id == channel_id)
    channel = await db.scalar(query.with_for_update() if lock else query)
    if channel is None:
        raise _missing()
    return channel


def channel_view(channel: NotificationChannel) -> ChannelView:
    return ChannelView(
        id=channel.id,
        name=channel.name,
        channel_type=channel.channel_type,
        config=CONFIG_MODELS[channel.channel_type].model_validate(channel.config_json),
        target_hint=channel.target_hint,
        credential_configured=channel.encrypted_credentials is not None,
        credential_updated_at=channel.credential_updated_at,
        is_enabled=channel.is_enabled,
        created_at=channel.created_at,
        updated_at=channel.updated_at,
    )


def channel_credentials(channel: NotificationChannel, settings: Settings) -> dict:
    if channel.encrypted_credentials is None:
        return {}
    try:
        value = CredentialCipher.from_settings(settings).decrypt(
            channel.encrypted_credentials, aad=_channel_aad(channel.id)
        )
        return json.loads(value)
    except (CredentialDecryptionError, ValueError):
        raise unavailable_credentials() from None


def _channel_aad(channel_id: UUID) -> bytes:
    return credential_aad("notification_channels", channel_id, "encrypted_credentials")


async def save_channel(
    db: AsyncSession,
    settings: Settings,
    user_id: UUID,
    data: ChannelCreate | ChannelPatch,
    channel_id: UUID | None = None,
) -> ChannelView:
    creating = isinstance(data, ChannelCreate)
    if creating:
        channel = NotificationChannel(
            id=uuid7(),
            user_id=user_id,
            name=data.name,
            channel_type=data.channel_type,
            is_enabled=data.is_enabled,
        )
        db.add(channel)
    else:
        channel = await get_channel(db, user_id, channel_id, lock=True)

    kind = channel.channel_type
    supplied = {
        key: (
            {name: item.get_secret_value() for name, item in value.items()}
            if key == "headers"
            else value.get_secret_value()
        )
        for key, value in data.credentials
        if value is not None
    }
    changes = {key: value for key, value in supplied.items() if value}
    clear = isinstance(data, ChannelPatch) and data.clear_credentials
    if (supplied.keys() - CREDENTIAL_FIELDS[kind]) or (clear and changes):
        raise invalid("credentials", "请检查通道凭据，清空和替换须分开提交。")

    config = channel.config_json or {}
    if data.config is not None:
        try:
            config = (
                CONFIG_MODELS[kind]
                .model_validate({**config, **data.config})
                .model_dump(mode="json")
            )
        except ValidationError:
            raise invalid("config", "请检查通道设置，邮件头不能包含换行。") from None
        channel.config_json = config

    if creating or clear or changes or (kind == "email_smtp" and data.config is not None):
        try:
            credentials = {} if clear else {**channel_credentials(channel, settings), **changes}
        except NotifyFailure:
            raise invalid("credentials", "请先清空旧凭据，再填写新凭据。") from None

        if kind == "email_smtp":
            username = credentials.get("username")
            if bool(username) != bool(credentials.get("password")):
                raise invalid("credentials", "请同时填写 SMTP 用户名和密码。")
            if username and config["security"] == "none":
                raise invalid("credentials", "SMTP 账密需要 STARTTLS 或 TLS。")
        else:
            url = credentials.get("webhook_url")
            if creating and not url:
                raise invalid("credentials", "请填写 Webhook URL。")
            if url:
                try:
                    target = validate_http_url(url)
                    if kind == "feishu_webhook" and target.scheme != "https":
                        raise ValueError
                    channel.target_hint = f"{target.raw_host.decode()}/…"
                except (AppError, ValueError):
                    raise invalid(
                        "credentials", "请填写有效的 Webhook URL，飞书要求 HTTPS。"
                    ) from None
            else:
                channel.target_hint = ""
            try:
                validate_headers(credentials.get("headers", {}))
            except ValueError:
                raise invalid("credentials", "请检查自定义请求头的名称和值。") from None
        if clear or changes:
            channel.encrypted_credentials = (
                CredentialCipher.from_settings(settings).encrypt(
                    json.dumps(credentials).encode(), aad=_channel_aad(channel.id)
                )
                if credentials
                else None
            )
            channel.credential_updated_at = datetime.now(UTC)

    if kind == "email_smtp":
        suffix = f":{config['port']} → {len(config['to_addresses'])} 位收件人"
        host = config["host"]
        limit = 255 - len(suffix)
        channel.target_hint = (host if len(host) <= limit else host[: limit - 1] + "…") + suffix
    for field in ("name", "is_enabled"):
        if (value := getattr(data, field)) is not None:
            setattr(channel, field, value)
    channel.updated_at = datetime.now(UTC)
    await commit_conflict(db, "已有同名推送通道。")
    return channel_view(channel)


async def dispatch_channel(
    channel: NotificationChannel, settings: Settings, payload: NotificationPayload
) -> int | None:
    return await send_notification(
        channel.channel_type,
        channel.config_json,
        channel_credentials(channel, settings),
        payload,
        settings,
    )


def cron_expression(kind: str, config: dict) -> str:
    if kind == "cron":
        return config["expression"]
    days = "*"
    if kind == "weekly":
        days = ",".join(str((day + 1) % 7) for day in sorted(config["weekdays"]))
    return f"{config['minute']} {config['hour']} * * {days}"


def next_slot(
    kind: str,
    config: dict,
    timezone: str,
    after: datetime,
    *,
    previous_slot: datetime | None = None,
) -> datetime:
    zone = ZoneInfo(timezone)
    local_now = after.astimezone(zone).replace(tzinfo=None)
    expression = cron_expression(kind, config)
    if kind == "cron" and (
        len(expression.split()) != 5
        or re.search(r"(?:^|[ ,])(?:r|h)(?=[,(/ ]|$)", expression, re.IGNORECASE)
    ):
        raise ValueError("Cron 须使用固定的五字段表达式。")
    clock = croniter(expression, local_now)
    if kind == "cron":
        # 同一个有效小时内，多个分钟值必然产生不足 60 分钟的相邻触发。
        if len(clock.expanded[0]) != 1 or clock.expanded[0][0] == "*":
            raise ValueError("Cron 最小触发间隔须为 60 分钟。")
    while True:
        local = clock.get_next(datetime)
        instant = local.replace(tzinfo=zone, fold=0).astimezone(UTC)
        # 跳过不存在的本地时刻。回拨时，每个墙上时刻只取第一次。
        if instant.astimezone(zone).replace(tzinfo=None) != local or instant <= after:
            continue
        if kind == "cron" and previous_slot and instant - previous_slot < timedelta(hours=1):
            continue
        return instant


def schedule_query(user_id: UUID):
    return select(ReportSchedule).where(ReportSchedule.user_id == user_id)


async def get_schedule(
    db: AsyncSession, user_id: UUID, schedule_id: UUID, *, lock: bool = False
) -> ReportSchedule:
    query = schedule_query(user_id).where(ReportSchedule.id == schedule_id)
    schedule = await db.scalar(query.with_for_update() if lock else query)
    if schedule is None:
        raise _missing()
    return schedule


async def schedule_views(db: AsyncSession, schedules: list[ReportSchedule]) -> list[ScheduleView]:
    channel_ids = {schedule.id: [] for schedule in schedules}
    if channel_ids:
        links = await db.scalars(
            select(ReportScheduleChannel)
            .join(NotificationChannel, NotificationChannel.id == ReportScheduleChannel.channel_id)
            .join(ReportSchedule, ReportSchedule.id == ReportScheduleChannel.schedule_id)
            .where(
                ReportScheduleChannel.schedule_id.in_(channel_ids),
                NotificationChannel.user_id == ReportSchedule.user_id,
            )
            .order_by(ReportScheduleChannel.channel_id)
        )
        for link in links:
            channel_ids[link.schedule_id].append(link.channel_id)
    return [
        ScheduleView(
            id=schedule.id,
            name=schedule.name,
            is_enabled=schedule.is_enabled,
            schedule_type=schedule.schedule_type,
            schedule_config=SCHEDULE_CONFIGS[schedule.schedule_type].model_validate(
                schedule.schedule_config_json
            ),
            timezone=schedule.timezone,
            lookback_hours=schedule.lookback_hours,
            max_articles=schedule.max_articles,
            skip_if_empty=schedule.skip_if_empty,
            filter_config=ScheduleFilter.model_validate(schedule.filter_config_json),
            template_id=schedule.template_id,
            extra_instructions=schedule.extra_instructions,
            last_run_at=schedule.last_run_at,
            last_run_status=schedule.last_run_status,
            next_run_at=schedule.next_run_at,
            channel_ids=channel_ids[schedule.id],
            created_at=schedule.created_at,
            updated_at=schedule.updated_at,
        )
        for schedule in schedules
    ]


async def selected_channels(
    db: AsyncSession, user_id: UUID, channel_ids: list[UUID], *, enabled_only: bool = False
) -> list[NotificationChannel]:
    if not channel_ids:
        return []
    query = channel_query(user_id).where(NotificationChannel.id.in_(channel_ids))
    if enabled_only:
        query = query.where(NotificationChannel.is_enabled)
    channels = list(
        await db.scalars(
            query.order_by(NotificationChannel.id).with_for_update(read=True, key_share=True)
        )
    )
    if len(channels) != len(set(channel_ids)):
        raise invalid("channel_ids", "请选择本人可用的推送通道。")
    return channels


async def save_schedule(
    db: AsyncSession,
    user_id: UUID,
    data: ScheduleCreate | SchedulePatch,
    schedule_id: UUID | None = None,
) -> ScheduleView:
    creating = isinstance(data, ScheduleCreate)
    now = datetime.now(UTC)
    if creating:
        schedule = ReportSchedule(
            id=uuid7(),
            user_id=user_id,
            name=data.name,
            schedule_type=data.schedule_type,
            timezone="Asia/Shanghai",
            is_enabled=True,
            lookback_hours=168 if data.schedule_type == "weekly" else 24,
            max_articles=30,
            skip_if_empty=True,
            filter_config_json={},
        )
    else:
        schedule = await get_schedule(db, user_id, schedule_id, lock=True)
    changes = data.model_dump(
        exclude_unset=True,
        exclude_none=True,
        exclude={
            "schedule_config",
            "filter_config",
            "channel_ids",
            "template_id",
            "extra_instructions",
        },
    )
    kind = changes.get("schedule_type", schedule.schedule_type)
    same_type = kind == schedule.schedule_type
    config = {} if creating or not same_type else schedule.schedule_config_json
    timezone = changes.get("timezone", schedule.timezone)
    try:
        ZoneInfo(timezone)
    except (ValueError, ZoneInfoNotFoundError):
        raise invalid("timezone", "请输入有效的 IANA 时区，如 Asia/Shanghai。") from None
    try:
        normalized = SCHEDULE_CONFIGS[kind].model_validate(
            {**config, **(data.schedule_config or {})}
        )
        config = normalized.model_dump(mode="json")
        next_run = next_slot(kind, config, timezone, now)
    except (ValueError, CroniterError, OverflowError):
        raise invalid(
            "schedule_config", "请检查运行时间。Cron 须为五字段表达式，间隔至少 60 分钟。"
        ) from None

    if "template_id" in data.model_fields_set:
        if data.template_id is not None:
            try:
                await get_template(db, user_id, data.template_id, lock=True)
            except AppError:
                raise invalid("template_id", "所选报告模板不可用。") from None
        schedule.template_id = data.template_id
    if data.channel_ids is not None:
        await selected_channels(db, user_id, data.channel_ids)

    timing_changed = (
        creating
        or not same_type
        or schedule.timezone != timezone
        or config != schedule.schedule_config_json
        or changes.get("is_enabled", schedule.is_enabled) != schedule.is_enabled
    )
    for field, value in changes.items():
        setattr(schedule, field, value)
    schedule.schedule_config_json = config
    if data.filter_config is not None:
        schedule.filter_config_json = data.filter_config.model_dump(mode="json", exclude_unset=True)
    if "extra_instructions" in data.model_fields_set:
        schedule.extra_instructions = data.extra_instructions
    if timing_changed:
        schedule.next_run_at = next_run if schedule.is_enabled else None
    schedule.updated_at = now
    if creating:
        db.add(schedule)
        await db.flush()
    if data.channel_ids is not None:
        await db.execute(
            delete(ReportScheduleChannel).where(ReportScheduleChannel.schedule_id == schedule.id)
        )
        db.add_all(
            ReportScheduleChannel(schedule_id=schedule.id, channel_id=channel_id)
            for channel_id in dict.fromkeys(data.channel_ids)
        )
    await db.commit()
    return (await schedule_views(db, [schedule]))[0]


def record_run_status(schedule: ReportSchedule, run: ReportScheduleRun) -> None:
    if schedule.last_run_at is None or schedule.last_run_at <= run.scheduled_for:
        schedule.last_run_at = run.scheduled_for
        schedule.last_run_status = run.status


async def list_runs(
    db: AsyncSession, user_id: UUID, schedule_id: UUID, limit: int
) -> list[ScheduleRunView]:
    await get_schedule(db, user_id, schedule_id)
    runs = list(
        await db.scalars(
            select(ReportScheduleRun)
            .where(
                ReportScheduleRun.schedule_id == schedule_id, ReportScheduleRun.user_id == user_id
            )
            .order_by(ReportScheduleRun.scheduled_for.desc(), ReportScheduleRun.id.desc())
            .limit(limit)
        )
    )
    if not runs:
        return []
    result = {run.id: ScheduleRunView.model_validate(run) for run in runs}
    deliveries = await db.scalars(
        select(ReportDelivery)
        .where(
            ReportDelivery.user_id == user_id,
            ReportDelivery.schedule_run_id.in_(result),
        )
        .order_by(ReportDelivery.created_at.desc(), ReportDelivery.id.desc())
    )
    for delivery in deliveries:
        result[delivery.schedule_run_id].deliveries.append(DeliveryView.model_validate(delivery))
    return list(result.values())


async def enqueue_run(redis: ArqRedis, run_id: UUID) -> None:
    # 数据库已经提交，恢复任务可在 Redis 恢复时重新投递。
    with suppress(RedisError):
        await redis.enqueue_job(
            "run_scheduled_report_job", str(run_id), _job_id=f"report-run:{run_id}"
        )


async def enqueue_delivery(
    redis: ArqRedis,
    delivery_id: UUID,
    attempt: int,
    retry_at: datetime | None,
) -> None:
    with suppress(RedisError):
        await redis.enqueue_job(
            "deliver_report_job",
            str(delivery_id),
            _job_id=f"report-delivery:{delivery_id}:{attempt}",
            _defer_until=retry_at,
        )


def deliveries_for(
    db: AsyncSession,
    report: Report,
    channels: list[NotificationChannel],
    run_id: UUID | None = None,
) -> list[ReportDelivery]:
    deliveries = [
        ReportDelivery(
            id=uuid7(),
            user_id=report.user_id,
            report_id=report.id,
            schedule_run_id=run_id,
            channel_id=channel.id,
            channel_name_snapshot=channel.name,
            channel_type=channel.channel_type,
            status="pending",
        )
        for channel in channels
    ]
    db.add_all(deliveries)
    return deliveries


async def list_deliveries(
    db: AsyncSession,
    user_id: UUID,
    page: int,
    size: int,
    *,
    report_id: UUID | None = None,
    schedule_id: UUID | None = None,
    channel_id: UUID | None = None,
    status: DeliveryStatus | None = None,
) -> Page[DeliveryView]:
    query = select(ReportDelivery).where(ReportDelivery.user_id == user_id)
    if report_id is not None:
        query = query.where(ReportDelivery.report_id == report_id)
    if schedule_id is not None:
        query = query.join(
            ReportScheduleRun, ReportScheduleRun.id == ReportDelivery.schedule_run_id
        )
        query = query.where(
            ReportScheduleRun.schedule_id == schedule_id, ReportScheduleRun.user_id == user_id
        )
    if channel_id is not None:
        query = query.where(ReportDelivery.channel_id == channel_id)
    if status is not None:
        query = query.where(ReportDelivery.status == status)
    total = (await db.scalar(select(func.count()).select_from(query.subquery()))) or 0
    records = await db.scalars(
        query.order_by(ReportDelivery.created_at.desc(), ReportDelivery.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    return Page(
        items=[DeliveryView.model_validate(record) for record in records],
        total=total,
        page=page,
        page_size=size,
        has_next=total > page * size,
    )


async def deliver_manually(
    db: AsyncSession, user_id: UUID, report_id: UUID, channel_ids: list[UUID]
) -> list[ReportDelivery]:
    report = await get_report(db, user_id, report_id, lock=True)
    if report.status != "completed":
        raise AppError(409, "CONFLICT", "报告完成后才能推送。")
    channels = await selected_channels(db, user_id, channel_ids, enabled_only=True)
    deliveries = deliveries_for(db, report, channels)
    await db.commit()
    return deliveries


async def retry_delivery(db: AsyncSession, user_id: UUID, delivery_id: UUID) -> ReportDelivery:
    delivery = await db.scalar(
        select(ReportDelivery)
        .where(ReportDelivery.id == delivery_id, ReportDelivery.user_id == user_id)
        .with_for_update()
    )
    if delivery is None:
        raise _missing()
    if delivery.status != "failed":
        raise AppError(409, "CONFLICT", "仅失败的推送可重试。")
    channel = await db.scalar(
        channel_query(user_id).where(
            NotificationChannel.id == delivery.channel_id, NotificationChannel.is_enabled
        )
    )
    if channel is None:
        raise AppError(409, "CHANNEL_DISABLED", "请先启用该推送通道。")
    delivery.status = "pending"
    delivery.attempt = 0
    delivery.next_retry_at = None
    delivery.error_code = delivery.error_summary = delivery.http_status = None
    delivery.updated_at = datetime.now(UTC)
    await db.commit()
    return delivery
