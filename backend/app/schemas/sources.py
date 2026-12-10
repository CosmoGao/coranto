import re
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator
from pydantic.aliases import AliasChoices

from app.core.ssrf import HOSTNAME, TRANSPORT_HEADERS

SourceType = Literal["rss", "search", "ai_declarative", "ai_sandbox", "wechat_bridge"]
Visibility = Literal["shared", "private"]
Health = Literal["healthy", "degraded", "failing", "paused"]
DriftState = Literal["none", "alerting", "repair_proposed"]
DriftSignal = Literal["consecutive_failures", "parse_rate_drop", "consecutive_empty"]
DriftStatus = Literal["open", "proposal_ready", "resolved", "dismissed"]
DriftSeverity = Literal["warning", "critical"]
ProviderType = Literal["searxng", "tavily", "brave"]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Url = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)]
Interval = Annotated[int, Field(ge=10, lt=2**31)]
SecretValue = Annotated[SecretStr, Field(min_length=1, max_length=4096)]
HEADER_NAME = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")


class WriteModel(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, str_strip_whitespace=True)

    @field_validator("*")
    @classmethod
    def no_null_bytes(cls, value):
        if isinstance(value, str) and re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", value):
            raise ValueError("文本包含无效字符")
        return value


class SourceCredentials(WriteModel):
    headers: dict[str, SecretValue] = Field(default_factory=dict, max_length=20)
    cookies: dict[str, SecretValue] = Field(default_factory=dict, max_length=20)

    @field_validator("headers", "cookies")
    @classmethod
    def valid_http_fields(cls, fields, info):
        for name, secret in fields.items():
            value = secret.get_secret_value()
            if (
                len(name) > 128
                or not HEADER_NAME.fullmatch(name)
                or name.lower() in TRANSPORT_HEADERS
                or value != value.strip()
                or any(not 32 <= ord(char) <= 126 for char in value)
                or (info.field_name == "cookies" and any(char in value for char in ' ;,"\\'))
            ):
                raise ValueError("请求头或 Cookie 格式不正确")
        if len({name.lower() for name in fields}) != len(fields):
            raise ValueError("请求头名称不能重复")
        return fields

    def values_for_storage(self) -> dict[str, dict[str, str]]:
        return {
            field: {key: secret.get_secret_value() for key, secret in values.items()}
            for field, values in (("headers", self.headers), ("cookies", self.cookies))
            if values
        }


class SearchSourceConfig(WriteModel):
    keywords: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]
    site_domains: list[str] = Field(default_factory=list, max_length=5)
    search_provider_id: UUID | None = None
    max_results_per_run: int = Field(10, ge=1, le=20)

    @field_validator("site_domains")
    @classmethod
    def validate_domains(cls, domains: list[str]) -> list[str]:
        normalized = set()
        for domain in domains:
            try:
                host = domain.strip().lower().rstrip(".").encode("idna").decode("ascii")
            except UnicodeError:
                raise ValueError("请输入有效的站点域名") from None
            if len(host) > 253 or "." not in host or not HOSTNAME.fullmatch(host):
                raise ValueError("请输入有效的站点域名")
            normalized.add(host)
        return sorted(normalized)


WechatFeedFormat = Literal["atom", "rss", "json"]


class WechatProviderConfig(WriteModel):
    mode: Literal["provider"]
    bridge_provider_id: UUID
    feed_identifier: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,128}$")] | None = (
        None
    )
    feed_format: WechatFeedFormat | None = None
    route_path: str | None = None

    @field_validator("route_path")
    @classmethod
    def valid_route(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if (
            not re.fullmatch(r"/?[A-Za-z0-9_./-]{1,256}", value)
            or ".." in value
            or "//" in value
            or "." in value.split("/")
        ):
            raise ValueError("请输入有效的 RSSHub 路由")
        return value.removeprefix("/")


class WechatDirectConfig(WriteModel):
    mode: Literal["direct_url"]


WechatConfig = Annotated[WechatProviderConfig | WechatDirectConfig, Field(discriminator="mode")]


AutoEnrichMode = Literal["inherit", "enabled", "disabled"]


class SourceCreate(WriteModel):
    auto_enrich_mode: AutoEnrichMode | None = None
    source_type: Literal["rss", "search", "wechat_bridge"]
    visibility: Visibility = "shared"
    title: Title
    feed_url: Url | None = None
    site_url: Url | None = None
    config_json: SearchSourceConfig | None = None
    wechat_config: WechatConfig | None = None
    credentials: SourceCredentials | None = None
    fetch_interval_minutes: Interval = 30
    group_id: UUID | None = None


class SourcePatch(WriteModel):
    auto_enrich_mode: AutoEnrichMode | None = None
    title: Title | None = None
    visibility: Visibility | None = None
    feed_url: Url | None = None
    site_url: Url | None = None
    config_json: SearchSourceConfig | None = None
    wechat_config: WechatConfig | None = None
    credentials: SourceCredentials | None = None
    clear_credentials: bool = False
    fetch_interval_minutes: Interval | None = None
    paused: bool | None = None


class DiscoverRequest(WriteModel):
    url: Url
    credentials: SourceCredentials | None = None


class FeedCandidate(BaseModel):
    title: str
    format: Literal["rss", "atom"]
    feed_url: str | None
    use_input_url: bool = False


class Discovery(BaseModel):
    candidates: list[FeedCandidate]
    hidden_candidates: int = 0


class SubscriptionPatch(WriteModel):
    auto_enrich_mode: AutoEnrichMode | None = None
    group_id: UUID | None = None
    custom_title: Title | None = None
    auto_translate_full: bool | None = None
    is_muted: bool | None = None


class GroupCreate(WriteModel):
    name: Name
    sort_order: int = Field(0, ge=-(2**31), lt=2**31)


class GroupPatch(WriteModel):
    name: Name | None = None
    sort_order: int | None = Field(None, ge=-(2**31), lt=2**31)


class View(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class GroupView(View):
    id: UUID
    name: str
    sort_order: int


class SubscriptionView(View):
    id: UUID
    source_id: UUID
    group_id: UUID | None
    custom_title: str | None
    auto_translate_full: bool
    is_muted: bool


class JobRunView(View):
    id: UUID
    status: str
    attempt: int
    items_fetched: int
    items_new: int
    items_matched: int
    items_parsed: int
    parse_rate: float | None
    duration_ms: int | None
    error_code: str | None
    error_summary: str | None
    started_at: datetime | None
    finished_at: datetime | None


class DriftAlertSummary(View):
    id: UUID
    signal_type: DriftSignal
    severity: DriftSeverity
    status: DriftStatus


class SourceView(View):
    auto_enrich_mode: AutoEnrichMode
    effective_auto_enrich: bool
    id: UUID
    source_type: SourceType
    visibility: Visibility
    title: str
    site_url: str | None
    feed_url: str | None
    config_json: dict
    fetch_interval_minutes: int
    health_status: Health
    consecutive_failures: int
    consecutive_empty_runs: int
    drift_state: DriftState
    last_parse_rate: float | None
    active_alert: DriftAlertSummary | None = None
    last_error_summary: str | None
    last_fetched_at: datetime | None
    last_success_at: datetime | None
    next_fetch_at: datetime | None
    credential_configured: bool = False
    credential_updated_at: datetime | None
    subscription: SubscriptionView
    article_count: int = 0
    unread_count: int = 0


class SourceDetail(SourceView):
    job_runs: list[JobRunView]


class ArticlePreview(View):
    id: UUID
    title: str
    fetched_at: datetime
    published_at: datetime | None
    preview: str


class OpmlReport(BaseModel):
    subscribed: int = 0
    existing: int = 0
    skipped: int = 0


class Page[Item](BaseModel):
    items: list[Item]
    total: int
    page: int
    page_size: int
    has_next: bool


class ProviderOptions(WriteModel):
    language: (
        Annotated[str, StringConstraints(pattern=r"^[a-zA-Z]{2,3}(-[a-zA-Z]{2,4})?$")] | None
    ) = None
    engines: Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_ ,.-]{1,160}$")] | None = None
    safe_search: Literal["off", "moderate", "strict"] | None = None


class ProviderCreate(WriteModel):
    name: Name
    provider_type: ProviderType
    base_url: Annotated[str, StringConstraints(max_length=512)] | None = None
    api_key: SecretValue | None = None
    config_json: ProviderOptions = Field(default_factory=ProviderOptions)
    is_default: bool = False
    is_enabled: bool = True


class ProviderPatch(WriteModel):
    name: Name | None = None
    base_url: Annotated[str, StringConstraints(max_length=512)] | None = None
    api_key: SecretValue | None = None
    clear_credentials: bool = Field(
        False, validation_alias=AliasChoices("clear_credentials", "clear_api_key")
    )
    config_json: ProviderOptions | None = None
    is_default: bool | None = None
    is_enabled: bool | None = None


class ProviderChoice(View):
    id: UUID
    name: str
    provider_type: ProviderType
    is_default: bool


class ProviderView(ProviderChoice):
    base_url: str
    is_enabled: bool
    config_json: ProviderOptions
    credential_configured: bool = False
    credential_updated_at: datetime | None


class ProviderTestResult(BaseModel):
    ok: bool
    latency_ms: int
