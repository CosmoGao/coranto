from datetime import UTC, datetime
from time import perf_counter
from uuid import UUID

from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.config import Settings
from app.core.crypto import CredentialCipher, CredentialDecryptionError, credential_aad
from app.core.errors import AppError
from app.core.ssrf import SafeHttpClient
from app.models.providers import SearchProvider
from app.models.sources import Source
from app.schemas.sources import (
    ProviderCreate,
    ProviderOptions,
    ProviderPatch,
    ProviderTestResult,
    ProviderView,
    SearchSourceConfig,
)
from app.services.ingest.search import (
    ADAPTERS,
    DEFAULT_ENDPOINTS,
    MockSearchAdapter,
    SearchProviderAdapter,
    provider_unavailable,
)
from app.services.ingest.urls import SecretRedactor

PROVIDER_LOCK = text("SELECT pg_advisory_xact_lock(113013, 3)")


def _aad(provider_id: UUID) -> bytes:
    return credential_aad("search_providers", provider_id, "encrypted_api_key")


def provider_view(provider: SearchProvider) -> ProviderView:
    return ProviderView.model_validate(provider).model_copy(
        update={"credential_configured": bool(provider.encrypted_api_key)}
    )


async def get_provider(db: AsyncSession, provider_id: UUID) -> SearchProvider:
    provider = await db.get(SearchProvider, provider_id)
    if provider is None or provider.provider_type not in ADAPTERS:
        raise AppError(404, "NOT_FOUND", "找不到该搜索服务。")
    return provider


async def enabled_provider(db: AsyncSession, provider_id: UUID | None) -> SearchProvider:
    target = (
        SearchProvider.id == provider_id if provider_id else SearchProvider.is_default.is_(True)
    )
    provider = await db.scalar(
        select(SearchProvider).where(target, SearchProvider.is_enabled.is_(True))
    )
    if provider is None:
        raise provider_unavailable("请先启用搜索服务，或选择已启用的服务。")
    return provider


def _key(provider: SearchProvider, settings: Settings) -> str | None:
    if not provider.encrypted_api_key:
        return None
    cipher = CredentialCipher.from_settings(settings)
    try:
        return cipher.decrypt(provider.encrypted_api_key, aad=_aad(provider.id)).decode()
    except (CredentialDecryptionError, UnicodeError):
        raise provider_unavailable("无法读取搜索服务凭据，请重新配置。") from None


def adapter_for(
    provider: SearchProvider, settings: Settings
) -> tuple[SearchProviderAdapter, str | None]:
    if provider.provider_type == "mock":
        return MockSearchAdapter(), None
    key = _key(provider, settings)
    return (
        ADAPTERS[provider.provider_type](
            SafeHttpClient.for_provider(settings),
            provider.base_url,
            key,
            ProviderOptions.model_validate(provider.config_json),
        ),
        key,
    )


async def save_provider(
    db: AsyncSession,
    settings: Settings,
    data: ProviderCreate | ProviderPatch,
    provider_id: UUID | None = None,
) -> SearchProvider:
    await db.execute(PROVIDER_LOCK)
    create = isinstance(data, ProviderCreate)
    if create:
        provider = SearchProvider(
            id=uuid7(),
            provider_type=data.provider_type,
            is_enabled=True,
            is_default=False,
        )
    else:
        provider = await get_provider(db, provider_id)

    clear = isinstance(data, ProviderPatch) and data.clear_credentials
    if data.api_key and clear:
        raise AppError(422, "VALIDATION_ERROR", "请在替换和清空凭据中选择一项。")
    key = (
        data.api_key.get_secret_value()
        if data.api_key
        else (None if create or clear else _key(provider, settings))
    )
    if key and (key != key.strip() or any(not 32 <= ord(char) <= 126 for char in key)):
        raise AppError(422, "VALIDATION_ERROR", "API Key 格式不正确。")

    base = data.base_url or (
        DEFAULT_ENDPOINTS.get(provider.provider_type) if create else provider.base_url
    )
    if not base:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "请填写搜索服务地址。",
            details={"fields": {"base_url": "请填写地址。"}},
        )
    url = SafeHttpClient.for_provider(settings).validate_url(base)
    name = data.name or provider.name
    options = (
        data.config_json.model_dump(exclude_none=True)
        if data.config_json is not None
        else provider.config_json
    )
    redact = SecretRedactor([key] if key else [])
    if (
        "?" in base
        or "#" in base
        or len(str(url)) > 512
        or any(redact(value) != value for value in (str(url), name, *options.values()))
    ):
        raise AppError(422, "VALIDATION_ERROR", "请将搜索服务凭据填写在 API Key 字段。")

    provider.name = name
    provider.base_url = str(url)
    provider.config_json = options
    if data.is_enabled is not None:
        provider.is_enabled = data.is_enabled
    disable_after_clear = clear and provider.provider_type in {"tavily", "brave"}
    if disable_after_clear:
        provider.is_enabled = False
    if provider.is_enabled and provider.provider_type in {"tavily", "brave"} and not key:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "启用此服务需要填写 API Key。",
            details={"fields": {"api_key": "请填写 API Key。"}},
        )
    if data.is_default is True and not provider.is_enabled and not disable_after_clear:
        raise AppError(422, "VALIDATION_ERROR", "默认搜索服务必须处于启用状态。")
    if data.is_default is True and provider.is_enabled:
        await db.execute(
            update(SearchProvider)
            .where(SearchProvider.id != provider.id, SearchProvider.is_default)
            .values(is_default=False)
        )
        provider.is_default = True
    elif data.is_default is False or not provider.is_enabled:
        provider.is_default = False
    if data.api_key or clear:
        provider.encrypted_api_key = (
            CredentialCipher.from_settings(settings).encrypt(key.encode(), aad=_aad(provider.id))
            if key
            else None
        )
        provider.credential_updated_at = datetime.now(UTC)

    db.add(provider)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise AppError(409, "CONFLICT", "搜索服务名称已存在。") from None
    return provider


async def delete_provider(db: AsyncSession, provider_id: UUID) -> None:
    await db.execute(PROVIDER_LOCK)
    provider = await get_provider(db, provider_id)
    used = await db.scalar(
        select(
            select(Source.id)
            .where(
                Source.deleted_at.is_(None),
                Source.config_json["search_provider_id"].astext == str(provider_id),
            )
            .exists()
        )
    )
    if used:
        raise AppError(409, "CONFLICT", "仍有搜索源引用此服务，请先更新这些信息源。")
    await db.delete(provider)
    await db.commit()


async def test_provider(provider: SearchProvider, settings: Settings) -> ProviderTestResult:
    adapter, _ = adapter_for(provider, settings)
    started = perf_counter()
    await adapter.search(SearchSourceConfig(keywords="Coranto", max_results_per_run=1))
    return ProviderTestResult(ok=True, latency_ms=round((perf_counter() - started) * 1000))
