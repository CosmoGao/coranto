from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, String, Text, Uuid, func, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column
from uuid6 import uuid7

from app.core.db import Base


class ReportTemplate(Base):
    __tablename__ = "report_templates"
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    is_system: Mapped[bool] = mapped_column(server_default=text("false"))
    visibility: Mapped[str] = mapped_column(String(16), server_default="private")
    forked_from_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("report_templates.id", ondelete="SET NULL")
    )
    slug: Mapped[str | None] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str] = mapped_column(String(512), server_default="")
    system_prompt: Mapped[str] = mapped_column(Text)
    user_prompt_template: Mapped[str] = mapped_column(Text)
    output_structure_hint: Mapped[str | None] = mapped_column(Text)
    default_language: Mapped[str] = mapped_column(String(16), server_default="zh-CN")
    model_tier: Mapped[str] = mapped_column(String(16), server_default="reasoning")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Report(Base):
    __tablename__ = "reports"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    template_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("report_templates.id", ondelete="SET NULL")
    )
    schedule_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("report_schedules.id", ondelete="SET NULL")
    )
    trigger_mode: Mapped[str] = mapped_column(String(16), server_default="manual")
    template_snapshot: Mapped[dict] = mapped_column(JSONB)
    title: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16))
    extra_instructions: Mapped[str | None] = mapped_column(Text)
    filter_snapshot: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'"))
    synthesis_strategy: Mapped[str] = mapped_column(String(16))
    content_markdown: Mapped[str] = mapped_column(Text, server_default="")
    citations_json: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'"))
    model_used: Mapped[str | None] = mapped_column(String(128))
    prompt_tokens: Mapped[int] = mapped_column(server_default=text("0"))
    completion_tokens: Mapped[int] = mapped_column(server_default=text("0"))
    error_message: Mapped[str | None] = mapped_column(String(512))
    error_code: Mapped[str | None] = mapped_column(String(64))
    invalid_citations_stripped: Mapped[int] = mapped_column(server_default=text("0"))
    clear_basket_item_ids: Mapped[list[UUID]] = mapped_column(
        ARRAY(Uuid), server_default=text("'{}'")
    )
    generation_attempt: Mapped[int] = mapped_column(server_default="1")
    generation_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReportArticle(Base):
    __tablename__ = "report_articles"

    report_id: Mapped[UUID] = mapped_column(
        ForeignKey("reports.id", ondelete="CASCADE"), primary_key=True
    )
    citation_index: Mapped[int] = mapped_column(primary_key=True)
    article_id: Mapped[UUID | None] = mapped_column(ForeignKey("articles.id", ondelete="SET NULL"))
    article_snapshot: Mapped[dict] = mapped_column(JSONB)
