from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CHAR,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from uuid6 import uuid7

from app.core.db import Base


class User(Base):
    __tablename__ = "users"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint("email = lower(email)", name="users_email_check"),
        CheckConstraint("role IN ('admin', 'member')", name="users_role_check"),
        CheckConstraint("daily_token_quota >= 0", name="users_daily_token_quota_check"),
        CheckConstraint(
            "theme_preference IN ('system', 'light', 'dark')",
            name="users_theme_preference_check",
        ),
        CheckConstraint(
            "tag_auto_create_mode IN ('auto_flat', 'match_only')",
            name="users_tag_auto_create_mode_check",
        ),
        Index(
            "uq_users_external_auth",
            "external_auth_provider",
            "external_auth_subject",
            unique=True,
            postgresql_where=text("external_auth_provider IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    display_name: Mapped[str] = mapped_column(String(128))
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(16))
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))
    daily_token_quota: Mapped[int] = mapped_column(BigInteger, server_default=text("200000"))
    preferred_lang: Mapped[str] = mapped_column(String(16), server_default="zh-CN")
    theme_preference: Mapped[str] = mapped_column(String(16), server_default="system")
    tag_auto_create_mode: Mapped[str] = mapped_column(String(16), server_default="auto_flat")
    external_auth_provider: Mapped[str | None] = mapped_column(String(32))
    external_auth_subject: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def has_local_password(self) -> bool:
        return not self.password_hash.startswith("!")


class UserSession(Base):
    __tablename__ = "user_sessions"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    token_hash: Mapped[str] = mapped_column(CHAR(64), unique=True)
    user_agent: Mapped[str | None] = mapped_column(String(512))
    ip_address: Mapped[str | None] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


Index("idx_user_sessions_expiry", UserSession.user_id, UserSession.expires_at.desc())


class UserApiKey(Base):
    __tablename__ = "user_api_keys"
    __table_args__ = (
        CheckConstraint("jsonb_typeof(scopes) = 'array'", name="ck_user_api_keys_scopes"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(128))
    key_prefix: Mapped[str] = mapped_column(String(24))
    key_hash: Mapped[str] = mapped_column(CHAR(64), unique=True)
    scopes: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_ip: Mapped[str | None] = mapped_column(String(64))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


Index("idx_user_api_keys_user", UserApiKey.user_id, UserApiKey.created_at.desc())
Index(
    "idx_user_api_keys_active",
    UserApiKey.user_id,
    postgresql_where=UserApiKey.revoked_at.is_(None),
)


class OAuthProvider(Base):
    __tablename__ = "oauth_providers"
    __mapper_args__ = {"eager_defaults": True}
    __table_args__ = (
        CheckConstraint("provider_type IN ('feishu', 'oidc')", name="ck_oauth_provider_type"),
        CheckConstraint("default_role IN ('member', 'admin')", name="ck_oauth_provider_role"),
        CheckConstraint(
            "jsonb_typeof(allowed_email_domains) = 'array'", name="ck_oauth_provider_domains"
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    provider_type: Mapped[str] = mapped_column(String(24))
    display_name: Mapped[str] = mapped_column(String(128))
    is_enabled: Mapped[bool] = mapped_column(server_default=text("false"))
    client_id: Mapped[str] = mapped_column(String(255))
    encrypted_client_secret: Mapped[str] = mapped_column(Text)
    credential_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    issuer_url: Mapped[str | None] = mapped_column(String(512))
    authorize_url: Mapped[str | None] = mapped_column(String(512))
    token_url: Mapped[str | None] = mapped_column(String(512))
    userinfo_url: Mapped[str | None] = mapped_column(String(512))
    jwks_uri: Mapped[str | None] = mapped_column(String(512))
    scopes: Mapped[str] = mapped_column(String(512), server_default="")
    auto_register: Mapped[bool] = mapped_column(server_default=text("false"))
    default_role: Mapped[str] = mapped_column(String(16), server_default="member")
    allowed_email_domains: Mapped[list[str]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    auto_link_by_verified_email: Mapped[bool] = mapped_column(server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class UserExternalIdentity(Base):
    __tablename__ = "user_external_identities"
    __table_args__ = (
        UniqueConstraint("provider_slug", "external_subject", name="uq_external_identity_subject"),
        UniqueConstraint("user_id", "provider_slug", name="uq_external_identity_user_provider"),
        CheckConstraint(
            "provider_type IN ('feishu', 'oidc')", name="ck_external_identity_provider_type"
        ),
        Index("idx_user_external_identities_user", "user_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    provider_slug: Mapped[str] = mapped_column(String(64))
    provider_type: Mapped[str] = mapped_column(String(24))
    provider_namespace: Mapped[str] = mapped_column(CHAR(64))
    external_subject: Mapped[str] = mapped_column(String(255))
    external_email: Mapped[str | None] = mapped_column(String(255))
    external_name: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
