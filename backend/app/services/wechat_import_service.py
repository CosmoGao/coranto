import asyncio
import re
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlencode, urlsplit
from uuid import UUID

from arq.connections import ArqRedis
from redis.exceptions import RedisError
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.config import Settings
from app.core.errors import AppError
from app.core.ssrf import SafeHttpClient, validate_http_url
from app.models.sources import Article, JobRun, Source
from app.schemas.wechat import WechatImportRequest, WechatImportResult
from app.services.ingest.extractor import plain_markdown
from app.services.ingest.pipeline import Capture, SavedArticles, save_articles
from app.services.ingest.urls import SecretRedactor, digest, sensitive_params
from app.services.ingest.wechat import SINGLE_IMPORT, WECHAT_BRIDGE, extract_wechat_article
from app.services.source_service import (
    _insert_source,
    live_subscription,
    require_group,
    subscribe_existing_source,
)

IMPORT_JOB = "import_wechat_article"
WECHAT_HOST = "mp.weixin.qq.com"
IMPORT_TITLE = "微信公众号单篇导入"
SHORT_PATH = re.compile(r"/s/[A-Za-z0-9_-]{1,128}")
ARTICLE_PARAMS = {
    "__biz": re.compile(r"[A-Za-z0-9+/=_-]{1,128}"),
    "mid": re.compile(r"[0-9]{1,24}"),
    "idx": re.compile(r"[0-9]{1,12}"),
    "sn": re.compile(r"[A-Za-z0-9_-]{1,128}"),
}
ACTIVE_IMPORTS = ("queued", "running")


def _invalid_url(*, blocked: bool = False) -> AppError:
    message = "请填写 mp.weixin.qq.com 的单篇公众号文章分享链接。"
    return AppError(
        400 if blocked else 422,
        "SSRF_BLOCKED" if blocked else "VALIDATION_ERROR",
        message,
        details={"fields": {"url": message}},
    )


def normalize_wechat_article_url(raw_url: str) -> str:
    validate_http_url(raw_url)
    try:
        parsed = urlsplit(raw_url)
        port = parsed.port
    except ValueError:
        raise _invalid_url(blocked=True) from None
    default_port = 443 if parsed.scheme == "https" else 80
    if (
        parsed.hostname != WECHAT_HOST
        or port not in (None, default_port)
        or parsed.username is not None
        or re.search(r"[\x00-\x20\x7f]", raw_url)
    ):
        raise _invalid_url(blocked=True)
    if SHORT_PATH.fullmatch(parsed.path):
        return f"https://{WECHAT_HOST}{parsed.path}"
    params = {}
    if parsed.path == "/s":
        for key, value in parse_qsl(parsed.query, keep_blank_values=True):
            if key in ARTICLE_PARAMS:
                if key in params or not ARTICLE_PARAMS[key].fullmatch(value):
                    raise _invalid_url()
                params[key] = value
    if params.keys() != ARTICLE_PARAMS.keys():
        raise _invalid_url()
    return f"https://{WECHAT_HOST}/s?{urlencode(sorted(params.items()))}"


def _import_runs(user_id: UUID):
    return select(JobRun).where(JobRun.job_type == IMPORT_JOB, JobRun.user_id == user_id)


def _import_source(source_id: UUID, user_id: UUID):
    return select(Source).where(
        Source.id == source_id,
        Source.source_type == WECHAT_BRIDGE,
        Source.config_json["mode"].astext == SINGLE_IMPORT,
        Source.visibility == "private",
        Source.owner_user_id == user_id,
        Source.deleted_at.is_(None),
        live_subscription(Source.id, user_id),
    )


def _job_view(run: JobRun) -> WechatImportResult:
    return WechatImportResult(
        job_id=run.id,
        status=run.status,
        duplicate=run.status == "succeeded" and run.items_new == 0,
        article_id=run.article_id,
        error_code=run.error_code,
        error_summary=run.error_summary,
        created_at=run.created_at,
    )


async def recent_imports(db: AsyncSession, user_id: UUID) -> list[WechatImportResult]:
    runs = await db.scalars(
        _import_runs(user_id).order_by(JobRun.created_at.desc(), JobRun.id.desc()).limit(20)
    )
    return [_job_view(run) for run in runs]


async def import_status(db: AsyncSession, user_id: UUID, job_id: UUID) -> WechatImportResult:
    run = await db.scalar(_import_runs(user_id).where(JobRun.id == job_id))
    if run is None:
        raise AppError(404, "NOT_FOUND", "找不到该公众号导入任务。")
    return _job_view(run)


async def _existing_article(
    db: AsyncSession, source_id: UUID, url_hash: str, content_hash: str | None = None
) -> UUID | None:
    matches_url = Article.canonical_url_hash == url_hash
    matches = (
        matches_url
        if content_hash is None
        else or_(matches_url, Article.content_hash == content_hash)
    )
    return await db.scalar(
        select(Article.id)
        .where(Article.source_id == source_id, matches)
        .order_by(matches_url.desc(), Article.id)
        .limit(1)
    )


async def submit_import(
    db: AsyncSession,
    settings: Settings,
    redis: ArqRedis,
    user_id: UUID,
    data: WechatImportRequest,
) -> WechatImportResult:
    url = normalize_wechat_article_url(data.url)
    if data.group_id is not None:
        await require_group(db, user_id, data.group_id)
    source, _ = await _insert_source(
        db,
        user_id,
        settings,
        WECHAT_BRIDGE,
        {
            "title": IMPORT_TITLE,
            "visibility": "private",
            "owner_user_id": user_id,
            "canonical_locator": f"wechat:single_import:{user_id}",
            "config_json": {"mode": SINGLE_IMPORT},
        },
        {},
        30,
        paused=True,
    )
    await subscribe_existing_source(db, user_id, source, IMPORT_TITLE, data.group_id)
    url_hash = digest(url)
    article_id = await _existing_article(db, source.id, url_hash)
    latest = await db.scalar(
        _import_runs(user_id)
        .where(JobRun.source_id == source.id, JobRun.idempotency_key == url_hash)
        .order_by(JobRun.created_at.desc(), JobRun.id.desc())
        .limit(1)
    )
    if latest is not None and latest.status == "succeeded":
        # 短链和长链经正文去重后，后续相同请求也可以直接打开已导入的文章。
        article_id = article_id or latest.article_id
    if article_id is not None:
        await db.commit()
        return WechatImportResult(status="duplicate", duplicate=True, article_id=article_id)

    if latest is None or latest.status not in ACTIVE_IMPORTS:
        client = SafeHttpClient()
        try:
            async with asyncio.timeout(client.total_timeout):
                await client.validate_target(client.validate_url(url))
        except TimeoutError:
            raise AppError(502, "PROVIDER_UNAVAILABLE", "验证微信地址时解析超时。") from None
        latest = JobRun(
            id=uuid7(),
            job_type=IMPORT_JOB,
            user_id=user_id,
            source_id=source.id,
            idempotency_key=url_hash,
            status="queued",
        )
        db.add(latest)
    await db.commit()
    try:
        # 同一导入记录使用固定队列 ID，提交重试可补发尚未入队的任务。
        await redis.enqueue_job(
            "import_wechat_article_job",
            str(latest.id),
            str(user_id),
            url,
            _job_id=f"wechat:{latest.id}",
        )
    except RedisError:
        raise AppError(503, "QUEUE_UNAVAILABLE", "导入队列暂不可用，请稍后提交同一链接。") from None
    return _job_view(latest)


async def fetch_import(url: str) -> dict:
    response = await SafeHttpClient().get(url)
    if response.status_code == 429 or response.status_code >= 500:
        raise AppError(502, "PROVIDER_UNAVAILABLE", "微信暂时无法响应，稍后可重新导入。")
    final_url = str(response.request.url)
    raw = response.text if response.charset_encoding else response.content
    extracted = await asyncio.to_thread(extract_wechat_article, raw, final_url)
    if response.status_code != 200:
        raise AppError(502, "ARTICLE_UNAVAILABLE", "微信页面未返回可读取的正文。")
    redact = SecretRedactor(sensitive_params(final_url))
    markdown = redact(extracted.body.markdown)
    plain = plain_markdown(markdown)
    author = redact(extracted.author)[:255] if extracted.author else None
    return {
        "original_url": url,
        "canonical_url": url,
        "canonical_url_hash": digest(url),
        "title": redact(extracted.title)[:1024],
        "author": author,
        "published_at": extracted.published_at,
        "content_markdown": markdown,
        "content_text": plain,
        "content_hash": digest(plain),
        "word_count": len(plain.split()),
        "raw_metadata": {"import_mode": "wechat_single", "account_name": author},
    }


async def start_import(
    db: AsyncSession, job_id: UUID, user_id: UUID, url: str, attempt: int
) -> JobRun | None:
    run = await db.scalar(_import_runs(user_id).where(JobRun.id == job_id).with_for_update())
    if run is None or run.status not in ACTIVE_IMPORTS or run.idempotency_key != digest(url):
        return None
    if not await db.scalar(_import_source(run.source_id, user_id)):
        await fail_import(db, run, AppError(404, "NOT_FOUND", "公众号导入源已不可用。"))
        return None
    run.attempt = attempt
    run.status = "running"
    run.started_at = datetime.now(UTC)
    await db.commit()
    return run


async def fail_import(
    db: AsyncSession, run: JobRun, error: AppError, *, will_retry: bool = False
) -> None:
    now = datetime.now(UTC)
    await db.execute(
        update(JobRun)
        .where(
            JobRun.id == run.id, JobRun.attempt == run.attempt, JobRun.status.in_(ACTIVE_IMPORTS)
        )
        .values(
            status="queued" if will_retry else "failed",
            error_code=None if will_retry else error.code,
            error_summary=None if will_retry else error.message,
            finished_at=None if will_retry else now,
            duration_ms=round((now - run.started_at).total_seconds() * 1000)
            if run.started_at and not will_retry
            else None,
        )
    )
    await db.commit()


async def finish_import(db: AsyncSession, run: JobRun, data: dict) -> SavedArticles:
    # 同一私有容器的正文查重与写入串行化，HTTP 请求在事务外并行执行。
    source = await db.scalar(_import_source(run.source_id, run.user_id).with_for_update())
    record = await db.scalar(select(JobRun).where(JobRun.id == run.id).with_for_update())
    if record is None or record.status != "running" or record.attempt != run.attempt:
        return SavedArticles()
    if source is None:
        await fail_import(db, record, AppError(404, "NOT_FOUND", "公众号导入源已不可用。"))
        return SavedArticles()
    article_id = await _existing_article(
        db, source.id, data["canonical_url_hash"], data["content_hash"]
    )
    saved = SavedArticles()
    if article_id is None:
        saved = await save_articles(db, source, Capture(articles=[data]))
        record.items_new = len(saved.article_ids)
        article_id = saved.article_ids[0]
    now = datetime.now(UTC)
    record.article_id = article_id
    record.items_fetched = record.items_matched = record.items_parsed = 1
    record.parse_rate = 1.0
    record.status = "succeeded"
    record.finished_at = now
    record.duration_ms = round((now - record.started_at).total_seconds() * 1000)
    await db.commit()
    return saved
