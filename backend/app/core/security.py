import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Annotated
from uuid import UUID

from anyio import CapacityLimiter, to_thread
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from argon2.low_level import Type
from fastapi import Depends, Request, Response
from redis.exceptions import RedisError
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, http_origin
from app.core.db import DB
from app.core.errors import AppError
from app.models.accounts import User, UserSession

COOKIE_NAME = "coranto_session"
SESSION_AGE = timedelta(days=14)
TOKEN_FORMAT = re.compile(r"[A-Za-z0-9_-]{43}")
PASSWORD_HASHER = PasswordHasher(type=Type.ID)
HASH_LIMITER = CapacityLimiter(4)
LOGIN_WINDOW_SECONDS = 300
LOGIN_ATTEMPTS = 30
RATE_LIMIT_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return count
"""


def unauthorized() -> AppError:
    return AppError(401, "UNAUTHORIZED", "请登录后继续。")


def forbidden() -> AppError:
    return AppError(403, "FORBIDDEN", "需要管理员权限。")


def check_origin(request: Request, settings: Settings) -> None:
    try:
        origins = request.headers.getlist("origin")
        referers = request.headers.getlist("referer")
        if len(origins) > 1 or (not origins and len(referers) != 1):
            raise ValueError
        origin = http_origin((origins or referers)[0], origin_only=bool(origins))
    except ValueError:
        raise AppError(403, "CSRF_REJECTED", "请求来源未通过校验。") from None
    if origin not in settings.allowed_origins:
        raise AppError(403, "CSRF_REJECTED", "请求来源未通过校验。")
    request.state.origin = origin


async def limit_login(request: Request) -> None:
    ip = request.client.host if request.client else ""
    key = "coranto:login:" + sha256(ip.encode()).hexdigest()
    try:
        count = await request.app.state.redis.eval(RATE_LIMIT_SCRIPT, 1, key, LOGIN_WINDOW_SECONDS)
    except RedisError:
        raise AppError(503, "SERVICE_UNAVAILABLE", "登录服务暂不可用，请稍后重试。") from None
    if count > LOGIN_ATTEMPTS:
        raise AppError(
            429,
            "RATE_LIMITED",
            "登录尝试过于频繁，请稍后重试。",
            headers={"Retry-After": str(LOGIN_WINDOW_SECONDS)},
        )


async def hash_password(password: str) -> str:
    return await to_thread.run_sync(PASSWORD_HASHER.hash, password, limiter=HASH_LIMITER)


async def verify_password(password_hash: str, password: str) -> bool:
    try:
        return await to_thread.run_sync(
            PASSWORD_HASHER.verify, password_hash, password, limiter=HASH_LIMITER
        )
    except VerificationError:
        return False


@dataclass(frozen=True)
class Identity:
    user: User
    session_id: UUID


async def get_identity(request: Request, db: DB) -> Identity:
    token = request.cookies.get(COOKIE_NAME, "")
    if not TOKEN_FORMAT.fullmatch(token):
        raise unauthorized()
    result = (
        await db.execute(
            select(User, UserSession.id)
            .join(UserSession, UserSession.user_id == User.id)
            .where(
                UserSession.token_hash == sha256(token.encode("ascii")).hexdigest(),
                UserSession.revoked_at.is_(None),
                UserSession.expires_at > func.now(),
                User.is_active.is_(True),
            )
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    if result is None:
        raise unauthorized()
    return Identity(result[0], result[1])


SignedIn = Annotated[Identity, Depends(get_identity)]


async def require_admin(identity: SignedIn) -> Identity:
    if identity.user.role != "admin":
        raise forbidden()
    return identity


Admin = Annotated[Identity, Depends(require_admin)]


def create_session(request: Request, db: AsyncSession, user: User) -> str:
    token = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    db.add(
        UserSession(
            user_id=user.id,
            token_hash=sha256(token.encode("ascii")).hexdigest(),
            expires_at=now + SESSION_AGE,
            user_agent=request.headers.get("user-agent", "").replace("\x00", "")[:512] or None,
            ip_address=request.client.host[:64] if request.client else None,
        )
    )
    user.last_login_at = now
    return token


def _secure_cookie(request: Request) -> bool:
    return (
        request.app.state.settings.coranto_cookie_secure
        or request.url.scheme == "https"
        or getattr(request.state, "origin", "").startswith("https://")
    )


def set_session_cookie(request: Request, response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=int(SESSION_AGE.total_seconds()),
        secure=_secure_cookie(request),
        httponly=True,
        samesite="lax",
        path="/",
    )


def clear_session_cookie(request: Request, response: Response) -> None:
    response.delete_cookie(
        COOKIE_NAME, secure=_secure_cookie(request), httponly=True, samesite="lax", path="/"
    )


async def revoke_sessions(db: AsyncSession, user_id: UUID, *, keep: UUID | None = None) -> None:
    query = update(UserSession).where(
        UserSession.user_id == user_id,
        UserSession.revoked_at.is_(None),
        UserSession.expires_at > func.now(),
    )
    if keep is not None:
        query = query.where(UserSession.id != keep)
    await db.execute(query.values(revoked_at=func.now()))
