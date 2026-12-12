"""将 Runner 卷上的准备记录与 PostgreSQL 同事务写入的提交回执配对。"""

import hashlib
import json
import logging
from uuid import UUID

from sqlalchemy import func, select

from app.core.errors import AppError
from app.models.providers import SystemSetting
from app.schemas.ai import CLIStagingView
from app.services.ai.cli_runner_client import CLIRunnerClient

PREFIX = "cli-handoff:"
logger = logging.getLogger(__name__)


def staging_key(staging_id):
    return f"coranto:cli_staging:{staging_id}"


async def get_staging(redis, provider_id, staging_id):
    key = staging_key(staging_id)
    raw = await redis.get(key)
    if not raw:
        return None
    binding = CLIStagingView.model_validate_json(raw)
    if binding.provider_id != provider_id or binding.staging_id != staging_id:
        raise AppError(422, "CLI_PROVIDER_REQUIRED", "临时登录与当前服务不匹配。")
    return binding if await redis.expire(key, 3600) else None


async def lock_provider(db, provider_id):
    await db.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"llm-provider:{provider_id}", 0)))
    )


async def receipt(db, provider_id):
    return await db.get(SystemSetting, PREFIX + str(provider_id), populate_existing=True)


def patch_digest(data):
    payload = data.model_dump(mode="json", exclude_unset=True)
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


async def record_commit(db, provider_id, handoff_id, staging_id, data):
    await db.merge(
        SystemSetting(
            key=PREFIX + str(provider_id),
            value_json={
                "handoff_id": str(handoff_id),
                "staging_id": str(staging_id) if staging_id else None,
                "complete": False,
                "patch_digest": patch_digest(data) if staging_id else None,
            },
        )
    )


async def resolve_locked(db, runner, redis, provider_id, handoff_id):
    # 所有提交/恢复者先持同一服务锁。读不到数据库时绝不向 Runner 猜测提交结果。
    row = await receipt(db, provider_id)
    committed = row is not None and row.value_json["handoff_id"] == str(handoff_id)
    if committed and row.value_json["complete"]:
        return True
    await runner.resolve_handoff(provider_id, handoff_id, committed=committed)
    if committed:
        if stage := row.value_json["staging_id"]:
            await redis.delete(staging_key(stage))
        # 保留最近一次回执，即使其他请求已完成清理，仍可核对提交结果。
        row.value_json = {**row.value_json, "complete": True}
    return committed


async def reconcile(db, runner, redis, provider_id, handoff_id):
    await lock_provider(db, provider_id)
    committed = await resolve_locked(db, runner, redis, provider_id, handoff_id)
    await db.commit()
    return committed


async def recover_cli_handoffs_cron(ctx):
    runner = CLIRunnerClient(ctx["settings"])
    if not runner.url:
        return
    async with ctx["sessions"]() as db:
        records = await runner.request("/v1/handoffs")
        pending = {
            (UUID(item["provider_id"]), UUID(item["handoff_id"])) for item in records["handoffs"]
        }
        # 包含 Runner 已清理成功，但 Redis 或数据库尚未收到清理确认的交接。
        rows = (
            await db.scalars(
                select(SystemSetting).where(
                    SystemSetting.key.startswith(PREFIX),
                    SystemSetting.value_json["complete"].as_boolean().is_(False),
                )
            )
        ).all()
        pending.update(
            (UUID(row.key.removeprefix(PREFIX)), UUID(row.value_json["handoff_id"])) for row in rows
        )
        await db.commit()
        for provider_id, handoff_id in pending:
            try:
                await reconcile(db, runner, ctx["redis"], provider_id, handoff_id)
            except Exception:
                await db.rollback()
                logger.warning("CLI 凭据交接待重试", extra={"provider_id": str(provider_id)})
