from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

from app.core.timezone import MAX_TIMEZONE_LENGTH
from app.schemas.accounts import InputModel

ModelTier = Literal["light", "reasoning", "embedding"]
ThinkingMode = Literal["default", "off", "on"]
ReasoningEffort = Literal["low", "medium", "high"]
TaskType = Literal[
    "enrich",
    "translate_full",
    "report_direct",
    "report_map",
    "report_reduce",
    "health_check",
    "scraper_generate",
    "scraper_refine",
    "scraper_repair",
    "embed",
]
UsageStatus = Literal["running", "ok", "error", "quota_blocked"]
ProviderName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)
]
ProviderURL = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)]
ModelWindow = Annotated[int, Field(ge=4096, le=2**31 - 1, strict=True)]
APIKey = Annotated[SecretStr, Field(min_length=1, max_length=4096)]


class SystemSettings(InputModel):
    auto_enrich_enabled: Annotated[bool, Field(strict=True)]


SharedQuotaMode = Literal["limited", "unlimited", "disabled"]
SharedQuotaSource = Literal["database", "environment"]
SharedQuotaEnvDefaultMode = Literal["limited", "disabled"]
SharedQuotaLimit = Annotated[int, Field(ge=0, le=2**53 - 1, strict=True)]


class SharedQuotaOperator(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    display_name: str
    username: str


class SharedQuotaView(BaseModel):
    mode: SharedQuotaMode
    daily_token_quota: int | None
    used_today: int
    usage_date: str
    timezone: str
    usage_date_utc: str = Field(
        deprecated=True,
        description="已废弃，返回真实 UTC 自然日以向后兼容；请改用 usage_date 与 timezone。",
    )
    source: SharedQuotaSource
    env_default_mode: SharedQuotaEnvDefaultMode
    env_default_quota: int
    updated_at: datetime | None
    updated_by: SharedQuotaOperator | None


class SharedQuotaUpdate(InputModel):
    mode: SharedQuotaMode
    daily_token_quota: SharedQuotaLimit | None = None


QuotaTimezoneSource = Literal["database", "environment"]


class QuotaTimezoneView(BaseModel):
    timezone: str
    usage_date: str
    utc_offset: str
    source: QuotaTimezoneSource
    env_default_timezone: str
    updated_at: datetime | None
    updated_by: SharedQuotaOperator | None


class QuotaTimezoneUpdate(InputModel):
    timezone: Annotated[str, Field(strict=True, max_length=MAX_TIMEZONE_LENGTH)]


ProviderType = Literal["openai_compatible", "cli_native"]
CLIEngine = Literal["codex", "agy", "codebuddy", "grok_build"]


class CLIUpgradeRequest(InputModel):
    pass


class CLIUpgradeState(BaseModel):
    status: Literal["idle", "running", "succeeded", "failed", "up_to_date"]
    previous_version: str | None = None
    target_version: str | None = None
    current_version: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error_code: str | None = None
    error_message: str | None = None


class CLIUpdateRow(BaseModel):
    engine: CLIEngine
    current_version: str | None
    target_version: str | None = None
    update_available: bool = False
    check_error: str | None = None
    upgrade: CLIUpgradeState


class CLIUpdates(BaseModel):
    enabled: bool
    healthy: bool
    checked_at: datetime | None = None
    engines: list[CLIUpdateRow]
    code: str | None = None


class CLISetupCreate(InputModel):
    cli_engine: CLIEngine


class CLIStagingView(BaseModel):
    staging_id: UUID
    provider_id: UUID
    cli_engine: CLIEngine


class CLIRuntimeConfig(InputModel):
    max_concurrency: int = Field(1, ge=1, le=8)
    timeout_seconds: int = Field(180, ge=30, le=600)
    daily_call_limit: int | None = Field(None, ge=0, le=100000)


class CLIFields(InputModel):
    cli_engine: CLIEngine | None = None
    cli_config: CLIRuntimeConfig | None = None


class LLMProviderCreate(CLIFields):
    name: ProviderName
    provider_type: ProviderType = "openai_compatible"
    base_url: ProviderURL | None = None
    api_key: APIKey | None = None
    light_model: ProviderName
    reasoning_model: ProviderName
    light_thinking_mode: ThinkingMode = "default"
    light_reasoning_effort: ReasoningEffort | None = None
    reasoning_thinking_mode: ThinkingMode = "default"
    reasoning_reasoning_effort: ReasoningEffort | None = None
    max_context_tokens: ModelWindow = 128000
    is_default: bool = False
    is_enabled: bool = True


class LLMProviderPatch(CLIFields):
    cli_staging_id: UUID | None = None
    provider_type: ProviderType | None = None
    name: ProviderName | None = None
    base_url: ProviderURL | None = None
    api_key: APIKey | None = None
    clear_credentials: bool = False
    light_model: ProviderName | None = None
    reasoning_model: ProviderName | None = None
    light_thinking_mode: ThinkingMode | None = None
    light_reasoning_effort: ReasoningEffort | None = None
    reasoning_thinking_mode: ThinkingMode | None = None
    reasoning_reasoning_effort: ReasoningEffort | None = None
    max_context_tokens: ModelWindow | None = None
    is_default: bool | None = None
    is_enabled: bool | None = None


class LLMProviderView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    provider_type: ProviderType
    cli_engine: CLIEngine | None = None
    cli_config: CLIRuntimeConfig | None = None
    base_url: str
    credential_configured: bool = False
    credential_updated_at: datetime | None
    light_model: str
    reasoning_model: str
    light_thinking_mode: ThinkingMode
    light_reasoning_effort: ReasoningEffort | None
    reasoning_thinking_mode: ThinkingMode
    reasoning_reasoning_effort: ReasoningEffort | None
    max_context_tokens: int
    is_default: bool
    is_enabled: bool
    updated_at: datetime


class LLMProviderTestResult(BaseModel):
    ok: bool
    latency_ms: int


class EmbeddingProviderCreate(InputModel):
    name: ProviderName
    base_url: ProviderURL
    api_key: APIKey | None = None
    embedding_model: ProviderName
    is_default: bool = False
    is_enabled: bool = True


class EmbeddingProviderPatch(InputModel):
    name: ProviderName | None = None
    base_url: ProviderURL | None = None
    api_key: APIKey | None = None
    clear_credentials: bool = False
    embedding_model: ProviderName | None = None
    is_default: bool | None = None
    is_enabled: bool | None = None


class EmbeddingProviderView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    base_url: str
    embedding_model: str
    credential_configured: bool = False
    credential_updated_at: datetime | None
    is_default: bool
    is_enabled: bool
    updated_at: datetime


class EmbeddingModelListRequest(InputModel):
    base_url: ProviderURL
    api_key: Annotated[SecretStr, Field(max_length=4096)] | None = None
    provider_id: UUID | None = None


EmbeddingProbeStatus = Literal[
    "ok", "unsupported", "dimension_mismatch", "rate_limited", "auth_failed", "error"
]


class EmbeddingProviderTestResult(BaseModel):
    ok: bool
    status: EmbeddingProbeStatus
    latency_ms: int
    dimensions: int | None = None
    message: str | None = None


class LLMProviderPreset(BaseModel, frozen=True):
    id: str
    name: str
    base_url: str


class LLMModelListRequest(InputModel):
    staging_id: UUID | None = None
    provider_type: ProviderType = "openai_compatible"
    cli_engine: CLIEngine | None = None
    base_url: ProviderURL | None = None
    api_key: Annotated[SecretStr, Field(max_length=4096)] | None = None
    provider_id: UUID | None = None


class LLMModelList(BaseModel):
    models: list[str]


class UsageTotals(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    calls: int = 0
    errors: int = 0
    quota_blocked: int = 0


class UsageView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID | None
    billed_scope: Literal["user", "system_shared"]
    provider_id: UUID | None
    embedding_provider_id: UUID | None = None
    task_type: TaskType
    model_tier: ModelTier
    model_name: str
    article_id: UUID | None
    report_id: UUID | None
    source_id: UUID | None
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    latency_ms: int | None
    status: UsageStatus
    created_at: datetime


class UsageSummary(UsageTotals):
    user_id: UUID | None
    billed_scope: Literal["user", "system_shared"]
    task_type: TaskType
    model_tier: ModelTier
    day: str


class UsagePage(BaseModel):
    items: list[UsageView]
    summary: UsageTotals
    groups: list[UsageSummary]
    timezone: str
    usage_date: str
    page: int
    page_size: int
    total: int
    has_next: bool


class CLIAuthStart(InputModel):
    mode: Literal["device", "oauth", "callback", "authorization_code"] | None = None


class CLIAuthInput(InputModel):
    key: Literal["enter", "up", "down", "tab", "escape", "ctrl_c"] | None = None
    text: SecretStr | None = Field(None, max_length=2048)


class CLIAuthCallback(InputModel):
    callback_url: SecretStr = Field(max_length=8192)
