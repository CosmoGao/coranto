from datetime import UTC, date, datetime, time
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.accounts import InputModel
from app.schemas.clusters import ClusterSummary

TagName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
TagColor = Literal["chart-1", "chart-2", "chart-3", "chart-4", "chart-5", "chart-6"]
TagOrder = Annotated[int, Field(ge=-(2**31), le=2**31 - 1)]
ArticleSort = Literal["published_desc", "fetched_desc", "importance_desc"]
EnrichmentStatus = Literal["pending", "processing", "completed", "failed"]
EnrichmentBilledScope = Literal["user", "system_shared"]
SearchMode = Literal["hybrid", "keyword", "semantic"]
DateBoundary = AwareDatetime | date
FilterIDs = Annotated[list[UUID], Field(max_length=100)]


def date_boundary(value: DateBoundary, *, end: bool = False) -> datetime:
    if isinstance(value, datetime):
        return value
    return datetime.combine(value, time.max if end else time.min, tzinfo=UTC)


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
    source_id: FilterIDs = Field(default_factory=list)
    group_id: UUID | None = None
    tag_ids: FilterIDs = Field(default_factory=list)
    tag_mode: Literal["and", "or"] = "or"
    exclude_tag_ids: FilterIDs = Field(default_factory=list)
    date_from: DateBoundary | None = None
    date_to: DateBoundary | None = None
    date_field: Literal["published_at", "fetched_at"] = "published_at"
    q: Annotated[str, Field(max_length=255)] = ""
    is_read: bool | None = None
    is_starred: bool | None = None
    min_importance: Annotated[int, Field(ge=1, le=5)] | None = None
    enrichment_status: Literal["failed"] | None = None
    in_basket: bool | None = None
    dedupe_clusters: bool = False

    @model_validator(mode="after")
    def check_range(self):
        if self.date_from and self.date_to:
            if date_boundary(self.date_from) > date_boundary(self.date_to, end=True):
                raise ValueError("开始日期须早于或等于结束日期")
        return self


class BatchStatePatch(ArticleStatePatch):
    article_ids: Annotated[list[UUID], Field(min_length=1, max_length=100)] | None = None
    filters: ArticleFilter | None = None

    @model_validator(mode="after")
    def select_scope(self):
        if (self.article_ids is None) == (self.filters is None):
            raise ValueError("请选择文章 ID 或筛选范围")
        return self


class ArticleSearchQuery(ArticleFilter):
    q: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    mode: SearchMode = "hybrid"
    limit: Annotated[int, Field(ge=1, le=50)] = 20
    min_similarity: Annotated[float, Field(ge=0, le=1)] = 0.55


class EnrichmentSummary(BaseModel):
    status: EnrichmentStatus
    billed_scope: EnrichmentBilledScope
    retry_billed_scope: EnrichmentBilledScope | None = Field(
        default=None,
        exclude_if=lambda scope: scope is None,
        description="补跑预算与当前摘要的计费归属不同时返回。",
    )
    failure_version: UUID | None
    can_retry: bool


class EnrichmentView(EnrichmentSummary):
    model_config = ConfigDict(from_attributes=True)

    target_lang: str
    title_translated: str | None
    one_liner: str | None
    key_points: list[str]
    suggested_tags: list[str]
    importance_score: int | None
    error_code: str | None
    error_message: str | None
    previous_error_message: str | None
    retry_id: UUID | None


class EnrichmentRetry(InputModel):
    failure_version: UUID


class EnrichmentBatchSelection(EnrichmentRetry):
    article_id: UUID


class EnrichmentBatchRequest(InputModel):
    articles: Annotated[list[EnrichmentBatchSelection], Field(min_length=1, max_length=100)]


class EnrichmentBatchReceipt(BaseModel):
    batch_id: UUID
    queued: int
    skipped: int


class EnrichmentBatchEntry(BaseModel):
    position: int
    status: (
        Literal["pending", "processing", "succeeded", "failed", "skipped", "cancelled"] | None
    ) = None
    article_id: UUID | None = None
    title: str | None = None
    billed_scope: EnrichmentBilledScope | None = None
    reason_code: str | None = None
    reason_message: str | None = None


class EnrichmentBatchProgress(EnrichmentBatchReceipt):
    target_lang: str
    remaining: int
    succeeded: int
    failed: int
    cancelled: int = 0
    entries: list[EnrichmentBatchEntry]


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
    cluster: ClusterSummary | None = None
    enrichment_summary: EnrichmentSummary | None = None


class ArticleDetail(ArticleListItem):
    can_generate_enrichment: bool
    original_url: str
    author: str | None
    language: str | None
    content_markdown: str
    enrichment: EnrichmentView | None
    translation: TranslationView


class ArticleSearchHit(ArticleListItem):
    match_type: SearchMode
    score: float
    semantic_similarity: float | None = None


class ArticleSearchResult(BaseModel):
    items: list[ArticleSearchHit]
    mode_used: SearchMode
    semantic_available: bool
    fallback_reason: str | None = None
