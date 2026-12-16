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

from app import executor, upgrade_api
from app.adapters import ADAPTER_REGISTRY, Command, Engine, Execute
from app.auth_api import router as auth_router
from app.auth_api import sessions
from app.catalog import provider_model_names
from app.handoffs import router as handoff_router
from app.output import RunnerError
from app.runtime_upgrade import clean_staging
from app.upgrade_api import Upgrades
from app.upgrade_api import router as upgrade_router


@asynccontextmanager
async def lifespan(app):
    clean_staging()
    upgrade_api.upgrades = Upgrades()
    try:
        yield
    finally:
        await executor.capacity.close()
        await upgrade_api.upgrades.close()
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
    return JSONResponse({"code": error.code}, status_code=executor.STATUSES[error.code])


@app.get("/healthz")
async def health():
    return {"status": "ok"}


@router.get("/capabilities")
async def capabilities():
    async def info(engine, adapter):
        version = await executor.inspect_binary(adapter)
        return dict(
            engine=engine,
            display_name=adapter.display_name,
            binary_name=adapter.binary,
            installed=bool(version),
            version=version,
            auth_modes=adapter.auth_modes,
            suggested_models=adapter.models,
        )

    return {
        "max_concurrency": executor.max_concurrency(),
        "engines": await asyncio.gather(*(info(k, v) for k, v in ADAPTER_REGISTRY.items())),
    }


@router.get("/providers/{provider_id}/status")
async def status(provider_id: UUID, engine: Engine, staged: bool = False):
    adapter = ADAPTER_REGISTRY[engine]

    async def probe():
        version = await executor.inspect_binary(adapter)
        authenticated = False
        if version:
            async with executor.capacity.probe(provider_id, staged=staged):
                with executor.workspace(provider_id, adapter, staged=staged) as (
                    run,
                    home,
                    env,
                ):
                    authenticated = await executor.is_authenticated(engine, run, home, env)
        return dict(
            installed=bool(version),
            version=version,
            authenticated=authenticated,
            account_hint=None,
            detail=None,
        )

    return await executor.capacity.run_status_probe(
        provider_id, engine, staged=staged, runner=probe
    )


@router.get("/providers/{provider_id}/models")
async def models(provider_id: UUID, engine: Engine, staged: bool = False):
    adapter = ADAPTER_REGISTRY[engine]
    async with executor.capacity.slot(provider_id, 1, staged=staged, exclusive=True):
        with executor.workspace(provider_id, adapter, staged=staged) as (run, home, env):
            return {"models": await provider_model_names(engine, run, home, env)}


@router.post("/providers/{provider_id}/logout")
async def logout(provider_id: UUID, engine: Engine, staged: bool = False):
    async with sessions.lock:
        try:
            await sessions.close_provider(provider_id, staged=staged)
            if staged:
                sessions.sweep()
            return await clear_credentials(provider_id, engine, staged)
        except OSError:
            raise RunnerError("CLI_CLEANUP_FAILED") from None


async def clear_credentials(provider_id, engine, staged):
    adapter = ADAPTER_REGISTRY[engine]
    async with executor.capacity.slot(provider_id, 1, staged=staged, exclusive=True):
        with executor.workspace(provider_id, adapter, staged=staged) as (run, home, env):
            try:
                if adapter.logout_args:
                    # 厂商命令失败时仍可完成本地注销。
                    with suppress(RunnerError):
                        await executor.capture(
                            Command([adapter.binary, *adapter.logout_args]), run, env
                        )
            finally:
                shutil.rmtree(home)
    return {"authenticated": False}


@router.post("/providers/{provider_id}/execute")
async def inference(provider_id: UUID, body: Execute, request: Request):
    if "staged" in request.query_params:
        raise HTTPException(422)

    async def invoke():
        async with aclosing(executor.execute(provider_id, body, False)) as results:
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
async def stream(provider_id: UUID, body: Execute, request: Request):
    if "staged" in request.query_params:
        raise HTTPException(422)

    async def events():
        try:
            async with aclosing(executor.execute(provider_id, body, True)) as results:
                async for event in results:
                    yield json.dumps(event) + "\n"
        except RunnerError as error:
            yield (
                json.dumps({"type": "error", "code": error.code, "message": "CLI 调用失败"})
                + "\n"
            )

    return StreamingResponse(events(), media_type="application/x-ndjson")


router.include_router(upgrade_router)
router.include_router(auth_router)
router.include_router(handoff_router)
app.include_router(router)
