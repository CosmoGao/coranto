import json
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from math import hypot, isfinite
from time import perf_counter
from typing import Annotated, Any
from uuid import UUID

import httpx
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.config import Settings
from app.core.crypto import CredentialCipher, CredentialDecryptionError, credential_aad
from app.core.errors import AppError
from app.core.ssrf import SafeHttpClient
from app.models.providers import LLMProvider
from app.models.sources import EMBEDDING_DIMENSIONS
from app.schemas.ai import (
    LLMProviderCreate,
    LLMProviderPatch,
    LLMProviderView,
    ModelTier,
    TaskType,
    UsageStatus,
)
from app.services.ai.quota import Charge, Quota, Tokens
from app.services.ingest.urls import SecretRedactor

PROVIDER_LOCK = text("SELECT pg_advisory_xact_lock(113013, 4)")
STREAM_TIMEOUT = 120
TokenCount = Annotated[int, Field(ge=0, le=2**31 - 1, strict=True)]
CompletionText = Annotated[str, StringConstraints(min_length=1)]


class ProviderUsage(BaseModel):
    prompt_tokens: TokenCount
    completion_tokens: TokenCount
    total_tokens: TokenCount


class EmbeddingUsage(BaseModel):
    prompt_tokens: TokenCount
    total_tokens: TokenCount


class CompletionMessage(BaseModel):
    content: CompletionText


class Choice(BaseModel):
    message: CompletionMessage


class Completion(BaseModel):
    choices: Annotated[list[Choice], Field(min_length=1)]


def unavailable(message: str = "模型服务暂不可用，请检查配置后重试。") -> AppError:
    return AppError(502, "PROVIDER_UNAVAILABLE", message)


def _format_error() -> AppError:
    return AppError(502, "INVALID_MODEL_OUTPUT", "模型返回的内容格式不符合要求。")


def _embedding_vector(data: Any) -> list[float]:
    try:
        values = data["data"][0]["embedding"]
        if not isinstance(values, list):
            raise ValueError
        if len(values) != EMBEDDING_DIMENSIONS:
            raise AppError(502, "EMBEDDING_DIMENSION_MISMATCH", "向量模型须返回 1536 维向量。")
        if not all(type(value) in (int, float) and isfinite(value) for value in values):
            raise ValueError
        scale = max(map(abs, values))
        scaled = [value / scale for value in values]
        length = hypot(*scaled)
        return [value / length for value in scaled]
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, ArithmeticError):
        raise _format_error() from None


def _dimensions_rejected(data: Any) -> bool:
    error = data.get("error") if isinstance(data, dict) else None
    if isinstance(error, dict):
        parameter, message = error.get("param"), error.get("message")
        return parameter == "dimensions" or (
            not parameter and (not message or "dimensions" in str(message).lower())
        )
    return not error or "dimensions" in str(error).lower()


def _aad(provider_id: UUID) -> bytes:
    return credential_aad("llm_providers", provider_id, "encrypted_api_key")


def _key(provider: LLMProvider, settings: Settings) -> str | None:
    if not provider.encrypted_api_key:
        return None
    try:
        return (
            CredentialCipher.from_settings(settings)
            .decrypt(provider.encrypted_api_key, aad=_aad(provider.id))
            .decode()
        )
    except (CredentialDecryptionError, UnicodeError):
        raise unavailable("无法读取模型服务凭据，请重新配置。") from None


def provider_view(provider: LLMProvider) -> LLMProviderView:
    return LLMProviderView.model_validate(provider).model_copy(
        update={"credential_configured": bool(provider.encrypted_api_key)}
    )


async def get_provider(db: AsyncSession, provider_id: UUID) -> LLMProvider:
    provider = await db.get(LLMProvider, provider_id)
    if provider is None:
        raise AppError(404, "NOT_FOUND", "找不到该模型服务。")
    return provider


def default_provider_query():
    return select(LLMProvider).where(LLMProvider.is_default, LLMProvider.is_enabled)


async def default_provider(db: AsyncSession) -> LLMProvider:
    provider = await db.scalar(default_provider_query())
    if provider is None:
        raise AppError(503, "PROVIDER_UNAVAILABLE", "请管理员先配置并启用默认模型服务。")
    return provider


async def save_provider(
    db: AsyncSession,
    settings: Settings,
    data: LLMProviderCreate | LLMProviderPatch,
    provider_id: UUID | None = None,
) -> LLMProvider:
    await db.execute(PROVIDER_LOCK)
    clear = isinstance(data, LLMProviderPatch) and data.clear_credentials
    if clear and data.api_key is not None:
        raise AppError(422, "VALIDATION_ERROR", "请在替换和清空凭据中选择一项。")
    provider = LLMProvider(id=uuid7(), is_enabled=True, is_default=False, max_context_tokens=128000)
    previous_key = None
    if provider_id is not None:
        provider = await get_provider(db, provider_id)
        try:
            previous_key = _key(provider, settings)
        except AppError:
            # 密钥轮换或显式清空可修复无法解密的旧配置。
            if not clear and data.api_key is None:
                raise

    values = data.model_dump(
        exclude_unset=True, exclude={"api_key", "clear_credentials", "is_default"}
    )
    for name, value in values.items():
        if value is not None or name == "embedding_model":
            setattr(provider, name, value)

    key = data.api_key.get_secret_value() if data.api_key else None
    if key and (key.strip() != key or any(not 33 <= ord(char) <= 126 for char in key)):
        raise AppError(422, "VALIDATION_ERROR", "API Key 格式不正确。")
    redact = SecretRedactor(value for value in (key, previous_key) if value)
    url = SafeHttpClient.for_provider(settings).validate_url(provider.base_url)
    visible = (
        str(url),
        provider.name,
        provider.light_model,
        provider.reasoning_model,
        provider.embedding_model,
    )
    if (
        "?" in provider.base_url
        or "#" in provider.base_url
        or len(str(url)) > 512
        or any(
            value is not None and (not value.isprintable() or redact(value) != value)
            for value in visible
        )
    ):
        raise AppError(422, "VALIDATION_ERROR", "请检查模型配置，并将凭据填写在 API Key 字段。")
    provider.base_url = str(url).rstrip("/")
    if data.is_default is True:
        if not provider.is_enabled:
            raise AppError(422, "VALIDATION_ERROR", "默认模型服务必须处于启用状态。")
        await db.execute(
            update(LLMProvider)
            .where(LLMProvider.id != provider.id, LLMProvider.is_default)
            .values(is_default=False)
        )
        provider.is_default = True
    elif data.is_default is False or not provider.is_enabled:
        provider.is_default = False
    if clear or key is not None:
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
        raise AppError(409, "CONFLICT", "模型服务名称已存在。") from None
    return provider


async def delete_provider(db: AsyncSession, provider_id: UUID) -> None:
    await db.execute(PROVIDER_LOCK)
    await db.delete(await get_provider(db, provider_id))
    await db.commit()


def json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _tokens(text_value: str) -> int:
    return (len(text_value.encode("utf-8", errors="replace")) + 1) // 2


def _clean(value: Any, redact: SecretRedactor) -> Any:
    if isinstance(value, str):
        return redact(value.encode("utf-8", errors="replace").decode())
    if isinstance(value, list):
        return [_clean(item, redact) for item in value]
    if isinstance(value, dict):
        return {key: _clean(item, redact) for key, item in value.items()}
    return value


async def _sse_data(response: httpx.Response, max_bytes: int) -> AsyncIterator[bytes]:
    buffer = bytearray()
    data = []
    received = 0
    async for chunk in response.aiter_raw():
        received += len(chunk)
        if received > max_bytes:
            raise AppError(502, "RESPONSE_TOO_LARGE", "模型流式响应超出体积上限。")
        lines = chunk.split(b"\n")
        buffer.extend(lines[0])
        for following in lines[1:]:
            line = bytes(buffer).removesuffix(b"\r")
            if line.startswith(b"data:"):
                data.append(line[5:].removeprefix(b" "))
            elif not line and data:
                yield b"\n".join(data)
                data.clear()
            buffer = bytearray(following)


class LLMClient:
    def __init__(self, provider: LLMProvider, settings: Settings, quota: Quota) -> None:
        self.provider = provider
        self.quota = quota
        self.http = SafeHttpClient.for_provider(settings)
        self.http.max_redirects = 0
        self.api_key = _key(provider, settings)
        self.redact = SecretRedactor([self.api_key] if self.api_key else [])
        self.base_url = provider.base_url.rstrip("/")
        self.url = self.base_url + "/chat/completions"

    def charge(
        self,
        task: TaskType,
        user_id: UUID | None,
        article_id: UUID | None = None,
        *,
        tier: ModelTier = "light",
        report_id: UUID | None = None,
        source_id: UUID | None = None,
    ) -> Charge:
        model = {
            "light": self.provider.light_model,
            "reasoning": self.provider.reasoning_model,
            "embedding": self.provider.embedding_model,
        }[tier]
        if model is None:
            raise AppError(503, "EMBEDDING_NOT_CONFIGURED", "尚未配置向量模型。")
        return Charge(
            self.provider.id, model, task, tier, user_id, article_id, report_id, source_id
        )

    def _headers(self) -> dict[str, str] | None:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else None

    async def _request[T](
        self,
        charge: Charge,
        messages: list[dict[str, str]],
        max_tokens: int,
        parse: Callable[[str], T],
        response_format: dict | None = None,
    ) -> tuple[int, T | None]:
        body: dict = {"model": charge.model_name, "messages": messages}
        body["max_tokens" if charge.model_tier == "light" else "max_completion_tokens"] = max_tokens
        if response_format is not None:
            body["response_format"] = response_format
        estimate = _tokens(json_text(body))
        reservation = await self.quota.reserve(charge, estimate + max_tokens)
        started = perf_counter()
        status: UsageStatus = "error"
        tokens = Tokens()
        try:
            response = await self.http.request("POST", self.url, headers=self._headers(), json=body)
            try:
                data = response.json()
            except (ValueError, RecursionError):
                data = None
            usage = None
            if isinstance(data, dict) and data.get("usage") is not None:
                try:
                    usage = ProviderUsage.model_validate(data["usage"])
                    tokens = Tokens(
                        usage.prompt_tokens, usage.completion_tokens, usage.total_tokens
                    )
                except ValueError:
                    pass
            if response.status_code == 400:
                return 400, None
            if not response.is_success:
                raise unavailable()
            completion = Completion.model_validate(data).choices[0].message.content
            if usage is None:
                output = _tokens(completion)
                tokens = Tokens(estimate, output, estimate + output)
            result = parse(completion)
            status = "ok"
            return response.status_code, result
        except (ValueError, RecursionError):
            raise _format_error() from None
        finally:
            await self.quota.finish(
                charge, reservation, status, tokens, round((perf_counter() - started) * 1000)
            )

    async def structured[T: BaseModel](
        self,
        charge: Charge,
        messages: list[dict[str, str]],
        schema: type[T],
        *,
        max_tokens: int,
        validate: Callable[[T], T] | None = None,
        retry_unavailable: bool = False,
    ) -> T:
        contract = schema.model_json_schema()
        response_format = {
            "type": "json_schema",
            "json_schema": {"name": schema.__name__, "strict": True, "schema": contract},
        }
        schema_prompt = {
            "role": "system",
            "content": f"仅返回满足此 JSON Schema 的对象：{json_text(contract)}",
        }
        json_mode = False

        def parse(content: str) -> T:
            output = schema.model_validate(_clean(json.loads(content), self.redact))
            return validate(output) if validate else output

        for repair in (False, True):
            prompts = messages
            if repair:
                prompts = [
                    *messages,
                    {
                        "role": "user",
                        "content": "请重新生成完整 JSON 对象，核对所有必需字段和类型。",
                    },
                ]
            try:
                if not json_mode:
                    status, output = await self._request(
                        charge, prompts, max_tokens, parse, response_format
                    )
                    if status != 400:
                        return output
                    json_mode = True
                status, output = await self._request(
                    charge, [schema_prompt, *prompts], max_tokens, parse, {"type": "json_object"}
                )
                if status == 400:
                    raise unavailable("模型接口拒绝了结构化请求，请检查模型兼容性。")
                return output
            except AppError as error:
                retryable = error.code == "INVALID_MODEL_OUTPUT" or (
                    retry_unavailable and error.code == "PROVIDER_UNAVAILABLE"
                )
                if not retryable or repair:
                    raise
        raise _format_error()

    async def probe(self, user_id: UUID) -> None:
        status, _ = await self._request(
            self.charge("health_check", user_id),
            [{"role": "user", "content": "Reply with OK."}],
            8,
            lambda _: True,
        )
        if status == 400:
            raise unavailable()

    async def embed(
        self,
        value: str,
        user_id: UUID | None,
        article_id: UUID | None = None,
        *,
        source_id: UUID | None = None,
    ) -> list[float]:
        charge = self.charge("embed", user_id, article_id, tier="embedding", source_id=source_id)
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
            response = await self.http.request(
                "POST", self.base_url + "/embeddings", headers=self._headers(), json=body
            )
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
            if response.status_code in {404, 405, 501}:
                raise AppError(502, "EMBEDDING_UNSUPPORTED", "模型服务未提供兼容的向量接口。")
            if response.status_code == 429:
                raise AppError(429, "EMBEDDING_RATE_LIMITED", "向量模型服务限流。")
            if not response.is_success:
                raise unavailable("向量模型服务暂不可用，请检查配置。")
            vector = _embedding_vector(data)
            status = "ok"
            return vector
        finally:
            await self.quota.finish(
                charge, reservation, status, tokens, round((perf_counter() - started) * 1000)
            )

    async def stream_text(
        self,
        charge: Charge,
        messages: list[dict[str, str]],
        *,
        prompt_estimate: int,
        max_tokens: int,
    ) -> AsyncIterator[str]:
        # 兼容暂不支持 stream_options 或仅接受传统 max_tokens 的服务。
        options = (
            {"max_completion_tokens": max_tokens, "stream_options": {"include_usage": True}},
            {"max_completion_tokens": max_tokens},
            {"max_tokens": max_tokens},
        )
        for index, option in enumerate(options):
            body = {"model": charge.model_name, "messages": messages, "stream": True, **option}
            reservation = await self.quota.reserve(
                charge, prompt_estimate + max_tokens, ttl=timedelta(seconds=STREAM_TIMEOUT + 15)
            )
            started = perf_counter()
            status: UsageStatus = "error"
            usage = None
            accepted = False
            output_bytes = 0
            carry = ""
            stopped = False
            try:
                async with self.http.stream(
                    "POST",
                    self.url,
                    headers=self._headers(),
                    json=body,
                    total_seconds=STREAM_TIMEOUT,
                ) as response:
                    if index < len(options) - 1 and response.status_code in {400, 422}:
                        continue
                    if not response.is_success:
                        raise unavailable()
                    accepted = True
                    async for frame in _sse_data(response, self.http.max_bytes):
                        if frame == b"[DONE]":
                            break
                        chunk = json.loads(frame)
                        if chunk.get("error"):
                            raise unavailable()
                        if chunk.get("usage"):
                            usage = ProviderUsage.model_validate(chunk["usage"])
                        for item in chunk.get("choices") or ():
                            reason = item.get("finish_reason")
                            if reason and reason != "stop":
                                raise AppError(
                                    502,
                                    "INCOMPLETE_REPORT",
                                    "模型未完成报告，请调整素材或模型配置后再生成。",
                                )
                            stopped |= reason == "stop"
                            delta = item.get("delta") or {}
                            output_bytes += len((delta.get("reasoning_content") or "").encode())
                            content = delta.get("content")
                            if content:
                                output_bytes += len(content.encode())
                                safe, carry = self.redact.redact_chunk(carry + content)
                                if safe:
                                    yield safe
                    if not stopped or not output_bytes:
                        raise _format_error()
                    if carry:
                        yield self.redact(carry)
                    status = "ok"
                return
            except (ValueError, RecursionError, AttributeError, TypeError):
                raise _format_error() from None
            finally:
                tokens = Tokens()
                if usage:
                    tokens = Tokens(
                        usage.prompt_tokens, usage.completion_tokens, usage.total_tokens
                    )
                elif accepted:
                    # 中断或兼容服务缺少 usage 时保守估算已经观察到的消耗。
                    output = min(max_tokens, (output_bytes + 1) // 2)
                    tokens = Tokens(prompt_estimate, output, prompt_estimate + output)
                await self.quota.finish(
                    charge, reservation, status, tokens, round((perf_counter() - started) * 1000)
                )
