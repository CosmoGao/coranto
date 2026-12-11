import asyncio
import hmac
import json
import os
import shutil
from contextlib import aclosing, asynccontextmanager, suppress
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse

from app.adapters import ADAPTER_REGISTRY, Command, Engine, Execute, model_names
from app.auth_api import router as auth_router
from app.auth_api import sessions
from app.executor import (
    STATUSES,
    capacity,
    capture,
    codex_model_names,
    execute,
    inspect_binary,
    is_authenticated,
    workspace,
)
from app.output import AUTH_ERROR, RunnerError, clean


@asynccontextmanager
async def lifespan(app):
    try:
        yield
    finally:
        pending = list(sessions.sessions.values())
        for session in pending:
            sessions.remove(session)
        await asyncio.gather(*(s.task for s in pending), return_exceptions=True)


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def authorize(x_cli_runner_token: Annotated[str, Header()] = ""):
    token = os.getenv("CORANTO_CLI_RUNNER_TOKEN", "")
    if not token.strip():
        raise RunnerError("CLI_RUNNER_UNAVAILABLE")
    if not hmac.compare_digest(token.encode(), x_cli_runner_token.encode()):
        raise HTTPException(403)


router = APIRouter(prefix="/v1", dependencies=[Depends(authorize)])


@app.exception_handler(RequestValidationError)
async def invalid(request, error):
    return JSONResponse({"code": "INVALID_REQUEST"}, status_code=422)


@app.exception_handler(RunnerError)
async def failure(request, error):
    return JSONResponse({"code": error.code}, status_code=STATUSES[error.code])


@app.get("/healthz")
async def health():
    return {"status": "ok"}


@router.get("/capabilities")
async def capabilities():
    async def info(engine, adapter):
        version = await inspect_binary(adapter)
        return dict(
            engine=engine,
            display_name=adapter.display_name,
            binary_name=adapter.binary,
            installed=bool(version),
            version=version,
            auth_modes=adapter.auth_modes,
            suggested_models=adapter.models,
        )

    return {"engines": await asyncio.gather(*(info(k, v) for k, v in ADAPTER_REGISTRY.items()))}


@router.get("/providers/{provider_id}/status")
async def status(provider_id: UUID, engine: Engine):
    adapter = ADAPTER_REGISTRY[engine]
    version = await inspect_binary(adapter)
    authenticated = False
    if version:
        async with capacity.slot(provider_id, 1):
            with workspace(provider_id, adapter) as (run, home, env):
                authenticated = await is_authenticated(engine, run, home, env)
    return dict(
        installed=bool(version),
        version=version,
        authenticated=authenticated,
        account_hint=None,
        detail=None,
    )


@router.get("/providers/{provider_id}/models")
async def models(provider_id: UUID, engine: Engine):
    adapter = ADAPTER_REGISTRY[engine]
    if engine == "codex":
        async with capacity.slot(provider_id, 1):
            with workspace(provider_id, adapter) as (run, home, env):
                return {"models": await codex_model_names(run, home, env)}
    names = list(adapter.models)
    if adapter.status_args == ("models",):
        async with capacity.slot(provider_id, 1):
            with workspace(provider_id, adapter) as (run, _, env):
                try:
                    rc, output = await capture(Command([adapter.binary, "models"]), run, env)
                    if rc == 0 and not AUTH_ERROR.search(output.encode()):
                        names.extend(
                            name for name in model_names(output) if clean(name) == name
                        )
                except RunnerError:
                    pass
    return {"models": list(dict.fromkeys(names))}


@router.post("/providers/{provider_id}/logout")
async def logout(provider_id: UUID, engine: Engine):
    async with sessions.lock:
        try:
            await sessions.close_provider(provider_id)
            return await clear_credentials(provider_id, engine)
        except OSError:
            raise RunnerError("CLI_CLEANUP_FAILED") from None


async def clear_credentials(provider_id, engine):
    adapter = ADAPTER_REGISTRY[engine]
    async with capacity.slot(provider_id, 1):
        with workspace(provider_id, adapter) as (run, home, env):
            try:
                if adapter.logout_args:
                    # 厂商命令失败时仍可完成本地注销。
                    with suppress(RunnerError):
                        await capture(Command([adapter.binary, *adapter.logout_args]), run, env)
            finally:
                shutil.rmtree(home)
    return {"authenticated": False}


@router.post("/providers/{provider_id}/execute")
async def inference(provider_id: UUID, body: Execute, request: Request):
    async def invoke():
        async with aclosing(execute(provider_id, body, False)) as results:
            return await anext(results)

    async def disconnect():
        while (await request.receive())["type"] != "http.disconnect":
            pass

    work = asyncio.create_task(invoke())
    monitor = asyncio.create_task(disconnect())
    try:
        await asyncio.wait((work, monitor), return_when=asyncio.FIRST_COMPLETED)
        if work.done():
            return work.result()
        raise HTTPException(499)
    finally:
        for task in (work, monitor):
            task.cancel()
        await asyncio.gather(work, monitor, return_exceptions=True)


@router.post("/providers/{provider_id}/stream")
async def stream(provider_id: UUID, body: Execute):
    async def events():
        try:
            async with aclosing(execute(provider_id, body, True)) as results:
                async for event in results:
                    yield json.dumps(event) + "\n"
        except RunnerError as error:
            yield (
                json.dumps({"type": "error", "code": error.code, "message": "CLI 调用失败"})
                + "\n"
            )

    return StreamingResponse(events(), media_type="application/x-ndjson")


router.include_router(auth_router)
app.include_router(router)
