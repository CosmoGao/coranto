from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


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
    coranto_api_key_rate_limit_per_minute: int = Field(120, ge=0)
    coranto_shared_daily_token_quota: int = Field(2_000_000, ge=0)
    coranto_default_user_daily_token_quota: int = Field(200_000, ge=0, le=2**53 - 1)
    coranto_provider_host_allowlist: str = ""
    coranto_bridge_host_allowlist: str = ""
    coranto_smtp_host_allowlist: str = ""
    coranto_sandbox_url: str = ""
    coranto_sandbox_token: SecretStr | None = None
    coranto_sandbox_timeout_seconds: int = Field(30, ge=5, le=60)
    coranto_worker_max_jobs: int = Field(16, ge=1)
    coranto_basket_limit: int = Field(200, ge=1, le=500)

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

    @property
    def allowed_origins(self) -> list[str]:
        return self.coranto_allowed_origins.split(",")


@lru_cache
def get_settings() -> Settings:
    return Settings()
