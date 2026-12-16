import asyncio
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from time import monotonic
from uuid import UUID

from sqlalchemy import Date, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from app.core import timezone as tz_core
from app.core.config import Settings
from app.core.errors import AppError
from app.core.timezone import current_day_bounds_utc, local_day_end_utc, local_day_start_utc
from app.models.accounts import User
from app.models.providers import EmbeddingProvider, LLMProvider, LLMQuotaReservation, LLMUsageLog
from app.schemas.ai import ModelTier, TaskType, UsagePage, UsageStatus, UsageView
from app.services.auth_service import usage_today
from app.services.system_settings_service import (
    effective_quota_timezone,
    effective_shared_quota_limit,
)

RESERVATION_TTL = timedelta(seconds=45)
STUDIO_TASKS = ("scraper_generate", "scraper_refine")


@dataclass(frozen=True)
class SharedUsageSnapshot:
    used_today: int
    usage_date: str
    timezone: str
    usage_date_utc: str


async def shared_usage_snapshot(
    db: AsyncSession, settings: Settings, *, now: datetime | None = None
) -> SharedUsageSnapshot:
    current_utc = tz_core.utc_now() if now is None else now.astimezone(UTC)
    tz_name, tz = await effective_quota_timezone(db, settings)
    today, start, end = current_day_bounds_utc(tz, now=current_utc)
    used = await db.scalar(
        select(func.sum(LLMUsageLog.total_tokens)).where(
            LLMUsageLog.billed_scope == "system_shared",
            LLMUsageLog.created_at >= start,
            LLMUsageLog.created_at < end,
        )
    )
    return SharedUsageSnapshot(
        used_today=int(used or 0),
        usage_date=today.isoformat(),
        timezone=tz_name,
        usage_date_utc=current_utc.date().isoformat(),
    )


async def shared_usage_today(
    db: AsyncSession, settings: Settings, *, now: datetime | None = None
) -> int:
    return (await shared_usage_snapshot(db, settings, now=now)).used_today


@dataclass(frozen=True)
class Tokens:
    prompt: int = 0
    completion: int = 0
    total: int = 0


@dataclass(frozen=True)
class Charge:
    provider_id: UUID | None
    model_name: str
    task_type: TaskType
    model_tier: ModelTier
    user_id: UUID | None
    article_id: UUID | None = None
    report_id: UUID | None = None
    source_id: UUID | None = None
    report_attempt: int | None = None

    cli_native: bool = False
    embedding_provider_id: UUID | None = None

    @property
    def scope(self) -> str:
        return "user" if self.user_id else "system_shared"

    @property
    def budget_key(self) -> str:
        return f"llm:user:{self.user_id}" if self.user_id else "llm:system_shared"


class Quota:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], settings: Settings) -> None:
        self.sessions = sessions
        self.settings = settings

    async def _budget(self, db: AsyncSession, charge: Charge) -> tuple[int | None, int]:
        if charge.user_id:
            limit = await db.scalar(
                select(User.daily_token_quota).where(User.id == charge.user_id, User.is_active)
            )
            if limit is None:
                raise AppError(404, "NOT_FOUND", "计费账号已不可用。")
            if limit == 0:
                return None, 0
            now = tz_core.utc_now()
            return limit, (await usage_today(db, [charge.user_id], self.settings, now=now)).get(
                charge.user_id, 0
            )

        limit = await effective_shared_quota_limit(db, self.settings)
        if limit is None:
            return None, 0
        return limit, await shared_usage_today(db, self.settings, now=tz_core.utc_now())

    @staticmethod
    async def _lock(db: AsyncSession, charge: Charge) -> None:
        await db.execute(
            select(func.pg_advisory_xact_lock(func.hashtextextended(charge.budget_key, 0)))
        )

    @staticmethod
    async def _record(
        db: AsyncSession,
        charge: Charge,
        status: UsageStatus,
        tokens: Tokens = Tokens(),
        latency_ms: int | None = None,
        record_id: UUID | None = None,
    ) -> None:
        user_id = None
        if charge.user_id:
            user_id = await db.scalar(
                select(User.id)
                .where(User.id == charge.user_id)
                .with_for_update(read=True, key_share=True)
            )
        provider_id = None
        if charge.provider_id is not None:
            provider_id = await db.scalar(
                select(LLMProvider.id)
                .where(LLMProvider.id == charge.provider_id)
                .with_for_update(read=True, key_share=True)
            )
        embedding_provider_id = None
        if charge.embedding_provider_id is not None:
            embedding_provider_id = await db.scalar(
                select(EmbeddingProvider.id)
                .where(EmbeddingProvider.id == charge.embedding_provider_id)
                .with_for_update(read=True, key_share=True)
            )
        db.add(
            LLMUsageLog(
                id=record_id or uuid7(),
                user_id=user_id,
                billed_scope=charge.scope,
                provider_id=provider_id,
                embedding_provider_id=embedding_provider_id,
                task_type=charge.task_type,
                model_tier=charge.model_tier,
                model_name=charge.model_name,
                article_id=charge.article_id,
                report_id=charge.report_id,
                report_attempt=charge.report_attempt,
                source_id=charge.source_id,
                status=status,
                prompt_tokens=tokens.prompt,
                completion_tokens=tokens.completion,
                total_tokens=tokens.total,
                latency_ms=latency_ms,
            )
        )

    async def _check(
        self, db: AsyncSession, charge: Charge, estimate: int = 0
    ) -> tuple[int | None, int]:
        limit, used = await self._budget(db, charge)
        if limit is not None and (used >= limit or used + estimate > limit):
            await self._record(db, charge, "quota_blocked")
            await db.commit()
            if charge.user_id:
                message = "今日个人 Token 配额不足，请明日重试或联系管理员。"
            elif limit == 0:
                message = "共享加工已暂停（当前共享日限额为 0），请联系管理员调整后再试。"
            else:
                message = "今日共享加工 Token 预算已用尽。"
            raise AppError(
                429,
                "QUOTA_EXCEEDED",
                message,
                details={"daily_quota": limit, "used_today": used},
            )
        return limit, used

    async def check(self, charge: Charge, *, estimate: int = 0) -> None:
        async with self.sessions() as db:
            await self._check(db, charge, estimate)

    async def _reserve_cli_call(self, db: AsyncSession, charge: Charge, reservation: UUID):
        await db.execute(
            select(
                func.pg_advisory_xact_lock(func.hashtextextended(f"cli:{charge.provider_id}", 0))
            )
        )
        config = await db.scalar(
            select(LLMProvider.cli_config_json).where(LLMProvider.id == charge.provider_id)
        )
        limit = (config or {}).get("daily_call_limit")
        if limit:
            _, tz = await effective_quota_timezone(db, self.settings)
            _, start, end = current_day_bounds_utc(tz, now=tz_core.utc_now())
            calls = await db.scalar(
                select(func.count())
                .select_from(LLMUsageLog)
                .where(
                    LLMUsageLog.provider_id == charge.provider_id,
                    LLMUsageLog.created_at >= start,
                    LLMUsageLog.created_at < end,
                    LLMUsageLog.status != "quota_blocked",
                )
            )
            if calls >= limit:
                await self._record(db, charge, "quota_blocked")
                await db.commit()
                raise AppError(
                    429, "PROVIDER_CALL_LIMIT_EXCEEDED", "该 CLI 服务今日调用次数已用尽。"
                )
        # 预登记与限流检查共用事务锁，结算时更新同一行。
        await self._record(db, charge, "running", record_id=reservation)

    async def reserve(
        self, charge: Charge, estimate: int, *, ttl: timedelta = RESERVATION_TTL
    ) -> UUID | None:
        deadline = monotonic() + 32
        while True:
            async with self.sessions() as db:
                await self._lock(db, charge)
                strict = charge.report_id is not None or charge.task_type in (
                    *STUDIO_TASKS,
                    "scraper_repair",
                    "embed",
                )
                limit, used = await self._check(db, charge, estimate if strict else 0)
                if limit is None:
                    if not charge.cli_native:
                        return None
                    reservation = uuid7()
                    await self._reserve_cli_call(db, charge, reservation)
                    await db.commit()
                    return reservation
                now = tz_core.utc_now()
                held = (
                    await db.scalar(
                        select(func.sum(LLMQuotaReservation.tokens)).where(
                            LLMQuotaReservation.budget_key == charge.budget_key,
                            LLMQuotaReservation.expires_at > now,
                        )
                    )
                    or 0
                )
                remaining = limit - used
                # 接近配额时让正在运行的调用先结算。单个请求可使用当日剩余预算。
                if not held or estimate <= remaining - held:
                    reservation = uuid7()
                    if charge.cli_native:
                        await self._reserve_cli_call(db, charge, reservation)
                    db.add(
                        LLMQuotaReservation(
                            id=reservation,
                            budget_key=charge.budget_key,
                            tokens=min(estimate, remaining),
                            expires_at=now + ttl,
                        )
                    )
                    await db.commit()
                    return reservation
            if monotonic() >= deadline:
                raise AppError(503, "QUOTA_BUSY", "模型调用正在结算，请稍后重试。")
            await asyncio.sleep(0.25)

    async def finish(
        self,
        charge: Charge,
        reservation: UUID | None,
        status: UsageStatus,
        tokens: Tokens,
        latency_ms: int,
    ) -> None:
        async with self.sessions() as db:
            await self._lock(db, charge)
            if reservation is not None:
                await db.execute(
                    delete(LLMQuotaReservation).where(LLMQuotaReservation.id == reservation)
                )
            if charge.cli_native and reservation is not None:
                await db.execute(
                    update(LLMUsageLog)
                    .where(LLMUsageLog.id == reservation)
                    .values(
                        status=status,
                        prompt_tokens=tokens.prompt,
                        completion_tokens=tokens.completion,
                        total_tokens=tokens.total,
                        latency_ms=latency_ms,
                    )
                )
            else:
                await self._record(db, charge, status, tokens, latency_ms)
            await db.commit()

    async def release(self, charge: Charge, reservation: UUID | None) -> None:
        if reservation is None:
            return
        async with self.sessions() as db:
            await self._lock(db, charge)
            if charge.cli_native and charge.provider_id is not None:
                await db.execute(
                    select(
                        func.pg_advisory_xact_lock(
                            func.hashtextextended(f"cli:{charge.provider_id}", 0)
                        )
                    )
                )
            await db.execute(
                delete(LLMQuotaReservation).where(LLMQuotaReservation.id == reservation)
            )
            if charge.cli_native:
                await db.execute(
                    delete(LLMUsageLog).where(
                        LLMUsageLog.id == reservation,
                        LLMUsageLog.status == "running",
                    )
                )
            await db.commit()


def _usage_columns():
    return (
        func.coalesce(func.sum(LLMUsageLog.prompt_tokens), 0).label("prompt_tokens"),
        func.coalesce(func.sum(LLMUsageLog.completion_tokens), 0).label("completion_tokens"),
        func.coalesce(func.sum(LLMUsageLog.total_tokens), 0).label("total_tokens"),
        func.count().filter(LLMUsageLog.status != "quota_blocked").label("calls"),
        func.count().filter(LLMUsageLog.status == "error").label("errors"),
        func.count().filter(LLMUsageLog.status == "quota_blocked").label("quota_blocked"),
    )


async def usage_page(
    db: AsyncSession,
    settings: Settings,
    *,
    user_id: UUID | None,
    scope: str | None,
    task_type: TaskType | None,
    model_tier: ModelTier | None,
    date_from: date | None,
    date_to: date | None,
    page: int,
    page_size: int,
    now: datetime | None = None,
) -> UsagePage:
    if date_from and date_to and date_from > date_to:
        raise AppError(422, "VALIDATION_ERROR", "开始日期须早于或等于结束日期。")
    tz_name, tz = await effective_quota_timezone(db, settings)
    today, _, _ = current_day_bounds_utc(tz, now=now)
    filters = [
        field == value
        for field, value in (
            (LLMUsageLog.user_id, user_id),
            (LLMUsageLog.billed_scope, scope),
            (LLMUsageLog.task_type, task_type),
            (LLMUsageLog.model_tier, model_tier),
        )
        if value is not None
    ]
    if date_from:
        start_utc = local_day_start_utc(date_from, tz)
        if start_utc is not None:
            filters.append(LLMUsageLog.created_at >= start_utc)
    if date_to:
        end_utc = local_day_end_utc(date_to, tz)
        if end_utc is not None:
            filters.append(LLMUsageLog.created_at < end_utc)

    totals = (
        (await db.execute(select(*_usage_columns()).select_from(LLMUsageLog).where(*filters)))
        .mappings()
        .one()
    )
    day = func.timezone(tz_name, LLMUsageLog.created_at).cast(Date).label("day")
    group_by = (
        LLMUsageLog.user_id,
        LLMUsageLog.billed_scope,
        LLMUsageLog.task_type,
        LLMUsageLog.model_tier,
        day,
    )
    groups = (
        await db.execute(
            select(*group_by, *_usage_columns())
            .where(*filters)
            .group_by(*group_by)
            .order_by(day.desc(), *group_by[:-1])
        )
    ).mappings()
    records = await db.scalars(
        select(LLMUsageLog)
        .where(*filters)
        .order_by(LLMUsageLog.created_at.desc(), LLMUsageLog.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    total = totals["calls"] + totals["quota_blocked"]
    return UsagePage(
        items=[UsageView.model_validate(record) for record in records],
        summary=totals,
        groups=[{**row, "day": row["day"].isoformat()} for row in groups],
        timezone=tz_name,
        usage_date=today.isoformat(),
        total=total,
        page=page,
        page_size=page_size,
        has_next=page * page_size < total,
    )
