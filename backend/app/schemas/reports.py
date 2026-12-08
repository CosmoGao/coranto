from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.schemas.accounts import InputModel
from app.schemas.ai import ModelTier
from app.schemas.reader import ArticleFilter, ArticleListItem

ArticleIDs = Annotated[list[UUID], Field(min_length=1, max_length=500)]
TemplateName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)
]
Prompt = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=512)]
Structure = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
Language = Annotated[
    str, StringConstraints(pattern=r"^[a-zA-Z]{2,8}(?:-[a-zA-Z0-9]{2,8})?$", max_length=16)
]
ReportStatus = Literal["pending", "streaming", "completed", "failed", "cancelled"]
Strategy = Literal["direct", "map_reduce"]
ReportTrigger = Literal["manual", "scheduled", "schedule_manual", "api", "mcp"]
PersonalVisibility = Literal["private", "shared"]
TemplateVisibility = Literal["system", "private", "shared"]


class BasketAdd(InputModel):
    article_id: UUID


class BasketBatchAdd(InputModel):
    article_ids: ArticleIDs


class BasketEntry(BaseModel):
    id: UUID
    article: ArticleListItem
    added_at: datetime


class BasketView(BaseModel):
    items: list[BasketEntry]
    limit: int


class TemplateContent(InputModel):
    name: TemplateName
    description: Description = ""
    system_prompt: Prompt
    user_prompt_template: Prompt
    output_structure_hint: Structure | None = None
    default_language: Language = "zh-CN"
    model_tier: ModelTier = "reasoning"


class TemplateCreate(TemplateContent):
    visibility: PersonalVisibility = "private"


class TemplatePatch(InputModel):
    name: TemplateName | None = None
    description: Description | None = None
    system_prompt: Prompt | None = None
    user_prompt_template: Prompt | None = None
    output_structure_hint: Structure | None = None
    default_language: Language | None = None
    model_tier: ModelTier | None = None
    visibility: PersonalVisibility | None = None

    @field_validator(
        "name",
        "description",
        "system_prompt",
        "user_prompt_template",
        "default_language",
        "model_tier",
        "visibility",
    )
    @classmethod
    def require_value(cls, value):
        if value is None:
            raise ValueError("此字段不能为空")
        return value


class TemplateView(TemplateContent):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    is_system: bool
    visibility: TemplateVisibility
    owner_user_id: UUID | None
    owner_display_name: str | None
    can_edit: bool
    forked_from_id: UUID | None
    slug: str | None
    created_at: datetime
    updated_at: datetime


class ReportCreate(InputModel):
    title: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
        | None
    ) = None
    template_id: UUID | None = None
    extra_instructions: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)] | None
    ) = None
    article_ids: ArticleIDs | None = None
    filters: ArticleFilter | None = None
    max_articles: Annotated[int, Field(ge=1, le=200)] = 30
    execution_mode: Literal["stream", "async"] = "stream"
    filter_snapshot: ArticleFilter | None = None
    clear_basket_after: bool = False

    @model_validator(mode="after")
    def exclusive_selection(self):
        if self.article_ids is not None and self.filters is not None:
            raise ValueError("文章 ID 和筛选条件只能填写一项")
        return self


class ReportRetry(InputModel):
    generation_attempt: Annotated[int, Field(strict=True, ge=1, le=2**31 - 1)]


class CitationView(BaseModel):
    article_id: UUID | None
    title: str
    title_translated: str | None
    source_name: str
    original_url: str
    published_at: datetime | None
    one_liner: str | None
    key_points: list[str]


class ReportCreated(BaseModel):
    id: UUID
    status: ReportStatus
    generation_attempt: int
    synthesis_strategy: Strategy
    citations: dict[int, CitationView]


class ReportListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    template_name: str
    status: ReportStatus
    generation_attempt: int
    synthesis_strategy: Strategy
    article_count: int
    created_at: datetime
    completed_at: datetime | None
    schedule_id: UUID | None = None
    trigger_mode: ReportTrigger = "manual"


class ReportDetail(ReportListItem):
    template_id: UUID | None
    template_snapshot: TemplateContent
    filter_snapshot: dict
    extra_instructions: str | None
    content_markdown: str
    citations: dict[int, CitationView]
    model_used: str | None
    prompt_tokens: int
    completion_tokens: int
    invalid_citations_stripped: int
    error_code: str | None
    error_message: str | None
