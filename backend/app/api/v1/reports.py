from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import StreamingResponse

from app.core.db import DB
from app.core.errors import AppError
from app.core.security import ReadReports, WriteReports
from app.schemas.reports import (
    ReportCreate,
    ReportCreated,
    ReportDetail,
    ReportListItem,
    ReportRetry,
    ReportStatus,
    TemplateCreate,
    TemplatePatch,
    TemplateView,
)
from app.schemas.schedules import DeliverRequest, DeliveryView
from app.schemas.sources import Page
from app.services import report_service
from app.services.ai.quota import Quota
from app.services.report_service import (
    cancel_report,
    create_report,
    enqueue_report_generation,
    get_report,
    get_template_view,
    list_reports,
    list_templates,
    markdown_export,
    remove_report,
    report_detail,
    retry_report,
    snapshots_for_report,
)
from app.services.report_stream import report_events, signal_cancel
from app.services.schedule_service import deliver_manually, enqueue_delivery, list_deliveries

router = APIRouter(tags=["reports"])


@router.get("/report-templates")
async def templates(identity: ReadReports, db: DB) -> list[TemplateView]:
    return await list_templates(db, identity.user)


@router.get("/report-templates/{template_id}")
async def template_detail(template_id: UUID, identity: ReadReports, db: DB) -> TemplateView:
    return await get_template_view(db, identity.user, template_id)


@router.post("/report-templates", status_code=201)
async def add_template(data: TemplateCreate, identity: WriteReports, db: DB) -> TemplateView:
    return await report_service.add_template(db, identity.user, data)


@router.patch("/report-templates/{template_id}")
async def update_template(
    template_id: UUID, data: TemplatePatch, identity: WriteReports, db: DB
) -> TemplateView:
    return await report_service.edit_template(db, identity.user, template_id, data)


@router.delete("/report-templates/{template_id}", status_code=204)
async def delete_template(template_id: UUID, identity: WriteReports, db: DB) -> None:
    await report_service.delete_template(db, identity.user, template_id)


@router.post("/report-templates/{template_id}/fork", status_code=201)
async def fork_template(template_id: UUID, identity: WriteReports, db: DB) -> TemplateView:
    return await report_service.fork_template(db, identity.user, template_id)


@router.post("/reports", status_code=201)
async def add_report(
    request: Request, data: ReportCreate, identity: WriteReports, db: DB
) -> ReportCreated:
    state = request.app.state
    created = await create_report(
        db, identity.user, state.settings, Quota(state.sessions, state.settings), data
    )
    await db.commit()
    await enqueue_report_generation(state.redis, created.id, created.generation_attempt)
    return created


@router.get("/reports")
async def reports(
    identity: ReadReports,
    db: DB,
    page: Annotated[int, Query(ge=1, le=2**31 - 1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Page[ReportListItem]:
    if page_size not in (20, 50, 100):
        raise AppError(422, "VALIDATION_ERROR", "每页条数须为 20、50 或 100。")
    return await list_reports(db, identity.user.id, page, page_size)


@router.get("/reports/{report_id}")
async def detail(report_id: UUID, identity: ReadReports, db: DB) -> ReportDetail:
    return await report_detail(db, identity.user.id, report_id)


@router.get("/reports/{report_id}/stream")
async def stream(
    report_id: UUID, request: Request, identity: WriteReports, db: DB
) -> StreamingResponse:
    state = request.app.state
    report = await get_report(db, identity.user.id, report_id, expire=False)
    citations, _ = await snapshots_for_report(db, report)
    await db.commit()
    return StreamingResponse(
        report_events(state.sessions, state.redis, report, citations),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/reports/{report_id}/cancel")
async def cancel(
    report_id: UUID,
    request: Request,
    identity: WriteReports,
    db: DB,
    generation_attempt: Annotated[int, Query(ge=1, le=2**31 - 1)] = 1,
) -> dict[str, ReportStatus]:
    report = await cancel_report(db, identity.user.id, report_id, generation_attempt)
    await signal_cancel(request.app.state.redis, report_id, generation_attempt)
    return {"status": report.status}


@router.post("/reports/{report_id}/retry", status_code=202)
async def retry_generation(
    report_id: UUID, data: ReportRetry, request: Request, identity: WriteReports, db: DB
) -> ReportCreated:
    state = request.app.state
    created = await retry_report(
        db,
        identity.user,
        report_id,
        data.generation_attempt,
        state.settings,
        Quota(state.sessions, state.settings),
    )
    await enqueue_report_generation(state.redis, created.id, created.generation_attempt)
    return created


@router.get("/reports/{report_id}/export")
async def export(
    report_id: UUID, identity: ReadReports, db: DB, format: Literal["markdown"] = "markdown"
) -> Response:
    report = await report_detail(db, identity.user.id, report_id)
    if report.status != "completed":
        raise AppError(409, "CONFLICT", "报告完成后才能导出 Markdown。")
    return Response(
        markdown_export(report),
        media_type="text/markdown",
        headers={
            "Content-Disposition": f'attachment; filename="report-{report_id}.md"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/reports/{report_id}", status_code=204)
async def delete_report(report_id: UUID, identity: WriteReports, db: DB) -> None:
    await remove_report(db, identity.user.id, report_id)


@router.get("/reports/{report_id}/deliveries")
async def report_deliveries(
    report_id: UUID,
    identity: ReadReports,
    db: DB,
    page: Annotated[int, Query(ge=1, le=2**31 - 1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Page[DeliveryView]:
    await get_report(db, identity.user.id, report_id)
    return await list_deliveries(db, identity.user.id, page, page_size, report_id=report_id)


@router.post("/reports/{report_id}/deliver", status_code=202)
async def deliver_report(
    report_id: UUID, data: DeliverRequest, identity: WriteReports, db: DB, request: Request
) -> list[DeliveryView]:
    rows = await deliver_manually(db, identity.user.id, report_id, data.channel_ids)
    for row in rows:
        await enqueue_delivery(request.app.state.redis, row.id, row.attempt, row.next_retry_at)
    return [DeliveryView.model_validate(row) for row in rows]
