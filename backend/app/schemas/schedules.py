from datetime import datetime
from ipaddress import ip_address
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
)

from app.core.ssrf import HOSTNAME
from app.schemas.accounts import InputModel
from app.schemas.reader import ArticleFilter
from app.schemas.reports import TemplateName

ChannelType = Literal["feishu_webhook", "email_smtp", "generic_webhook"]
ScheduleType = Literal["daily", "weekly", "cron"]
RunStatus = Literal["queued", "running", "succeeded", "skipped_empty", "failed"]
DeliveryStatus = Literal["pending", "sending", "succeeded", "failed"]
ChannelIDs = Annotated[list[UUID], Field(max_length=30)]
Hour = Annotated[int, Field(ge=0, le=23, strict=True)]
Minute = Annotated[int, Field(ge=0, le=59, strict=True)]
Weekday = Annotated[int, Field(ge=0, le=6, strict=True)]


class FeishuConfig(InputModel):
    msg_type: Literal["interactive", "post"] = "interactive"


class WebhookConfig(InputModel):
    pass


class SmtpConfig(InputModel):
    host: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=253)]
    port: Literal[25, 465, 587, 2525] = 587
    security: Literal["starttls", "ssl", "none"] = "starttls"
    from_address: EmailStr
    to_addresses: Annotated[list[EmailStr], Field(min_length=1, max_length=10)]
    subject_prefix: Annotated[str, StringConstraints(max_length=100)] = ""

    @field_validator("host")
    @classmethod
    def normalize_host(cls, value: str) -> str:
        host = value.lower().removesuffix(".").removeprefix("[").removesuffix("]")
        try:
            if "%" in host:
                raise ValueError
            return str(ip_address(host))
        except ValueError:
            if HOSTNAME.fullmatch(host):
                return host
            raise ValueError("SMTP 主机格式无效") from None

    @field_validator("from_address", "to_addresses", "subject_prefix", mode="before")
    @classmethod
    def safe_header(cls, value):
        values = value if isinstance(value, list) else [value]
        if any(isinstance(item, str) and ("\r" in item or "\n" in item) for item in values):
            raise ValueError("邮件头不能包含换行")
        return value


class ChannelCredentials(InputModel):
    webhook_url: Annotated[SecretStr, Field(max_length=4096)] | None = None
    signing_secret: Annotated[SecretStr, Field(max_length=1024)] | None = None
    headers: (
        Annotated[
            dict[
                Annotated[str, StringConstraints(max_length=128)],
                Annotated[SecretStr, Field(max_length=4096)],
            ],
            Field(max_length=16),
        ]
        | None
    ) = None
    username: Annotated[SecretStr, Field(max_length=320)] | None = None
    password: Annotated[SecretStr, Field(max_length=1024)] | None = None


class ChannelCreate(InputModel):
    name: TemplateName
    channel_type: ChannelType
    config: dict = Field(default_factory=dict)
    credentials: ChannelCredentials = Field(default_factory=ChannelCredentials)
    is_enabled: bool = True


class ChannelPatch(InputModel):
    name: TemplateName | None = None
    config: dict | None = None
    credentials: ChannelCredentials = Field(default_factory=ChannelCredentials)
    clear_credentials: bool = False
    is_enabled: bool | None = None


class ChannelView(BaseModel):
    id: UUID
    name: str
    channel_type: ChannelType
    config: FeishuConfig | SmtpConfig | WebhookConfig
    target_hint: str
    credential_configured: bool
    credential_updated_at: datetime | None
    is_enabled: bool
    created_at: datetime
    updated_at: datetime


class ChannelTestView(BaseModel):
    status: Literal["succeeded"] = "succeeded"
    http_status: int | None = None


class DailyConfig(InputModel):
    hour: Hour = 8
    minute: Minute = 30


class WeeklyConfig(DailyConfig):
    hour: Hour = 9
    minute: Minute = 0
    weekdays: Annotated[set[Weekday], Field(min_length=1, max_length=7)] = Field(
        default_factory=lambda: {0}
    )


class CronConfig(InputModel):
    expression: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)
    ]


class ScheduleFilter(ArticleFilter):
    dedupe_clusters: bool = True


class SchedulePatch(InputModel):
    name: TemplateName | None = None
    is_enabled: bool | None = None
    schedule_type: ScheduleType | None = None
    schedule_config: dict | None = None
    timezone: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)] | None
    ) = None
    lookback_hours: Annotated[int, Field(ge=1, le=720)] | None = None
    filter_config: ScheduleFilter | None = None
    max_articles: Annotated[int, Field(ge=1, le=200)] | None = None
    skip_if_empty: bool | None = None
    template_id: UUID | None = None
    extra_instructions: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)] | None
    ) = None
    channel_ids: ChannelIDs | None = None


class ScheduleCreate(SchedulePatch):
    name: TemplateName
    schedule_type: ScheduleType
    schedule_config: dict = Field(default_factory=dict)


class ScheduleView(BaseModel):
    id: UUID
    name: str
    schedule_type: ScheduleType
    schedule_config: WeeklyConfig | DailyConfig | CronConfig
    timezone: str
    lookback_hours: int
    filter_config: ScheduleFilter
    max_articles: int
    skip_if_empty: bool
    template_id: UUID | None
    extra_instructions: str | None
    channel_ids: list[UUID]
    is_enabled: bool
    next_run_at: datetime | None
    last_run_at: datetime | None
    last_run_status: RunStatus | None
    created_at: datetime
    updated_at: datetime


class DeliveryView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    schedule_run_id: UUID | None
    report_id: UUID
    channel_id: UUID | None
    channel_name_snapshot: str
    channel_type: ChannelType
    status: DeliveryStatus
    attempt: int
    max_attempts: int
    next_retry_at: datetime | None
    http_status: int | None
    error_code: str | None
    error_summary: str | None
    sent_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ScheduleRunView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    schedule_id: UUID
    trigger_mode: Literal["scheduled", "manual"]
    scheduled_for: datetime
    status: RunStatus
    report_id: UUID | None
    matched_articles: int
    error_code: str | None
    error_summary: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    deliveries: list[DeliveryView] = Field(default_factory=list)


class DeliverRequest(InputModel):
    channel_ids: Annotated[ChannelIDs, Field(min_length=1)]
