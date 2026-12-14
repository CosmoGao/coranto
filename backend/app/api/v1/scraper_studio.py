from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Request
from redis.exceptions import RedisError

from app.core.db import DB
from app.core.errors import AppError
from app.core.security import RATE_LIMIT_SCRIPT, Identity, ReadSources, WriteSources
from app.schemas.scraper import (
    ExtractorSpecView,
    PreviewResult,
    StudioCapabilities,
    StudioCreate,
    StudioPreview,
    StudioRefine,
    StudioSave,
    StudioSessionView,
)
from app.schemas.sources import SourceView
from app.services import scraper_studio_service as studio
from app.services.ai.cli_runner_client import app_cli_runner
from app.services.source_service import commit_conflict, source_view
from app.services.system_settings_service import global_auto_enrich
from app.workers.jobs import enqueue_due

router = APIRouter(prefix="/sources", tags=["scraper-studio"])
STUDIO_LIMIT = 20
STUDIO_WINDOW = 60


async def _limit_studio(request: Request, user_id: UUID) -> None:
    try:
        count = await request.app.state.redis.eval(
            RATE_LIMIT_SCRIPT, 1, f"coranto:scraper-studio:{user_id}", STUDIO_WINDOW
        )
    except RedisError:
        raise AppError(503, "SERVICE_UNAVAILABLE", "工作室限频服务暂不可用，请稍后重试。") from None
    if count > STUDIO_LIMIT:
        raise AppError(
            429,
            "RATE_LIMITED",
            "试跑或嗅探请求过于频繁，请稍后重试。",
            headers={"Retry-After": str(STUDIO_WINDOW)},
        )


@router.get("/studio/capabilities")
async def capabilities(request: Request, identity: WriteSources) -> StudioCapabilities:
    return await request.app.state.sandbox.capabilities()


@router.post("/studio/sessions", status_code=201)
async def create_session(
    data: StudioCreate, db: DB, identity: WriteSources, request: Request
) -> StudioSessionView:
    await _limit_studio(request, identity.user.id)
    session = await studio.create_session(db, identity.user.id, request.app.state.settings, data)
    await db.commit()
    return studio.session_view(session)


@router.get("/studio/sessions/{session_id}")
async def read_session(session_id: UUID, db: DB, identity: WriteSources) -> StudioSessionView:
    return studio.session_view(await studio.require_session(db, identity.user.id, session_id))


async def _generate_or_refine(
    session_id: UUID, db: DB, identity: Identity, request: Request, data: StudioRefine | None = None
) -> StudioSessionView:
    await _limit_studio(request, identity.user.id)
    session = await studio.require_session(db, identity.user.id, session_id, lock=True)
    state = request.app.state
    await studio.generate_or_refine(
        db,
        state.sessions,
        state.settings,
        session,
        data,
        runner=app_cli_runner(state),
        redis=state.redis,
    )
    await db.commit()
    return studio.session_view(session)


@router.post("/studio/sessions/{session_id}/probe-sandbox")
async def probe_sandbox(
    session_id: UUID, db: DB, identity: WriteSources, request: Request
) -> StudioSessionView:
    await _limit_studio(request, identity.user.id)
    session = await studio.require_session(db, identity.user.id, session_id, lock=True)
    await studio.reprobe_sandbox(request.app.state.settings, session)
    await db.commit()
    return studio.session_view(session)


@router.post("/studio/sessions/{session_id}/generate")
async def generate(
    session_id: UUID, db: DB, identity: WriteSources, request: Request
) -> StudioSessionView:
    return await _generate_or_refine(session_id, db, identity, request)


@router.post("/studio/sessions/{session_id}/refine")
async def refine(
    session_id: UUID, data: StudioRefine, db: DB, identity: WriteSources, request: Request
) -> StudioSessionView:
    return await _generate_or_refine(session_id, db, identity, request, data)


@router.post("/studio/sessions/{session_id}/preview")
async def preview(
    session_id: UUID,
    db: DB,
    identity: WriteSources,
    request: Request,
    data: StudioPreview | None = None,
) -> PreviewResult:
    await _limit_studio(request, identity.user.id)
    session = await studio.require_session(db, identity.user.id, session_id, lock=True)
    result = await studio.preview_session(
        request.app.state.settings, session, data.spec if data else None
    )
    await db.commit()
    return result


@router.post("/studio/sessions/{session_id}/save", status_code=201)
async def save(
    session_id: UUID, data: StudioSave, db: DB, identity: WriteSources, request: Request
) -> SourceView:
    session = await studio.require_session(db, identity.user.id, session_id, lock=True)
    source, subscription = await studio.save_session(db, request.app.state.settings, session, data)
    await commit_conflict(db, "信息源或订阅分组已变更，请重试。")
    await enqueue_due(request.app.state.redis, [source])
    return source_view(source, subscription, await global_auto_enrich(db))


@router.get("/{source_id}/extractor-specs")
async def versions(source_id: UUID, db: DB, identity: ReadSources) -> list[ExtractorSpecView]:
    return await studio.list_versions(db, identity.user.id, source_id)


@router.post("/{source_id}/extractor-specs/{version}/rollback")
async def rollback(
    source_id: UUID,
    version: Annotated[int, Path(ge=1, lt=2**31)],
    db: DB,
    identity: WriteSources,
    request: Request,
) -> ExtractorSpecView:
    source, row = await studio.rollback_version(db, identity, source_id, version)
    await commit_conflict(db, "抓取规范已变更，请重试。")
    await enqueue_due(request.app.state.redis, [source], spec_version=row.version)
    return ExtractorSpecView.model_validate(row)
