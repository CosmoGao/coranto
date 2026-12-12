import asyncio
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app import runtime_upgrade as runtime
from app import upgrade_sources as sources
from app.adapters import ADAPTER_REGISTRY, Engine
from app.executor import inspect_binary
from app.output import RunnerError

router = APIRouter(prefix="/engines")


def now():
    return datetime.now(UTC).isoformat()


def state():
    return dict(
        status="idle",
        previous_version=None,
        current_version=None,
        target_version=None,
        started_at=None,
        finished_at=None,
        error_code=None,
    )


class Upgrades:
    def __init__(self):
        self.tasks = {}
        self.states = {}
        self.checks = {}
        self.locks = {engine: asyncio.Lock() for engine in ADAPTER_REGISTRY}

    async def check(self, engine, refresh):
        async with self.locks[engine]:
            cached = self.checks.get(engine)
            if refresh or not cached or cached[0] <= monotonic():
                target = await sources.latest(engine)
                cached = self.checks[engine] = (monotonic() + 300, target)
            return cached[1]

    async def row(self, engine, *, upstream, refresh=False):
        target = error = None
        if upstream:
            try:
                target = (await self.check(engine, refresh)).version
            except RunnerError as failure:
                error = failure.code
        job = dict(self.states.get(engine, state()))
        version = await inspect_binary(ADAPTER_REGISTRY[engine])
        result = dict(engine=engine, current_version=version, upgrade=job)
        if upstream:
            result.update(
                target_version=target,
                check_error=error,
                update_available=runtime.parse_version(target) > runtime.parse_version(version),
            )
        return result

    async def run(self, engine, job):
        try:
            version = await inspect_binary(ADAPTER_REGISTRY[engine])
            job.update(previous_version=version, current_version=version)
            target = await self.check(engine, True)
            job["target_version"] = target.version
            if runtime.parse_version(version) >= runtime.parse_version(target.version):
                job["status"] = "up_to_date"
                return
            root = runtime.engine_root(engine)
            for directory in (root.parent, root, root / "releases"):
                directory.mkdir(mode=0o700, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".staging-", dir=root) as directory:
                staging = Path(directory)
                await sources.install(engine, target, staging)
                try:
                    binary = runtime.release_binary(
                        staging / "install", ADAPTER_REGISTRY[engine].binary
                    )
                except (ValueError, OSError, RuntimeError):
                    raise RunnerError("CLI_UPGRADE_VERIFY_FAILED") from None
                verify = staging / "verify"
                verify.mkdir(mode=0o700)
                if await runtime.binary_version(binary, verify) != target.version:
                    raise RunnerError("CLI_UPGRADE_VERIFY_FAILED")
                runtime.activate(root, staging, target.version)
                job.update(status="succeeded", current_version=target.version)
        except RunnerError as failure:
            job.update(status="failed", error_code=failure.code)
        except Exception:
            job.update(status="failed", error_code="CLI_UPGRADE_FAILED")
        finally:
            job["finished_at"] = now()

    def start(self, engine):
        # 在单事件循环内连续登记任务，中间没有 await，同引擎重复 POST 共享结果。
        task = self.tasks.get(engine)
        if not task or task.done():
            job = self.states[engine] = dict(state(), status="running", started_at=now())
            self.tasks[engine] = asyncio.create_task(self.run(engine, job))
        return self.states[engine]

    async def close(self):
        for task in self.tasks.values():
            task.cancel()
        await asyncio.gather(*self.tasks.values(), return_exceptions=True)


upgrades = Upgrades()


@router.get("/updates")
async def updates(refresh: bool = False):
    engines = await asyncio.gather(
        *(upgrades.row(e, upstream=True, refresh=refresh) for e in ADAPTER_REGISTRY)
    )
    return {"engines": engines, "checked_at": now()}


@router.get("/upgrades")
async def statuses():
    return {
        "engines": await asyncio.gather(
            *(upgrades.row(e, upstream=False) for e in ADAPTER_REGISTRY)
        )
    }


class UpgradeRequest(BaseModel, extra="forbid"):
    pass


@router.post("/{engine}/upgrade", status_code=202)
async def start(engine: Engine, request: Request, body: UpgradeRequest | None = None):
    if request.query_params:
        raise HTTPException(422)
    return upgrades.start(engine)
