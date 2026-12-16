from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import timezone as tz_core
from app.core.config import Settings
from app.core.errors import AppError
from app.core.timezone import (
    DEFAULT_QUOTA_TIMEZONE,
    current_day_bounds_utc,
    format_utc_offset,
    validate_iana_timezone,
)
from app.models.accounts import User
from app.models.providers import SystemSetting
from app.models.reader import ArticleEnrichment
from app.models.sources import Article, Source
from app.schemas.ai import (
    QuotaTimezoneSource,
    QuotaTimezoneUpdate,
    QuotaTimezoneView,
    SharedQuotaEnvDefaultMode,
    SharedQuotaMode,
    SharedQuotaOperator,
    SharedQuotaSource,
    SharedQuotaUpdate,
    SharedQuotaView,
)

KEY = "ai_enrichment"
SHARED_QUOTA_KEY = "shared_daily_token_quota"
QUOTA_TIMEZONE_KEY = "quota_timezone"
MAX_SHARED_QUOTA = 2**53 - 1


def effective_auto_enrich(global_enabled: bool, auto_enrich_mode: str) -> bool:
    return global_enabled if auto_enrich_mode == "inherit" else auto_enrich_mode == "enabled"


async def global_auto_enrich(db: AsyncSession, *, lock: bool = False) -> bool:
    if lock:
        # 设置行可能尚不存在。入库事务共享此锁，关闭事务等待已开始的入库提交再清队列。
        await db.execute(select(func.pg_advisory_xact_lock_shared(func.hashtext(KEY))))
    value = await db.scalar(select(SystemSetting.value_json).where(SystemSetting.key == KEY))
    return (value or {}).get("auto_enrich_enabled", True)


async def cancel_pending_auto(db: AsyncSession, source_filter) -> None:
    article_ids = (
        select(Article.id).join(Source, Source.id == Article.source_id).where(source_filter)
    )
    await db.execute(
        delete(ArticleEnrichment)
        .where(
            ArticleEnrichment.status == "pending",
            ArticleEnrichment.trigger_mode == "auto",
            ArticleEnrichment.retry_id.is_(None),
            ArticleEnrichment.article_id.in_(article_ids),
        )
        .execution_options(synchronize_session=False)
    )


async def set_global_auto_enrich(db: AsyncSession, user: User, enabled: bool) -> None:
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtext(KEY))))
    previous = await global_auto_enrich(db)
    await db.merge(
        SystemSetting(
            key=KEY, value_json={"auto_enrich_enabled": enabled}, updated_by_user_id=user.id
        )
    )
    if previous and not enabled:
        await cancel_pending_auto(db, Source.auto_enrich_mode == "inherit")


async def set_source_mode(db: AsyncSession, source: Source, user: User, mode: str) -> None:
    if source.visibility == "shared" and user.role != "admin":
        raise AppError(403, "FORBIDDEN", "共享信息源的摘要策略由管理员维护。")
    enabled = await global_auto_enrich(db, lock=True)
    previous = effective_auto_enrich(enabled, source.auto_enrich_mode)
    source.auto_enrich_mode = mode
    if previous and not effective_auto_enrich(enabled, mode):
        await cancel_pending_auto(db, Source.id == source.id)


def env_default_shared_quota(settings: Settings) -> tuple[SharedQuotaEnvDefaultMode, int]:
    quota = settings.coranto_shared_daily_token_quota
    return ("limited", quota) if quota > 0 else ("disabled", 0)


def parse_shared_quota_record(
    value_json: dict | None, settings: Settings
) -> tuple[SharedQuotaMode, int | None, SharedQuotaSource]:
    if isinstance(value_json, dict):
        mode = value_json.get("mode")
        limit = value_json.get("daily_token_quota")
        if mode == "unlimited":
            return "unlimited", None, "database"
        if mode == "disabled":
            return "disabled", 0, "database"
        if (
            mode == "limited"
            and isinstance(limit, int)
            and not isinstance(limit, bool)
            and 1 <= limit <= MAX_SHARED_QUOTA
        ):
            return "limited", limit, "database"
    env_mode, env_quota = env_default_shared_quota(settings)
    return env_mode, env_quota, "environment"


def validate_shared_quota_update(data: SharedQuotaUpdate) -> tuple[SharedQuotaMode, int | None]:
    if data.mode == "limited":
        if data.daily_token_quota is None:
            message = "按日限额模式须填写不小于 1 的正整数；如需不限或暂停请切换模式。"
            raise AppError(
                422,
                "VALIDATION_ERROR",
                message,
                details={"fields": {"daily_token_quota": message}},
            )
        if data.daily_token_quota == 0:
            message = "禁止输入 0；如需不限或暂停共享加工请切换上方模式。"
            raise AppError(
                422,
                "VALIDATION_ERROR",
                message,
                details={"fields": {"daily_token_quota": message}},
            )
        return "limited", data.daily_token_quota
    if data.mode == "unlimited":
        if data.daily_token_quota is not None:
            message = "不限模式无需填写限额数值，请留空或传 null。"
            raise AppError(
                422,
                "VALIDATION_ERROR",
                message,
                details={"fields": {"daily_token_quota": message}},
            )
        return "unlimited", None
    if data.daily_token_quota not in (None, 0):
        message = "暂停共享加工模式仅接受 null 或 0。"
        raise AppError(
            422,
            "VALIDATION_ERROR",
            message,
            details={"fields": {"daily_token_quota": message}},
        )
    return "disabled", 0


async def effective_shared_quota_limit(db: AsyncSession, settings: Settings) -> int | None:
    value = await db.scalar(
        select(SystemSetting.value_json).where(SystemSetting.key == SHARED_QUOTA_KEY)
    )
    _, limit, _ = parse_shared_quota_record(value, settings)
    return limit


async def set_shared_quota(db: AsyncSession, user: User, data: SharedQuotaUpdate) -> None:
    mode, limit = validate_shared_quota_update(data)
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtext(SHARED_QUOTA_KEY))))
    payload = {"mode": mode, "daily_token_quota": limit}
    existing = await db.get(SystemSetting, SHARED_QUOTA_KEY)
    if existing is None:
        db.add(
            SystemSetting(
                key=SHARED_QUOTA_KEY,
                value_json=payload,
                updated_by_user_id=user.id,
                updated_at=func.now(),
            )
        )
    else:
        existing.value_json = payload
        existing.updated_by_user_id = user.id
        existing.updated_at = func.now()


async def reset_shared_quota(db: AsyncSession) -> None:
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtext(SHARED_QUOTA_KEY))))
    await db.execute(delete(SystemSetting).where(SystemSetting.key == SHARED_QUOTA_KEY))


async def get_shared_quota_view(
    db: AsyncSession,
    settings: Settings,
    *,
    used_today: int,
    usage_date: str,
    timezone: str,
    usage_date_utc: str,
) -> SharedQuotaView:
    row = (
        await db.execute(
            select(SystemSetting, User)
            .outerjoin(User, User.id == SystemSetting.updated_by_user_id)
            .where(SystemSetting.key == SHARED_QUOTA_KEY)
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    env_mode, env_quota = env_default_shared_quota(settings)
    if row is None:
        return SharedQuotaView(
            mode=env_mode,
            daily_token_quota=env_quota,
            used_today=used_today,
            usage_date=usage_date,
            timezone=timezone,
            usage_date_utc=usage_date_utc,
            source="environment",
            env_default_mode=env_mode,
            env_default_quota=env_quota,
            updated_at=None,
            updated_by=None,
        )
    setting, operator = row
    mode, limit, source = parse_shared_quota_record(setting.value_json, settings)
    return SharedQuotaView(
        mode=mode,
        daily_token_quota=limit,
        used_today=used_today,
        usage_date=usage_date,
        timezone=timezone,
        usage_date_utc=usage_date_utc,
        source=source,
        env_default_mode=env_mode,
        env_default_quota=env_quota,
        updated_at=setting.updated_at if source == "database" else None,
        updated_by=(
            SharedQuotaOperator.model_validate(operator)
            if source == "database" and operator is not None
            else None
        ),
    )


def env_default_quota_timezone(settings: Settings) -> str:
    raw = settings.coranto_quota_timezone.strip() or settings.tz.strip()
    if not raw:
        return DEFAULT_QUOTA_TIMEZONE
    return validate_iana_timezone(raw)


def parse_quota_timezone_record(
    value_json: dict | None, settings: Settings
) -> tuple[str, QuotaTimezoneSource]:
    if isinstance(value_json, dict):
        raw = value_json.get("timezone")
        if isinstance(raw, str):
            try:
                return validate_iana_timezone(raw), "database"
            except ValueError:
                pass
    return env_default_quota_timezone(settings), "environment"


def validate_quota_timezone_update(data: QuotaTimezoneUpdate) -> str:
    try:
        return validate_iana_timezone(data.timezone)
    except ValueError as exc:
        message = str(exc)
        raise AppError(
            422,
            "VALIDATION_ERROR",
            message,
            details={"fields": {"timezone": message}},
        ) from None


async def effective_quota_timezone(db: AsyncSession, settings: Settings) -> tuple[str, ZoneInfo]:
    value = await db.scalar(
        select(SystemSetting.value_json).where(SystemSetting.key == QUOTA_TIMEZONE_KEY)
    )
    tz_name, _ = parse_quota_timezone_record(value, settings)
    return tz_name, ZoneInfo(tz_name)


async def set_quota_timezone(db: AsyncSession, user: User, data: QuotaTimezoneUpdate) -> str:
    tz_name = validate_quota_timezone_update(data)
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtext(QUOTA_TIMEZONE_KEY))))
    pg_supported = await db.scalar(
        text("SELECT EXISTS (SELECT 1 FROM pg_timezone_names WHERE name = :tz)"),
        {"tz": tz_name},
    )
    if not pg_supported:
        message = f"数据库未识别该 IANA 时区：{tz_name}，请选择标准 IANA 时区名称。"
        raise AppError(
            422,
            "VALIDATION_ERROR",
            message,
            details={"fields": {"timezone": message}},
        )
    payload = {"timezone": tz_name}
    existing = await db.get(SystemSetting, QUOTA_TIMEZONE_KEY)
    if existing is None:
        db.add(
            SystemSetting(
                key=QUOTA_TIMEZONE_KEY,
                value_json=payload,
                updated_by_user_id=user.id,
                updated_at=func.now(),
            )
        )
    else:
        existing.value_json = payload
        existing.updated_by_user_id = user.id
        existing.updated_at = func.now()
    return tz_name


async def reset_quota_timezone(db: AsyncSession) -> None:
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtext(QUOTA_TIMEZONE_KEY))))
    await db.execute(delete(SystemSetting).where(SystemSetting.key == QUOTA_TIMEZONE_KEY))


async def get_quota_timezone_view(
    db: AsyncSession,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> QuotaTimezoneView:
    row = (
        await db.execute(
            select(SystemSetting, User)
            .outerjoin(User, User.id == SystemSetting.updated_by_user_id)
            .where(SystemSetting.key == QUOTA_TIMEZONE_KEY)
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    env_default = env_default_quota_timezone(settings)
    if row is None:
        tz_name = env_default
        source: QuotaTimezoneSource = "environment"
        updated_at = None
        updated_by = None
    else:
        setting, operator = row
        tz_name, source = parse_quota_timezone_record(setting.value_json, settings)
        updated_at = setting.updated_at if source == "database" else None
        updated_by = (
            SharedQuotaOperator.model_validate(operator)
            if source == "database" and operator is not None
            else None
        )
    tz = ZoneInfo(tz_name)
    current_utc = tz_core.utc_now() if now is None else now.astimezone(UTC)
    today, _, _ = current_day_bounds_utc(tz, now=current_utc)
    return QuotaTimezoneView(
        timezone=tz_name,
        usage_date=today.isoformat(),
        utc_offset=format_utc_offset(tz, now=current_utc),
        source=source,
        env_default_timezone=env_default,
        updated_at=updated_at,
        updated_by=updated_by,
    )
