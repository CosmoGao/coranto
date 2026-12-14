import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import AppError
from app.core.ssrf import SafeHttpClient
from app.models.accounts import User
from app.models.sources import (
    ACTIVE_DRIFT_STATUSES,
    ExtractorSpec,
    JobRun,
    Source,
    SourceDriftAlert,
)
from app.schemas.drift import ApplyRepair, DriftAlertView, SourceHealthDetail
from app.schemas.scraper import SCRAPER_TIERS
from app.schemas.sources import DriftSeverity, DriftSignal, JobRunView, SearchSourceConfig
from app.services.ai.cli_runner_client import CLIRunnerClient
from app.services.ai.provider import LLMClient, default_provider
from app.services.ai.quota import Quota
from app.services.ai.scraper_repair import Diagnosis, diagnose_scraper, validate_repair
from app.services.ingest import rss
from app.services.ingest.declarative import invalid_spec, stored_spec
from app.services.ingest.sandbox_client import SandboxClient
from app.services.ingest.urls import SecretRedactor, credential_values, origin, public_target
from app.services.ingest.wechat import WECHAT_BRIDGE, bridge_signatures, read_bridge_feed
from app.services.scraper_studio_service import (
    active_spec_query,
    append_spec_version,
)
from app.services.search_provider_service import adapter_for, enabled_provider
from app.services.source_service import (
    FETCH_JOB_TYPES,
    SOURCE_TYPES,
    health_for_failures,
    recent_runs,
    require_source,
    source_credentials,
    source_scope,
)
from app.services.wall_service import health_error_summary

HEALTHY_RATE = 0.70
LOW_RATE = 0.35
RATE_DROP = 0.50


@dataclass(frozen=True)
class Signal:
    kind: DriftSignal
    severity: DriftSeverity


def _rate(run: JobRun) -> float | None:
    if run.parse_rate is None:
        return None
    # 使用计数还原比例，避免 PostgreSQL REAL 舍入影响阈值判断。
    return run.items_parsed / run.items_matched if run.items_matched else 0.0


def _low(run: JobRun, baseline: float) -> bool:
    rate = _rate(run)
    return (
        rate is not None
        and run.items_matched > 0
        and (rate < LOW_RATE or round(baseline - rate, 7) >= RATE_DROP)
    )


def _signal(source: Source, failures: int, empty: int, runs: list[JobRun]) -> Signal | None:
    if failures >= 3:
        return Signal("consecutive_failures", "critical")
    baseline = source.baseline_parse_rate
    if empty >= 3 and (baseline is not None or source.source_type in SCRAPER_TIERS):
        return Signal("consecutive_empty", "critical" if empty >= 5 else "warning")
    if (
        baseline is not None
        and (baseline := round(baseline, 7)) >= HEALTHY_RATE
        and len(runs) == 2
        and all(_low(run, baseline) for run in runs)
    ):
        return Signal("parse_rate_drop", "critical" if _rate(runs[0]) == 0 else "warning")
    return None


def _completed_runs(run: JobRun):
    return (
        select(JobRun)
        .where(
            JobRun.source_id == run.source_id,
            JobRun.id != run.id,
            JobRun.job_type.in_(FETCH_JOB_TYPES),
            JobRun.status.in_(("succeeded", "failed")),
        )
        .order_by(JobRun.created_at.desc(), JobRun.id.desc())
    )


async def _baseline(db: AsyncSession, run: JobRun, rate: float) -> float:
    previous = await db.scalars(
        _completed_runs(run)
        .where(
            JobRun.status == "succeeded",
            JobRun.parse_rate.is_not(None),
            JobRun.items_matched > 0,
            JobRun.items_parsed * 10 >= JobRun.items_matched * 7,
        )
        .limit(4)
    )
    rates = [rate, *(row.items_parsed / row.items_matched for row in previous)]
    return sum(rates) / len(rates)


def _alerts(source_id: UUID):
    return select(SourceDriftAlert).where(SourceDriftAlert.source_id == source_id)


async def active_alert(db: AsyncSession, source_id: UUID) -> SourceDriftAlert | None:
    return await db.scalar(
        _alerts(source_id)
        .where(SourceDriftAlert.status.in_(ACTIVE_DRIFT_STATUSES))
        .execution_options(populate_existing=True)
    )


def _metrics(source: Source, run: JobRun | None) -> dict:
    return {
        "consecutive_failures": source.consecutive_failures,
        "consecutive_empty_runs": source.consecutive_empty_runs,
        "baseline_parse_rate": source.baseline_parse_rate,
        "last_parse_rate": source.last_parse_rate,
        "items_matched": run.items_matched if run else None,
        "items_parsed": run.items_parsed if run else None,
        "parse_rate": _rate(run) if run else None,
    }


def _open_alert(
    db: AsyncSession, source: Source, signal: Signal, run: JobRun | None
) -> SourceDriftAlert:
    metrics = _metrics(source, run)
    alert = SourceDriftAlert(
        source_id=source.id,
        status="open",
        signal_type=signal.kind,
        severity=signal.severity,
        metrics_json={**metrics, "trigger": metrics},
    )
    db.add(alert)
    source.drift_state = "alerting"
    return alert


def _close_alert(
    source: Source, alert: SourceDriftAlert, status: str, user_id: UUID | None = None
) -> None:
    alert.status = status
    alert.resolved_at = datetime.now(UTC)
    alert.resolved_by_user_id = user_id
    source.drift_state = "none"


async def observe_capture(db: AsyncSession, source: Source, run: JobRun) -> None:
    """在 Worker 持有源行锁时更新遥测与单活告警。"""
    if run.status == "skipped":
        return

    previous = list(await db.scalars(_completed_runs(run).limit(2)))
    prior_signal = _signal(
        source, source.consecutive_failures, source.consecutive_empty_runs, previous
    )
    rate = _rate(run)
    failed = run.status == "failed"
    source.consecutive_failures = source.consecutive_failures + 1 if failed else 0
    source.consecutive_empty_runs = (
        source.consecutive_empty_runs + 1
        if not failed and rate == 0 and run.items_matched == 0
        else 0
    )
    if rate is not None:
        source.last_parse_rate = rate
    signal = _signal(
        source, source.consecutive_failures, source.consecutive_empty_runs, [run, *previous[:1]]
    )
    recovered = not failed and rate is not None and rate >= HEALTHY_RATE
    if recovered:
        source.baseline_parse_rate = await _baseline(db, run, rate)

    alert = await active_alert(db, source.id)
    if alert:
        alert.metrics_json = {**alert.metrics_json, **_metrics(source, run)}
        alert.updated_at = run.finished_at
        if recovered and alert.status == "open":
            _close_alert(source, alert, "resolved")
            alert = None
        elif signal:
            alert.signal_type, alert.severity = signal.kind, signal.severity
    elif signal:
        latest = await db.scalar(
            _alerts(source.id)
            .order_by(SourceDriftAlert.created_at.desc(), SourceDriftAlert.id.desc())
            .limit(1)
        )
        dismissed_current_signal = (
            latest
            and latest.status == "dismissed"
            and prior_signal == signal == Signal(latest.signal_type, latest.severity)
        )
        if not dismissed_current_signal:
            alert = _open_alert(db, source, signal, run)

    source.health_status = health_for_failures(source.consecutive_failures)
    severity = alert.severity if alert and not recovered else signal.severity if signal else None
    if severity == "critical":
        source.health_status = "failing"
    elif severity == "warning" and source.health_status == "healthy":
        source.health_status = "degraded"


def alert_view(alert: SourceDriftAlert) -> DriftAlertView:
    return DriftAlertView(
        id=alert.id,
        source_id=alert.source_id,
        signal_type=alert.signal_type,
        severity=alert.severity,
        status=alert.status,
        metrics_json=alert.metrics_json,
        diagnosis_summary=alert.diagnosis_summary,
        change_summary=alert.change_summary,
        warnings=alert.warnings_json,
        studio_url=alert.studio_url,
        proposed_spec=alert.proposed_spec_json,
        spec_diff=alert.spec_diff_json or [],
        preview_samples=alert.preview_samples_json or [],
        proposed_from_version=alert.proposed_from_version,
        applied_spec_version=alert.applied_spec_version,
        created_at=alert.created_at,
        updated_at=alert.updated_at,
        diagnosed_at=alert.diagnosed_at,
        resolved_at=alert.resolved_at,
    )


def _can_repair(source: Source, user: User) -> bool:
    if source.visibility == "private":
        return source.owner_user_id == user.id
    return user.role == "admin"


async def _managed_source(db: AsyncSession, source_id: UUID, user: User) -> Source:
    source = await db.scalar(
        select(Source)
        .where(
            Source.id == source_id,
            Source.deleted_at.is_(None),
            Source.source_type.in_(SOURCE_TYPES),
            source_scope(user.id),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if source is None:
        raise AppError(404, "NOT_FOUND", "找不到该信息源。")
    if not _can_repair(source, user):
        raise AppError(403, "FORBIDDEN", "公共源由管理员执行诊断与修复。")
    return source


async def health_detail(db: AsyncSession, source_id: UUID, user: User) -> SourceHealthDetail:
    source, subscription = await require_source(db, user.id, source_id)
    alert = await active_alert(db, source_id)
    runs = await recent_runs(db, source_id, limit=15)
    version = None
    if tier := SCRAPER_TIERS.get(source.source_type):
        version = await db.scalar(
            active_spec_query(source_id, tier).with_only_columns(ExtractorSpec.version)
        )
    return SourceHealthDetail(
        source_id=source_id,
        source_title=subscription.custom_title or source.title,
        source_type=source.source_type,
        health_status=source.health_status,
        drift_state=source.drift_state,
        baseline_parse_rate=source.baseline_parse_rate,
        last_parse_rate=source.last_parse_rate,
        consecutive_failures=source.consecutive_failures,
        consecutive_empty_runs=source.consecutive_empty_runs,
        job_runs=[
            JobRunView.model_validate(run).model_copy(
                update={
                    "error_summary": health_error_summary(
                        run.error_summary is not None, run.error_code
                    )
                }
            )
            for run in runs
        ],
        drift_alert=alert_view(alert) if alert else None,
        active_spec_version=version,
        can_repair=_can_repair(source, user),
    )


async def _diagnose_rss(source: Source, credentials: dict) -> Diagnosis:
    url = credentials.get("feed_url") or source.feed_url
    if not url:
        return Diagnosis("缺少 Feed 地址。请编辑信息源，填写有效的 RSS 或 Atom 地址。")
    shared = source.visibility == "shared"
    wechat = source.source_type == WECHAT_BRIDGE

    def allowed(target: httpx.URL) -> bool:
        public = not bridge_signatures(str(target)) if wechat else public_target(target)
        return (not shared or public) and (not credentials or origin(target) == origin(url))

    try:
        response = await SafeHttpClient().get(
            url, headers=rss.feed_headers(credentials), target_allowed=allowed
        )
    except AppError as error:
        if error.code == "SSRF_BLOCKED":
            raise
        return Diagnosis("无法连接 Feed。请检查站点是否在线以及 Feed 地址是否有效。")
    code = response.status_code
    if code in {401, 403}:
        return Diagnosis(f"Feed 返回 HTTP {code}。请检查访问权限，并在信息源设置中更新凭据。")
    if code in {404, 410}:
        return Diagnosis(
            f"Feed 返回 HTTP {code}。请检查站点是否迁移或下线了订阅地址。",
            studio_url=(source.site_url or source.feed_url) if not credentials else None,
        )
    if code != 200:
        return Diagnosis(f"Feed 返回 HTTP {code}。请检查上游服务状态后重新诊断。")
    try:
        if wechat:
            count, _ = await asyncio.to_thread(
                read_bridge_feed, response, str(response.request.url), allow_json=True
            )
        else:
            parsed = await asyncio.to_thread(rss.parse_feed, response)
            rss.feed_format(parsed)
            count = len(parsed.entries)
    except AppError:
        if wechat:
            return Diagnosis("无法识别公众号 Feed 格式。请核对桥接地址和访问凭据。")
        return Diagnosis(
            "当前地址已无法解析为 RSS 或 Atom。请更新 Feed 地址，或在抓取器工作室配置站点页面。",
            studio_url=(source.site_url or source.feed_url) if not credentials else None,
        )
    if not count:
        return Diagnosis("Feed 格式有效，当前没有条目。请检查站点是否仍在发布订阅内容。")
    return Diagnosis(f"Feed 格式有效，返回 {count} 条条目。请检查条目链接、正文和近期采集记录。")


async def _diagnose_search(db: AsyncSession, settings: Settings, source: Source) -> Diagnosis:
    config = SearchSourceConfig.model_validate(source.config_json)
    try:
        adapter, _ = adapter_for(await enabled_provider(db, config.search_provider_id), settings)
        await db.commit()
        results = await adapter.search(config)
    except AppError as error:
        if error.code == "SSRF_BLOCKED":
            raise
        return Diagnosis("无法执行搜索。请检查关键词、搜索服务状态和系统管理中的服务配置。")
    if results:
        return Diagnosis(f"搜索服务返回 {len(results)} 条结果。请检查结果站点和正文可访问性。")
    return Diagnosis("搜索服务可连接，当前没有匹配结果。请调整关键词或站点范围。")


def _capture_config(source: Source) -> tuple:
    return (
        source.source_type,
        source.visibility,
        source.canonical_locator,
        source.site_url,
        source.feed_url,
        source.config_json,
        source.encrypted_credentials,
    )


def _changed() -> AppError:
    return AppError(409, "CONFLICT", "告警或生效规范已变更，请刷新后重新诊断。")


async def diagnose(
    db: AsyncSession,
    sessions: async_sessionmaker[AsyncSession],
    settings: Settings,
    source_id: UUID,
    user: User,
    *,
    runner: CLIRunnerClient | None = None,
    redis=None,
) -> SourceDriftAlert:
    source = await _managed_source(db, source_id, user)
    alert = await active_alert(db, source_id)
    runs = await recent_runs(db, source_id, limit=5)
    if alert is None:
        if source.health_status not in {"degraded", "failing"}:
            raise AppError(409, "CONFLICT", "该信息源当前没有需要诊断的采集异常。")
        signal = _signal(
            source, source.consecutive_failures, source.consecutive_empty_runs, runs[:2]
        ) or Signal("consecutive_failures", "warning")
        alert = _open_alert(db, source, signal, runs[0] if runs else None)
    config = _capture_config(source)
    tier = SCRAPER_TIERS.get(source.source_type)
    version = await db.scalar(active_spec_query(source_id, tier)) if tier else None
    # 现场探测、模型计费与试跑期间释放源行锁，让采集和版本操作继续执行。
    await db.commit()
    alert_id, diagnosed_at = alert.id, alert.diagnosed_at
    credentials = source_credentials(source, settings)
    if tier:
        if version is None:
            raise invalid_spec()
        client = LLMClient(
            await default_provider(db), settings, Quota(sessions, settings), runner=runner
        )
        await db.commit()
        diagnosis = await diagnose_scraper(
            client,
            user.id,
            source_id,
            stored_spec(version.spec_json, tier),
            credentials,
            [
                {"status": run.status, "error_code": run.error_code, "parse_rate": _rate(run)}
                for run in runs
            ],
            sandbox=SandboxClient(settings),
            shared=source.visibility == "shared",
            redis=redis,
        )
    elif source.source_type == WECHAT_BRIDGE and source.config_json.get("mode") == "provider":
        diagnosis = Diagnosis("请核对 Feed ID 或 RSSHub 路由，并让管理员在系统管理中测试桥接服务。")
    elif source.source_type in ("rss", WECHAT_BRIDGE):
        diagnosis = await _diagnose_rss(source, credentials)
    else:
        diagnosis = await _diagnose_search(db, settings, source)

    source = await _managed_source(db, source_id, user)
    alert = await active_alert(db, source_id)
    if (
        alert is None
        or alert.id != alert_id
        or alert.diagnosed_at != diagnosed_at
        or _capture_config(source) != config
    ):
        raise _changed()
    if version is not None:
        current_version = await db.scalar(
            active_spec_query(source_id, tier).with_only_columns(ExtractorSpec.version)
        )
        if current_version != version.version:
            raise _changed()
    proposal = diagnosis.spec
    alert.status = "proposal_ready" if proposal else "open"
    alert.diagnosis_summary = diagnosis.summary
    alert.change_summary = diagnosis.change_summary
    alert.warnings_json = diagnosis.warnings
    alert.studio_url = diagnosis.studio_url
    alert.proposed_spec_json = proposal.model_dump(mode="json") if proposal else None
    alert.spec_diff_json = (
        [change.model_dump(mode="json") for change in diagnosis.changes] if proposal else None
    )
    alert.preview_samples_json = (
        [sample.model_dump(mode="json") for sample in diagnosis.samples] if proposal else None
    )
    alert.proposed_from_version = version.version if proposal and version else None
    alert.triggered_by_user_id = user.id
    alert.diagnosed_at = datetime.now(UTC)
    source.drift_state = "repair_proposed" if proposal else "alerting"
    return alert


async def apply_repair(
    db: AsyncSession, settings: Settings, source_id: UUID, user: User, data: ApplyRepair
) -> tuple[Source, SourceDriftAlert]:
    source = await _managed_source(db, source_id, user)
    alert = await active_alert(db, source_id)
    tier = SCRAPER_TIERS.get(source.source_type)
    if (
        tier is None
        or alert is None
        or alert.id != data.alert_id
        or alert.status != "proposal_ready"
        or alert.proposed_spec_json is None
        or (
            data.expected_diagnosed_at is not None
            and data.expected_diagnosed_at != alert.diagnosed_at
        )
        or (
            source.credential_updated_at
            and alert.diagnosed_at
            and source.credential_updated_at > alert.diagnosed_at
        )
    ):
        raise _changed()
    current = await db.scalar(active_spec_query(source_id, tier))
    expected = data.expected_from_version or alert.proposed_from_version
    if (
        current is None
        or current.version != expected
        or current.version != alert.proposed_from_version
    ):
        raise _changed()
    credentials = source_credentials(source, settings)
    spec = validate_repair(
        stored_spec(current.spec_json, tier),
        stored_spec(alert.proposed_spec_json, tier),
        credentials,
        SecretRedactor(credential_values(credentials)),
    )
    row = ExtractorSpec(
        source_id=source.id,
        tier=tier,
        spec_json=spec.model_dump(mode="json"),
        origin="ai_repaired",
        parent_version=current.version,
        created_by_user_id=user.id,
        change_summary=alert.change_summary,
        sample_preview_json=alert.preview_samples_json,
    )
    await append_spec_version(db, row)
    _close_alert(source, alert, "resolved", user.id)
    alert.applied_spec_version = row.version
    source.consecutive_failures = source.consecutive_empty_runs = 0
    source.last_error_summary = None
    source.health_status = "healthy"
    source.etag = source.last_modified = None
    source.next_fetch_at = datetime.now(UTC)
    return source, alert


async def dismiss(
    db: AsyncSession, source_id: UUID, user: User, alert_id: UUID | None
) -> SourceDriftAlert:
    source = await _managed_source(db, source_id, user)
    alert = await active_alert(db, source_id)
    if alert is None or (alert_id is not None and alert.id != alert_id):
        raise _changed()
    _close_alert(source, alert, "dismissed", user.id)
    return alert
