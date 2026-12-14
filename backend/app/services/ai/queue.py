from collections.abc import Iterable
from uuid import UUID

from arq.connections import ArqRedis
from redis.exceptions import RedisError

from app.services.ai.cli_slots import CLI_RUNNER_BUSY_MAX_DEFERRALS, CLI_SLOT_MAX_DEFERRALS

AIQueueItem = tuple[UUID, str] | tuple[UUID, str, UUID | None]
ENRICH_TIMEOUT = 240
TRANSLATE_TIMEOUT = 240
MAX_CLI_JOB_TIMEOUT = 660
EMBED_TIMEOUT = 145
ENRICH_RETRIES = (15, 60, 180)
TRANSLATE_RETRIES = (30, 120)
EMBED_RETRIES = (30, 120)
ENRICH_MAX_TRIES = CLI_SLOT_MAX_DEFERRALS + CLI_RUNNER_BUSY_MAX_DEFERRALS + len(ENRICH_RETRIES) + 2
TRANSLATE_MAX_TRIES = (
    CLI_SLOT_MAX_DEFERRALS + CLI_RUNNER_BUSY_MAX_DEFERRALS + len(TRANSLATE_RETRIES) + 2
)


def ai_job_id(kind: str, article_id: UUID, language: str, retry_id: UUID | None = None) -> str:
    key = f"{kind}:{article_id}:{language}"
    # 上一轮任务的 Redis 键仍可能存在。同一轮的主动投递与扫描使用同一个键。
    return f"{key}:{retry_id}" if retry_id is not None else key


async def enqueue_ai(redis: ArqRedis, kind: str, items: Iterable[AIQueueItem]) -> None:
    for item in items:
        article_id, language = item[:2]
        retry_id = item[2] if len(item) == 3 else None
        args = (str(article_id), language)
        if retry_id is not None:
            args += (str(retry_id),)
        try:
            await redis.enqueue_job(
                f"{kind}_article_job",
                *args,
                _job_id=ai_job_id(kind, article_id, language, retry_id),
            )
        except RedisError:
            # 待处理记录已随业务事务提交，定时扫描会重新入队。
            return


async def enqueue_embeddings(redis: ArqRedis, ids: list[UUID]) -> None:
    for article_id in ids:
        try:
            await redis.enqueue_job(
                "embed_article_job", str(article_id), _job_id=f"embed:{article_id}"
            )
        except RedisError:
            return
