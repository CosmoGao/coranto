from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import StreamingResponse

from app.core.db import DB
from app.core.errors import AppError
from app.core.security import ReadReports, WriteReports
from app.models.reports import ReportTemplate
from app.schemas.reports import (
    ReportCreate,
    ReportCreated,
    ReportDetail,
    ReportListItem,
    ReportStatus,
    TemplateCreate,
    TemplatePatch,
    TemplateView,
)
from app.schemas.schedules import DeliverRequest, DeliveryView
from app.schemas.sources import Page
from app.services.ai.quota import Quota
from app.services.report_service import (
    cancel_report,
    claim_report,
    create_report,
    edit_template,
    enqueue_report_generation,
    get_report,
    get_template,
    list_reports,
    markdown_export,
    remove_report,
    report_detail,
    templates_query,
)
from app.services.report_stream import report_events, signal_cancel
from app.services.schedule_service import deliver_manually, enqueue_delivery, list_deliveries

router = APIRouter(tags=["reports"])


@router.get("/report-templates")
async def templates(identity: ReadReports, db: DB) -> list[TemplateView]:
    query = templates_query(identity.user.id).order_by(
        ReportTemplate.is_system.desc(), ReportTemplate.created_at, ReportTemplate.id
    )
    return [TemplateView.model_validate(template) for template in await db.scalars(query)]


@router.get("/report-templates/{template_id}")
async def template_detail(template_id: UUID, identity: ReadReports, db: DB) -> TemplateView:
    return TemplateView.model_validate(await get_template(db, identity.user.id, template_id))


@router.post("/report-templates", status_code=201)
async def add_template(data: TemplateCreate, identity: WriteReports, db: DB) -> TemplateView:
    template = ReportTemplate(user_id=identity.user.id, **data.model_dump())
    db.add(template)
    await db.commit()
    return TemplateView.model_validate(template)


@router.patch("/report-templates/{template_id}")
async def update_template(
    template_id: UUID, data: TemplatePatch, identity: WriteReports, db: DB
) -> TemplateView:
    return TemplateView.model_validate(await edit_template(db, identity.user.id, template_id, data))


@router.delete("/report-templates/{template_id}", status_code=204)
async def delete_template(template_id: UUID, identity: WriteReports, db: DB) -> None:
    await edit_template(db, identity.user.id, template_id, None)


@router.post("/reports", status_code=201)
async def add_report(
    request: Request, data: ReportCreate, identity: WriteReports, db: DB
) -> ReportCreated:
    state = request.app.state
    created = await create_report(
        db, identity.user, state.settings, Quota(state.sessions, state.settings), data
    )
    if data.execution_mode == "async":
        await enqueue_report_generation(state.redis, created.id)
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
    report, citations, generation = await claim_report(
        db, identity.user, report_id, state.settings, Quota(state.sessions, state.settings)
    )
    return StreamingResponse(
        report_events(state.sessions, state.redis, report, citations, generation),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/reports/{report_id}/cancel")
async def cancel(
    report_id: UUID, request: Request, identity: WriteReports, db: DB
) -> dict[str, ReportStatus]:
    report = await cancel_report(db, identity.user.id, report_id)
    await signal_cancel(request.app.state.redis, report_id)
    return {"status": report.status}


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
