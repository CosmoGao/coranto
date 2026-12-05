from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.accounts import InputModel

TagName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
TagColor = Literal["chart-1", "chart-2", "chart-3", "chart-4", "chart-5", "chart-6"]
TagOrder = Annotated[int, Field(ge=-(2**31), le=2**31 - 1)]
ArticleSort = Literal["published_desc", "fetched_desc", "importance_desc"]


class TagCreate(InputModel):
    name: TagName
    parent_id: UUID | None = None
    color_token: TagColor | None = None
    sort_order: TagOrder = 0


class TagPatch(InputModel):
    name: TagName | None = None
    parent_id: UUID | None = None
    color_token: TagColor | None = None
    sort_order: TagOrder | None = None


class TagMerge(InputModel):
    source_id: UUID
    target_id: UUID


class TagView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    parent_id: UUID | None
    name: str
    slug: str
    color_token: TagColor | None
    sort_order: int
    article_count: int = 0


class ArticleTagView(BaseModel):
    id: UUID
    name: str
    origin: Literal["ai", "manual"]


class ArticleTagPatch(InputModel):
    tag_ids: Annotated[list[UUID], Field(max_length=200)]
    adopt_suggestions: Annotated[list[TagName], Field(max_length=12)] = Field(default_factory=list)


class ArticleState(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    is_read: bool = False
    read_at: datetime | None = None
    is_starred: bool = False
    starred_at: datetime | None = None
    note: str | None = None


class ArticleStatePatch(InputModel):
    is_read: bool | None = None
    is_starred: bool | None = None
    note: Annotated[str, Field(max_length=20000)] | None = None

    @model_validator(mode="after")
    def has_updates(self):
        if self.is_read is None and self.is_starred is None and "note" not in self.model_fields_set:
            raise ValueError("至少更新一项阅读状态")
        return self


class ArticleFilter(InputModel):
    source_id: Annotated[list[UUID], Field(max_length=100)] = Field(default_factory=list)
    group_id: UUID | None = None
    tag_ids: Annotated[list[UUID], Field(max_length=100)] = Field(default_factory=list)
    q: Annotated[str, Field(max_length=255)] = ""
    is_read: bool | None = None
    is_starred: bool | None = None


class BatchStatePatch(ArticleStatePatch):
    article_ids: Annotated[list[UUID], Field(min_length=1, max_length=100)] | None = None
    filters: ArticleFilter | None = None

    @model_validator(mode="after")
    def select_scope(self):
        if (self.article_ids is None) == (self.filters is None):
            raise ValueError("请选择文章 ID 或筛选范围")
        return self


class EnrichmentView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    target_lang: str
    status: Literal["pending", "processing", "completed", "failed"]
    title_translated: str | None
    one_liner: str | None
    key_points: list[str]
    suggested_tags: list[str]
    importance_score: int | None
    error_code: str | None
    error_message: str | None


class Segment(BaseModel):
    index: int
    original_md: str
    translated_md: str


class TranslationView(BaseModel):
    target_lang: str
    status: Literal[
        "not_requested", "pending", "processing", "completed", "failed", "already_target_language"
    ]
    segments_json: list[Segment] = Field(default_factory=list)
    translated_markdown: str | None = None
    completed_parts: int = 0
    error_code: str | None = None
    error_message: str | None = None


class ArticleCard(BaseModel):
    id: UUID
    source_id: UUID
    source_title: str
    title: str
    title_translated: str | None
    one_liner: str | None
    importance_score: int | None
    published_at: datetime | None
    fetched_at: datetime
    tags: list[ArticleTagView]


class ArticleListItem(ArticleCard):
    state: ArticleState


class ArticleDetail(ArticleListItem):
    original_url: str
    author: str | None
    language: str | None
    content_markdown: str
    enrichment: EnrichmentView | None
    translation: TranslationView
