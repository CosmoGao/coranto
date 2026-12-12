from datetime import UTC, datetime
from math import hypot, isfinite
from time import perf_counter
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.config import Settings
from app.core.crypto import CredentialCipher, CredentialDecryptionError, credential_aad
from app.core.errors import AppError
from app.core.ssrf import SafeHttpClient
from app.models.providers import EmbeddingProvider
from app.models.sources import EMBEDDING_DIMENSIONS
from app.schemas.ai import (
    EmbeddingProviderCreate,
    EmbeddingProviderPatch,
    EmbeddingProviderView,
    UsageStatus,
)
from app.services.ai.provider import (
    TokenCount,
    _tokens,
    normalize_base_url,
    read_api_key,
    unavailable,
)
from app.services.ai.quota import Charge, Quota, Tokens
from app.services.ingest.urls import SecretRedactor

EMBEDDING_PROVIDER_LOCK = text("SELECT pg_advisory_xact_lock(113013, 6)")


def _aad(provider_id: UUID) -> bytes:
    return credential_aad("embedding_providers", provider_id, "encrypted_api_key")


def saved_embedding_api_key(provider: EmbeddingProvider, settings: Settings) -> str | None:
    if not provider.encrypted_api_key:
        return None
    try:
        return (
            CredentialCipher.from_settings(settings)
            .decrypt(provider.encrypted_api_key, aad=_aad(provider.id))
            .decode()
        )
    except (CredentialDecryptionError, UnicodeError):
        raise unavailable("无法读取向量服务凭据，请重新配置。") from None


def embedding_provider_view(provider: EmbeddingProvider) -> EmbeddingProviderView:
    return EmbeddingProviderView.model_validate(provider).model_copy(
        update={"credential_configured": bool(provider.encrypted_api_key)}
    )


async def get_embedding_provider(db: AsyncSession, provider_id: UUID) -> EmbeddingProvider:
    provider = await db.get(EmbeddingProvider, provider_id, populate_existing=True)
    if provider is None:
        raise AppError(404, "NOT_FOUND", "找不到该向量服务。")
    return provider


def default_embedding_provider_query():
    return select(EmbeddingProvider).where(
        EmbeddingProvider.is_default, EmbeddingProvider.is_enabled
    )


async def default_embedding_provider(db: AsyncSession) -> EmbeddingProvider | None:
    return await db.scalar(default_embedding_provider_query())


async def save_embedding_provider(
    db: AsyncSession,
    settings: Settings,
    data: EmbeddingProviderCreate | EmbeddingProviderPatch,
    provider_id: UUID | None = None,
) -> EmbeddingProvider:
    clear = isinstance(data, EmbeddingProviderPatch) and data.clear_credentials
    key = read_api_key(data.api_key)
    if clear and key:
        raise AppError(422, "VALIDATION_ERROR", "请在替换和清空凭据中选择一项。")

    await db.execute(EMBEDDING_PROVIDER_LOCK)
    provider = (
        await get_embedding_provider(db, provider_id)
        if provider_id
        else EmbeddingProvider(id=uuid7(), is_enabled=True, is_default=False)
    )
    previous_key = None
    try:
        previous_key = saved_embedding_api_key(provider, settings)
    except AppError:
        if not clear and not key:
            raise

    http = SafeHttpClient.for_provider(settings)
    raw_url = data.base_url or provider.base_url
    url = normalize_base_url(http, raw_url)
    if (
        previous_key
        and not key
        and not clear
        and url != normalize_base_url(http, provider.base_url)
    ):
        message = "API Base URL 已更改，请填写新地址的 API Key 或清空已保存的凭据。"
        raise AppError(422, "VALIDATION_ERROR", message, details={"fields": {"api_key": message}})
    provider.name = data.name or provider.name
    provider.embedding_model = data.embedding_model or provider.embedding_model
    redact = SecretRedactor(value for value in (key, previous_key) if value)
    if any(
        not value.isprintable() or redact(value) != value
        for value in (raw_url, url, provider.name, provider.embedding_model)
    ):
        raise AppError(422, "VALIDATION_ERROR", "请检查向量配置，并将凭据填写在 API Key 字段。")
    provider.base_url = url
    if clear or key:
        provider.encrypted_api_key = (
            CredentialCipher.from_settings(settings).encrypt(key.encode(), aad=_aad(provider.id))
            if key
            else None
        )
        provider.credential_updated_at = datetime.now(UTC)

    if data.is_enabled is not None:
        provider.is_enabled = data.is_enabled
    if data.is_default is True:
        if not provider.is_enabled:
            raise AppError(422, "VALIDATION_ERROR", "默认向量服务必须处于启用状态。")
        await db.execute(
            update(EmbeddingProvider)
            .where(EmbeddingProvider.id != provider.id, EmbeddingProvider.is_default)
            .values(is_default=False)
            .execution_options(autoflush=False)
        )
        provider.is_default = True
    elif data.is_default is False or not provider.is_enabled:
        provider.is_default = False
    db.add(provider)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise AppError(409, "CONFLICT", "向量服务名称已存在。") from None
    return provider


async def delete_embedding_provider(db: AsyncSession, provider_id: UUID) -> None:
    await db.execute(EMBEDDING_PROVIDER_LOCK)
    await db.delete(await get_embedding_provider(db, provider_id))
    await db.commit()


class EmbeddingUsage(BaseModel):
    prompt_tokens: TokenCount
    total_tokens: TokenCount


def _embedding_vector(data: Any) -> list[float]:
    try:
        values = data["data"][0]["embedding"]
        if not isinstance(values, list):
            raise ValueError
        if len(values) != EMBEDDING_DIMENSIONS:
            raise AppError(
                502,
                "EMBEDDING_DIMENSION_MISMATCH",
                "向量模型须返回 1536 维向量。",
                details={"actual_dimensions": len(values)},
            )
        if not all(type(value) in (int, float) and isfinite(value) for value in values):
            raise ValueError
        scale = max(map(abs, values))
        scaled = [value / scale for value in values]
        length = hypot(*scaled)
        return [value / length for value in scaled]
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, ArithmeticError):
        raise ValueError("无效的向量响应") from None


def _dimensions_rejected(data: Any) -> bool:
    error = data.get("error") if isinstance(data, dict) else None
    if isinstance(error, dict):
        parameter, message = error.get("param"), error.get("message")
        return parameter == "dimensions" or (
            not parameter and (not message or "dimensions" in str(message).lower())
        )
    return not error or "dimensions" in str(error).lower()


class EmbeddingClient:
    def __init__(self, provider: EmbeddingProvider, settings: Settings, quota: Quota) -> None:
        self.provider = provider
        self.quota = quota
        self.http = SafeHttpClient.for_provider(settings)
        self.http.max_redirects = 0
        key = saved_embedding_api_key(provider, settings)
        self.headers = {"Authorization": f"Bearer {key}"} if key else None
        self.url = provider.base_url.rstrip("/") + "/embeddings"

    async def embed(
        self,
        value: str,
        user_id: UUID | None,
        article_id: UUID | None = None,
        *,
        source_id: UUID | None = None,
    ) -> list[float]:
        charge = Charge(
            provider_id=None,
            embedding_provider_id=self.provider.id,
            model_name=self.provider.embedding_model,
            task_type="embed",
            model_tier="embedding",
            user_id=user_id,
            article_id=article_id,
            source_id=source_id,
        )
        body = {"model": charge.model_name, "input": value}
        vector = await self._embed_request(charge, {**body, "dimensions": EMBEDDING_DIMENSIONS})
        if vector is None:
            vector = await self._embed_request(charge, body)
        assert vector is not None
        return vector

    async def _embed_request(self, charge: Charge, body: dict) -> list[float] | None:
        estimate = _tokens(body["input"])
        reservation = await self.quota.reserve(charge, estimate)
        started = perf_counter()
        status: UsageStatus = "error"
        tokens = Tokens()
        try:
            response = await self.http.request("POST", self.url, headers=self.headers, json=body)
            try:
                data = response.json()
            except (ValueError, RecursionError):
                data = None
            usage = data.get("usage") if isinstance(data, dict) else None
            if response.is_success:
                # 兼容未提供 usage 的服务，按输入估算用量。
                tokens = Tokens(estimate, 0, estimate)
            if usage is not None:
                try:
                    parsed = EmbeddingUsage.model_validate(usage)
                    tokens = Tokens(parsed.prompt_tokens, 0, parsed.total_tokens)
                except ValueError:
                    pass
            if response.status_code == 400 and "dimensions" in body and _dimensions_rejected(data):
                return None
            if response.status_code in {401, 403}:
                raise AppError(
                    502, "EMBEDDING_AUTH_FAILED", "向量服务鉴权失败，请检查 API Key 和权限。"
                )
            if response.status_code in {404, 405, 501}:
                raise AppError(502, "EMBEDDING_UNSUPPORTED", "模型服务未提供兼容的向量接口。")
            if response.status_code == 429:
                raise AppError(429, "EMBEDDING_RATE_LIMITED", "向量模型服务限流。")
            if not response.is_success:
                raise unavailable("向量模型服务暂不可用，请检查配置。")
            try:
                vector = _embedding_vector(data)
            except ValueError:
                raise AppError(
                    502, "INVALID_MODEL_OUTPUT", "向量响应无效，请检查模型配置。"
                ) from None
            status = "ok"
            return vector
        finally:
            await self.quota.finish(
                charge, reservation, status, tokens, round((perf_counter() - started) * 1000)
            )
