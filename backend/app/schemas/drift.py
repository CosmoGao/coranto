from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, JsonValue, StringConstraints

from app.schemas.scraper import ExtractorSpec, PreviewSample
from app.schemas.sources import (
    DriftAlertSummary,
    DriftState,
    Health,
    JobRunView,
    SourceType,
    View,
    WriteModel,
)

Version = Annotated[int, Field(strict=True, ge=1, lt=2**31)]
Summary = Annotated[str, StringConstraints(min_length=1, max_length=2000)]
ChangeSummary = Annotated[str, StringConstraints(max_length=512)]


class SpecChange(View):
    path: str
    op: Literal["add", "remove", "replace"]
    old_value: JsonValue
    new_value: JsonValue


class DriftRepairOutput(WriteModel):
    diagnosis_summary: Summary
    can_repair_declaratively: bool
    proposed_spec: ExtractorSpec | None
    change_summary: ChangeSummary
    warnings: list[ChangeSummary] = Field(max_length=8)


class DriftAlertView(DriftAlertSummary):
    source_id: UUID
    metrics_json: dict
    diagnosis_summary: str | None
    change_summary: str | None
    warnings: list[str]
    studio_url: str | None
    proposed_spec: ExtractorSpec | None
    spec_diff: list[SpecChange]
    preview_samples: list[PreviewSample]
    proposed_from_version: int | None
    applied_spec_version: int | None
    created_at: datetime
    updated_at: datetime
    diagnosed_at: datetime | None
    resolved_at: datetime | None


class SourceHealthDetail(View):
    source_id: UUID
    source_title: str
    source_type: SourceType
    health_status: Health
    drift_state: DriftState
    baseline_parse_rate: float | None
    last_parse_rate: float | None
    consecutive_failures: int
    consecutive_empty_runs: int
    job_runs: list[JobRunView]
    drift_alert: DriftAlertView | None
    active_spec_version: int | None
    can_repair: bool


class ApplyRepair(WriteModel):
    alert_id: UUID
    expected_from_version: Version | None = None
    expected_diagnosed_at: datetime | None = None
