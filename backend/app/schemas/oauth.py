import re
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, Field, SecretStr, StringConstraints

from app.schemas.accounts import DisplayName, InputModel, Role

ProviderType = Literal["feishu", "oidc"]
ProviderSource = Literal["database", "environment"]
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")]
ClientId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
ProviderUrl = Annotated[str, StringConstraints(strip_whitespace=True, max_length=512)]
Scopes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=512)]
ClientSecret = Annotated[SecretStr, Field(max_length=4096)]
DOMAIN_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def normalized_domains(values: list[str]) -> list[str]:
    domains = []
    for value in values:
        domain = value.strip().removesuffix(".").encode("idna").decode().lower()
        if len(domain) > 253 or not all(DOMAIN_LABEL.fullmatch(part) for part in domain.split(".")):
            raise ValueError("请输入完整的邮箱域名。")
        domains.append(domain)
    return list(dict.fromkeys(domains))


Domains = Annotated[list[str], Field(max_length=50), AfterValidator(normalized_domains)]


class PublicOAuthProvider(BaseModel):
    slug: Slug
    provider_type: ProviderType
    display_name: DisplayName


class OAuthProviderFields(InputModel):
    display_name: DisplayName
    is_enabled: bool = False
    client_id: ClientId
    issuer_url: ProviderUrl | None = None
    authorize_url: ProviderUrl | None = None
    token_url: ProviderUrl | None = None
    userinfo_url: ProviderUrl | None = None
    jwks_uri: ProviderUrl | None = None
    scopes: Scopes = ""
    auto_register: bool = False
    default_role: Role = "member"
    allowed_email_domains: Domains = Field(default_factory=list)
    auto_link_by_verified_email: bool = False


class OAuthProviderCreate(OAuthProviderFields):
    slug: Slug
    provider_type: ProviderType
    client_secret: ClientSecret


class OAuthProviderPatch(InputModel):
    display_name: DisplayName | None = None
    is_enabled: bool | None = None
    client_id: ClientId | None = None
    issuer_url: ProviderUrl | None = None
    authorize_url: ProviderUrl | None = None
    token_url: ProviderUrl | None = None
    userinfo_url: ProviderUrl | None = None
    jwks_uri: ProviderUrl | None = None
    scopes: Scopes | None = None
    auto_register: bool | None = None
    default_role: Role | None = None
    allowed_email_domains: Domains | None = None
    auto_link_by_verified_email: bool | None = None
    client_secret: ClientSecret | None = None


class OAuthProviderView(OAuthProviderFields, PublicOAuthProvider):
    id: str
    source: ProviderSource
    credential_configured: bool
    credential_updated_at: datetime | None
    redirect_uri: str | None


class OAuthProviderTestResult(BaseModel):
    ok: bool
    message: str


class ExternalIdentityView(BaseModel, from_attributes=True):
    id: UUID
    provider_slug: Slug
    provider_type: ProviderType
    external_subject: str
    external_email: str | None
    external_name: str | None
    created_at: datetime
    last_login_at: datetime | None
