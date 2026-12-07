import secrets
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import UUID

from pydantic import SecretStr
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.security import unauthorized
from app.models.accounts import UserApiKey
from app.schemas.api_keys import ApiKeyCreate, ApiKeyCreated, ApiKeyStatus, ApiKeyView
from app.services.auth_service import lock_user

ACTIVE_KEY_LIMIT = 20
MAX_KEY_AGE = timedelta(days=3650)


def _key_status(key: UserApiKey, now: datetime) -> ApiKeyStatus:
    if key.revoked_at is not None:
        return "revoked"
    if key.expires_at is not None and key.expires_at <= now:
        return "expired"
    return "active"


def _view(key: UserApiKey, now: datetime) -> ApiKeyView:
    return ApiKeyView(
        id=key.id,
        name=key.name,
        key_prefix=key.key_prefix,
        scopes=key.scopes,
        status=_key_status(key, now),
        created_at=key.created_at,
        expires_at=key.expires_at,
        last_used_at=key.last_used_at,
        last_used_ip=key.last_used_ip,
        revoked_at=key.revoked_at,
    )


async def list_api_keys(db: AsyncSession, user_id: UUID) -> list[ApiKeyView]:
    keys = await db.scalars(
        select(UserApiKey)
        .where(UserApiKey.user_id == user_id)
        .order_by(UserApiKey.created_at.desc(), UserApiKey.id.desc())
    )
    now = datetime.now(UTC)
    return [_view(key, now) for key in keys]


async def create_api_key(db: AsyncSession, user_id: UUID, data: ApiKeyCreate) -> ApiKeyCreated:
    # 串行化同一用户的创建请求，确保并发时也不会超过活跃密钥上限。
    user = await lock_user(db, user_id)
    if user is None or not user.is_active:
        raise unauthorized()
    now = datetime.now(UTC)
    if data.expires_at is not None and not now < data.expires_at <= now + MAX_KEY_AGE:
        message = "过期时间须晚于现在，且最多为 3650 天后。"
        raise AppError(
            422, "VALIDATION_ERROR", message, details={"fields": {"expires_at": message}}
        )
    count = await db.scalar(
        select(func.count())
        .select_from(UserApiKey)
        .where(
            UserApiKey.user_id == user_id,
            UserApiKey.revoked_at.is_(None),
            or_(UserApiKey.expires_at.is_(None), UserApiKey.expires_at > now),
        )
    )
    if count >= ACTIVE_KEY_LIMIT:
        raise AppError(409, "API_KEY_LIMIT", f"最多可同时保有 {ACTIVE_KEY_LIMIT} 个活跃 API Key。")

    prefix = f"crk_{secrets.token_hex(4)}"
    raw = f"{prefix}_{secrets.token_urlsafe(32)}"
    key = UserApiKey(
        user_id=user_id,
        name=data.name,
        key_prefix=prefix,
        key_hash=sha256(raw.encode("ascii")).hexdigest(),
        scopes=list(dict.fromkeys(data.scopes)),
        expires_at=data.expires_at,
    )
    db.add(key)
    await db.commit()
    return ApiKeyCreated(**_view(key, now).model_dump(), secret_key=SecretStr(raw))


async def revoke_api_key(db: AsyncSession, user_id: UUID, key_id: UUID) -> None:
    revoked = await db.scalar(
        update(UserApiKey)
        .where(UserApiKey.id == key_id, UserApiKey.user_id == user_id)
        .values(revoked_at=func.coalesce(UserApiKey.revoked_at, func.now()))
        .returning(UserApiKey.id)
    )
    if revoked is None:
        raise AppError(404, "NOT_FOUND", "找不到指定 API Key。")
    await db.commit()
