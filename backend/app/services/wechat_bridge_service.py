import asyncio
from datetime import UTC, datetime
from time import perf_counter
from uuid import UUID

import httpx
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.config import Settings
from app.core.crypto import CredentialCipher, CredentialDecryptionError, credential_aad
from app.core.errors import AppError
from app.core.ssrf import TRANSPORT_HEADERS, SafeHttpClient
from app.models.providers import WechatBridgeProvider
from app.models.sources import Source
from app.schemas.sources import HEADER_NAME, ProviderTestResult, WechatProviderConfig
from app.schemas.wechat import WechatBridgeCreate, WechatBridgePatch, WechatBridgeView
from app.services.ingest.urls import SecretRedactor, origin
from app.services.ingest.wechat import BRIDGE_TYPES, WECHAT_BRIDGE, ManagedFeed, managed_path

BRIDGE_LOCK = text("SELECT pg_advisory_xact_lock(113013, 5)")


def bridge_providers(*, enabled_only: bool = False):
    query = select(WechatBridgeProvider).where(WechatBridgeProvider.provider_type.in_(BRIDGE_TYPES))
    if enabled_only:
        query = query.where(WechatBridgeProvider.is_enabled)
    return query.order_by(WechatBridgeProvider.is_default.desc(), WechatBridgeProvider.name)


def bridge_view(provider: WechatBridgeProvider) -> WechatBridgeView:
    return WechatBridgeView.model_validate(provider).model_copy(
        update={"credential_configured": bool(provider.encrypted_auth_token)}
    )


async def get_bridge(db: AsyncSession, provider_id: UUID) -> WechatBridgeProvider:
    provider = await db.get(WechatBridgeProvider, provider_id)
    if provider is None or provider.provider_type not in BRIDGE_TYPES:
        raise AppError(404, "NOT_FOUND", "找不到该公众号桥接服务。")
    return provider


async def enabled_bridge(db: AsyncSession, provider_id: UUID) -> WechatBridgeProvider:
    provider = await db.get(WechatBridgeProvider, provider_id)
    if provider is None or not provider.is_enabled or provider.provider_type not in BRIDGE_TYPES:
        raise AppError(422, "BRIDGE_UNAVAILABLE", "请选择已启用的公众号桥接服务。")
    return provider


def _aad(provider_id: UUID) -> bytes:
    return credential_aad("wechat_bridge_providers", provider_id, "encrypted_auth_token")


def _token(provider: WechatBridgeProvider, settings: Settings) -> str | None:
    if provider.encrypted_auth_token:
        try:
            return (
                CredentialCipher.from_settings(settings)
                .decrypt(provider.encrypted_auth_token, aad=_aad(provider.id))
                .decode()
            )
        except (CredentialDecryptionError, UnicodeError):
            raise AppError(
                502, "CREDENTIAL_UNAVAILABLE", "无法读取桥接凭据，请重新配置。"
            ) from None
    return None


def _refs(provider_id: UUID):
    return (
        Source.source_type == WECHAT_BRIDGE,
        Source.deleted_at.is_(None),
        Source.config_json["bridge_provider_id"].astext == str(provider_id),
    )


async def save_bridge(
    db: AsyncSession,
    settings: Settings,
    data: WechatBridgeCreate | WechatBridgePatch,
    provider_id: UUID | None = None,
) -> WechatBridgeProvider:
    creating = provider_id is None
    # 在持有写锁前验证地址，避免 DNS 超时阻塞其它桥接配置写入。
    candidate = None
    if data.base_url is not None:
        client = SafeHttpClient.for_bridge(settings)
        candidate = client.validate_url(data.base_url)
        if "?" in data.base_url or "#" in data.base_url or len(str(candidate)) > 512:
            raise AppError(422, "VALIDATION_ERROR", "桥接根地址不能包含查询参数或片段。")
        try:
            async with asyncio.timeout(client.total_timeout):
                await client.validate_target(candidate)
        except TimeoutError:
            raise AppError(502, "PROVIDER_UNAVAILABLE", "验证桥接地址时解析超时。") from None
    await db.execute(BRIDGE_LOCK)
    if creating:
        assert isinstance(data, WechatBridgeCreate) and candidate is not None
        provider = WechatBridgeProvider(
            id=uuid7(), provider_type=data.provider_type, is_enabled=True, is_default=False
        )
    else:
        provider = await get_bridge(db, provider_id)
    base = str(candidate).rstrip("/") if candidate is not None else provider.base_url
    mode = data.auth_mode or provider.auth_mode
    clear = isinstance(data, WechatBridgePatch) and data.clear_credentials
    if data.auth_token is not None and (clear or mode == "none"):
        raise AppError(422, "VALIDATION_ERROR", "请先选择认证方式或取消清空凭据。")
    if (
        provider.encrypted_auth_token
        and origin(base) != origin(provider.base_url)
        and data.auth_token is None
        and not clear
        and mode != "none"
    ):
        raise AppError(422, "VALIDATION_ERROR", "更换桥接来源时请替换或清空原有凭据。")
    if data.auth_token is not None:
        token = data.auth_token.get_secret_value()
        if token != token.strip() or any(not 32 <= ord(char) <= 126 for char in token):
            raise AppError(422, "VALIDATION_ERROR", "桥接凭据格式不正确。")
    else:
        token = None if clear or mode == "none" else _token(provider, settings)
    header_name = None
    if mode == "header_key":
        header_name = data.auth_header_name or provider.auth_header_name
        if (
            not header_name
            or not HEADER_NAME.fullmatch(header_name)
            or header_name.lower() in (*TRANSPORT_HEADERS, "if-none-match", "if-modified-since")
        ):
            raise AppError(422, "VALIDATION_ERROR", "请输入有效的认证请求头名称。")

    name = data.name or provider.name
    options = (
        data.config_json.model_dump(exclude_none=True)
        if data.config_json is not None
        else provider.config_json
    )
    redact = SecretRedactor([token] if token else [])
    if any(redact(value) != value for value in (base, name, header_name or "", *options.values())):
        raise AppError(422, "VALIDATION_ERROR", "请将访问凭据放在认证凭据字段。")
    changed_target = (base, mode, header_name, options) != (
        provider.base_url,
        provider.auth_mode,
        provider.auth_header_name,
        provider.config_json,
    ) or (data.is_enabled is not None and data.is_enabled != provider.is_enabled)
    provider.base_url, provider.name = base, name
    provider.auth_mode, provider.auth_header_name = mode, header_name
    provider.config_json = options
    if data.is_enabled is not None:
        provider.is_enabled = data.is_enabled
    if data.is_default is True:
        if not provider.is_enabled:
            raise AppError(422, "VALIDATION_ERROR", "默认桥接服务必须处于启用状态。")
        await db.execute(
            update(WechatBridgeProvider)
            .where(WechatBridgeProvider.id != provider.id, WechatBridgeProvider.is_default)
            .values(is_default=False)
        )
        provider.is_default = True
    elif data.is_default is False or not provider.is_enabled:
        provider.is_default = False
    changed_token = (
        data.auth_token is not None
        or clear
        or (mode == "none" and provider.encrypted_auth_token is not None)
    )
    if changed_token:
        provider.encrypted_auth_token = (
            CredentialCipher.from_settings(settings).encrypt(token.encode(), aad=_aad(provider.id))
            if token
            else None
        )
        provider.credential_updated_at = datetime.now(UTC)
    db.add(provider)
    try:
        if not creating and (changed_target or changed_token):
            # 配置变更后，旧请求的缓存标记和在途采集结果都不再有效。
            await db.execute(
                update(Source)
                .where(*_refs(provider.id))
                .values(etag=None, last_modified=None, updated_at=func.now())
            )
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise AppError(409, "CONFLICT", "桥接服务名称已存在。") from None
    return provider


async def delete_bridge(db: AsyncSession, provider_id: UUID) -> None:
    await db.execute(BRIDGE_LOCK)
    provider = await get_bridge(db, provider_id)
    if await db.scalar(select(select(Source.id).where(*_refs(provider_id)).exists())):
        raise AppError(409, "CONFLICT", "仍有信息源引用此桥接服务，请先更新这些信息源。")
    await db.delete(provider)
    await db.commit()


def _managed_feed(provider: WechatBridgeProvider, settings: Settings, path: str) -> ManagedFeed:
    client = SafeHttpClient.for_bridge(settings)
    url = client.validate_url(f"{provider.base_url}/{path}")
    token = _token(provider, settings)
    headers = {}
    if token:
        if provider.auth_mode == "bearer":
            headers["Authorization"] = f"Bearer {token}"
        elif provider.auth_mode == "header_key":
            headers[provider.auth_header_name] = token
        elif provider.auth_mode == "query_key":
            url = url.copy_set_param(provider.config_json.get("query_param_name", "key"), token)
    return ManagedFeed(
        client, url, headers, (token,) if token else (), provider.provider_type == "wewe_rss"
    )


def bridge_feed(
    provider: WechatBridgeProvider, settings: Settings, config: WechatProviderConfig
) -> ManagedFeed:
    return _managed_feed(provider, settings, managed_path(config, provider.provider_type))


async def test_bridge(provider: WechatBridgeProvider, settings: Settings) -> ProviderTestResult:
    path = "feeds/all.atom?limit=1" if provider.provider_type == "wewe_rss" else ""
    started = perf_counter()
    response = await _managed_feed(provider, settings, path).fetch(httpx.Headers())
    return ProviderTestResult(
        ok=response.is_success, latency_ms=round((perf_counter() - started) * 1000)
    )
