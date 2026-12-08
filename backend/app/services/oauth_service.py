import base64
import json
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from hmac import compare_digest
from typing import Any, Literal
from urllib.parse import quote_plus, urlencode, urlsplit
from uuid import UUID

import jwt
from fastapi import Request
from pydantic import BaseModel, TypeAdapter, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.config import Settings
from app.core.errors import AppError
from app.core.security import TOKEN_FORMAT, create_session, get_identity
from app.core.ssrf import SafeHttpClient
from app.models.accounts import User, UserExternalIdentity
from app.schemas.accounts import Email
from app.services.auth_service import add_account, lock_account_writes, lock_user
from app.services.oauth_provider_service import (
    Provider,
    enabled_provider,
    endpoint_url,
    list_providers,
)

Intent = Literal["login", "link"]
STATE_TTL = 600
JWKS_TTL = 300
LINK_PAGE = "/settings?tab=connections"
FEISHU_AUTHORIZE = "https://accounts.feishu.cn/open-apis/authen/v1/authorize"
FEISHU_TOKEN = "https://open.feishu.cn/open-apis/authen/v2/oauth/token"
FEISHU_USERINFO = "https://open.feishu.cn/open-apis/authen/v1/user_info"
ALGORITHMS = {
    "RS256": "RSA",
    "RS384": "RSA",
    "RS512": "RSA",
    "PS256": "RSA",
    "ES256": "EC",
    "ES384": "EC",
    "ES512": "EC",
}
EC_CURVES = {"ES256": "P-256", "ES384": "P-384", "ES512": "P-521"}
NEXT_PATH = re.compile(
    r"/(?:reader|wall|reports(?:/[\da-f-]{36})?|tags|settings|admin|"
    r"sources(?:/new|/studio|/[\da-f-]{36}/edit)?)",
    re.IGNORECASE | re.ASCII,
)
ACCESS_TOKEN = re.compile(r"[A-Za-z0-9._~+/=-]{1,8192}")
EMAIL = TypeAdapter(Email)


class Transaction(BaseModel):
    slug: str
    intent: Intent
    user_id: UUID | None
    session_id: UUID | None
    nonce: str
    code_verifier: str
    binding_hash: str
    redirect_uri: str
    next_path: str
    provider_namespace: str


@dataclass(frozen=True)
class Endpoints:
    authorize: str
    token: str
    userinfo: str | None
    jwks: str | None = None
    token_auth: str = "client_secret_basic"


@dataclass(frozen=True)
class Profile:
    subject: str
    emails: tuple[str, ...]
    email_verified: bool
    name: str | None

    @property
    def email(self) -> str | None:
        return self.emails[0] if self.emails else None


def _error(code: str, message: str, status: int = 400) -> AppError:
    return AppError(status, f"OAUTH_{code}", message)


def invalid_state() -> AppError:
    return _error("INVALID_STATE", "授权会话已失效，请重新发起。")


def _invalid_identity() -> AppError:
    return _error("INVALID_IDENTITY", "提供商返回的身份未通过验证。")


def _unavailable() -> AppError:
    return _error("PROVIDER_UNAVAILABLE", "无法读取登录提供商的配置或响应。", 502)


def _sha256(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def _base64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def safe_next(value: str, fallback: str) -> str:
    if len(value) <= 2048 and not any(c.isspace() or c == "\\" or ord(c) < 32 for c in value):
        try:
            parsed = urlsplit(value)
            if (
                value.startswith("/")
                and not value.startswith("//")
                and NEXT_PATH.fullmatch(parsed.path)
            ):
                return value
        except ValueError:
            pass
    return fallback


async def _json(client: SafeHttpClient, method: str, url: str, **kwargs) -> dict[str, Any]:
    response = await client.request(method, url, **kwargs)
    if not response.is_success:
        raise _unavailable()
    try:
        data = response.json()
    except ValueError:
        raise _unavailable() from None
    if not isinstance(data, dict):
        raise _unavailable()
    return data


async def endpoints(client: SafeHttpClient, provider: Provider) -> Endpoints:
    fields = provider.fields
    if provider.provider_type == "feishu":
        result = Endpoints(
            fields.authorize_url or FEISHU_AUTHORIZE,
            fields.token_url or FEISHU_TOKEN,
            fields.userinfo_url or FEISHU_USERINFO,
        )
    else:
        issuer = fields.issuer_url
        if not issuer or "?" in issuer:
            raise _unavailable()
        endpoint_url(client, issuer)
        if fields.authorize_url and fields.token_url and fields.jwks_uri:
            result = Endpoints(
                fields.authorize_url, fields.token_url, fields.userinfo_url, fields.jwks_uri
            )
        else:
            metadata = await _json(
                client, "GET", issuer.rstrip("/") + "/.well-known/openid-configuration"
            )
            if metadata.get("issuer") != issuer:
                raise _unavailable()
            methods = metadata.get("token_endpoint_auth_methods_supported", ["client_secret_basic"])
            if not isinstance(methods, list):
                raise _unavailable()
            token_auth = next(
                (
                    method
                    for method in ("client_secret_basic", "client_secret_post")
                    if method in methods
                ),
                None,
            )
            if token_auth is None:
                raise _unavailable()
            result = Endpoints(
                fields.authorize_url or metadata.get("authorization_endpoint"),
                fields.token_url or metadata.get("token_endpoint"),
                fields.userinfo_url or metadata.get("userinfo_endpoint"),
                fields.jwks_uri or metadata.get("jwks_uri"),
                token_auth,
            )
        if not result.jwks:
            raise _unavailable()
    if not result.authorize or not result.token:
        raise _unavailable()
    for url in (result.authorize, result.token, result.userinfo, result.jwks):
        if url is not None:
            if not isinstance(url, str):
                raise _unavailable()
            endpoint_url(client, url)
    return result


async def _fetch_keys(client: SafeHttpClient, url: str) -> list[dict]:
    jwks = await _json(client, "GET", url)
    keys = jwks.get("keys")
    if not isinstance(keys, list) or not keys or not all(isinstance(key, dict) for key in keys):
        raise _unavailable()
    return keys


async def test_connection(settings: Settings, provider: Provider) -> str:
    provider.client_secret(settings)
    client = SafeHttpClient.for_oauth(settings)
    urls = await endpoints(client, provider)
    for url in (urls.authorize, urls.token, urls.userinfo):
        if url:
            await client.validate_target(endpoint_url(client, url))
    if urls.jwks:
        keys = await _fetch_keys(client, urls.jwks)
        for alg in ALGORITHMS:
            for key in _matching_keys(keys, alg, None):
                try:
                    jwt.PyJWK.from_dict(key, algorithm=alg)
                except (jwt.PyJWTError, ValueError, TypeError):
                    continue
                return "已验证提供商端点与 JWKS。"
        raise _error("PROVIDER_INVALID", "JWKS 缺少受支持的签名公钥。", 422)
    return "已验证飞书端点与域名解析。"


async def authorization_url(
    request: Request, provider: Provider, tx: Transaction, state: str
) -> str:
    client = SafeHttpClient.for_oauth(request.app.state.settings)
    urls = await endpoints(client, provider)
    authorize = endpoint_url(client, urls.authorize)
    await client.validate_target(authorize)
    scopes = provider.fields.scopes.split()
    if provider.provider_type == "oidc":
        scopes = list(dict.fromkeys(["openid", *(scopes or ["email", "profile"])]))
    params = {
        "response_type": "code",
        "client_id": provider.fields.client_id,
        "redirect_uri": tx.redirect_uri,
        "state": state,
        "nonce": tx.nonce,
        "code_challenge": _base64url(sha256(tx.code_verifier.encode()).digest()),
        "code_challenge_method": "S256",
    }
    if scopes:
        params["scope"] = " ".join(scopes)
    if provider.provider_type == "oidc":
        params["response_mode"] = "query"
    return str(authorize.copy_merge_params(params))


async def store_transaction(redis: Redis, tx: Transaction, state: str) -> None:
    try:
        await redis.set(f"coranto:oauth:tx:{_sha256(state)}", tx.model_dump_json(), ex=STATE_TTL)
    except RedisError:
        raise _error("SERVICE_UNAVAILABLE", "单点登录暂不可用，请稍后重试。", 503) from None


async def consume_transaction(redis: Redis, state: str, binding: str) -> Transaction:
    if not TOKEN_FORMAT.fullmatch(state):
        raise invalid_state()
    try:
        raw = await redis.getdel(f"coranto:oauth:tx:{_sha256(state)}")
    except RedisError:
        raise _error("SERVICE_UNAVAILABLE", "单点登录暂不可用，请稍后重试。", 503) from None
    if raw is None or not TOKEN_FORMAT.fullmatch(binding):
        raise invalid_state()
    try:
        tx = Transaction.model_validate_json(raw)
    except ValidationError:
        raise invalid_state() from None
    if not compare_digest(_sha256(binding), tx.binding_hash):
        raise invalid_state()
    return tx


def _matching_keys(keys: list[dict], alg: str, kid: str | None) -> list[dict]:
    return [
        key
        for key in keys
        if (kid is None or key.get("kid") == kid)
        and key.get("kty") == ALGORITHMS[alg]
        and (alg not in EC_CURVES or key.get("crv") == EC_CURVES[alg])
        and "d" not in key
        and key.get("use") in (None, "sig")
        and key.get("alg") in (None, alg)
        and (
            "key_ops" not in key
            or (isinstance(key["key_ops"], list) and "verify" in key["key_ops"])
        )
    ]


async def _signing_key(
    redis: Redis, client: SafeHttpClient, url: str, namespace: str, alg: str, kid: str | None
) -> jwt.PyJWK:
    cache_key = f"coranto:oauth:jwks:{_sha256(namespace + url)}"
    cached = await redis.get(cache_key)
    matches = _matching_keys(json.loads(cached), alg, kid) if cached else []
    if not matches:
        keys = await _fetch_keys(client, url)
        await redis.set(cache_key, json.dumps(keys), ex=JWKS_TTL)
        matches = _matching_keys(keys, alg, kid)
    if len(matches) != 1:
        raise _invalid_identity()
    return jwt.PyJWK.from_dict(matches[0], algorithm=alg)


async def _oidc_claims(
    request: Request,
    client: SafeHttpClient,
    provider: Provider,
    urls: Endpoints,
    tx: Transaction,
    token: dict,
) -> dict[str, Any]:
    encoded = token.get("id_token")
    if not isinstance(encoded, str) or not urls.jwks:
        raise _invalid_identity()
    try:
        header = jwt.get_unverified_header(encoded)
        alg, kid = header.get("alg"), header.get("kid")
        if not isinstance(alg, str) or alg not in ALGORITHMS or header.get("crit"):
            raise _invalid_identity()
        if kid is not None and not isinstance(kid, str):
            raise _invalid_identity()
        key = await _signing_key(
            request.app.state.redis, client, urls.jwks, provider.namespace, alg, kid
        )
        claims = jwt.decode(
            encoded,
            key.key,
            algorithms=[alg],
            issuer=provider.fields.issuer_url,
            audience=provider.fields.client_id,
            options={
                "require": ["iss", "aud", "exp", "iat", "nonce", "sub"],
                "enforce_minimum_key_length": True,
            },
        )
        if any(type(claims[key]) is not int for key in ("exp", "iat", "nbf") if key in claims):
            raise _invalid_identity()
        nonce = claims["nonce"]
        if not isinstance(nonce, str) or not compare_digest(nonce.encode(), tx.nonce.encode()):
            raise _invalid_identity()
        client_id = provider.fields.client_id
        if (
            claims["aud"] not in (client_id, [client_id])
            or claims.get("azp", client_id) != client_id
        ):
            raise _invalid_identity()
        if "at_hash" in claims:
            access_token = _access_token(token)
            digest = key.Algorithm.compute_hash_digest(access_token.encode("ascii"))
            if claims["at_hash"] != _base64url(digest[: len(digest) // 2]):
                raise _invalid_identity()
        return claims
    except (jwt.PyJWTError, TypeError, ValueError, OverflowError):
        raise _invalid_identity() from None


def _access_token(token: dict) -> str:
    value = token.get("access_token")
    kind = token.get("token_type", "Bearer")
    if not isinstance(value, str) or not ACCESS_TOKEN.fullmatch(value):
        raise _invalid_identity()
    if not isinstance(kind, str) or kind.lower() != "bearer":
        raise _invalid_identity()
    return value


def _text(value: Any, limit: int) -> str | None:
    if isinstance(value, str) and not any(ord(c) < 32 or ord(c) == 127 for c in value):
        return value.strip()[:limit] or None
    return None


def _email(value: Any) -> str | None:
    try:
        return str(EMAIL.validate_python(value)).lower() if value else None
    except ValidationError:
        return None


def _profile(subject: Any, claims: dict, *, feishu: bool = False) -> Profile:
    if not isinstance(subject, str) or not 0 < len(subject) <= 255 or not subject.isascii():
        raise _invalid_identity()
    if not all(32 < ord(c) < 127 for c in subject):
        raise _invalid_identity()
    email = _email(claims.get("email"))
    enterprise_email = _email(claims.get("enterprise_email")) if feishu else None
    emails = tuple(dict.fromkeys(value for value in (enterprise_email, email) if value))
    verified = claims.get("email_verified")
    # 飞书用户信息接口通常只返回邮箱字段，通用 OIDC 仍要求布尔值 true。
    email_verified = verified is not False if feishu else verified is True
    return Profile(subject, emails, bool(emails) and email_verified, _text(claims.get("name"), 255))


async def exchange_code(
    request: Request, provider: Provider, tx: Transaction, code: str
) -> Profile:
    settings = request.app.state.settings
    client = SafeHttpClient.for_oauth(settings)
    urls = await endpoints(client, provider)
    secret = provider.client_secret(settings)
    payload = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": tx.redirect_uri,
        "code_verifier": tx.code_verifier,
    }
    if provider.provider_type == "feishu":
        token = await _json(
            client,
            "POST",
            urls.token,
            json={
                **payload,
                "client_id": provider.fields.client_id,
                "client_secret": secret,
            },
        )
        if token.get("code") != 0 or not urls.userinfo:
            raise _invalid_identity()
        info = await _json(
            client,
            "GET",
            urls.userinfo,
            headers={
                "Authorization": f"Bearer {_access_token(token)}",
            },
        )
        claims = info.get("data")
        if info.get("code") != 0 or not isinstance(claims, dict):
            raise _invalid_identity()
        union_id, open_id = claims.get("union_id"), claims.get("open_id")
        if isinstance(union_id, str) and union_id:
            return _profile(f"union:{union_id}", claims, feishu=True)
        if isinstance(open_id, str) and open_id:
            return _profile(f"open:{open_id}", claims, feishu=True)
        raise _invalid_identity()

    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    if urls.token_auth == "client_secret_post":
        payload.update(client_id=provider.fields.client_id, client_secret=secret)
    else:
        credentials = f"{quote_plus(provider.fields.client_id)}:{quote_plus(secret)}"
        headers["Authorization"] = "Basic " + base64.b64encode(credentials.encode()).decode()
    token = await _json(
        client, "POST", urls.token, headers=headers, content=urlencode(payload).encode()
    )
    claims = await _oidc_claims(request, client, provider, urls, tx, token)
    profile = _profile(claims["sub"], claims)
    incomplete = not profile.email or not profile.name or "email_verified" not in claims
    if urls.userinfo and token.get("access_token") and incomplete:
        info = await _json(
            client,
            "GET",
            urls.userinfo,
            headers={
                "Authorization": f"Bearer {_access_token(token)}",
            },
        )
        if info.get("sub") != profile.subject:
            raise _invalid_identity()
        extra = _profile(info["sub"], info)
        verified = profile.email_verified or (
            extra.email_verified
            and (
                not profile.email
                or (profile.email == extra.email and "email_verified" not in claims)
            )
        )
        return Profile(
            profile.subject,
            profile.emails or extra.emails,
            verified,
            profile.name or extra.name,
        )
    return profile


def _check_domains(provider: Provider, email: str | None, email_verified: bool) -> None:
    allowed = provider.fields.allowed_email_domains
    if allowed and (
        not email_verified
        or email is None
        or email.rsplit("@", 1)[-1].encode("idna").decode() not in allowed
    ):
        raise _error("EMAIL_DOMAIN_NOT_ALLOWED", "仅允许使用已验证的指定域名邮箱登录。", 403)


async def linked_user(request: Request, db: AsyncSession, tx: Transaction) -> User:
    try:
        identity = await get_identity(request, db)
    except AppError:
        raise _error("SESSION_CHANGED", "登录会话已变化，请登录后重新绑定。", 403) from None
    if identity.user.id != tx.user_id or identity.session_id != tx.session_id:
        raise _error("SESSION_CHANGED", "登录会话已变化，请登录后重新绑定。", 403)
    return identity.user


async def _register_or_link(
    db: AsyncSession, settings: Settings, provider: Provider, profile: Profile
) -> tuple[User, str | None]:
    users = (
        (await db.scalars(select(User).where(User.email.in_(profile.emails)))).all()
        if profile.emails
        else []
    )
    if len(users) > 1:
        raise _error(
            "EMAIL_CONFLICT_BIND_REQUIRED",
            "飞书返回的邮箱对应多个邸报账号，请登录要绑定的账号后手动绑定。",
            409,
        )
    if users:
        (user,) = users
        if not (provider.fields.auto_link_by_verified_email and profile.email_verified):
            raise _error("EMAIL_EXISTS_BIND_REQUIRED", "请用已有账号登录后手动绑定。", 409)
        _check_domains(provider, user.email, profile.email_verified)
        return user, user.email
    if not provider.fields.auto_register:
        raise _error("REGISTRATION_DISABLED", "此提供商未开放注册，请联系管理员。", 403)
    email = profile.email
    _check_domains(provider, email, profile.email_verified)
    username = f"oauth-{uuid7().hex}"
    user = add_account(
        db,
        email=email if profile.email_verified else f"{username}@oauth.invalid",
        username=username,
        display_name=(profile.name or provider.fields.display_name)[:128],
        password_hash="!oauth:" + secrets.token_hex(16),
        role=provider.fields.default_role,
        quota=settings.coranto_default_user_daily_token_quota,
    )
    await db.flush()
    return user, email


async def finish_flow(
    request: Request, db: AsyncSession, tx: Transaction, profile: Profile
) -> str | None:
    settings: Settings = request.app.state.settings
    await lock_account_writes(db)
    provider = await enabled_provider(db, settings, tx.slug)
    if provider.namespace != tx.provider_namespace:
        raise invalid_state()
    binding = await db.scalar(
        select(UserExternalIdentity).where(
            UserExternalIdentity.provider_slug == tx.slug,
            UserExternalIdentity.external_subject == profile.subject,
        )
    )
    if binding is not None and binding.provider_namespace != provider.namespace:
        raise _error("IDENTITY_CONFLICT", "此外部账号与现有绑定冲突。", 409)

    external_email = profile.email
    if tx.intent == "link":
        user = await linked_user(request, db, tx)
        user = await lock_user(db, user.id)
        # 设密可能并发撤销发起绑定的会话。
        await linked_user(request, db, tx)
        if binding is not None and binding.user_id != tx.user_id:
            raise _error("IDENTITY_CONFLICT", "此外部账号已绑定到其他用户。", 409)
    elif binding is not None:
        user = await lock_user(db, binding.user_id)
        # 邮箱仍由提供商返回时，保留绑定时的邮箱。
        if binding.external_email in profile.emails:
            external_email = binding.external_email
    else:
        user, external_email = await _register_or_link(db, settings, provider, profile)
        user = await lock_user(db, user.id)
    if user is None or not user.is_active:
        raise _error("ACCOUNT_DISABLED", "此账号已停用，请联系管理员。", 403)

    if binding is None:
        existing = await db.scalar(
            select(UserExternalIdentity.id).where(
                UserExternalIdentity.user_id == user.id,
                UserExternalIdentity.provider_slug == tx.slug,
            )
        )
        if existing is not None:
            raise _error("IDENTITY_CONFLICT", "此提供商已有账号绑定，请先解绑。", 409)
        binding = UserExternalIdentity(
            user_id=user.id,
            provider_slug=tx.slug,
            provider_type=provider.provider_type,
            provider_namespace=provider.namespace,
            external_subject=profile.subject,
        )
        db.add(binding)
    binding.external_email = external_email
    binding.external_name = profile.name
    token = None
    if tx.intent == "login":
        binding.last_login_at = datetime.now(UTC)
        token = create_session(request, db, user)
    await db.commit()
    return token


def identity_query(user_id: UUID):
    return select(UserExternalIdentity).where(UserExternalIdentity.user_id == user_id)


async def unlink_identity(request: Request, db: AsyncSession, user_id: UUID, id: UUID) -> None:
    await lock_account_writes(db)
    user = await lock_user(db, user_id)
    await get_identity(request, db)
    identity = await db.scalar(identity_query(user_id).where(UserExternalIdentity.id == id))
    if identity is None:
        raise AppError(404, "NOT_FOUND", "找不到此外部账号绑定。")
    if not user.has_local_password:
        settings = request.app.state.settings
        active = {
            provider.namespace for provider in await list_providers(db, settings, enabled_only=True)
        }
        others = await db.scalars(identity_query(user_id).where(UserExternalIdentity.id != id))
        if not any(other.provider_namespace in active for other in others):
            raise AppError(
                409, "CANNOT_UNLINK_LAST_AUTH", "请先设置本地密码，再解绑唯一的外部登录方式。"
            )
    await db.delete(identity)
    await db.commit()
