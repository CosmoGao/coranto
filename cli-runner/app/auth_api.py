import os
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.adapters import Engine
from app.auth_sessions import AuthSessions, Session
from app.output import RunnerError

sessions = AuthSessions()


def require_configured_token():
    if not os.getenv("CORANTO_CLI_RUNNER_TOKEN"):
        raise RunnerError("CLI_RUNNER_UNAVAILABLE")


router = APIRouter(prefix="/auth/sessions", dependencies=[Depends(require_configured_token)])


class Start(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider_id: UUID
    engine: Engine
    mode: Literal["device", "oauth", "callback", "authorization_code"] | None = None


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: Literal["enter", "up", "down", "tab", "escape", "ctrl_c"] | None = None
    text: SecretStr | None = Field(None, max_length=2048)


class Callback(BaseModel):
    model_config = ConfigDict(extra="forbid")
    callback_url: SecretStr = Field(max_length=8192)


def bound(session_id: UUID, provider_id: UUID, engine: Engine):
    return sessions.get(session_id, provider_id, engine)


@router.post("", status_code=201)
async def start(data: Start):
    return (await sessions.start(data.provider_id, data.engine, data.mode)).view()


@router.get("/{session_id}/events")
async def events(
    session: Annotated[Session, Depends(bound)], last_event_id: Annotated[int, Header(ge=0)] = 0
):
    return StreamingResponse(
        session.events(last_event_id),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"},
    )


@router.post("/{session_id}/input")
async def send(data: Input, session: Annotated[Session, Depends(bound)]):
    if (data.key is None) == (data.text is None):
        raise RunnerError("CLI_INPUT_REJECTED")
    await session.input(data.key, data.text.get_secret_value() if data.text else None)
    return {"ok": True}


@router.post("/{session_id}/callback")
async def callback(data: Callback, session: Annotated[Session, Depends(bound)]):
    return await session.callback(data.callback_url.get_secret_value())


@router.delete("/{session_id}")
async def close(session: Annotated[Session, Depends(bound)]):
    sessions.remove(session)
    return {"ok": True}
