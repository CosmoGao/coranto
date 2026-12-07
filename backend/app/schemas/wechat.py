from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from app.schemas.sources import Name, SecretValue, Url, View, WechatFeedFormat, WriteModel

WechatBridgeType = Literal["wewe_rss", "rsshub"]
WechatAuthMode = Literal["none", "bearer", "header_key", "query_key"]
BridgeBaseUrl = Annotated[str, StringConstraints(min_length=1, max_length=512)]
BridgeHeaderName = Annotated[str, StringConstraints(min_length=1, max_length=128)]


class WechatBridgeOptions(WriteModel):
    feed_format: WechatFeedFormat | None = None
    query_param_name: (
        Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_-]{0,63}$")] | None
    ) = None


class WechatBridgeCreate(WriteModel):
    name: Name
    provider_type: WechatBridgeType
    base_url: BridgeBaseUrl
    auth_mode: WechatAuthMode = "none"
    auth_header_name: BridgeHeaderName | None = None
    auth_token: SecretValue | None = None
    config_json: WechatBridgeOptions = Field(default_factory=WechatBridgeOptions)
    is_default: bool = False
    is_enabled: bool = True


class WechatBridgePatch(WriteModel):
    name: Name | None = None
    base_url: BridgeBaseUrl | None = None
    auth_mode: WechatAuthMode | None = None
    auth_header_name: BridgeHeaderName | None = None
    auth_token: SecretValue | None = None
    clear_credentials: bool = False
    config_json: WechatBridgeOptions | None = None
    is_default: bool | None = None
    is_enabled: bool | None = None


class WechatBridgeChoice(View):
    id: UUID
    name: str
    provider_type: WechatBridgeType
    is_default: bool


class WechatBridgeView(WechatBridgeChoice):
    base_url: str
    auth_mode: WechatAuthMode
    auth_header_name: str | None
    is_enabled: bool
    config_json: WechatBridgeOptions
    credential_configured: bool = False
    credential_updated_at: datetime | None


class WechatImportRequest(WriteModel):
    url: Url
    group_id: UUID | None = None


class WechatImportResult(View):
    job_id: UUID | None = None
    status: Literal["queued", "running", "succeeded", "failed", "duplicate"]
    article_id: UUID | None = None
    duplicate: bool = False
    error_code: str | None = None
    error_summary: str | None = None
    created_at: datetime | None = None
