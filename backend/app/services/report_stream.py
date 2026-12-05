import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import suppress
from time import monotonic
from uuid import UUID

from anyio import CancelScope
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.models.reports import Report
from app.schemas.reports import CitationView
from app.services.ai.provider import LLMClient, json_text
from app.services.ai.reporter import Material, ReportPlan, synthesize
from app.services.report_service import (
    FINAL_STATES,
    GENERATION_TIMEOUT,
    TIMED_OUT,
    get_report,
    report_query,
    settle_report,
)

logger = logging.getLogger(__name__)
HEARTBEAT_SECONDS = 10
POLL_SECONDS = 1

Generation = tuple[LLMClient, ReportPlan, list[Material]]


def cancel_key(report_id: UUID) -> str:
    return f"coranto:reports:cancel:{report_id}"


async def signal_cancel(redis: Redis, report_id: UUID) -> None:
    # Redis 暂不可用时，流仍会检查数据库里已经提交的取消状态。
    with suppress(RedisError):
        await redis.set(cancel_key(report_id), "1", ex=GENERATION_TIMEOUT + 60)


def _event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json_text(data)}\n\n"


def _terminal(report: Report | None) -> str:
    if report is None:
        return _event("error", {"code": "NOT_FOUND", "message": "找不到指定报告。"})
    if report.status == "completed":
        return _event(
            "done",
            {
                "report_id": str(report.id),
                "status": report.status,
                "prompt_tokens": report.prompt_tokens,
                "completion_tokens": report.completion_tokens,
                "invalid_citations_stripped": report.invalid_citations_stripped,
            },
        )
    return _event(
        "error",
        {
            "code": report.error_code or "REPORT_FAILED",
            "message": report.error_message or "报告生成失败，请重新生成。",
        },
    )


async def _observe(
    sessions: async_sessionmaker[AsyncSession], report: Report
) -> AsyncIterator[str]:
    next_ping = monotonic() + HEARTBEAT_SECONDS
    user_id, report_id = report.user_id, report.id
    while report.status not in FINAL_STATES:
        await asyncio.sleep(POLL_SECONDS)
        try:
            async with sessions() as db:
                report = await get_report(db, user_id, report_id)
                await db.commit()
        except AppError:
            yield _terminal(None)
            return
        if report.status not in FINAL_STATES and monotonic() >= next_ping:
            yield ": ping\n\n"
            next_ping = monotonic() + HEARTBEAT_SECONDS
    if report.status == "completed":
        yield _event("delta", {"text": report.content_markdown})
    yield _terminal(report)


async def _generate(
    sessions: async_sessionmaker[AsyncSession], redis: Redis, report: Report, generation: Generation
) -> AsyncIterator[str]:
    llm, plan, materials = generation
    queue: asyncio.Queue[tuple[str, dict]] = asyncio.Queue(maxsize=32)

    async def emit(event: str, payload: dict) -> None:
        await queue.put((event, payload))

    async def run() -> Report | None:
        error, result = None, None
        try:
            async with asyncio.timeout(GENERATION_TIMEOUT):
                result = await synthesize(llm, report.id, report.user_id, plan, materials, emit)
        except AppError as exc:
            error = exc
        except TimeoutError:
            error = AppError(504, "REPORT_TIMEOUT", TIMED_OUT)
        except Exception as exc:
            logger.error(
                "报告生成失败",
                extra={"report_id": str(report.id), "exception_type": type(exc).__name__},
            )
            error = AppError(500, "REPORT_FAILED", "报告生成失败，请稍后重试。")
        async with sessions() as db:
            return await settle_report(db, report.user_id, report.id, result=result, error=error)

    async def cancelled() -> bool:
        with suppress(RedisError):
            if await redis.exists(cancel_key(report.id)):
                return True
        async with sessions() as db:
            status = await db.scalar(
                report_query(report.user_id, report.id).with_only_columns(Report.status)
            )
        return status == "cancelled" or status is None

    producer = asyncio.create_task(run())
    next_poll = 0.0
    next_ping = monotonic() + HEARTBEAT_SECONDS
    settled = False
    try:
        while not producer.done() or not queue.empty():
            now = monotonic()
            if now >= next_poll:
                if await cancelled():
                    producer.cancel()
                    await asyncio.gather(producer, return_exceptions=True)
                    async with sessions() as db:
                        final = await settle_report(db, report.user_id, report.id)
                    settled = True
                    yield _terminal(final)
                    return
                next_poll = now + POLL_SECONDS
            try:
                event, payload = await asyncio.wait_for(queue.get(), timeout=POLL_SECONDS)
            except TimeoutError:
                if not producer.done() and monotonic() >= next_ping:
                    yield ": ping\n\n"
                    next_ping = monotonic() + HEARTBEAT_SECONDS
            else:
                yield _event(event, payload)
                next_ping = monotonic() + HEARTBEAT_SECONDS

        final = await producer
        settled = True
        yield _terminal(final)
    finally:
        if not settled:
            # 客户端离开时释放上游连接和配额，并保留可核验的终态。
            with CancelScope(shield=True):
                if not producer.done():
                    producer.cancel()
                await asyncio.gather(producer, return_exceptions=True)
                async with sessions() as db:
                    await settle_report(db, report.user_id, report.id)


async def report_events(
    sessions: async_sessionmaker[AsyncSession],
    redis: Redis,
    report: Report,
    citations: dict[int, CitationView],
    generation: Generation | None,
) -> AsyncIterator[str]:
    yield _event(
        "meta",
        {
            "report_id": str(report.id),
            "synthesis_strategy": report.synthesis_strategy,
            "article_count": len(citations),
            "citations": {
                str(key): item.model_dump(mode="json") for key, item in citations.items()
            },
        },
    )
    events = (
        _generate(sessions, redis, report, generation) if generation else _observe(sessions, report)
    )
    try:
        async for event in events:
            yield event
    finally:
        await events.aclose()
