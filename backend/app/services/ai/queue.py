from uuid import UUID

from arq.connections import ArqRedis
from redis.exceptions import RedisError

AIQueueItem = tuple[UUID, str]
ENRICH_TIMEOUT = 90
TRANSLATE_TIMEOUT = 180
EMBED_TIMEOUT = 145
ENRICH_RETRIES = (15, 60, 180)
TRANSLATE_RETRIES = (30, 120)
EMBED_RETRIES = (30, 120)


async def enqueue_ai(redis: ArqRedis, kind: str, items: list[AIQueueItem]) -> None:
    for article_id, language in items:
        try:
            await redis.enqueue_job(
                f"{kind}_article_job",
                str(article_id),
                language,
                _job_id=f"{kind}:{article_id}:{language}",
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
