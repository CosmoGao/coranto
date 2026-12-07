import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from anyio import CapacityLimiter, to_thread
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from argon2.low_level import Type
from fastapi import Depends, Request, Response
from redis.exceptions import RedisError
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, http_origin
from app.core.db import DB
from app.core.errors import AppError
from app.models.accounts import User, UserApiKey, UserSession
from app.schemas.api_keys import ApiKeyScope

COOKIE_NAME = "coranto_session"
SESSION_AGE = timedelta(days=14)
TOKEN_FORMAT = re.compile(r"[A-Za-z0-9_-]{43}")
API_KEY_FORMAT = re.compile(r"crk_[0-9a-f]{8}_[A-Za-z0-9_-]{43}")
BEARER_HEADER = re.compile(r"Bearer +([^\s,]+)", re.IGNORECASE)
KEY_USE_INTERVAL = timedelta(minutes=5)
PASSWORD_HASHER = PasswordHasher(type=Type.ID)
HASH_LIMITER = CapacityLimiter(4)
LOGIN_WINDOW_SECONDS = 300
LOGIN_ATTEMPTS = 30
RATE_LIMIT_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return count
"""
API_KEY_RATE_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], 60) end
if count > tonumber(ARGV[1]) then return math.max(1, redis.call('TTL', KEYS[1])) end
return 0
"""


def unauthorized() -> AppError:
    return AppError(401, "UNAUTHORIZED", "请登录后继续。")


def forbidden() -> AppError:
    return AppError(403, "FORBIDDEN", "需要管理员权限。")


def bearer_value(request: Request) -> str | None:
    values = request.headers.getlist("authorization")
    match = BEARER_HEADER.fullmatch(values[0]) if len(values) == 1 else None
    return match[1] if match else None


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


async def limit_login(request: Request, *, bucket: str = "login") -> None:
    ip = request.client.host if request.client else ""
    key = f"coranto:{bucket}:" + sha256(ip.encode()).hexdigest()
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
    if password_hash.startswith("!"):
        return False
    try:
        return await to_thread.run_sync(
            PASSWORD_HASHER.verify, password_hash, password, limiter=HASH_LIMITER
        )
    except VerificationError:
        return False


@dataclass(frozen=True)
class Identity:
    user: User
    auth_type: Literal["session", "api_key"]
    session_id: UUID | None = None
    api_key_id: UUID | None = None
    scopes: frozenset[str] = frozenset()


async def get_identity(request: Request, db: DB) -> Identity:
    if "authorization" in request.headers:
        return await _api_key_identity(request, db)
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
    return Identity(result[0], "session", session_id=result[1])


async def _limit_api_key(request: Request, key_id: UUID) -> None:
    limit = request.app.state.settings.coranto_api_key_rate_limit_per_minute
    if not limit:
        return
    try:
        retry_after = await request.app.state.redis.eval(
            API_KEY_RATE_SCRIPT, 1, f"coranto:apikey:rl:{key_id}", limit
        )
    except RedisError:
        raise AppError(503, "SERVICE_UNAVAILABLE", "API Key 限频服务暂不可用。") from None
    if retry_after:
        raise AppError(
            429,
            "RATE_LIMITED",
            "API Key 请求过于频繁，请稍后重试。",
            headers={"Retry-After": str(retry_after)},
        )


async def _api_key_identity(request: Request, db: AsyncSession) -> Identity:
    token = bearer_value(request)
    if token is None or not API_KEY_FORMAT.fullmatch(token):
        raise unauthorized()
    result = (
        await db.execute(
            select(User, UserApiKey)
            .join(UserApiKey, UserApiKey.user_id == User.id)
            .where(
                UserApiKey.key_hash == sha256(token.encode("ascii")).hexdigest(),
                UserApiKey.revoked_at.is_(None),
                or_(UserApiKey.expires_at.is_(None), UserApiKey.expires_at > func.now()),
                User.is_active.is_(True),
            )
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    if result is None:
        raise unauthorized()
    user, key = result
    await _limit_api_key(request, key.id)
    cutoff = datetime.now(UTC) - KEY_USE_INTERVAL
    if key.last_used_at is None or key.last_used_at <= cutoff:
        # 写入时再次判断，避免并发请求更新同一窗口的记录。
        await db.execute(
            update(UserApiKey)
            .where(
                UserApiKey.id == key.id,
                UserApiKey.revoked_at.is_(None),
                or_(UserApiKey.last_used_at.is_(None), UserApiKey.last_used_at <= cutoff),
            )
            .values(
                last_used_at=func.now(),
                last_used_ip=request.client.host[:64] if request.client else None,
            )
        )
        await db.commit()
    return Identity(user, "api_key", api_key_id=key.id, scopes=frozenset(key.scopes))


SignedIn = Annotated[Identity, Depends(get_identity)]


def require_scope(scope: ApiKeyScope):
    async def authorize(identity: SignedIn) -> Identity:
        if identity.auth_type == "api_key" and scope not in identity.scopes:
            raise AppError(403, "INSUFFICIENT_SCOPE", "此 API Key 缺少所需权限。")
        return identity

    return authorize


ReadArticles = Annotated[Identity, Depends(require_scope("read:articles"))]
WriteArticles = Annotated[Identity, Depends(require_scope("write:articles"))]
ReadSources = Annotated[Identity, Depends(require_scope("read:sources"))]
WriteSources = Annotated[Identity, Depends(require_scope("write:sources"))]
ReadReports = Annotated[Identity, Depends(require_scope("read:reports"))]
WriteReports = Annotated[Identity, Depends(require_scope("write:reports"))]


async def require_session(identity: SignedIn) -> Identity:
    if identity.auth_type != "session":
        raise AppError(403, "SESSION_REQUIRED", "请通过浏览器登录后操作。")
    return identity


SessionSignedIn = Annotated[Identity, Depends(require_session)]


async def require_admin(identity: SignedIn) -> Identity:
    await require_session(identity)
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
