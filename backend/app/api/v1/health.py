import asyncio

from fastapi import APIRouter, Request
from sqlalchemy import text

from app.core.buildinfo import BuildInfo, get_build_info
from app.core.errors import AppError

router = APIRouter(tags=["health"])


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/version")
def version() -> BuildInfo:
    return get_build_info()


@router.get("/readyz")
async def readyz(request: Request) -> dict[str, str]:
    try:
        async with asyncio.timeout(4):
            async with request.app.state.engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
            if not await request.app.state.redis.ping():
                raise ConnectionError
    except Exception:
        raise AppError(503, "NOT_READY", "数据库或队列暂不可用。") from None
    return {"status": "ok"}
