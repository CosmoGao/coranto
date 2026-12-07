import json
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from uuid import UUID

import httpx
from fastapi import Request
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.config import Settings, http_origin
from app.core.crypto import CredentialCipher, CredentialDecryptionError, credential_aad
from app.core.errors import AppError
from app.core.ssrf import SafeHttpClient
from app.models.accounts import OAuthProvider, UserExternalIdentity
from app.schemas.oauth import (
    OAuthProviderCreate,
    OAuthProviderFields,
    OAuthProviderPatch,
    OAuthProviderView,
    ProviderSource,
    ProviderType,
    PublicOAuthProvider,
)
from app.services.auth_service import lock_account_writes

OAUTH_PATH = "/api/v1/auth/oauth"
URL_FIELDS = ("issuer_url", "authorize_url", "token_url", "userinfo_url", "jwks_uri")
IDENTITY_FIELDS = ("client_id", *URL_FIELDS)


@dataclass(frozen=True)
class Provider:
    id: str
    slug: str
    provider_type: ProviderType
    source: ProviderSource
    fields: OAuthProviderFields
    credential: SecretStr
    credential_updated_at: datetime | None = None

    @property
    def namespace(self) -> str:
        # 同一 sub 在不同 issuer 或应用下可能对应不同的人。
        values = [
            self.id,
            self.provider_type,
            *(getattr(self.fields, key) for key in IDENTITY_FIELDS),
        ]
        return sha256(json.dumps(values).encode()).hexdigest()

    def public_view(self) -> PublicOAuthProvider:
        return PublicOAuthProvider(
            slug=self.slug, provider_type=self.provider_type, display_name=self.fields.display_name
        )

    def admin_view(self, origin: str | None) -> OAuthProviderView:
        return OAuthProviderView(
            **self.fields.model_dump(),
            id=self.id,
            slug=self.slug,
            provider_type=self.provider_type,
            source=self.source,
            credential_configured=bool(self.credential.get_secret_value()),
            credential_updated_at=self.credential_updated_at,
            redirect_uri=f"{origin}{OAUTH_PATH}/{self.slug}/callback" if origin else None,
        )

    def client_secret(self, settings: Settings) -> str:
        value = self.credential.get_secret_value()
        if self.source == "environment":
            return value
        try:
            return (
                CredentialCipher.from_settings(settings)
                .decrypt(value, aad=_secret_aad(UUID(self.id)))
                .decode()
            )
        except CredentialDecryptionError:
            raise AppError(
                503, "OAUTH_PROVIDER_UNAVAILABLE", "客户端密钥无法读取，请重新配置。"
            ) from None


def _secret_aad(id: UUID) -> bytes:
    return credential_aad("oauth_providers", id, "encrypted_client_secret")


def _database_provider(row: OAuthProvider) -> Provider:
    fields = OAuthProviderFields.model_validate(row, from_attributes=True)
    return Provider(
        str(row.id),
        row.slug,
        row.provider_type,
        "database",
        fields,
        SecretStr(row.encrypted_client_secret),
        row.credential_updated_at,
    )


def environment_providers(settings: Settings) -> dict[str, Provider]:
    providers = {}
    for kind, default_name in (("feishu", "飞书"), ("oidc", "OIDC 单点登录")):
        prefix = f"coranto_{kind}_"
        client_id = getattr(settings, prefix + "client_id").strip()
        secret = getattr(settings, prefix + "client_secret")
        issuer = settings.coranto_oidc_issuer_url.strip() if kind == "oidc" else None
        if not (client_id and secret.get_secret_value().strip()) or issuer == "":
            continue
        fields = OAuthProviderFields(
            is_enabled=True,
            client_id=client_id,
            issuer_url=issuer,
            display_name=getattr(settings, prefix + "display_name").strip() or default_name,
            auto_register=getattr(settings, prefix + "auto_register"),
            default_role=getattr(settings, prefix + "default_role"),
            allowed_email_domains=[
                domain
                for domain in getattr(settings, prefix + "allowed_domains").split(",")
                if domain.strip()
            ],
            scopes=settings.coranto_oidc_scopes if kind == "oidc" else "",
            authorize_url=(settings.coranto_feishu_authorize_url.strip() or None)
            if kind == "feishu"
            else None,
            token_url=(settings.coranto_feishu_token_url.strip() or None)
            if kind == "feishu"
            else None,
            userinfo_url=(settings.coranto_feishu_userinfo_url.strip() or None)
            if kind == "feishu"
            else None,
        )
        providers[kind] = Provider(f"env:{kind}", kind, kind, "environment", fields, secret)
    return providers


def request_origin(request: Request) -> str:
    settings: Settings = request.app.state.settings
    if settings.coranto_public_base_url:
        return settings.coranto_public_base_url
    hosts = request.headers.getlist("host")
    forwarded = request.headers.getlist("x-forwarded-proto")
    try:
        if len(hosts) != 1 or len(forwarded) > 1:
            raise ValueError
        host = hosts[0]
        if not host or any(char.isspace() or char in "\\/?#@,%" for char in host):
            raise ValueError
        proto = (forwarded or [request.url.scheme])[0].lower()
        if proto not in ("http", "https"):
            raise ValueError
        origin = http_origin(f"{proto}://{host}", origin_only=True)
        if origin in settings.allowed_origins:
            return origin
    except ValueError:
        pass
    raise AppError(400, "OAUTH_ORIGIN_NOT_ALLOWED", "OAuth 回调来源未加入允许列表。")


def endpoint_url(client: SafeHttpClient, raw: str) -> httpx.URL:
    if not raw or len(raw) > 2048 or any(c.isspace() or c == "#" for c in raw):
        raise AppError(422, "OAUTH_PROVIDER_INVALID", "提供商端点地址无效。")
    return client.validate_url(raw)


def _invalid_field(field: str, message: str) -> AppError:
    return AppError(422, "VALIDATION_ERROR", message, details={"fields": {field: message}})


def _validate_fields(fields: OAuthProviderFields, kind: ProviderType, settings: Settings) -> None:
    client = SafeHttpClient.for_oauth(settings)
    if kind == "oidc" and not fields.issuer_url:
        raise _invalid_field("issuer_url", "请填写 OIDC Issuer URL。")
    for key in URL_FIELDS:
        if raw := getattr(fields, key):
            endpoint_url(client, raw)
            if key == "issuer_url" and "?" in raw:
                raise _invalid_field(key, "Issuer URL 不能包含查询参数。")


def _not_found() -> AppError:
    return AppError(404, "OAUTH_PROVIDER_NOT_FOUND", "此登录提供商不存在或已停用。")


async def list_providers(
    db: AsyncSession, settings: Settings, *, enabled_only=False
) -> list[Provider]:
    managed = environment_providers(settings)
    query = select(OAuthProvider).where(OAuthProvider.slug.not_in(tuple(managed)))
    if enabled_only:
        query = query.where(OAuthProvider.is_enabled.is_(True))
    providers = [*managed.values(), *map(_database_provider, await db.scalars(query))]
    return sorted(providers, key=lambda provider: provider.slug)


async def enabled_provider(db: AsyncSession, settings: Settings, slug: str) -> Provider:
    if provider := environment_providers(settings).get(slug):
        return provider
    row = await db.scalar(
        select(OAuthProvider)
        .where(OAuthProvider.slug == slug, OAuthProvider.is_enabled.is_(True))
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise _not_found()
    return _database_provider(row)


async def _database_row(db: AsyncSession, id: str) -> OAuthProvider:
    try:
        key = UUID(id)
    except ValueError:
        raise _not_found() from None
    row = await db.get(OAuthProvider, key)
    if row is None:
        raise _not_found()
    return row


async def admin_provider(db: AsyncSession, settings: Settings, id: str) -> Provider:
    by_slug = environment_providers(settings)
    if id.startswith("env:") and (provider := by_slug.get(id.removeprefix("env:"))):
        return provider
    row = await _database_row(db, id)
    if row.slug in by_slug:
        raise _not_found()
    return _database_provider(row)


async def _require_unused_slug(db: AsyncSession, slug: str) -> None:
    linked = select(UserExternalIdentity.id).where(UserExternalIdentity.provider_slug == slug)
    if await db.scalar(select(linked.exists())):
        raise AppError(409, "OAUTH_PROVIDER_IN_USE", "已有账号绑定此提供商，请先完成解绑。")


async def save_provider(
    db: AsyncSession,
    settings: Settings,
    data: OAuthProviderCreate | OAuthProviderPatch,
    id: str | None = None,
) -> Provider:
    await lock_account_writes(db)
    env = environment_providers(settings)
    if isinstance(data, OAuthProviderCreate):
        if data.slug in env or await db.scalar(
            select(OAuthProvider.id).where(OAuthProvider.slug == data.slug)
        ):
            raise AppError(409, "OAUTH_SLUG_CONFLICT", "此提供商标识已被使用。")
        # 环境变量撤销后，保留的绑定不能被同名新提供商接管。
        await _require_unused_slug(db, data.slug)
        row = OAuthProvider(id=uuid7(), slug=data.slug, provider_type=data.provider_type)
        values = data.model_dump(exclude={"slug", "provider_type", "client_secret"})
    else:
        row = await _editable_row(db, env, id)
        values = {
            key: value
            for key, value in data.model_dump(exclude_unset=True, exclude={"client_secret"}).items()
            if value is not None or key in URL_FIELDS
        }
        if any(key in values and values[key] != getattr(row, key) for key in IDENTITY_FIELDS):
            await _require_unused_slug(db, row.slug)
    for key, value in values.items():
        setattr(row, key, value)
    _validate_fields(
        OAuthProviderFields.model_validate(row, from_attributes=True), row.provider_type, settings
    )
    secret = data.client_secret.get_secret_value() if data.client_secret else ""
    if secret.strip():
        row.encrypted_client_secret = CredentialCipher.from_settings(settings).encrypt(
            secret.encode(), aad=_secret_aad(row.id)
        )
        row.credential_updated_at = datetime.now(UTC)
    elif id is None:
        raise _invalid_field("client_secret", "请填写 Client Secret。")
    db.add(row)
    await db.flush()
    result = _database_provider(row)
    await db.commit()
    return result


async def _editable_row(
    db: AsyncSession, env: dict[str, Provider], id: str | None
) -> OAuthProvider:
    if id is None:
        raise _not_found()
    if id.startswith("env:") and id.removeprefix("env:") in env:
        raise AppError(409, "OAUTH_PROVIDER_READ_ONLY", "此提供商由环境变量托管。")
    row = await _database_row(db, id)
    if row.slug in env:
        raise AppError(409, "OAUTH_PROVIDER_READ_ONLY", "此标识当前由环境变量托管。")
    return row


async def delete_provider(db: AsyncSession, settings: Settings, id: str) -> None:
    await lock_account_writes(db)
    row = await _editable_row(db, environment_providers(settings), id)
    await _require_unused_slug(db, row.slug)
    await db.delete(row)
    await db.commit()
