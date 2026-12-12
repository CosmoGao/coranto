import json
import logging
import re
from collections.abc import AsyncIterator, Callable, Iterable, Iterator
from contextlib import aclosing
from datetime import UTC, datetime, timedelta
from math import hypot, isfinite
from time import perf_counter
from typing import Annotated, Any
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import func, select, text, update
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
    CLIRuntimeConfig,
    LLMProviderCreate,
    LLMProviderPatch,
    LLMProviderView,
    ModelTier,
    TaskType,
    UsageStatus,
)
from app.services.ai import cli_handoff
from app.services.ai.cli_runner_client import CLIRunnerClient
from app.services.ai.quota import Charge, Quota, Tokens
from app.services.ingest.urls import SecretRedactor

logger = logging.getLogger(__name__)
PROVIDER_LOCK = text("SELECT pg_advisory_xact_lock(113013, 4)")
STREAM_TIMEOUT = 120
COMPATIBILITY_STATUSES = {400, 422}
THINKING_BUDGET = {"low": 1024, "medium": 2048, "high": 4096}
BIGMODEL_EFFORT = {"low": "low", "medium": "high", "high": "max"}
BOOLEAN_THINKING_HOSTS = {
    "dashscope.aliyuncs.com",
    "dashscope-intl.aliyuncs.com",
    "api.siliconflow.cn",
    "api.siliconflow.com",
}
TYPED_THINKING_HOSTS = {
    "api.deepseek.com",
    "api.moonshot.ai",
    "api.moonshot.cn",
    "ark.cn-beijing.volces.com",
    "open.bigmodel.cn",
}
TYPED_THINKING_WITH_EFFORT = {"api.deepseek.com", "ark.cn-beijing.volces.com"}
JSON_START = re.compile(r"<think\s*>|\{", re.IGNORECASE)
THINK_END = re.compile(r"</think\s*>", re.IGNORECASE)
JSON_PREFIX_HINT = "模型接口未返回 JSON，请核对 API Base URL 是否为 OpenAI 兼容前缀。"
TokenCount = Annotated[int, Field(ge=0, le=2**31 - 1, strict=True)]


class ProviderUsage(BaseModel):
    prompt_tokens: TokenCount
    completion_tokens: TokenCount
    total_tokens: TokenCount


class EmbeddingUsage(BaseModel):
    prompt_tokens: TokenCount
    total_tokens: TokenCount


def unavailable(message: str = "模型服务暂不可用，请检查配置后重试。") -> AppError:
    return AppError(502, "PROVIDER_UNAVAILABLE", message)


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            part["text"]
            for part in content
            if isinstance(part, dict)
            and part.get("type") in ("text", "output_text")
            and isinstance(part.get("text"), str)
        )
    return ""


def _usage(data: Any) -> Tokens | None:
    if data is None:
        return None
    try:
        usage = ProviderUsage.model_validate(data)
    except ValueError:
        return None
    return Tokens(usage.prompt_tokens, usage.completion_tokens, usage.total_tokens)


def _first_json_object(value: str) -> dict:
    decoder = json.JSONDecoder()
    position = 0
    # 只在对象之外跳过思考块和围栏，保留 JSON 字符串中的原始文本。
    for _ in range(64):
        start = JSON_START.search(value, position)
        if start is None:
            break
        if start[0] != "{":
            end = THINK_END.search(value, start.end())
            if end is None:
                break
            position = end.end()
            continue
        try:
            result, _ = decoder.raw_decode(value, start.start())
            return result
        except json.JSONDecodeError as error:
            position = max(start.end(), error.pos)
    raise ValueError("未找到完整的 JSON 对象")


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
        raise ValueError("无效的向量响应") from None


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


def saved_api_key(provider: LLMProvider, settings: Settings) -> str | None:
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


def read_api_key(value: SecretStr | None) -> str | None:
    key = value.get_secret_value() if value is not None else ""
    if any(not 33 <= ord(char) <= 126 for char in key):
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "API Key 格式不正确。",
            details={"fields": {"api_key": "请输入不含空白或控制字符的 API Key。"}},
        )
    return key or None


def normalize_base_url(http: SafeHttpClient, value: str) -> str:
    if "?" in value or "#" in value or not value.isprintable():
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "API Base URL 不能包含查询参数、片段或控制字符。",
            details={"fields": {"base_url": "请填写 OpenAI 兼容接口前缀。"}},
        )
    url = str(http.validate_url(value)).rstrip("/")
    if len(url) > 512:
        raise AppError(422, "VALIDATION_ERROR", "API Base URL 过长。")
    return url


def provider_view(
    provider: LLMProvider, embedding_provider_name: str | None = None
) -> LLMProviderView:
    return LLMProviderView.model_validate(provider).model_copy(
        update={
            "credential_configured": bool(provider.encrypted_api_key),
            "cli_config": CLIRuntimeConfig.model_validate(provider.cli_config_json or {})
            if provider.cli_engine
            else None,
            "embedding_provider_name": embedding_provider_name,
        }
    )


async def get_provider(db: AsyncSession, provider_id: UUID, *, lock: bool = False) -> LLMProvider:
    if lock:
        await cli_handoff.lock_provider(db, provider_id)
    provider = await db.get(LLMProvider, provider_id, populate_existing=lock)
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


async def resolve_embedding_provider(
    db: AsyncSession, provider: LLMProvider | None
) -> LLMProvider | None:
    if provider is None:
        return None
    if provider.provider_type == "cli_native":
        if not provider.embedding_provider_id or provider.embedding_provider_id == provider.id:
            return None
        provider = await db.get(LLMProvider, provider.embedding_provider_id, populate_existing=True)
        if not provider or not provider.is_enabled or provider.provider_type != "openai_compatible":
            return None
    return provider if provider.embedding_model else None


async def reserve_provider_name(db: AsyncSession, provider_id: UUID, name: str) -> None:
    # 新建和改名共用目标名称锁，防止检查通过后、Runner 清理期间被并发请求占用。
    await db.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"llm-provider-name:{name}", 0)))
    )
    existing = await db.scalar(
        select(LLMProvider.id).where(LLMProvider.name == name, LLMProvider.id != provider_id)
    )
    if existing is not None:
        raise AppError(409, "CONFLICT", "模型服务名称已存在。")


CLI_LABELS = {
    "codex": "OpenAI Codex",
    "agy": "Google Antigravity (agy)",
    "codebuddy": "腾讯 CodeBuddy",
    "grok_build": "xAI Grok Build",
}


async def create_cli_setup(db: AsyncSession, engine: str) -> LLMProvider:
    # 登录会话与凭据目录都按服务 ID 隔离，管理员可以稍后回来完成配置。
    provider_id = uuid7()
    provider = LLMProvider(
        id=provider_id,
        name=f"{CLI_LABELS[engine]} 待配置 · {provider_id.hex[-12:]}",
        provider_type="cli_native",
        cli_engine=engine,
        light_model="",
        reasoning_model="",
        is_enabled=False,
        is_default=False,
    )
    db.add(provider)
    await db.commit()
    return provider


async def validate_embedding_binding(db, provider, data):
    if provider.provider_type == "cli_native":
        if "embedding_provider_id" in data.model_fields_set:
            provider.embedding_provider_id = data.embedding_provider_id
        with db.no_autoflush:
            binding = await resolve_embedding_provider(db, provider)
        if provider.embedding_provider_id and (
            provider.embedding_provider_id == provider.id or not binding
        ):
            raise AppError(422, "VALIDATION_ERROR", "请选择已启用且已配置向量模型的 HTTP 服务。")
    else:
        provider.embedding_provider_id = None


async def save_provider(
    db: AsyncSession,
    settings: Settings,
    data: LLMProviderCreate | LLMProviderPatch,
    provider_id: UUID | None = None,
    *,
    runner: CLIRunnerClient | None = None,
    redis=None,
) -> LLMProvider:
    clear = isinstance(data, LLMProviderPatch) and data.clear_credentials
    key = read_api_key(data.api_key)
    if clear and key is not None:
        raise AppError(422, "VALIDATION_ERROR", "请在替换和清空凭据中选择一项。")
    provider = LLMProvider(
        id=uuid7(),
        provider_type="openai_compatible",
        is_enabled=True,
        is_default=False,
        max_context_tokens=128000,
    )
    runner = runner or CLIRunnerClient(settings)
    staging_id = data.cli_staging_id if isinstance(data, LLMProviderPatch) else None
    previous_key = None
    previous_url = None
    previous_engine = None
    if provider_id is not None:
        provider = await get_provider(db, provider_id, lock=True)
        last = await cli_handoff.receipt(db, provider_id)
        if last:
            if not last.value_json["complete"]:
                await cli_handoff.resolve_locked(
                    db, runner, redis, provider_id, last.value_json["handoff_id"]
                )
            if (
                staging_id
                and last.value_json["staging_id"] == str(staging_id)
                and provider.cli_engine == data.cli_engine
                and provider.provider_type == (data.provider_type or provider.provider_type)
            ):
                digest = last.value_json.get("patch_digest")
                if digest:
                    if digest != cli_handoff.patch_digest(data):
                        raise AppError(
                            409, "CONFLICT", "该临时登录已保存其他配置，请关闭表单并重新编辑。"
                        )
                    await db.commit()
                    return provider
                # 兼容早期回执：按当前服务重新校验并保存字段，无需再次移动凭据。
                staging_id = None
        previous_url = provider.base_url
        previous_engine = provider.cli_engine
        try:
            previous_key = saved_api_key(provider, settings)
        except AppError:
            # 密钥轮换或显式清空可修复无法解密的旧配置。
            if not clear and key is None:
                raise

    completing_setup = provider.provider_type == "cli_native" and (
        not provider.light_model or not provider.reasoning_model
    )
    previous_name = provider.name
    values = data.model_dump(
        exclude_unset=True,
        exclude={
            "api_key",
            "clear_credentials",
            "is_default",
            "embedding_provider_id",
            "cli_staging_id",
        },
    )
    nullable = {
        "cli_engine",
        "embedding_model",
        "light_reasoning_effort",
        "reasoning_reasoning_effort",
    }
    cli_config = values.pop("cli_config", None)
    for name, value in values.items():
        if value is not None or name in nullable:
            setattr(provider, name, value)

    for tier in ("light", "reasoning"):
        mode_field = f"{tier}_thinking_mode"
        effort_field = f"{tier}_reasoning_effort"
        mode = getattr(provider, mode_field) or "default"
        setattr(provider, mode_field, mode)
        setattr(
            provider,
            effort_field,
            (getattr(provider, effort_field) or "medium") if mode == "on" else None,
        )

    if not provider.light_model or not provider.reasoning_model:
        raise AppError(422, "VALIDATION_ERROR", "请填写轻量和推理模型。")
    redact = SecretRedactor(value for value in (key, previous_key) if value)
    http = SafeHttpClient.for_provider(settings)
    if provider.provider_type == "cli_native":
        if any(
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,127}", model)
            for model in (provider.light_model, provider.reasoning_model)
        ):
            raise AppError(422, "VALIDATION_ERROR", "请填写有效的 CLI 模型 ID。")
        if not provider.cli_engine or key or data.base_url or data.embedding_model:
            raise AppError(
                422, "VALIDATION_ERROR", "请选择 CLI 引擎，并使用独立 HTTP 服务绑定向量模型。"
            )
        provider.embedding_model = None
        provider.encrypted_api_key = None
        if previous_engine is None:
            provider.credential_updated_at = None
        provider.cli_config_json = CLIRuntimeConfig.model_validate(
            cli_config if cli_config is not None else provider.cli_config_json or {}
        ).model_dump()
        url = ""
    else:
        if not provider.base_url or data.cli_engine or cli_config or data.embedding_provider_id:
            raise AppError(422, "VALIDATION_ERROR", "请填写 HTTP 服务地址并检查接入类型。")
        provider.cli_engine = None
        provider.cli_config_json = {}
        url = normalize_base_url(http, provider.base_url)
    if (
        url
        and previous_url
        and previous_key
        and key is None
        and not clear
        and url != normalize_base_url(http, previous_url)
    ):
        message = "API Base URL 已更改，请填写新地址的 API Key 或清空已保存的凭据。"
        raise AppError(422, "VALIDATION_ERROR", message, details={"fields": {"api_key": message}})
    visible = (
        url,
        provider.name,
        provider.light_model,
        provider.reasoning_model,
        provider.embedding_model,
    )
    if any(
        value is not None and (not value.isprintable() or redact(value) != value)
        for value in visible
    ):
        raise AppError(422, "VALIDATION_ERROR", "请检查模型配置，并将凭据填写在 API Key 字段。")
    provider.base_url = url
    if data.is_default is True and not provider.is_enabled:
        raise AppError(422, "VALIDATION_ERROR", "默认模型服务必须处于启用状态。")

    await validate_embedding_binding(db, provider, data)
    if provider.name != previous_name:
        with db.no_autoflush:
            await reserve_provider_name(db, provider.id, provider.name)
    if (
        completing_setup
        and provider.provider_type == "cli_native"
        and previous_engine == provider.cli_engine
    ):
        status = await runner.request(
            f"/v1/providers/{provider.id}/status?engine={provider.cli_engine}"
        )
        if status.get("authenticated") is not True:
            raise AppError(401, "CLI_AUTH_REQUIRED", "请先登录当前 CLI 服务。")
    changing = provider_id is not None and provider.cli_engine != previous_engine
    if staging_id:
        if not changing or not provider.cli_engine:
            raise AppError(422, "CLI_PROVIDER_REQUIRED", "临时登录与目标引擎不匹配。")
        binding = await cli_handoff.get_staging(redis, provider_id, staging_id)
        if not binding or binding.cli_engine != provider.cli_engine:
            raise AppError(401, "CLI_AUTH_REQUIRED", "请重新登录目标 CLI 服务。")
    elif changing and provider.cli_engine and runner.url:
        raise AppError(401, "CLI_AUTH_REQUIRED", "请先登录目标 CLI 服务。")

    if not changing or (not previous_engine and not staging_id):
        await persist_provider(db, provider, data, provider_id, key, clear, settings)
        return provider

    handoff_id = uuid7()
    try:
        await runner.adopt_staging(
            provider_id, staging_id, provider.cli_engine, previous_engine, handoff_id=handoff_id
        )
        if provider.cli_engine:
            provider.credential_updated_at = datetime.now(UTC)
        await persist_provider(
            db,
            provider,
            data,
            provider_id,
            key,
            clear,
            settings,
            handoff_id=handoff_id,
            staging_id=staging_id,
        )
    except BaseException as failure:
        # 包括提交应答丢失。在新事务持锁读取回执，数据库不可用时保留卷上日志供 Worker 恢复。
        await db.rollback()
        try:
            committed = await cli_handoff.reconcile(db, runner, redis, provider_id, handoff_id)
        except Exception:
            await db.rollback()
            committed = False
        if committed and isinstance(failure, Exception):
            return await get_provider(db, provider_id)
        raise
    try:
        await cli_handoff.reconcile(db, runner, redis, provider_id, handoff_id)
    except Exception:
        await db.rollback()
        raise AppError(502, "CLI_HANDOFF_PENDING", "模型服务配置已保存，凭据清理待重试。") from None
    return provider


async def persist_provider(
    db, provider, data, provider_id, key, clear, settings, *, handoff_id=None, staging_id=None
):
    # 仅在写入阶段串行处理跨服务的默认项和向量绑定。
    with db.no_autoflush:
        await db.execute(PROVIDER_LOCK)
        if provider_id is not None:
            # 其他服务可能在清理期间被设为默认或被删除（外键 ON DELETE SET NULL）。
            await db.refresh(provider, ["is_default", "embedding_provider_id"])
    await validate_embedding_binding(db, provider, data)
    if data.is_default is True:
        await db.execute(
            update(LLMProvider)
            .where(LLMProvider.id != provider.id, LLMProvider.is_default)
            .values(is_default=False)
            .execution_options(autoflush=False)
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
        if handoff_id:
            await cli_handoff.record_commit(db, provider_id, handoff_id, staging_id, data)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise AppError(409, "CONFLICT", "模型服务名称已存在。") from None


async def delete_provider(
    db: AsyncSession, provider_id: UUID, runner: CLIRunnerClient, *, redis=None
) -> None:
    provider = await get_provider(db, provider_id, lock=True)
    last = await cli_handoff.receipt(db, provider_id)
    if last:
        if not last.value_json["complete"]:
            await cli_handoff.resolve_locked(
                db, runner, redis, provider_id, last.value_json["handoff_id"]
            )
        await db.delete(last)
    if provider.provider_type == "cli_native":
        await runner.logout(provider.id, provider.cli_engine)
    await db.execute(PROVIDER_LOCK)
    await db.delete(provider)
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
    def __init__(
        self,
        provider: LLMProvider,
        settings: Settings,
        quota: Quota,
        embedding_provider: LLMProvider | None = None,
    ) -> None:
        self.provider = provider
        self.settings = settings
        self.embedding_provider = embedding_provider
        self.runner = CLIRunnerClient(settings) if provider.provider_type == "cli_native" else None
        self.quota = quota
        self.http = SafeHttpClient.for_provider(settings)
        self.http.max_redirects = 0
        self.api_key = saved_api_key(provider, settings)
        self.redact = SecretRedactor([self.api_key] if self.api_key else [])
        self.base_url = provider.base_url.rstrip("/")
        self.host = (urlsplit(self.base_url).hostname or "").rstrip(".")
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
        report_attempt: int | None = None,
    ) -> Charge:
        model = {
            "light": self.provider.light_model,
            "reasoning": self.provider.reasoning_model,
            "embedding": self.provider.embedding_model,
        }[tier]
        if model is None:
            raise AppError(503, "EMBEDDING_NOT_CONFIGURED", "尚未配置向量模型。")
        return Charge(
            self.provider.id,
            model,
            task,
            tier,
            user_id,
            article_id,
            report_id,
            source_id,
            report_attempt,
            cli_native=self.runner is not None,
        )

    def concurrency(self, maximum: int) -> int:
        if not self.runner:
            return maximum
        return min(maximum, (self.provider.cli_config_json or {}).get("max_concurrency", 1))

    def _cli_timeout(self):
        return (self.provider.cli_config_json or {}).get("timeout_seconds", 180)

    def _cli_payload(self, charge, messages, schema=None):
        config = CLIRuntimeConfig.model_validate(self.provider.cli_config_json or {})
        mode, depth = self._thinking_config(charge.model_tier)
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        prompt = "\n\n".join(m["content"] for m in messages if m["role"] != "system")
        return dict(
            engine=self.provider.cli_engine,
            model=charge.model_name,
            system=system,
            prompt=prompt,
            output_schema=schema,
            max_concurrency=config.max_concurrency,
            timeout_seconds=config.timeout_seconds,
            effort=depth if mode == "on" else "none" if mode == "off" else None,
        )

    def _headers(self) -> dict[str, str] | None:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else None

    def _thinking_config(self, tier: ModelTier) -> tuple[str | None, str]:
        if tier == "light":
            return (
                self.provider.light_thinking_mode,
                self.provider.light_reasoning_effort or "medium",
            )
        if tier == "reasoning":
            return (
                self.provider.reasoning_thinking_mode,
                self.provider.reasoning_reasoning_effort or "medium",
            )
        return "default", "medium"

    def _thinking_fields(self, charge: Charge) -> dict:
        mode, effort = self._thinking_config(charge.model_tier)
        if mode not in ("on", "off"):
            return {}
        enabled = mode == "on"
        if self.host in BOOLEAN_THINKING_HOSTS:
            fields = {"enable_thinking": enabled}
            if enabled:
                fields["thinking_budget"] = THINKING_BUDGET[effort]
            return fields
        mimo = self.host == "xiaomimimo.com" or self.host.endswith(".xiaomimimo.com")
        if mimo or self.host in TYPED_THINKING_HOSTS:
            fields = {"thinking": {"type": "enabled" if enabled else "disabled"}}
            if enabled and self.host in TYPED_THINKING_WITH_EFFORT:
                fields["reasoning_effort"] = effort
            if (
                enabled
                and self.host == "open.bigmodel.cn"
                and charge.model_name.lower().startswith(("glm-5.2", "glm-5.3", "glm-5.4"))
            ):
                # GLM-5.2 会把 low 映射到 high，GLM-5.3 起直接支持 low/high/max。
                fields["reasoning_effort"] = BIGMODEL_EFFORT[effort]
            return fields
        return {"reasoning_effort": effort if enabled else "none"}

    def _token_budget(self, tier: ModelTier, prompt_tokens: int, max_tokens: int) -> int:
        mode, effort = self._thinking_config(tier)
        if mode != "on":
            return max_tokens
        window = self.provider.max_context_tokens or 128000
        extra = min(THINKING_BUDGET[effort], max(0, window - prompt_tokens - max_tokens))
        return max_tokens + extra

    def _chat_bodies(self, charge: Charge, options: Iterable[dict]) -> Iterator[dict]:
        thinking = self._thinking_fields(charge)
        for option in options:
            body = {"model": charge.model_name, **option}
            if thinking:
                yield {**body, **thinking}
            # 只有上一个请求被 400/422 拒绝时，调用方才会取下一个请求体。
            yield body

    def _format_error(
        self, charge: Charge, status_code: int, stage: str, message: str | None = None
    ) -> AppError:
        logger.warning(
            "模型返回的内容格式不符合要求",
            extra={
                "task_type": charge.task_type,
                "model_name": self.redact(charge.model_name),
                "status_code": status_code,
                "stage": stage,
            },
        )
        return AppError(502, "INVALID_MODEL_OUTPUT", message or "模型返回的内容格式不符合要求。")

    async def _request[T](
        self,
        charge: Charge,
        body: dict,
        max_tokens: int,
        parse: Callable[[str], T],
        *,
        accept_reasoning: bool = False,
    ) -> T | None:
        estimate = _tokens(json_text(body))
        ttl = timedelta(seconds=self._cli_timeout() + 15) if self.runner else None
        reservation = await self.quota.reserve(
            charge, estimate + max_tokens, **({"ttl": ttl} if ttl else {})
        )
        started = perf_counter()
        status: UsageStatus = "error"
        tokens = Tokens()
        try:
            if self.runner:
                schema = body.get("response_format", {}).get("json_schema", {}).get("schema")
                data = await self.runner.request(
                    f"/v1/providers/{self.provider.id}/execute",
                    self._cli_payload(charge, body["messages"], schema),
                )
                content = data.get("content")
                if data.get("structured_output") is not None:
                    structured = data["structured_output"]
                    content = structured if isinstance(structured, str) else json_text(structured)
                if not isinstance(content, str) or not content.strip():
                    raise self._format_error(charge, 200, "completion_text")
                output = _tokens(content)
                tokens = _usage(data.get("usage")) or Tokens(estimate, output, estimate + output)
                try:
                    result = parse(content)
                except (ValueError, RecursionError):
                    raise self._format_error(charge, 200, "structured_output") from None
                status = "ok"
                return result
            response = await self.http.request("POST", self.url, headers=self._headers(), json=body)
            status_code = response.status_code
            try:
                data = response.json()
            except (ValueError, RecursionError):
                if response.is_success:
                    tokens = Tokens(estimate, 0, estimate)
                    raise self._format_error(
                        charge, status_code, "response_json", JSON_PREFIX_HINT
                    ) from None
                data = None
            usage = _usage(data.get("usage")) if isinstance(data, dict) else None
            if usage is not None:
                tokens = usage
            if status_code in COMPATIBILITY_STATUSES:
                return None
            if not response.is_success:
                raise unavailable()
            if usage is None:
                tokens = Tokens(estimate, 0, estimate)
            try:
                message = data["choices"][0]["message"]
                content = _content_text(message.get("content"))
                reasoning = _content_text(message.get("reasoning_content"))
            except (AttributeError, IndexError, KeyError, TypeError):
                raise self._format_error(charge, status_code, "completion_message") from None
            if usage is None:
                output = min(max_tokens, _tokens(content) + _tokens(reasoning))
                tokens = Tokens(estimate, output, estimate + output)
            if not content.strip() and not (accept_reasoning and reasoning.strip()):
                raise self._format_error(charge, status_code, "completion_text")
            try:
                result = parse(content)
            except (ValueError, RecursionError):
                raise self._format_error(charge, status_code, "structured_output") from None
            status = "ok"
            return result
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

        def parse(content: str) -> T:
            output = schema.model_validate(_clean(_first_json_object(content), self.redact))
            return validate(output) if validate else output

        token_fields = ("max_tokens", "max_completion_tokens")
        if charge.model_tier == "reasoning":
            token_fields = token_fields[::-1]
        repaired = False
        for token_field in token_fields:
            for format_option in (response_format, {"type": "json_object"}, None):
                while True:
                    prompts = (
                        list(messages)
                        if format_option is response_format
                        else [schema_prompt, *messages]
                    )
                    if repaired:
                        prompts.append(
                            {
                                "role": "user",
                                "content": "请重新生成完整 JSON 对象，核对所有必需字段和类型。",
                            }
                        )
                    limit = self._token_budget(
                        charge.model_tier, _tokens(json_text(prompts)), max_tokens
                    )
                    option = {"messages": prompts, token_field: limit}
                    if format_option is not None:
                        option["response_format"] = format_option
                    try:
                        for body in self._chat_bodies(charge, (option,)):
                            result = await self._request(charge, body, limit, parse)
                            if result is not None:
                                return result
                    except AppError as error:
                        retryable = error.code == "INVALID_MODEL_OUTPUT" or (
                            retry_unavailable and error.code == "PROVIDER_UNAVAILABLE"
                        )
                        if not retryable or repaired:
                            raise
                        repaired = True
                        continue
                    break
        raise unavailable("模型接口拒绝了结构化请求，请检查模型兼容性。")

    async def probe(self, user_id: UUID) -> None:
        charge = self.charge("health_check", user_id)
        messages = [{"role": "user", "content": "Reply with OK."}]
        limit = self._token_budget(charge.model_tier, _tokens(json_text(messages)), 512)
        options = (
            {"messages": messages, field: limit}
            for field in ("max_tokens", "max_completion_tokens")
        )
        for body in self._chat_bodies(charge, options):
            if await self._request(charge, body, limit, lambda _: True, accept_reasoning=True):
                return
        raise unavailable()

    async def embed(
        self,
        value: str,
        user_id: UUID | None,
        article_id: UUID | None = None,
        *,
        source_id: UUID | None = None,
    ) -> list[float]:
        if self.runner:
            provider = self.embedding_provider
            if provider is None and self.provider.embedding_provider_id:
                async with self.quota.sessions() as db:
                    provider = await resolve_embedding_provider(db, self.provider)
            if provider is None:
                raise AppError(503, "EMBEDDING_NOT_CONFIGURED", "尚未绑定 HTTP 向量服务。")
            return await LLMClient(provider, self.settings, self.quota).embed(
                value, user_id, article_id, source_id=source_id
            )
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
            try:
                vector = _embedding_vector(data)
            except ValueError:
                raise self._format_error(charge, response.status_code, "embedding_vector") from None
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
        limit = self._token_budget(charge.model_tier, prompt_estimate, max_tokens)
        if self.runner:
            payload = self._cli_payload(charge, messages)
            reservation = await self.quota.reserve(
                charge, prompt_estimate + limit, ttl=timedelta(seconds=self._cli_timeout() + 15)
            )
            started = perf_counter()
            status: UsageStatus = "error"
            output_bytes = 0
            usage = None
            try:
                path = f"/v1/providers/{self.provider.id}/stream"
                async with aclosing(self.runner.frames(path, payload, stream=True)) as frames:
                    async for frame in frames:
                        if frame.get("type") == "done" and output_bytes:
                            usage = _usage(frame.get("usage"))
                            status = "ok"
                            return
                        if frame.get("type") != "delta" or not isinstance(frame.get("text"), str):
                            break
                        output_bytes += len(frame["text"].encode())
                        yield frame["text"]
                raise self._format_error(charge, 200, "stream_end")
            finally:
                count = (output_bytes + 1) // 2
                tokens = usage or Tokens(prompt_estimate, count, prompt_estimate + count)
                await self.quota.finish(
                    charge, reservation, status, tokens, round((perf_counter() - started) * 1000)
                )
        options = (
            {"max_completion_tokens": limit, "stream_options": {"include_usage": True}},
            {"max_completion_tokens": limit},
            {"max_tokens": limit},
        )
        payloads = ({"messages": messages, "stream": True, **option} for option in options)
        for body in self._chat_bodies(charge, payloads):
            reservation = await self.quota.reserve(
                charge, prompt_estimate + limit, ttl=timedelta(seconds=STREAM_TIMEOUT + 15)
            )
            started = perf_counter()
            status: UsageStatus = "error"
            usage = None
            accepted = False
            output_bytes = 0
            carry = ""
            stopped = False
            done = False
            has_text = False
            status_code = 0
            try:
                async with self.http.stream(
                    "POST",
                    self.url,
                    headers=self._headers(),
                    json=body,
                    total_seconds=STREAM_TIMEOUT,
                ) as response:
                    status_code = response.status_code
                    if status_code in COMPATIBILITY_STATUSES:
                        continue
                    if not response.is_success:
                        raise unavailable()
                    accepted = True
                    if response.headers.get("Content-Type", "").lower().startswith("text/html"):
                        raise self._format_error(
                            charge, status_code, "stream_content_type", JSON_PREFIX_HINT
                        )
                    async for frame in _sse_data(response, self.http.max_bytes):
                        frame = frame.strip()
                        if not frame:
                            continue
                        if frame == b"[DONE]":
                            done = True
                            break
                        chunk = json.loads(frame)
                        if chunk.get("error"):
                            raise unavailable()
                        usage = _usage(chunk.get("usage")) or usage
                        for item in chunk.get("choices") or ():
                            reason = item.get("finish_reason")
                            if reason:
                                if not isinstance(reason, str) or reason.casefold() != "stop":
                                    raise AppError(
                                        502,
                                        "INCOMPLETE_REPORT",
                                        "模型未完成报告，请调整素材或模型配置后再生成。",
                                    )
                                stopped = True
                            delta = item.get("delta") or {}
                            reasoning = _content_text(delta.get("reasoning_content"))
                            output_bytes += len(reasoning.encode("utf-8", errors="replace"))
                            content = _content_text(delta.get("content"))
                            if content:
                                encoded = content.encode("utf-8", errors="replace")
                                output_bytes += len(encoded)
                                content = encoded.decode()
                                has_text |= bool(content.strip())
                                safe, carry = self.redact.redact_chunk(carry + content)
                                if safe:
                                    yield safe
                    if not has_text or not (stopped or done):
                        raise self._format_error(charge, status_code, "stream_end")
                    if carry:
                        yield self.redact(carry)
                    status = "ok"
                return
            except (ValueError, RecursionError, AttributeError, TypeError):
                raise self._format_error(charge, status_code, "stream_frame") from None
            finally:
                tokens = usage or Tokens()
                if usage is None and accepted:
                    # 中断或兼容服务缺少 usage 时保守估算已经观察到的消耗。
                    output = min(limit, (output_bytes + 1) // 2)
                    tokens = Tokens(prompt_estimate, output, prompt_estimate + output)
                await self.quota.finish(
                    charge, reservation, status, tokens, round((perf_counter() - started) * 1000)
                )
        raise unavailable()
