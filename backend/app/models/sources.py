from datetime import datetime
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CHAR,
    REAL,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column
from uuid6 import uuid7

from app.core.db import Base

ACTIVE_DRIFT_STATUSES = ("open", "proposal_ready")
EMBEDDING_DIMENSIONS = 1536


class Source(Base):
    __tablename__ = "sources"
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    source_type: Mapped[str] = mapped_column(String(32))
    visibility: Mapped[str] = mapped_column(String(16))
    owner_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(String(255))
    site_url: Mapped[str | None] = mapped_column(String(2048))
    feed_url: Mapped[str | None] = mapped_column(String(2048))
    canonical_locator: Mapped[str] = mapped_column(String(2048))
    config_json: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'"))
    encrypted_credentials: Mapped[str | None] = mapped_column(Text)
    credential_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    auto_enrich_mode: Mapped[str] = mapped_column(
        String(16),
        CheckConstraint(
            "auto_enrich_mode IN ('inherit','enabled','disabled')",
            name="ck_sources_auto_enrich_mode",
        ),
        server_default="inherit",
    )
    fetch_interval_minutes: Mapped[int] = mapped_column(server_default=text("30"))
    etag: Mapped[str | None] = mapped_column(String(512))
    last_modified: Mapped[str | None] = mapped_column(String(512))
    last_fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_fetch_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consecutive_failures: Mapped[int] = mapped_column(server_default=text("0"))
    consecutive_empty_runs: Mapped[int] = mapped_column(server_default=text("0"))
    baseline_parse_rate: Mapped[float | None] = mapped_column(REAL)
    last_parse_rate: Mapped[float | None] = mapped_column(REAL)
    drift_state: Mapped[str] = mapped_column(String(24), server_default="none")
    health_status: Mapped[str] = mapped_column(String(16), server_default="healthy")
    last_error_summary: Mapped[str | None] = mapped_column(String(512))
    is_pinned_by_admin: Mapped[bool] = mapped_column(server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ExtractorSpec(Base):
    __tablename__ = "extractor_specs"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    source_id: Mapped[UUID] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    version: Mapped[int] = mapped_column(server_default=text("1"))
    tier: Mapped[str] = mapped_column(String(32))
    spec_json: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'"))
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    origin: Mapped[str] = mapped_column(String(24), server_default="ai_generated")
    parent_version: Mapped[int | None]
    change_summary: Mapped[str | None] = mapped_column(String(512))
    sample_preview_json: Mapped[list[dict]] = mapped_column(JSONB, server_default=text("'[]'"))
    diagnostics_json: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'"))


class SourceDriftAlert(Base):
    __tablename__ = "source_drift_alerts"
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    source_id: Mapped[UUID] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(24), server_default="open")
    signal_type: Mapped[str] = mapped_column(String(32))
    severity: Mapped[str] = mapped_column(String(16))
    metrics_json: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'"))
    diagnosis_summary: Mapped[str | None] = mapped_column(Text)
    change_summary: Mapped[str | None] = mapped_column(String(512))
    warnings_json: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'"))
    studio_url: Mapped[str | None] = mapped_column(String(2048))
    proposed_spec_json: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    spec_diff_json: Mapped[list[dict] | None] = mapped_column(JSONB(none_as_null=True))
    preview_samples_json: Mapped[list[dict] | None] = mapped_column(JSONB(none_as_null=True))
    proposed_from_version: Mapped[int | None]
    applied_spec_version: Mapped[int | None]
    triggered_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    resolved_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    diagnosed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ScraperStudioSession(Base):
    __tablename__ = "scraper_studio_sessions"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    target_url: Mapped[str | None] = mapped_column(String(2048))
    requirement: Mapped[str] = mapped_column(Text, server_default="")
    visibility: Mapped[str] = mapped_column(String(16), server_default="shared")
    scraper_tier: Mapped[str] = mapped_column(String(24), server_default="declarative_t1")
    forced_private: Mapped[bool] = mapped_column(server_default=text("false"))
    encrypted_credentials: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), server_default="draft")
    probe_result_json: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'"))
    current_spec_json: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    messages_json: Mapped[list[dict]] = mapped_column(JSONB, server_default=text("'[]'"))
    last_preview_json: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    saved_source_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("sources.id", ondelete="SET NULL")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class SubscriptionGroup(Base):
    __tablename__ = "subscription_groups"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(128))
    sort_order: Mapped[int] = mapped_column(server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Subscription(Base):
    __tablename__ = "subscriptions"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    source_id: Mapped[UUID] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    group_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("subscription_groups.id", ondelete="SET NULL")
    )
    custom_title: Mapped[str | None] = mapped_column(String(255))
    auto_translate_full: Mapped[bool] = mapped_column(server_default=text("false"))
    is_muted: Mapped[bool] = mapped_column(server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Article(Base):
    __tablename__ = "articles"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    source_id: Mapped[UUID] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    visibility: Mapped[str] = mapped_column(String(16))
    owner_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    external_guid: Mapped[str | None] = mapped_column(String(1024))
    original_url: Mapped[str] = mapped_column(String(2048))
    canonical_url: Mapped[str] = mapped_column(String(2048))
    canonical_url_hash: Mapped[str] = mapped_column(CHAR(64))
    title: Mapped[str] = mapped_column(String(1024))
    author: Mapped[str | None] = mapped_column(String(255))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    language: Mapped[str | None] = mapped_column(String(16))
    content_markdown: Mapped[str] = mapped_column(Text, server_default="")
    content_text: Mapped[str] = mapped_column(Text, server_default="")
    content_hash: Mapped[str] = mapped_column(CHAR(64))
    word_count: Mapped[int] = mapped_column(server_default=text("0"))
    lead_image_url: Mapped[str | None] = mapped_column(String(2048))
    raw_metadata: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'"))
    embedding: Mapped[list[float] | None] = mapped_column(
        Vector(EMBEDDING_DIMENSIONS), deferred=True
    )
    embedding_status: Mapped[str] = mapped_column(String(16), server_default="pending")
    embedding_model: Mapped[str | None] = mapped_column(String(128))
    embedded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    search_tsv: Mapped[str | None] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('simple', coalesce(title, '') || ' ' || "
            "left(coalesce(content_text, ''), 32768))"
        ),
        deferred=True,
    )


class UserArticleState(Base):
    __tablename__ = "user_article_states"

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    article_id: Mapped[UUID] = mapped_column(
        ForeignKey("articles.id", ondelete="CASCADE"), primary_key=True
    )
    is_read: Mapped[bool] = mapped_column(server_default=text("false"))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_starred: Mapped[bool] = mapped_column(server_default=text("false"))
    starred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)
    tags_edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class JobRun(Base):
    __tablename__ = "job_runs"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    job_type: Mapped[str] = mapped_column(String(32))
    idempotency_key: Mapped[str | None] = mapped_column(String(255))
    source_id: Mapped[UUID | None]
    article_id: Mapped[UUID | None]
    user_id: Mapped[UUID | None]
    status: Mapped[str] = mapped_column(String(16))
    attempt: Mapped[int] = mapped_column(server_default=text("1"))
    items_fetched: Mapped[int] = mapped_column(server_default=text("0"))
    items_new: Mapped[int] = mapped_column(server_default=text("0"))
    items_matched: Mapped[int] = mapped_column(server_default=text("0"))
    items_parsed: Mapped[int] = mapped_column(server_default=text("0"))
    parse_rate: Mapped[float | None] = mapped_column(REAL)
    duration_ms: Mapped[int | None]
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_summary: Mapped[str | None] = mapped_column(String(512))
    cli_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
