import re

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.core.ssrf import SafeHttpClient
from app.schemas.ai import EmbeddingModelListRequest, LLMModelListRequest, LLMProviderPreset
from app.services.ai.embedding_provider import get_embedding_provider, saved_embedding_api_key
from app.services.ai.provider import get_provider, normalize_base_url, read_api_key, saved_api_key
from app.services.ingest.urls import SecretRedactor

PRESETS = tuple(
    LLMProviderPreset(id=slug, name=name, base_url=url)
    for slug, name, url in (
        ("deepseek", "DeepSeek（深度求索）", "https://api.deepseek.com/v1"),
        (
            "dashscope",
            "阿里云百炼（通义千问）",
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
        ),
        ("ark", "火山方舟（豆包）", "https://ark.cn-beijing.volces.com/api/v3"),
        ("bigmodel", "智谱 BigModel（GLM）", "https://open.bigmodel.cn/api/paas/v4"),
        ("moonshot", "月之暗面（Kimi）", "https://api.moonshot.cn/v1"),
        ("siliconflow", "硅基流动（SiliconFlow）", "https://api.siliconflow.cn/v1"),
        ("hunyuan", "腾讯混元", "https://api.hunyuan.cloud.tencent.com/v1"),
        ("minimax", "MiniMax", "https://api.minimax.chat/v1"),
        ("mimo", "小米 MiMo（按量计费）", "https://api.xiaomimimo.com/v1"),
        (
            "mimo-token-plan-cn",
            "小米 MiMo（Token Plan · 国内）",
            "https://token-plan-cn.xiaomimimo.com/v1",
        ),
        ("openai", "OpenAI", "https://api.openai.com/v1"),
        (
            "gemini",
            "Google Gemini（OpenAI 兼容）",
            "https://generativelanguage.googleapis.com/v1beta/openai",
        ),
        ("anthropic", "Anthropic（OpenAI 兼容）", "https://api.anthropic.com/v1"),
        ("openrouter", "OpenRouter", "https://openrouter.ai/api/v1"),
        ("xai", "xAI（Grok）", "https://api.x.ai/v1"),
        ("groq", "Groq", "https://api.groq.com/openai/v1"),
        ("custom", "自定义（OpenAI 兼容）", ""),
    )
)
EMBEDDING_PRESETS = tuple(
    preset
    for preset in PRESETS
    if preset.id
    in {"openrouter", "openai", "dashscope", "siliconflow", "gemini", "ark", "bigmodel", "custom"}
)
EMBEDDING_ID = re.compile(r"embed|bge|e5-|gte-|m3e|voyage", re.IGNORECASE)
MAX_MODELS = 500
MAX_CATALOG_BYTES = 512 * 1024


def _catalog_error() -> AppError:
    return AppError(
        502,
        "INVALID_MODEL_LIST",
        "模型列表格式不受支持，请核对 API Base URL 或手工输入模型 ID。",
    )


def _embedding_candidate(item, name: str) -> bool:
    if EMBEDDING_ID.search(name):
        return True
    if not isinstance(item, dict):
        return False
    architecture = item.get("architecture")
    outputs = architecture.get("output_modalities") if isinstance(architecture, dict) else None
    return (
        item.get("type") == "embedding"
        or item.get("object") == "embedding"
        or (isinstance(outputs, list) and "embeddings" in outputs)
    )


def _model_ids(
    response: httpx.Response, redact: SecretRedactor, *, prioritize_embeddings: bool = False
) -> list[str]:
    try:
        payload = response.json()
    except (ValueError, RecursionError):
        raise _catalog_error() from None
    if isinstance(payload, dict):
        data = payload.get("data")
        payload = data if isinstance(data, list) else payload.get("models")
    if not isinstance(payload, list):
        raise _catalog_error()
    models = set()
    candidates = set()
    for item in payload:
        name = item.get("id") if isinstance(item, dict) else item
        if isinstance(name, str) and name.isprintable():
            name = name.strip()
            if 0 < len(name) <= 128 and redact(name) == name:
                models.add(name)
                if prioritize_embeddings and _embedding_candidate(item, name):
                    candidates.add(name)
    return sorted(models, key=lambda name: (name not in candidates, name.casefold(), name))[
        :MAX_MODELS
    ]


async def discover_models(
    db: AsyncSession, settings: Settings, request: LLMModelListRequest
) -> list[str]:
    return await _discover(db, settings, request)


async def discover_embedding_models(
    db: AsyncSession, settings: Settings, request: EmbeddingModelListRequest
) -> list[str]:
    return await _discover(db, settings, request)


async def _discover(
    db: AsyncSession, settings: Settings, request: LLMModelListRequest | EmbeddingModelListRequest
) -> list[str]:
    embedding = isinstance(request, EmbeddingModelListRequest)
    http = SafeHttpClient.for_provider(settings)
    http.max_redirects = 0
    http.max_bytes = MAX_CATALOG_BYTES
    http.total_timeout = 15
    url = normalize_base_url(http, request.base_url)
    key = read_api_key(request.api_key)
    if key is None and request.provider_id is not None:
        lookup = get_embedding_provider if embedding else get_provider
        provider = await lookup(db, request.provider_id)
        if provider.encrypted_api_key:
            if url != normalize_base_url(http, provider.base_url):
                raise AppError(
                    422, "MODEL_LIST_KEY_REQUIRED", "API Base URL 已更改，请填写新地址的 API Key。"
                )
            key = (saved_embedding_api_key if embedding else saved_api_key)(provider, settings)

    redact = SecretRedactor([key] if key else [])
    if redact(request.base_url) != request.base_url or redact(url) != url:
        raise AppError(422, "VALIDATION_ERROR", "请将凭据填写在 API Key 字段。")
    # 释放鉴权和凭据查询占用的连接，再请求上游目录。
    await db.commit()
    headers = {"Authorization": f"Bearer {key}"} if key else None
    empty_catalog = False
    if embedding:
        response = await http.get(url + "/embeddings/models", headers=headers)
        if response.is_success:
            try:
                models = _model_ids(response, redact)
            except AppError:
                # 部分兼容网关会在未知路径返回 HTML 或非目录 JSON。
                pass
            else:
                if models:
                    return models
                empty_catalog = True
        elif response.status_code not in {400, 403, 404, 405, 501}:
            _check_status(response)
    response = await http.get(url + "/models", headers=headers)
    if empty_catalog and response.status_code in {404, 405, 501}:
        return []
    _check_status(response)
    return _model_ids(response, redact, prioritize_embeddings=embedding)


def _check_status(response: httpx.Response) -> None:
    status = response.status_code
    # 错误使用本地文案，避免回显网关响应中的凭据或敏感详情。
    if status in {401, 403}:
        raise AppError(502, "MODEL_LIST_AUTH_FAILED", "模型列表鉴权失败，请检查 API Key 和权限。")
    if status in {404, 405, 501}:
        raise AppError(
            502, "MODEL_LIST_UNSUPPORTED", "该服务未提供兼容的模型列表接口，可手工输入模型 ID。"
        )
    if status in {408, 504}:
        raise AppError(502, "MODEL_LIST_TIMEOUT", "获取模型列表超时，请重试或手工输入模型 ID。")
    if not response.is_success:
        raise AppError(
            502, "MODEL_LIST_UNAVAILABLE", "无法获取模型列表，请检查配置或手工输入模型 ID。"
        )
