from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.schemas.accounts import InputModel
from app.schemas.reader import EnrichmentBatchEntry, EnrichmentBilledScope

QueueTaskType = Literal["enrich", "translate", "embed"]
QueueItemStatus = Literal["pending", "processing", "failed"]
QueueStatusFilter = Literal["all", "active", "pending", "processing", "failed"]
QueueState = Literal["queued", "waiting_slot", "waiting_enrichment", "processing", "failed"]
QueueProviderMode = Literal["cli_native", "openai_compatible", "unconfigured"]
QueueTargetLang = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16)
]


class QueueTypeCounts(BaseModel):
    pending: int = 0
    waiting_slot: int = 0
    processing: int = 0
    failed: int = 0
    active: int = 0


class QueueCounts(BaseModel):
    pending: int = 0
    waiting_slot: int = 0
    processing: int = 0
    failed: int = 0
    active: int = 0
    by_type: dict[QueueTaskType, QueueTypeCounts]


class QueueCLISlotStatus(BaseModel):
    available: bool
    global_active: int | None = None
    global_limit: int | None = None
    provider_active: int | None = None
    provider_limit: int | None = None
    degraded_reason: str | None = None


class QueueRuntimeStatus(BaseModel):
    provider_mode: QueueProviderMode
    embedding_configured: bool
    cli_slots: QueueCLISlotStatus | None = None


class ProcessingQueueSummary(BaseModel):
    counts: QueueCounts
    runtime: QueueRuntimeStatus
    can_write: bool


class ProcessingQueueItem(BaseModel):
    id: str
    task_type: QueueTaskType
    article_id: UUID
    article_title: str
    source_title: str
    article_accessible: bool
    target_lang: str | None = None
    status: QueueItemStatus
    queue_state: QueueState
    billed_scope: EnrichmentBilledScope
    retry_billed_scope: EnrichmentBilledScope | None = None
    failure_version: UUID | None = None
    waiting_since: datetime | None = None
    defer_count: int = 0
    error_code: str | None = None
    error_message: str | None = None
    can_retry: bool = False
    can_cancel: bool = False
    action_hint: str | None = None
    created_at: datetime
    updated_at: datetime


class ProcessingQueueBatchEntry(EnrichmentBatchEntry):
    article_accessible: bool = False


class ProcessingQueueBatchView(BaseModel):
    batch_id: UUID
    target_lang: str
    created_at: datetime
    queued: int
    remaining: int
    succeeded: int
    failed: int
    skipped: int
    cancelled: int = 0
    entries: list[ProcessingQueueBatchEntry]


class ProcessingQueueBatchList(BaseModel):
    items: list[ProcessingQueueBatchView]


class QueueTaskRef(InputModel):
    task_type: QueueTaskType
    article_id: UUID
    target_lang: QueueTargetLang | None = None
    failure_version: UUID | None = None

    @model_validator(mode="after")
    def validate_target_lang(self):
        if self.task_type == "embed":
            if self.target_lang is not None:
                raise ValueError("向量化任务不需要目标语言参数")
        elif not self.target_lang:
            raise ValueError("摘要和翻译任务必须提供目标语言")
        return self


class ProcessingQueueRetryRequest(InputModel):
    items: Annotated[list[QueueTaskRef], Field(min_length=1, max_length=100)]


class QueueRetryItemResult(BaseModel):
    task_type: QueueTaskType
    article_id: UUID
    target_lang: str | None = None
    outcome: Literal["queued", "skipped"]
    billed_scope: EnrichmentBilledScope | None = None
    reason_code: str | None = None
    reason_message: str | None = None


class ProcessingQueueRetryResponse(BaseModel):
    queued: int
    skipped: int
    user_billed: int
    shared_billed: int
    batch_ids: list[UUID] = Field(default_factory=list)
    results: list[QueueRetryItemResult]


class ProcessingQueueRetryFailedRequest(InputModel):
    task_type: QueueTaskType | None = None


class QueueRetryFailedTypeBreakdown(BaseModel):
    total_failed: int = 0
    eligible: int = 0
    user_billed: int = 0
    shared_billed: int = 0
    skipped_permission: int = 0
    skipped_unavailable: int = 0


class ProcessingQueueRetryFailedPreview(BaseModel):
    total_failed: int = 0
    eligible: int = 0
    capped_limit: int = 500
    truncated: bool = False
    user_billed: int = 0
    shared_billed: int = 0
    skipped_permission: int = 0
    skipped_unavailable: int = 0
    by_type: dict[QueueTaskType, QueueRetryFailedTypeBreakdown]


class ProcessingQueueRetryFailedResponse(BaseModel):
    queued: int
    skipped: int
    skipped_permission: int
    skipped_unavailable: int
    skipped_quota: int = 0
    user_billed: int
    shared_billed: int
    capped_limit: int = 500
    truncated: bool = False
    batch_ids: list[UUID] = Field(default_factory=list)


class ProcessingQueueCancelRequest(InputModel):
    items: Annotated[list[QueueTaskRef], Field(min_length=1, max_length=100)]


class QueueCancelItemResult(BaseModel):
    task_type: QueueTaskType
    article_id: UUID
    target_lang: str | None = None
    outcome: Literal["cancelled", "skipped"]
    reason_code: str | None = None
    reason_message: str | None = None


class ProcessingQueueCancelResponse(BaseModel):
    cancelled: int
    skipped: int
    results: list[QueueCancelItemResult]
