from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import StreamingResponse
from uuid6 import uuid7

from app.api.v1.oauth import reject_authorization
from app.core.db import DB
from app.core.errors import AppError
from app.core.security import Admin
from app.models.providers import LLMProvider
from app.schemas.ai import (
    CLIAuthCallback,
    CLIAuthInput,
    CLIAuthStart,
    CLISetupCreate,
    CLIStagingView,
)
from app.services.ai.provider import get_provider

router = APIRouter(
    prefix="/llm-providers/{provider_id}/cli-auth", dependencies=[Depends(reject_authorization)]
)


@dataclass(frozen=True)
class CLITarget:
    provider: LLMProvider
    engine: str
    staging_id: UUID | None = None

    @property
    def id(self):
        return self.staging_id or self.provider.id

    @property
    def query(self):
        return f"engine={self.engine}" + ("&staged=true" if self.staging_id else "")

    def path(self, operation):
        return f"/v1/providers/{self.id}/{operation}?{self.query}"


def staging_key(staging_id):
    return f"coranto:cli_staging:{staging_id}"


async def get_staging(request, provider_id, staging_id):
    key = staging_key(staging_id)
    redis = request.app.state.redis
    raw = await redis.get(key)
    if not raw:
        return None
    binding = CLIStagingView.model_validate_json(raw)
    if binding.provider_id != provider_id or binding.staging_id != staging_id:
        raise AppError(422, "CLI_PROVIDER_REQUIRED", "临时登录与当前服务不匹配。")
    return binding if await redis.expire(key, 3600) else None


async def resolve_cli_target(provider, request, staging_id):
    if staging_id:
        binding = await get_staging(request, provider.id, staging_id)
        if not binding:
            raise AppError(401, "CLI_AUTH_REQUIRED", "临时登录已过期，请重新连接。")
        return CLITarget(provider, binding.cli_engine, staging_id)
    if provider.provider_type != "cli_native" or not provider.cli_engine:
        raise AppError(422, "CLI_PROVIDER_REQUIRED", "请选择原生 CLI 模型服务。")
    return CLITarget(provider, provider.cli_engine)


@router.post("/staging", status_code=201)
async def create_staging(
    provider_id: UUID, data: CLISetupCreate, _identity: Admin, db: DB, request: Request
) -> CLIStagingView:
    provider = await get_provider(db, provider_id, lock=True)
    if provider.cli_engine == data.cli_engine:
        raise AppError(422, "VALIDATION_ERROR", "当前引擎可以直接登录。")
    binding = CLIStagingView(
        staging_id=uuid7(), provider_id=provider_id, cli_engine=data.cli_engine
    )
    await request.app.state.redis.set(
        staging_key(binding.staging_id), binding.model_dump_json(), ex=3600
    )
    return binding


@router.delete("/staging/{staging_id}", status_code=204)
async def discard_staging(
    provider_id: UUID, staging_id: UUID, _identity: Admin, db: DB, request: Request
) -> None:
    await get_provider(db, provider_id, lock=True)
    if binding := await get_staging(request, provider_id, staging_id):
        await request.app.state.cli_runner.logout(staging_id, binding.cli_engine, staged=True)
        await request.app.state.redis.delete(staging_key(staging_id))


async def cli_provider(
    provider_id: UUID, _identity: Admin, db: DB, request: Request, staging_id: UUID | None = None
):
    provider = await get_provider(db, provider_id)
    await db.commit()
    return await resolve_cli_target(provider, request, staging_id)


Provider = Annotated[CLITarget, Depends(cli_provider)]


async def locked_cli_provider(
    provider_id: UUID, _identity: Admin, db: DB, request: Request, staging_id: UUID | None = None
):
    provider = await get_provider(db, provider_id, lock=True)
    return await resolve_cli_target(provider, request, staging_id)


LockedProvider = Annotated[CLITarget, Depends(locked_cli_provider)]


def session_path(provider, session_id, suffix=""):
    return f"/v1/auth/sessions/{session_id}{suffix}?provider_id={provider.id}&{provider.query}"


@router.get("/status")
async def status(provider: Provider, request: Request):
    return await request.app.state.cli_runner.request(provider.path("status"))


@router.post("/sessions", status_code=201)
async def start(provider: LockedProvider, data: CLIAuthStart, request: Request):
    return await request.app.state.cli_runner.request(
        "/v1/auth/sessions",
        {
            "provider_id": str(provider.id),
            "engine": provider.engine,
            "staged": bool(provider.staging_id),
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
    await request.app.state.cli_runner.logout(
        provider.id, provider.engine, staged=bool(provider.staging_id)
    )
    if not provider.staging_id:
        provider.provider.credential_updated_at = datetime.now(UTC)
    await db.commit()
    return await status(provider, request)
