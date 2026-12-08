import secrets
from hashlib import sha256
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from redis.exceptions import RedisError

from app.core.db import DB
from app.core.errors import AppError
from app.core.security import SessionSignedIn, get_identity, limit_login, set_session_cookie
from app.models.accounts import UserExternalIdentity
from app.schemas.oauth import ExternalIdentityView, PublicOAuthProvider
from app.services import oauth_service as oauth
from app.services.auth_service import initialized
from app.services.oauth_provider_service import (
    OAUTH_PATH,
    enabled_provider,
    list_providers,
    request_origin,
)

STATE_COOKIE = "coranto_oauth_state"
CALLBACK_ERRORS = {
    "OAUTH_ACCESS_DENIED": "access_denied",
    "OAUTH_ACCOUNT_DISABLED": "account_disabled",
    "OAUTH_EMAIL_CONFLICT_BIND_REQUIRED": "email_conflict_bind_required",
    "OAUTH_EMAIL_DOMAIN_NOT_ALLOWED": "email_domain_not_allowed",
    "OAUTH_EMAIL_EXISTS_BIND_REQUIRED": "email_exists_bind_required",
    "OAUTH_IDENTITY_CONFLICT": "identity_conflict",
    "OAUTH_INVALID_IDENTITY": "invalid_identity",
    "OAUTH_INVALID_STATE": "invalid_state",
    "OAUTH_REGISTRATION_DISABLED": "registration_disabled",
    "OAUTH_SESSION_CHANGED": "session_changed",
}


def reject_authorization(request: Request) -> None:
    if "authorization" in request.headers:
        raise AppError(403, "SESSION_REQUIRED", "请通过浏览器登录后操作。")


router = APIRouter(
    prefix="/auth/oauth", tags=["auth"], dependencies=[Depends(reject_authorization)]
)


async def _require_setup(db: DB) -> None:
    if not await initialized(db):
        raise AppError(403, "SETUP_REQUIRED", "请先完成管理员初始化。")


def _query(request: Request, key: str, default: str = "") -> str:
    values = request.query_params.getlist(key)
    if len(values) > 1:
        raise oauth.invalid_state()
    return values[0] if values else default


def _redirect(path: str) -> RedirectResponse:
    return RedirectResponse(path, status_code=302, headers={"Referrer-Policy": "no-referrer"})


@router.get("/providers")
async def public_providers(request: Request, db: DB) -> list[PublicOAuthProvider]:
    providers = await list_providers(db, request.app.state.settings, enabled_only=True)
    return [provider.public_view() for provider in providers]


@router.get("/identities")
async def list_identities(identity: SessionSignedIn, db: DB) -> list[ExternalIdentityView]:
    return [
        ExternalIdentityView.model_validate(binding)
        for binding in await db.scalars(
            oauth.identity_query(identity.user.id).order_by(UserExternalIdentity.created_at)
        )
    ]


@router.delete("/identities/{id}", status_code=204)
async def delete_identity(id: UUID, request: Request, identity: SessionSignedIn, db: DB) -> None:
    await oauth.unlink_identity(request, db, identity.user.id, id)


@router.get("/{slug}/start")
async def start(slug: str, request: Request, db: DB) -> RedirectResponse:
    await _require_setup(db)
    intent = _query(request, "intent", "login")
    if intent not in ("login", "link"):
        raise AppError(422, "VALIDATION_ERROR", "请选择有效的授权用途。")
    session = await get_identity(request, db) if intent == "link" else None
    settings = request.app.state.settings
    origin = request_origin(request)
    provider = await enabled_provider(db, settings, slug)
    state, binding = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    tx = oauth.Transaction(
        slug=slug,
        intent=intent,
        user_id=session.user.id if session else None,
        session_id=session.session_id if session else None,
        nonce=secrets.token_urlsafe(32),
        code_verifier=secrets.token_urlsafe(48),
        binding_hash=sha256(binding.encode()).hexdigest(),
        redirect_uri=f"{origin}{OAUTH_PATH}/{slug}/callback",
        next_path=oauth.safe_next(
            _query(request, "next"), oauth.LINK_PAGE if intent == "link" else "/reader"
        ),
        provider_namespace=provider.namespace,
    )
    await db.rollback()
    await limit_login(request, bucket="oauth:start")
    redirect = _redirect(await oauth.authorization_url(request, provider, tx, state))
    await oauth.store_transaction(request.app.state.redis, tx, state)
    redirect.set_cookie(
        STATE_COOKIE,
        binding,
        max_age=oauth.STATE_TTL,
        httponly=True,
        samesite="lax",
        path=OAUTH_PATH,
        secure=settings.coranto_cookie_secure or origin.startswith("https://"),
    )
    return redirect


@router.get("/{slug}/callback")
async def callback(slug: str, request: Request, db: DB) -> RedirectResponse:
    await _require_setup(db)
    settings = request.app.state.settings
    origin = request_origin(request)
    request.state.origin = origin
    tx = None
    error_page = "/login"
    try:
        tx = await oauth.consume_transaction(
            request.app.state.redis, _query(request, "state"), request.cookies.get(STATE_COOKIE, "")
        )
        if tx.slug != slug or tx.redirect_uri != f"{origin}{OAUTH_PATH}/{slug}/callback":
            raise oauth.invalid_state()
        if tx.intent == "link":
            await oauth.linked_user(request, db, tx)
            error_page = oauth.LINK_PAGE
        if error := _query(request, "error"):
            if error == "access_denied":
                raise AppError(400, "OAUTH_ACCESS_DENIED", "授权已取消。")
            raise oauth.invalid_state()
        code = _query(request, "code")
        if not code or len(code) > 4096:
            raise oauth.invalid_state()
        provider = await enabled_provider(db, settings, slug)
        if provider.namespace != tx.provider_namespace:
            raise oauth.invalid_state()
        issuer = _query(request, "iss")
        if issuer and issuer != provider.fields.issuer_url:
            raise oauth.invalid_state()
        await db.rollback()
        profile = await oauth.exchange_code(request, provider, tx, code)
        token = await oauth.finish_flow(request, db, tx, profile)
        target = (
            oauth.LINK_PAGE + "&oauth_result=linked"
            if tx.intent == "link" and tx.next_path == oauth.LINK_PAGE
            else tx.next_path
        )
        response = _redirect(target)
        if token is not None:
            set_session_cookie(request, response, token)
    except (AppError, RedisError) as error:
        await db.rollback()
        key = (
            CALLBACK_ERRORS.get(error.code, "provider_unavailable")
            if isinstance(error, AppError)
            else "provider_unavailable"
        )
        separator = "&" if "?" in error_page else "?"
        response = _redirect(error_page + separator + urlencode({"oauth_error": key}))
    if tx is not None:
        response.delete_cookie(
            STATE_COOKIE,
            path=OAUTH_PATH,
            httponly=True,
            samesite="lax",
            secure=settings.coranto_cookie_secure or origin.startswith("https://"),
        )
    return response
