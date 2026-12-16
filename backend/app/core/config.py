from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.timezone import validate_iana_timezone


def http_origin(value: str, *, origin_only: bool = False) -> str:
    parsed = urlsplit(value)
    host = parsed.hostname
    if (
        parsed.scheme not in ("http", "https")
        or not host
        or parsed.username is not None
        or parsed.password is not None
        or (origin_only and (parsed.path not in ("", "/") or parsed.query or parsed.fragment))
    ):
        raise ValueError("需要有效的 HTTP(S) 来源")
    port = parsed.port
    host = f"[{host}]" if ":" in host else host
    default_port = 443 if parsed.scheme == "https" else 80
    authority = f"{host}:{port}" if port is not None and port != default_port else host
    return f"{parsed.scheme}://{authority}"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"), extra="ignore", hide_input_in_errors=True
    )

    database_url: SecretStr
    redis_url: SecretStr = SecretStr("redis://localhost:6379/0")
    coranto_env: Literal["production", "development"] = "production"
    coranto_allowed_origins: str = "http://localhost:8080,http://127.0.0.1:8080"
    coranto_secret_key: SecretStr
    coranto_secret_key_previous: SecretStr | None = None
    coranto_cookie_secure: bool = False
    coranto_public_base_url: str = ""
    coranto_oauth_host_allowlist: str = ""
    coranto_feishu_client_id: str = ""
    coranto_feishu_client_secret: SecretStr = SecretStr("")
    coranto_feishu_display_name: str = ""
    coranto_feishu_auto_register: bool = False
    coranto_feishu_default_role: Literal["admin", "member"] = "member"
    coranto_feishu_allowed_domains: str = ""
    coranto_feishu_authorize_url: str = ""
    coranto_feishu_token_url: str = ""
    coranto_feishu_userinfo_url: str = ""
    coranto_oidc_client_id: str = ""
    coranto_oidc_client_secret: SecretStr = SecretStr("")
    coranto_oidc_issuer_url: str = ""
    coranto_oidc_display_name: str = ""
    coranto_oidc_scopes: str = ""
    coranto_oidc_auto_register: bool = False
    coranto_oidc_default_role: Literal["admin", "member"] = "member"
    coranto_oidc_allowed_domains: str = ""
    coranto_api_key_rate_limit_per_minute: int = Field(120, ge=0)
    coranto_shared_daily_token_quota: int = Field(2_000_000, ge=0, le=2**53 - 1)
    coranto_default_user_daily_token_quota: int = Field(200_000, ge=0, le=2**53 - 1)
    coranto_provider_host_allowlist: str = ""
    coranto_bridge_host_allowlist: str = ""
    coranto_smtp_host_allowlist: str = ""
    coranto_cli_runner_url: str = ""
    coranto_cli_runner_token: SecretStr | None = None
    coranto_cli_runner_timeout_seconds: int = Field(180, ge=30, le=600)
    coranto_sandbox_url: str = ""
    coranto_sandbox_token: SecretStr | None = None
    coranto_sandbox_timeout_seconds: int = Field(30, ge=5, le=60)
    coranto_worker_max_jobs: int = Field(16, ge=1)
    coranto_basket_limit: int = Field(200, ge=1, le=500)
    coranto_quota_timezone: str = ""
    tz: str = ""

    @field_validator("database_url")
    @classmethod
    def require_asyncpg(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith("postgresql+asyncpg://"):
            raise ValueError("DATABASE_URL 需要使用 postgresql+asyncpg 协议")
        return value

    @field_validator("coranto_secret_key_previous", mode="before")
    @classmethod
    def normalize_empty_previous_key(cls, value: str | SecretStr | None) -> str | SecretStr | None:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("coranto_secret_key", "coranto_secret_key_previous")
    @classmethod
    def require_real_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        key = value.get_secret_value()
        if len(key.encode()) < 32 or key.lower().startswith("change-me"):
            raise ValueError("请配置至少 32 字节的随机密钥")
        return value

    @field_validator("coranto_allowed_origins")
    @classmethod
    def normalize_origins(cls, value: str) -> str:
        return ",".join(
            dict.fromkeys(http_origin(v.strip(), origin_only=True) for v in value.split(","))
        )

    @field_validator("coranto_public_base_url")
    @classmethod
    def normalize_public_base_url(cls, value: str) -> str:
        value = value.strip()
        if not value:
            return ""
        if any(char.isspace() or char in "\\#?" for char in value):
            raise ValueError("需要有效的 OAuth 回调来源")
        return http_origin(value, origin_only=True)

    @field_validator("coranto_feishu_auto_register", "coranto_oidc_auto_register", mode="before")
    @classmethod
    def empty_auto_register(cls, value):
        return False if value == "" else value

    @field_validator("coranto_feishu_default_role", "coranto_oidc_default_role", mode="before")
    @classmethod
    def empty_oauth_role(cls, value):
        return "member" if value == "" else value

    @model_validator(mode="after")
    def validate_quota_timezone_env(self) -> "Settings":
        quota_tz = self.coranto_quota_timezone.strip()
        if quota_tz:
            self.coranto_quota_timezone = validate_iana_timezone(quota_tz)
            return self
        self.coranto_quota_timezone = ""
        tz_value = self.tz.strip()
        self.tz = validate_iana_timezone(tz_value) if tz_value else ""
        return self

    @property
    def allowed_origins(self) -> list[str]:
        return self.coranto_allowed_origins.split(",")


@lru_cache
def get_settings() -> Settings:
    return Settings()
