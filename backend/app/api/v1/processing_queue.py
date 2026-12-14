from typing import Annotated

from fastapi import APIRouter, Body, Query, Request

from app.core.db import DB
from app.core.errors import AppError
from app.core.security import Identity, ReadArticles, WriteArticles
from app.schemas.processing_queue import (
    ProcessingQueueBatchList,
    ProcessingQueueCancelRequest,
    ProcessingQueueCancelResponse,
    ProcessingQueueItem,
    ProcessingQueueRetryFailedPreview,
    ProcessingQueueRetryFailedRequest,
    ProcessingQueueRetryFailedResponse,
    ProcessingQueueRetryRequest,
    ProcessingQueueRetryResponse,
    ProcessingQueueSummary,
    QueueStatusFilter,
    QueueTaskType,
)
from app.schemas.sources import Page
from app.services.ai.cli_runner_client import app_cli_runner
from app.services.ai.quota import Quota
from app.services.processing_queue_service import (
    cancel_processing_queue_items,
    get_processing_queue_summary,
    list_processing_queue_batches,
    list_processing_queue_items,
    preview_retry_failed_items,
    retry_all_failed_items,
    retry_processing_queue_items,
)

router = APIRouter(prefix="/processing-queue", tags=["processing-queue"])


def _can_write(identity: Identity) -> bool:
    return identity.auth_type == "session" or "write:articles" in identity.scopes


@router.get("/summary")
async def summary(identity: ReadArticles, db: DB, request: Request) -> ProcessingQueueSummary:
    state = request.app.state
    return await get_processing_queue_summary(
        db,
        state.redis,
        app_cli_runner(state),
        identity.user,
        can_write=_can_write(identity),
    )


@router.get("/items")
async def items(
    identity: ReadArticles,
    db: DB,
    request: Request,
    task_type: QueueTaskType | None = None,
    status: QueueStatusFilter = "all",
    page: Annotated[int, Query(ge=1, le=2**31 - 1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Page[ProcessingQueueItem]:
    if page_size not in (20, 50, 100):
        raise AppError(422, "VALIDATION_ERROR", "每页条数须为 20、50 或 100。")
    return await list_processing_queue_items(
        db,
        request.app.state.redis,
        identity.user,
        task_type=task_type,
        status_filter=status,
        page=page,
        page_size=page_size,
        can_write=_can_write(identity),
    )


@router.get("/batches")
async def batches(
    identity: ReadArticles,
    db: DB,
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
) -> ProcessingQueueBatchList:
    return await list_processing_queue_batches(db, identity.user, limit=limit)


@router.post("/retry", status_code=202)
async def retry(
    data: ProcessingQueueRetryRequest,
    identity: WriteArticles,
    db: DB,
    request: Request,
) -> ProcessingQueueRetryResponse:
    state = request.app.state
    return await retry_processing_queue_items(
        db,
        state.redis,
        identity.user,
        Quota(state.sessions, state.settings),
        data.items,
    )


@router.post("/retry-failed/preview")
async def retry_failed_preview(
    identity: ReadArticles,
    db: DB,
    data: Annotated[
        ProcessingQueueRetryFailedRequest,
        Body(default_factory=ProcessingQueueRetryFailedRequest),
    ],
) -> ProcessingQueueRetryFailedPreview:
    return await preview_retry_failed_items(db, identity.user, task_type=data.task_type)


@router.post("/retry-failed", status_code=202)
async def retry_failed(
    identity: WriteArticles,
    db: DB,
    request: Request,
    data: Annotated[
        ProcessingQueueRetryFailedRequest,
        Body(default_factory=ProcessingQueueRetryFailedRequest),
    ],
) -> ProcessingQueueRetryFailedResponse:
    state = request.app.state
    return await retry_all_failed_items(
        db,
        state.redis,
        identity.user,
        Quota(state.sessions, state.settings),
        task_type=data.task_type,
    )


@router.post("/cancel")
async def cancel(
    data: ProcessingQueueCancelRequest,
    identity: WriteArticles,
    db: DB,
    request: Request,
) -> ProcessingQueueCancelResponse:
    return await cancel_processing_queue_items(
        db, request.app.state.redis, identity.user, data.items
    )
