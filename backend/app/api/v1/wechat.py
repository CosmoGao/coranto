from uuid import UUID

from fastapi import APIRouter, Request, Response

from app.core.db import DB
from app.core.security import ReadSources, WriteSources
from app.schemas.wechat import WechatImportRequest, WechatImportResult
from app.services.wechat_import_service import import_status, recent_imports, submit_import

router = APIRouter(prefix="/wechat", tags=["wechat"])


@router.post(
    "/import-article",
    status_code=202,
    responses={200: {"model": WechatImportResult}},
    response_model_exclude_none=True,
)
@router.post(
    "/import",
    status_code=202,
    responses={200: {"model": WechatImportResult}},
    response_model_exclude_none=True,
)
async def import_article(
    data: WechatImportRequest, identity: WriteSources, db: DB, request: Request, response: Response
) -> WechatImportResult:
    result = await submit_import(
        db, request.app.state.settings, request.app.state.redis, identity.user.id, data
    )
    if result.duplicate:
        response.status_code = 200
    return result


@router.get("/imports")
async def list_imports(identity: ReadSources, db: DB) -> list[WechatImportResult]:
    return await recent_imports(db, identity.user.id)


@router.get("/imports/{job_id}")
async def read_import(job_id: UUID, identity: ReadSources, db: DB) -> WechatImportResult:
    return await import_status(db, identity.user.id, job_id)
