from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import column, func, select, table, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.core.timezone import current_day_bounds_utc
from app.models.accounts import User
from app.schemas.accounts import UserView
from app.services.system_settings_service import effective_quota_timezone

# 初始化和管理员之间串行化账号写入，防止并发移除最后一位有效管理员。
ACCOUNT_WRITE_LOCK = text("SELECT pg_advisory_xact_lock(113013, 2)")
USAGE = table(
    "llm_usage_logs",
    column("user_id"),
    column("billed_scope"),
    column("total_tokens"),
    column("created_at"),
)


async def lock_account_writes(db: AsyncSession) -> None:
    await db.execute(ACCOUNT_WRITE_LOCK)


async def lock_user(db: AsyncSession, user_id: UUID) -> User | None:
    return await db.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def initialized(db: AsyncSession) -> bool:
    return bool(await db.scalar(select(select(User.id).exists())))


def add_account(
    db: AsyncSession,
    *,
    email: str,
    username: str,
    display_name: str,
    password_hash: str,
    role: str,
    quota: int,
) -> User:
    user = User(
        email=email.lower(),
        username=username,
        display_name=display_name,
        password_hash=password_hash,
        role=role,
        daily_token_quota=quota,
    )
    db.add(user)
    return user


async def flush_account(db: AsyncSession) -> None:
    try:
        await db.flush()
    except IntegrityError as error:
        constraint = getattr(error.orig.__cause__, "constraint_name", None)
        fields = {"users_email_key": "email", "users_username_key": "username"}
        if constraint in fields:
            field = fields[constraint]
            label = {"email": "邮箱", "username": "用户名"}[field]
            message = f"该{label}已被使用。"
            raise AppError(409, "CONFLICT", message, details={"fields": {field: message}}) from None
        raise


async def usage_today(
    db: AsyncSession,
    ids: list[UUID],
    settings: Settings,
    *,
    tz: ZoneInfo | None = None,
    now: datetime | None = None,
) -> dict[UUID, int]:
    if not ids:
        return {}
    resolved_tz = tz
    if resolved_tz is None:
        _, resolved_tz = await effective_quota_timezone(db, settings)
    _, start, end = current_day_bounds_utc(resolved_tz, now=now)
    rows = await db.execute(
        select(USAGE.c.user_id, func.sum(USAGE.c.total_tokens))
        .where(
            USAGE.c.user_id.in_(ids),
            USAGE.c.billed_scope == "user",
            USAGE.c.created_at >= start,
            USAGE.c.created_at < end,
        )
        .group_by(USAGE.c.user_id)
    )
    return {uid: int(used) for uid, used in rows}


async def user_view(db: AsyncSession, user: User, settings: Settings) -> UserView:
    usage = await usage_today(db, [user.id], settings)
    return UserView.model_validate(user).model_copy(update={"used_today": usage.get(user.id, 0)})
