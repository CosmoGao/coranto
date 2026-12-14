import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import suppress
from time import monotonic
from uuid import UUID

from anyio import CancelScope
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.reports import Report
from app.schemas.reports import CitationView
from app.services.ai.cli_slots import CLISlotLease, safe_release_cli_slot
from app.services.ai.provider import json_text
from app.services.report_service import (
    CLI_REPORT_GENERATION_TIMEOUT,
    FINAL_STATES,
    Generation,
    generate_report,
    report_query,
    settle_report,
)

HEARTBEAT_SECONDS = 10
POLL_SECONDS = 0.35
PREVIEW_TTL_SECONDS = CLI_REPORT_GENERATION_TIMEOUT + 60
MAX_PREVIEW_CHARS = 64 * 1024
PROGRESS_STAGE_ORDER = {"queue": 0, "direct": 1, "map": 2, "reduce": 3}


def _ordered_progress(progress: dict) -> dict:
    return dict(sorted(progress.items(), key=lambda item: PROGRESS_STAGE_ORDER.get(item[0], 99)))


def preview_key(report_id: UUID, attempt: int) -> str:
    return f"coranto:reports:preview:{report_id}:{attempt}"


def cancel_key(report_id: UUID, attempt: int) -> str:
    key = f"coranto:reports:cancel:{report_id}"
    return key if attempt == 1 else f"{key}:{attempt}"


async def signal_cancel(redis: Redis, report_id: UUID, attempt: int) -> None:
    # Worker 同时检查已提交的数据库状态，Redis 暂不可用时仍能取消。
    with suppress(RedisError):
        await redis.set(cancel_key(report_id, attempt), "1", ex=PREVIEW_TTL_SECONDS)


async def write_report_progress(
    redis: Redis | None, report_id: UUID, attempt: int, payload: dict
) -> None:
    """在预认领等待阶段将排队进度写入预览缓存，供 SSE 在 pending 期即时推送。"""
    if redis is None:
        return
    key = preview_key(report_id, attempt)
    with suppress(RedisError):
        existing = await _get_preview(redis, key)
        progress = dict(existing.get("progress") or {})
        progress[payload["stage"]] = payload
        await redis.set(
            key,
            json_text(
                {
                    "markdown": existing.get("markdown", ""),
                    "progress": _ordered_progress(progress),
                }
            ),
            ex=PREVIEW_TTL_SECONDS,
        )


async def run_report_generation(
    sessions: async_sessionmaker[AsyncSession],
    redis: Redis,
    report: Report,
    generation: Generation,
    *,
    initial_lease: CLISlotLease | None = None,
) -> Report | None:
    report_id, user_id, attempt = report.id, report.user_id, report.generation_attempt
    key = preview_key(report_id, attempt)
    markdown = ""
    progress = {}

    async def emit(event: str, payload: dict) -> None:
        nonlocal markdown
        if event == "progress":
            progress[payload["stage"]] = payload
        elif len(markdown) < MAX_PREVIEW_CHARS:
            markdown += payload["text"][: MAX_PREVIEW_CHARS - len(markdown)]
        else:
            return
        with suppress(RedisError):
            await redis.set(
                key,
                json_text({"markdown": markdown, "progress": _ordered_progress(progress)}),
                ex=PREVIEW_TTL_SECONDS,
            )

    async def still_running() -> bool:
        with suppress(RedisError):
            if await redis.exists(cancel_key(report_id, attempt)):
                return False
        async with sessions() as db:
            return bool(
                await db.scalar(
                    report_query(user_id, report_id)
                    .where(Report.generation_attempt == attempt, Report.status == "streaming")
                    .with_only_columns(Report.id)
                )
            )

    producer = None
    settled = False
    try:
        if await still_running():
            producer = asyncio.create_task(
                generate_report(
                    sessions,
                    report,
                    generation,
                    emit,
                    redis=redis,
                    initial_lease=initial_lease,
                )
            )
            while True:
                done, _ = await asyncio.wait({producer}, timeout=POLL_SECONDS)
                if done:
                    final = producer.result()
                    settled = True
                    return final
                if not await still_running():
                    break
    finally:
        if not settled:
            with CancelScope(shield=True):
                if producer is not None:
                    producer.cancel()
                    await asyncio.gather(producer, return_exceptions=True)
                if initial_lease is not None:
                    await safe_release_cli_slot(redis, initial_lease)
                async with sessions() as db:
                    final = await settle_report(db, user_id, report_id, attempt)
    return final


def _event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json_text(data)}\n\n"


def _terminal(report: Report) -> str:
    if report.status == "completed":
        return _event(
            "done",
            {
                "report_id": str(report.id),
                "generation_attempt": report.generation_attempt,
                "status": report.status,
                "prompt_tokens": report.prompt_tokens,
                "completion_tokens": report.completion_tokens,
                "invalid_citations_stripped": report.invalid_citations_stripped,
                "content_markdown": report.content_markdown,
            },
        )
    return _event(
        "error",
        {
            "code": report.error_code or "REPORT_FAILED",
            "message": report.error_message or "报告生成失败，请重新生成。",
        },
    )


async def _get_preview(redis: Redis, key: str) -> dict:
    with suppress(RedisError, ValueError):
        raw = await redis.get(key)
        if raw is not None:
            return json.loads(raw)
    return {}


async def report_events(
    sessions: async_sessionmaker[AsyncSession],
    redis: Redis,
    report: Report,
    citations: dict[int, CitationView],
) -> AsyncIterator[str]:
    report_id, user_id, attempt = report.id, report.user_id, report.generation_attempt
    key = preview_key(report_id, attempt)
    query = report_query(user_id, report_id)
    metadata = {
        "report_id": str(report_id),
        "generation_attempt": attempt,
        "article_count": len(citations),
        "citations": {
            str(number): item.model_dump(mode="json") for number, item in citations.items()
        },
    }
    status = None
    sent = ""
    progress = {}
    next_ping = monotonic() + HEARTBEAT_SECONDS
    while True:
        if status is None or (status == "pending" and report.status == "streaming"):
            status = report.status
            yield _event(
                "meta",
                {
                    **metadata,
                    "status": status,
                    "synthesis_strategy": report.synthesis_strategy,
                },
            )
        if report.status not in {"failed", "cancelled"}:
            # 每次连接从头收到一份预览，后续只发送该连接尚未看到的后缀。
            if report.status == "completed" and report.content_markdown.startswith(sent):
                markdown = report.content_markdown
            else:
                preview = await _get_preview(redis, key)
                for stage, update in _ordered_progress(preview.get("progress", {})).items():
                    if update != progress.get(stage):
                        progress[stage] = update
                        yield _event("progress", update)
                markdown = preview.get("markdown", "")
            if len(markdown) > len(sent) and markdown.startswith(sent):
                yield _event("delta", {"text": markdown[len(sent) :]})
                sent = markdown
        if report.status in FINAL_STATES:
            yield _terminal(report)
            return
        if monotonic() >= next_ping:
            yield ": ping\n\n"
            next_ping = monotonic() + HEARTBEAT_SECONDS
        await asyncio.sleep(POLL_SECONDS)
        async with sessions() as db:
            current = await db.scalar(query)
        if current is None:
            yield _event("error", {"code": "NOT_FOUND", "message": "找不到指定报告。"})
            return
        if current.generation_attempt != attempt:
            yield _event(
                "error", {"code": "REPORT_ATTEMPT_CHANGED", "message": "报告已开始新一轮生成。"}
            )
            return
        report = current
