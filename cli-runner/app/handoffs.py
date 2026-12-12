"""卷上日志先于目录改名落盘。只有数据库确认提交，才允许注销备份中的旧账号。"""

import os
import shutil
from contextlib import suppress
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, model_validator

from app import executor
from app.adapters import ADAPTER_REGISTRY, Command, Engine
from app.auth_api import sessions
from app.catalog import provider_model_names
from app.output import RunnerError

router = APIRouter()


class Handoff(BaseModel):
    model_config = ConfigDict(extra="forbid")
    handoff_id: UUID
    staging_id: UUID | None = None
    engine: Engine | None = None
    previous_engine: Engine | None = None

    @model_validator(mode="after")
    def check_target(self):
        matching_stage = (self.engine is None) == (self.staging_id is None)
        if not matching_stage or self.engine == self.previous_engine:
            raise ValueError("无效的凭据交接目标")
        return self


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    committed: bool


def sync_directory(path: Path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def move(source: Path, target: Path):
    source.replace(target)
    sync_directory(source.parent)
    if source.parent != target.parent:
        sync_directory(target.parent)


class Transfer:
    def __init__(self, provider_id: UUID, data: Handoff):
        self.provider_id = provider_id
        self.data = data
        root = executor.HOMES
        self.record = root / ".handoffs" / f"{provider_id}.json"
        self.live = root / str(provider_id)
        self.backup = self.record.parent / f"{data.handoff_id}.old"
        self.stage = root / ".staging" / str(data.staging_id) if data.staging_id else None

    def record_intent(self):
        self.record.parent.mkdir(mode=0o700, exist_ok=True)
        sync_directory(self.record.parent.parent)
        temp = self.record.with_suffix(".tmp")
        with temp.open("w") as stream:
            stream.write(self.data.model_dump_json())
            stream.flush()
            os.fsync(stream.fileno())
        move(temp, self.record)

    def forget(self):
        self.record.unlink()
        sync_directory(self.record.parent)

    def restore(self):
        # 阶段由原子改名后两端的存在性决定。恢复本身也可以中断后重跑。
        if self.stage and not self.stage.exists():
            move(self.live, self.stage)
        if self.backup.exists():
            move(self.backup, self.live)
        self.forget()

    async def prepare(self):
        if self.record.exists() or (
            self.stage and self.stage.name in executor.reserved_staging()
        ):
            raise RunnerError("CLI_RUNNER_BUSY")
        if self.stage:
            if not self.stage.is_dir():
                raise RunnerError("CLI_AUTH_REQUIRED")
            adapter = ADAPTER_REGISTRY[self.data.engine]
            with executor.workspace(self.data.staging_id, adapter, staged=True) as work:
                if self.data.engine in {"grok_build", "codebuddy"}:
                    # 保存前强制刷新 Grok 目录或建立新的 ACP 会话，跳过快速登录轮询。
                    await provider_model_names(self.data.engine, *work)
                elif not await executor.is_authenticated(self.data.engine, *work):
                    raise RunnerError("CLI_AUTH_REQUIRED")
            await sessions.close_provider(self.data.staging_id, staged=True)
        await sessions.close_provider(self.provider_id)
        self.record_intent()
        try:
            if self.live.exists():
                move(self.live, self.backup)
            if self.stage:
                move(self.stage, self.live)
        except OSError:
            self.restore()
            raise

    async def finish(self):
        if self.backup.exists():
            if self.data.previous_engine:
                adapter = ADAPTER_REGISTRY[self.data.previous_engine]
                if adapter.logout_args:
                    # 旧厂商命令是尽力而为；清理只以此交接唯一的备份目录为目标。
                    with (
                        suppress(RunnerError, OSError),
                        executor.workspace(self.provider_id, adapter, backup=self.backup) as (
                            run,
                            _,
                            env,
                        ),
                    ):
                        await executor.capture(
                            Command([adapter.binary, *adapter.logout_args]), run, env
                        )
            shutil.rmtree(self.backup)
            sync_directory(self.backup.parent)
        self.forget()


@router.post("/providers/{provider_id}/adopt-staging")
async def prepare_handoff(provider_id: UUID, data: Handoff):
    async with (
        sessions.lock,
        executor.capacity.slot(provider_id, 1, staging_id=data.staging_id),
    ):
        try:
            await Transfer(provider_id, data).prepare()
        except OSError:
            raise RunnerError("CLI_CLEANUP_FAILED") from None
    return {"prepared": True}


@router.get("/handoffs")
async def pending_handoffs():
    root = executor.HOMES / ".handoffs"
    return {
        "handoffs": [
            {
                "provider_id": path.stem,
                "handoff_id": Handoff.model_validate_json(path.read_bytes()).handoff_id,
            }
            for path in root.glob("*.json")
        ]
    }


@router.post("/providers/{provider_id}/handoffs/{handoff_id}/resolve")
async def resolve_handoff(provider_id: UUID, handoff_id: UUID, decision: Decision):
    async with sessions.lock:
        try:
            path = executor.HOMES / ".handoffs" / f"{provider_id}.json"
            if path.exists():
                data = Handoff.model_validate_json(path.read_bytes())
                if data.handoff_id == handoff_id:
                    transfer = Transfer(provider_id, data)
                    async with executor.capacity.slot(
                        provider_id, 1, staging_id=data.staging_id
                    ):
                        if decision.committed:
                            await transfer.finish()
                        else:
                            transfer.restore()
        except OSError:
            raise RunnerError("CLI_CLEANUP_FAILED") from None
    return {"resolved": True}
