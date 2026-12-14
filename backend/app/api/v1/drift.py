from uuid import UUID

from fastapi import APIRouter, Request
from sqlalchemy import func, select

from app.api.v1.sources import PageNumber, PageSize
from app.core.db import DB
from app.core.security import ReadSources, WriteSources
from app.models.sources import Source, SourceDriftAlert
from app.schemas.drift import ApplyRepair, DriftAlertView, SourceHealthDetail
from app.schemas.sources import DriftStatus, Page, WriteModel
from app.services import drift_service as service
from app.services.ai.cli_runner_client import app_cli_runner
from app.services.source_service import commit_conflict, source_rows
from app.workers.jobs import enqueue_due

router = APIRouter(tags=["drift"])


class DismissAlert(WriteModel):
    alert_id: UUID


@router.get("/drift-alerts")
async def list_alerts(
    db: DB,
    identity: ReadSources,
    status: DriftStatus | None = None,
    page: PageNumber = 1,
    page_size: PageSize = 20,
) -> Page[DriftAlertView]:
    subscribed = source_rows(identity.user.id).with_only_columns(Source.id)
    query = select(SourceDriftAlert).where(SourceDriftAlert.source_id.in_(subscribed))
    if status is not None:
        query = query.where(SourceDriftAlert.status == status)
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = await db.scalars(
        query.order_by(SourceDriftAlert.created_at.desc(), SourceDriftAlert.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return Page(
        items=[service.alert_view(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
        has_next=page * page_size < total,
    )


@router.get("/sources/{source_id}/health")
async def source_health(source_id: UUID, db: DB, identity: ReadSources) -> SourceHealthDetail:
    return await service.health_detail(db, source_id, identity.user)


@router.post("/sources/{source_id}/drift/diagnose")
async def diagnose(
    source_id: UUID, db: DB, identity: WriteSources, request: Request
) -> DriftAlertView:
    state = request.app.state
    alert = await service.diagnose(
        db,
        state.sessions,
        state.settings,
        source_id,
        identity.user,
        runner=app_cli_runner(state),
        redis=state.redis,
    )
    await commit_conflict(db, "告警或生效规范已变更，请重新诊断。")
    return service.alert_view(alert)


@router.post("/sources/{source_id}/drift/apply")
async def apply_repair(
    source_id: UUID, data: ApplyRepair, db: DB, identity: WriteSources, request: Request
) -> DriftAlertView:
    state = request.app.state
    source, alert = await service.apply_repair(db, state.settings, source_id, identity.user, data)
    await commit_conflict(db, "生效规范已变更，请重新诊断。")
    await enqueue_due(state.redis, [source], spec_version=alert.applied_spec_version)
    return service.alert_view(alert)


@router.post("/sources/{source_id}/drift/dismiss")
async def dismiss(
    source_id: UUID, db: DB, identity: WriteSources, data: DismissAlert | None = None
) -> DriftAlertView:
    alert = await service.dismiss(db, source_id, identity.user, data.alert_id if data else None)
    await db.commit()
    return service.alert_view(alert)
