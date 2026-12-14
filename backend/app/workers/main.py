from arq import cron, func
from arq.connections import RedisSettings
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.db import make_engine
from app.core.logging import configure_logging
from app.services.ai.cli_handoff import recover_cli_handoffs_cron
from app.services.ai.cli_runner_client import CLIRunnerClient
from app.services.ai.cli_slots import REPORT_CLI_SLOT_MAX_DEFERRALS
from app.services.ai.queue import (
    EMBED_RETRIES,
    EMBED_TIMEOUT,
    ENRICH_MAX_TRIES,
    MAX_CLI_JOB_TIMEOUT,
    TRANSLATE_MAX_TRIES,
)
from app.workers.ai_jobs import embed_article_job, recover_ai_queue_cron
from app.workers.jobs import (
    FETCH_TIMEOUT,
    REPORT_JOB_TIMEOUT,
    RETRY_DELAYS,
    WECHAT_IMPORT_TIMEOUT,
    cleanup_expired_studio_sessions_cron,
    enrich_article_job,
    fetch_source_job,
    generate_report_job,
    import_wechat_article_job,
    poll_due_sources_cron,
    recover_pending_reports_cron,
    translate_article_job,
)
from app.workers.schedule_jobs import (
    SCHEDULE_JOB_TIMEOUT,
    deliver_report_job,
    poll_due_report_schedules_cron,
    recover_deliveries_cron,
    run_scheduled_report_job,
)


async def startup(ctx):
    configure_logging()
    ctx["settings"] = get_settings()
    ctx["engine"] = make_engine(ctx["settings"])
    ctx["sessions"] = async_sessionmaker(ctx["engine"], expire_on_commit=False)
    ctx["cli_runner"] = CLIRunnerClient(ctx["settings"])


async def shutdown(ctx):
    await ctx["engine"].dispose()


async def healthcheck_job(ctx) -> str:
    return "ok"


REPORT_MAX_TRIES = REPORT_CLI_SLOT_MAX_DEFERRALS + 2


class WorkerSettings:
    functions = [
        healthcheck_job,
        func(
            generate_report_job,
            timeout=REPORT_JOB_TIMEOUT,
            max_tries=REPORT_MAX_TRIES,
            keep_result=0,
        ),
        func(
            run_scheduled_report_job,
            timeout=SCHEDULE_JOB_TIMEOUT,
            max_tries=REPORT_MAX_TRIES,
            keep_result=0,
        ),
        func(deliver_report_job, timeout=30, max_tries=1, keep_result=0),
        func(fetch_source_job, timeout=FETCH_TIMEOUT, max_tries=len(RETRY_DELAYS) + 1),
        func(
            import_wechat_article_job,
            timeout=WECHAT_IMPORT_TIMEOUT,
            max_tries=len(RETRY_DELAYS) + 1,
            keep_result=0,
        ),
        func(
            enrich_article_job,
            timeout=MAX_CLI_JOB_TIMEOUT,
            max_tries=ENRICH_MAX_TRIES,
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
            timeout=MAX_CLI_JOB_TIMEOUT,
            max_tries=TRANSLATE_MAX_TRIES,
            keep_result=0,
        ),
    ]
    cron_jobs = [
        cron(recover_cli_handoffs_cron, second=20, timeout=120, max_tries=1, unique=True),
        cron(poll_due_report_schedules_cron, second=30, timeout=30, max_tries=1, unique=True),
        cron(recover_pending_reports_cron, second=35, timeout=30, max_tries=1, unique=True),
        cron(recover_deliveries_cron, second=45, timeout=30, max_tries=1, unique=True),
        cron(cleanup_expired_studio_sessions_cron, minute=10, second=0, timeout=30, max_tries=1),
        cron(recover_ai_queue_cron, second=15, timeout=30, max_tries=1, unique=True),
        cron(poll_due_sources_cron, second=0, timeout=30, max_tries=1, unique=True),
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url.get_secret_value())
    max_jobs = get_settings().coranto_worker_max_jobs
    health_check_interval = 10
