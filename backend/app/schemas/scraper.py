from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.schemas.sources import (
    Discovery,
    Interval,
    SourceCredentials,
    Title,
    Url,
    View,
    Visibility,
    WriteModel,
)

Selector = Annotated[str, StringConstraints(min_length=1, max_length=256)]
JsonPath = Annotated[str, StringConstraints(max_length=256)]
UrlPattern = Annotated[str, StringConstraints(min_length=1, max_length=128)]
Instruction = Annotated[str, StringConstraints(min_length=1, max_length=1000)]
Attr = Literal[
    "text",
    "html",
    "href",
    "src",
    "datetime",
    "title",
    "content",
    "data-url",
    "data-href",
    "data-time",
    "data-publish-time",
]
Origin = Literal["ai_generated", "ai_repaired", "manual_edited", "rollback"]


class FieldRule(WriteModel):
    selector: Selector | None = None
    attr: Attr = "text"
    json_path: JsonPath | None = None
    required: bool = False
    date_format: Annotated[str, StringConstraints(min_length=1, max_length=80)] | None = None


class Fields(WriteModel):
    title: FieldRule
    link: FieldRule
    published_at: FieldRule | None = None
    author: FieldRule | None = None
    summary: FieldRule | None = None
    content: FieldRule | None = None


class HttpOptions(WriteModel):
    accept_language: (
        Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9 .*,;=\-]{1,128}$")] | None
    ) = None


class UrlFilters(WriteModel):
    same_domain_only: bool = True
    include_regex: UrlPattern | None = None
    exclude_regex: UrlPattern | None = None


class DetailFetch(WriteModel):
    enabled: bool = True
    body_selector: Selector | None = None
    fallback_trafilatura: bool = True
    min_list_body_chars: Annotated[int, Field(ge=0, le=150_000)] = 600


class ExtractorSpec(WriteModel):
    schema_version: Literal[1] = 1
    mode: Literal["html_list", "json_api"]
    entry_url: Url
    http: HttpOptions = Field(default_factory=HttpOptions)
    list_selector: Selector | None = None
    json_items_path: JsonPath | None = None
    fields: Fields
    url_filters: UrlFilters = Field(default_factory=UrlFilters)
    detail_fetch: DetailFetch = Field(default_factory=DetailFetch)
    max_items: Annotated[int, Field(strict=True, ge=1, le=50)] = 30

    @model_validator(mode="after")
    def mode_fields(self):
        html_mode = self.mode == "html_list"
        if html_mode != (self.list_selector is not None) or html_mode == (
            self.json_items_path is not None
        ):
            raise ValueError("列表定位方式与抓取模式不一致")
        for name, rule in self.fields:
            if rule is None:
                continue
            if html_mode != (rule.selector is not None) or html_mode == (
                rule.json_path is not None
            ):
                raise ValueError("字段定位方式与抓取模式不一致")
            if (not html_mode and rule.attr != "text") or (
                rule.date_format is not None and name != "published_at"
            ):
                raise ValueError("字段属性与抓取模式不一致")
        return self


class GeneratedSpecResponse(WriteModel):
    spec: ExtractorSpec
    summary: Annotated[str, StringConstraints(min_length=1, max_length=512)]
    warnings: list[Annotated[str, StringConstraints(max_length=512)]] = Field(
        default_factory=list, max_length=8
    )
    suggested_title: Title


class ProbeResult(BaseModel):
    detected_kind: Literal["rss_available", "json_api", "html_dom", "js_render_likely"]
    status_code: int
    discovery: Discovery = Field(default_factory=Discovery)
    structure: str = ""


class PreviewSample(BaseModel):
    title: str
    published_at: datetime | None = None
    link: str | None = None
    body_excerpt: str = ""


class PreviewDiagnostics(BaseModel):
    items_matched: int
    items_parsed: int
    duration_ms: int
    warnings: list[str] = Field(default_factory=list)


class PreviewResult(BaseModel):
    samples: list[PreviewSample]
    diagnostics: PreviewDiagnostics


class StudioTurn(BaseModel):
    instruction: str | None = None
    summary: str


class StudioCreate(WriteModel):
    url: Url
    requirement: Instruction
    visibility: Visibility = "shared"
    credentials: SourceCredentials | None = None


class StudioRefine(WriteModel):
    instruction: Instruction | None = None
    spec: ExtractorSpec | None = None

    @model_validator(mode="after")
    def one_change(self):
        if (self.instruction is None) == (self.spec is None):
            raise ValueError("请选择对话微调或提交规范")
        return self


class StudioPreview(WriteModel):
    spec: ExtractorSpec | None = None


class StudioSave(WriteModel):
    title: Title
    visibility: Visibility
    fetch_interval_minutes: Interval = 30
    group_id: UUID | None = None


class StudioSessionView(BaseModel):
    id: UUID
    target_url: str | None
    visibility: Visibility
    forced_private: bool
    status: Literal["draft", "saved", "expired"]
    probe_result: ProbeResult
    current_spec: ExtractorSpec | None
    messages: list[StudioTurn]
    last_preview: PreviewResult | None
    suggested_title: str | None
    saved_source_id: UUID | None
    expires_at: datetime


class ExtractorSpecView(View):
    version: int
    is_active: bool
    origin: Origin
    parent_version: int | None
    change_summary: str | None
    spec_json: ExtractorSpec
    sample_preview_json: list[PreviewSample]
    diagnostics_json: dict
    created_at: datetime
