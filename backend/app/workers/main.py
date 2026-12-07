from arq import cron, func
from arq.connections import RedisSettings
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.db import make_engine
from app.core.logging import configure_logging
from app.services.ai.queue import (
    EMBED_RETRIES,
    EMBED_TIMEOUT,
    ENRICH_RETRIES,
    ENRICH_TIMEOUT,
    TRANSLATE_RETRIES,
    TRANSLATE_TIMEOUT,
)
from app.workers.ai_jobs import embed_article_job, recover_ai_queue_cron
from app.workers.jobs import (
    FETCH_TIMEOUT,
    RETRY_DELAYS,
    WECHAT_IMPORT_TIMEOUT,
    cleanup_expired_studio_sessions_cron,
    enrich_article_job,
    fetch_source_job,
    import_wechat_article_job,
    poll_due_sources_cron,
    translate_article_job,
)


async def startup(ctx):
    configure_logging()
    ctx["settings"] = get_settings()
    ctx["engine"] = make_engine(ctx["settings"])
    ctx["sessions"] = async_sessionmaker(ctx["engine"], expire_on_commit=False)


async def shutdown(ctx):
    await ctx["engine"].dispose()


async def healthcheck_job(ctx) -> str:
    return "ok"


class WorkerSettings:
    functions = [
        healthcheck_job,
        func(fetch_source_job, timeout=FETCH_TIMEOUT, max_tries=len(RETRY_DELAYS) + 1),
        func(
            import_wechat_article_job,
            timeout=WECHAT_IMPORT_TIMEOUT,
            max_tries=len(RETRY_DELAYS) + 1,
            keep_result=0,
        ),
        func(
            enrich_article_job,
            timeout=ENRICH_TIMEOUT,
            max_tries=len(ENRICH_RETRIES) + 1,
            keep_result=0,
        ),
        func(
            embed_article_job,
            timeout=EMBED_TIMEOUT,
            max_tries=len(EMBED_RETRIES) + 1,
            keep_result=0,
        ),
        func(
            translate_article_job,
            timeout=TRANSLATE_TIMEOUT,
            max_tries=len(TRANSLATE_RETRIES) + 1,
            keep_result=0,
        ),
    ]
    cron_jobs = [
        cron(cleanup_expired_studio_sessions_cron, minute=10, second=0, timeout=30, max_tries=1),
        cron(recover_ai_queue_cron, second=15, timeout=30, max_tries=1, unique=True),
        cron(poll_due_sources_cron, second=0, timeout=30, max_tries=1, unique=True),
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url.get_secret_value())
    max_jobs = get_settings().coranto_worker_max_jobs
    health_check_interval = 10
