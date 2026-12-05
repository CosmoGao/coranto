from arq import cron, func
from arq.connections import RedisSettings
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.db import make_engine
from app.core.logging import configure_logging
from app.workers.jobs import FETCH_TIMEOUT, RETRY_DELAYS, fetch_source_job, poll_due_sources_cron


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
    ]
    cron_jobs = [
        cron(poll_due_sources_cron, second=0, timeout=30, max_tries=1, unique=True),
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url.get_secret_value())
    max_jobs = get_settings().coranto_worker_max_jobs
    health_check_interval = 10
