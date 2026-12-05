from arq.connections import RedisSettings

from app.core.config import get_settings
from app.core.logging import configure_logging


async def startup(ctx):
    configure_logging()


async def healthcheck_job(ctx) -> str:
    return "ok"


class WorkerSettings:
    functions = [healthcheck_job]
    on_startup = startup
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url.get_secret_value())
    max_jobs = get_settings().coranto_worker_max_jobs
    health_check_interval = 10
