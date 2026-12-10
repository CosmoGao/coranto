from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import StreamingResponse

from app.api.v1.oauth import reject_authorization
from app.core.db import DB
from app.core.errors import AppError
from app.core.security import Admin
from app.models.providers import LLMProvider
from app.schemas.ai import CLIAuthCallback, CLIAuthInput, CLIAuthStart
from app.services.ai.provider import get_provider

router = APIRouter(
    prefix="/llm-providers/{provider_id}/cli-auth", dependencies=[Depends(reject_authorization)]
)


async def get_cli_provider(db: DB, provider_id: UUID, *, for_update: bool = False):
    provider = await get_provider(db, provider_id, for_update=for_update)
    if provider.provider_type != "cli_native" or not provider.cli_engine:
        raise AppError(422, "CLI_PROVIDER_REQUIRED", "请选择原生 CLI 模型服务。")
    return provider


async def cli_provider(provider_id: UUID, _identity: Admin, db: DB):
    provider = await get_cli_provider(db, provider_id)
    # 状态探测和长连接期间释放数据库连接。
    await db.commit()
    return provider


Provider = Annotated[LLMProvider, Depends(cli_provider)]


async def locked_cli_provider(provider_id: UUID, _identity: Admin, db: DB):
    # 登录与注销持有该行直到 Runner 响应，避免与删除交错后重新生成凭据。
    return await get_cli_provider(db, provider_id, for_update=True)


LockedProvider = Annotated[LLMProvider, Depends(locked_cli_provider)]


def session_path(provider, session_id, suffix=""):
    binding = f"provider_id={provider.id}&engine={provider.cli_engine}"
    return f"/v1/auth/sessions/{session_id}{suffix}?{binding}"


@router.get("/status")
async def status(provider: Provider, request: Request):
    return await request.app.state.cli_runner.request(
        f"/v1/providers/{provider.id}/status?engine={provider.cli_engine}"
    )


@router.post("/sessions", status_code=201)
async def start(provider: LockedProvider, data: CLIAuthStart, request: Request):
    return await request.app.state.cli_runner.request(
        "/v1/auth/sessions",
        {
            "provider_id": str(provider.id),
            "engine": provider.cli_engine,
            "mode": data.mode,
        },
    )


async def event_stream(
    provider: Provider,
    session_id: UUID,
    request: Request,
    last_event_id: Annotated[int, Header(ge=0)] = 0,
):
    async with request.app.state.cli_runner.auth_events(
        session_path(provider, session_id, "/events"), last_event_id
    ) as events:
        yield events


@router.get("/sessions/{session_id}/events")
async def events(stream: Annotated[object, Depends(event_stream)]):
    return StreamingResponse(
        stream,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/sessions/{session_id}/input")
async def send(provider: Provider, session_id: UUID, data: CLIAuthInput, request: Request):
    return await request.app.state.cli_runner.request(
        session_path(provider, session_id, "/input"),
        {
            "key": data.key,
            "text": data.text.get_secret_value() if data.text else None,
        },
    )


@router.post("/sessions/{session_id}/callback")
async def callback(provider: Provider, session_id: UUID, data: CLIAuthCallback, request: Request):
    return await request.app.state.cli_runner.request(
        session_path(provider, session_id, "/callback"),
        {"callback_url": data.callback_url.get_secret_value()},
    )


@router.delete("/sessions/{session_id}")
async def close(provider: Provider, session_id: UUID, request: Request):
    return await request.app.state.cli_runner.request(
        session_path(provider, session_id), method="DELETE"
    )


@router.post("/logout")
async def logout(provider: LockedProvider, request: Request, db: DB):
    await request.app.state.cli_runner.logout(provider.id, provider.cli_engine)
    provider.credential_updated_at = datetime.now(UTC)
    await db.commit()
    return await status(provider, request)
