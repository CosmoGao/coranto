import asyncio
import logging
import re
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID

from arq.connections import ArqRedis
from redis.exceptions import RedisError
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from app.core.config import Settings
from app.core.errors import AppError
from app.models.accounts import User
from app.models.providers import LLMUsageLog
from app.models.reader import ArticleEnrichment, BasketItem
from app.models.reports import Report, ReportArticle, ReportTemplate
from app.models.sources import Article
from app.schemas.reader import ArticleFilter
from app.schemas.reports import (
    CitationView,
    ReportCreate,
    ReportCreated,
    ReportDetail,
    ReportListItem,
    ReportTrigger,
    TemplateContent,
    TemplateCreate,
    TemplatePatch,
    TemplateView,
)
from app.schemas.sources import Page
from app.services.ai.cli_runner_client import CLIRunnerClient
from app.services.ai.cli_slots import CLISlotLease
from app.services.ai.provider import LLMClient, default_provider
from app.services.ai.quota import Quota
from app.services.ai.reporter import (
    Emit,
    Material,
    ReportPlan,
    freeze_excerpts,
    plan_report,
    synthesize,
)
from app.services.article_service import _filtered, article_rows, visible_articles
from app.services.basket_service import basket_rows, lock_basket
from app.services.ingest.urls import normalized_url, sensitive_params

logger = logging.getLogger(__name__)
Generation = tuple[LLMClient, ReportPlan, list[Material]]
GENERATION_TIMEOUT = 360
CLI_REPORT_GENERATION_TIMEOUT = 600
CANCELLED = "报告生成已取消。"
INTERRUPTED = "报告生成已中断，请重新生成。"
TIMED_OUT = "报告生成已超时，请缩短素材或稍后重试。"
FINAL_STATES = {"completed", "failed", "cancelled"}
WORKER_REPORT_TRIGGERS = ("manual", "api", "mcp")


def report_generation_timeout(llm: LLMClient) -> int:
    """HTTP 报告保持 360s 超时；原生 CLI 报告在 [360s, 600s] 内按 cli_timeout + 180s 计算。"""
    if getattr(llm, "runner", None) is None:
        return GENERATION_TIMEOUT
    provider = getattr(llm, "provider", None)
    cli_config = getattr(provider, "cli_config_json", None) or {}
    cli_timeout = int(cli_config.get("timeout_seconds", 180))
    return max(GENERATION_TIMEOUT, min(CLI_REPORT_GENERATION_TIMEOUT, cli_timeout + 180))


def _visible_template(template, user_id: UUID):
    return or_(
        template.visibility.in_(("system", "shared")),
        and_(template.visibility == "private", template.user_id == user_id),
    )


def templates_query(user_id: UUID):
    return select(ReportTemplate).where(_visible_template(ReportTemplate, user_id))


def _can_edit_template(template: ReportTemplate, user: User) -> bool:
    return not template.is_system and (
        template.user_id == user.id or (template.visibility == "shared" and user.role == "admin")
    )


def _template_views_query(user_id: UUID):
    origin = aliased(ReportTemplate)
    return (
        select(ReportTemplate, User.display_name, origin.id)
        .outerjoin(User, User.id == ReportTemplate.user_id)
        .outerjoin(
            origin,
            and_(
                origin.id == ReportTemplate.forked_from_id,
                _visible_template(origin, user_id),
            ),
        )
    )


def _template_view(
    user: User, template: ReportTemplate, owner_name: str | None, origin_id: UUID | None
) -> TemplateView:
    return TemplateView(
        **_template_content(template),
        id=template.id,
        is_system=template.is_system,
        visibility=template.visibility,
        slug=template.slug,
        owner_user_id=template.user_id,
        owner_display_name=owner_name,
        can_edit=_can_edit_template(template, user),
        forked_from_id=origin_id,
        created_at=template.created_at,
        updated_at=template.updated_at,
    )


async def list_templates(db: AsyncSession, user: User) -> list[TemplateView]:
    query = (
        _template_views_query(user.id)
        .where(_visible_template(ReportTemplate, user.id))
        .order_by(ReportTemplate.is_system.desc(), ReportTemplate.created_at, ReportTemplate.id)
    )
    return [_template_view(user, *row) for row in await db.execute(query)]


async def get_template_view(db: AsyncSession, user: User, template_id: UUID) -> TemplateView:
    row = (
        await db.execute(
            _template_views_query(user.id).where(
                ReportTemplate.id == template_id, _visible_template(ReportTemplate, user.id)
            )
        )
    ).one_or_none()
    if row is None:
        raise AppError(404, "NOT_FOUND", "找不到指定提示词模板。")
    return _template_view(user, *row)


async def get_template(
    db: AsyncSession, user_id: UUID, template_id: UUID, *, lock: bool = False
) -> ReportTemplate:
    query = templates_query(user_id).where(ReportTemplate.id == template_id)
    if lock:
        query = query.with_for_update(read=True, key_share=True)
    template = await db.scalar(query)
    if template is None:
        raise AppError(404, "NOT_FOUND", "找不到指定提示词模板。")
    return template


async def _editable_template(db: AsyncSession, user: User, template_id: UUID) -> ReportTemplate:
    template = await db.scalar(
        templates_query(user.id).where(ReportTemplate.id == template_id).with_for_update()
    )
    if template is None:
        raise AppError(404, "NOT_FOUND", "找不到指定提示词模板。")
    if template.is_system:
        raise AppError(403, "FORBIDDEN", "系统模板为只读，可复制为个人模板。")
    if not _can_edit_template(template, user):
        raise AppError(403, "FORBIDDEN", "仅作者或管理员可编辑共享模板，可复制为个人模板。")
    return template


async def _save_template_view(
    db: AsyncSession, user: User, template: ReportTemplate
) -> TemplateView:
    await db.flush()
    row = (
        await db.execute(_template_views_query(user.id).where(ReportTemplate.id == template.id))
    ).one()
    view = _template_view(user, *row)
    await db.commit()
    return view


async def add_template(db: AsyncSession, user: User, data: TemplateCreate) -> TemplateView:
    template = ReportTemplate(user_id=user.id, **data.model_dump())
    db.add(template)
    return await _save_template_view(db, user, template)


async def edit_template(
    db: AsyncSession, user: User, template_id: UUID, data: TemplatePatch
) -> TemplateView:
    template = await _editable_template(db, user, template_id)
    for name, value in data.model_dump(exclude_unset=True).items():
        setattr(template, name, value)
    return await _save_template_view(db, user, template)


async def delete_template(db: AsyncSession, user: User, template_id: UUID) -> None:
    await db.delete(await _editable_template(db, user, template_id))
    await db.commit()


def _template_content(template: ReportTemplate) -> dict:
    return {name: getattr(template, name) for name in TemplateContent.model_fields}


async def fork_template(db: AsyncSession, user: User, template_id: UUID) -> TemplateView:
    original = await get_template(db, user.id, template_id, lock=True)
    if original.visibility == "private":
        raise AppError(403, "FORBIDDEN", "仅系统模板与团队共享模板可复制派生。")
    content = _template_content(original)
    content["name"] = f"{original.name[:125]} 副本"
    template = ReportTemplate(
        **content,
        user_id=user.id,
        visibility="private",
        forked_from_id=original.id,
    )
    db.add(template)
    return await _save_template_view(db, user, template)


def _template_snapshot(template: ReportTemplate | None, user: User) -> dict:
    if template is None:
        return TemplateContent(
            name="临时报告",
            system_prompt="你是邸报编辑。围绕用户的关注点综合材料。",
            user_prompt_template="综合 {{article_count}} 篇材料。临时要求：{{extra_requirements}}",
            default_language=user.preferred_lang,
        ).model_dump()
    return _template_content(template)


def _freeze_material(rows: Sequence) -> list[dict]:
    snapshots = []
    for article, source_name, enrichment, _ in rows:
        lead, body = freeze_excerpts(article.content_text or article.content_markdown)
        snapshots.append(
            {
                "title": article.title,
                "title_translated": enrichment.title_translated if enrichment else None,
                "original_url": (
                    normalized_url(article.original_url, omit_sensitive=True)
                    if sensitive_params(article.original_url)
                    else article.original_url
                ),
                "source_name": source_name,
                "published_at": article.published_at.isoformat() if article.published_at else None,
                "fetched_at": article.fetched_at.isoformat(),
                "one_liner": enrichment.one_liner if enrichment else None,
                "key_points": enrichment.key_points if enrichment else [],
                "lead_excerpt": lead,
                "body_excerpt": body,
            }
        )
    return snapshots


def materials_from(snapshots: Sequence[dict]) -> list[Material]:
    return [
        Material(
            number,
            snapshot["title_translated"] or snapshot["title"],
            snapshot["source_name"],
            (snapshot["published_at"] or snapshot.get("fetched_at", ""))[:10],
            snapshot["one_liner"] or "",
            snapshot["key_points"],
            snapshot.get("lead_excerpt", ""),
            snapshot.get("body_excerpt", ""),
        )
        for number, snapshot in enumerate(snapshots, start=1)
    ]


async def create_report(
    db: AsyncSession,
    user: User,
    settings: Settings,
    quota: Quota,
    data: ReportCreate,
    *,
    trigger_mode: ReportTrigger | None = None,
) -> ReportCreated:
    """冻结选材并创建报告，由调用方提交或认领。"""
    template = (
        await get_template(db, user.id, data.template_id, lock=True) if data.template_id else None
    )
    if not template and not data.extra_instructions:
        raise AppError(422, "VALIDATION_ERROR", "请选择模板，或填写临时追加要求。")
    if data.clear_basket_after or (data.article_ids is None and data.filters is None):
        await lock_basket(db, user.id)
    if data.filters is not None:
        rows = await filtered_material_rows(
            db, user, data.filters, min(data.max_articles, settings.coranto_basket_limit)
        )
    else:
        query = article_rows(user)
        if data.article_ids is None:
            query = basket_rows(user, query)
        else:
            query = query.where(Article.id.in_(data.article_ids))
        rows = (
            await db.execute(query.with_for_update(of=Article, read=True, key_share=True))
        ).all()
    if data.article_ids is not None:
        by_id = {row[0].id: row for row in rows}
        ids = list(dict.fromkeys(data.article_ids))
        if len(by_id) != len(ids):
            raise AppError(404, "NOT_FOUND", "部分文章已不可访问，请更新选材后重试。")
        rows = [by_id[article_id] for article_id in ids]
    if not rows:
        raise AppError(422, "BASKET_EMPTY", "请先选择至少一篇可访问的文章。")
    if len(rows) > settings.coranto_basket_limit:
        raise AppError(
            422, "BASKET_LIMIT", f"每份报告最多使用 {settings.coranto_basket_limit} 篇文章。"
        )

    return await prepare_report(
        db,
        user,
        settings,
        quota,
        data,
        rows,
        template,
        trigger_mode=trigger_mode or ("api" if data.execution_mode == "async" else "manual"),
    )


async def filtered_material_rows(
    db: AsyncSession,
    user: User,
    filters: ArticleFilter,
    limit: int,
    *,
    date_window: tuple[datetime, datetime] | None = None,
):
    query = (
        _filtered(user, filters, date_window=date_window)
        .order_by(
            ArticleEnrichment.importance_score.desc().nulls_last(),
            Article.published_at.desc().nulls_last(),
            Article.fetched_at.desc(),
            Article.id,
        )
        .limit(limit)
        .with_for_update(of=Article, read=True, key_share=True)
    )
    return (await db.execute(query)).all()


def worker_report():
    return or_(Report.trigger_mode.in_(WORKER_REPORT_TRIGGERS), Report.generation_attempt > 1)


def report_job_id(report_id: UUID, attempt: int = 1) -> str:
    # 第一轮沿用升级前的任务键和参数，避免补投递时重复入队。
    key = f"generate_report:{report_id}"
    return key if attempt == 1 else f"{key}:{attempt}"


async def enqueue_report_generation(redis: ArqRedis, report_id: UUID, attempt: int = 1) -> None:
    try:
        args = (str(report_id),) if attempt == 1 else (str(report_id), attempt)
        await redis.enqueue_job(
            "generate_report_job", *args, _job_id=report_job_id(report_id, attempt)
        )
    except RedisError:
        # 报告已持久化，Worker 会补投递尚未开始生成的报告。
        logger.warning("报告队列暂不可用，等待重新投递")


async def prepare_report(
    db: AsyncSession,
    user: User,
    settings: Settings,
    quota: Quota,
    data: ReportCreate,
    rows: Sequence,
    template: ReportTemplate | None,
    *,
    schedule_id: UUID | None = None,
    trigger_mode: ReportTrigger = "manual",
) -> ReportCreated:
    snapshot = _template_snapshot(template, user)
    snapshots = await asyncio.to_thread(_freeze_material, rows)
    strategy = "direct"
    if rows:
        llm = LLMClient(await default_provider(db), settings, quota)
        plan = await asyncio.to_thread(
            plan_report,
            llm.provider.max_context_tokens,
            snapshot,
            data.extra_instructions,
            materials_from(snapshots),
        )
        strategy = plan.strategy
        await check_initial_quota(quota, user.id, llm, plan)

    articles = [row[0].id for row in rows]
    citations = {
        index: CitationView(article_id=article_id, **frozen)
        for index, (article_id, frozen) in enumerate(zip(articles, snapshots, strict=True), start=1)
    }
    clear_items = []
    if data.clear_basket_after:
        clear_items = list(
            await db.scalars(
                select(BasketItem.id).where(
                    BasketItem.user_id == user.id, BasketItem.article_id.in_(articles)
                )
            )
        )
    filters = data.filters if data.filters is not None else data.filter_snapshot
    report = Report(
        user_id=user.id,
        template_id=template.id if template else None,
        schedule_id=schedule_id,
        trigger_mode=trigger_mode,
        template_snapshot=snapshot,
        title=data.title or f"{snapshot['name']} · {datetime.now(UTC):%Y-%m-%d}",
        status="pending" if rows else "completed",
        content_markdown="" if rows else _empty_report_content(snapshot["default_language"]),
        completed_at=None if rows else datetime.now(UTC),
        extra_instructions=data.extra_instructions,
        filter_snapshot=filters.model_dump(mode="json", exclude_unset=True) if filters else {},
        synthesis_strategy=strategy,
        citations_json={
            str(key): value.model_dump(mode="json") for key, value in citations.items()
        },
        clear_basket_item_ids=clear_items,
    )
    db.add(report)
    await db.flush()
    db.add_all(
        ReportArticle(
            report_id=report.id,
            citation_index=index,
            article_id=article_id,
            article_snapshot=frozen,
        )
        for index, (article_id, frozen) in enumerate(zip(articles, snapshots, strict=True), start=1)
    )
    return ReportCreated(
        id=report.id,
        status=report.status,
        generation_attempt=report.generation_attempt,
        synthesis_strategy=strategy,
        citations=citations,
    )


def _empty_report_content(language: str) -> str:
    if language.lower().startswith("zh"):
        return "本期回看窗口内没有符合筛选条件的文章。"
    return "No articles matched the filters in this reporting window."


def report_query(user_id: UUID, report_id: UUID):
    return select(Report).where(Report.user_id == user_id, Report.id == report_id)


def _missing() -> AppError:
    return AppError(404, "NOT_FOUND", "找不到指定报告。")


async def expire_reports(
    db: AsyncSession, user_id: UUID | None = None, report_id: UUID | None = None
) -> None:
    query = update(Report).where(
        Report.status == "streaming",
        or_(Report.generation_deadline <= func.now(), Report.generation_deadline.is_(None)),
    )
    if user_id is not None:
        query = query.where(Report.user_id == user_id)
    if report_id is not None:
        query = query.where(Report.id == report_id)
    await db.execute(
        query.values(
            status="failed",
            error_code="REPORT_INTERRUPTED",
            error_message=INTERRUPTED,
            completed_at=func.now(),
            generation_deadline=None,
        )
    )


async def get_report(
    db: AsyncSession, user_id: UUID, report_id: UUID, *, lock: bool = False, expire: bool = True
) -> Report:
    if expire:
        await expire_reports(db, user_id, report_id)
    query = report_query(user_id, report_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    report = await db.scalar(query)
    if report is None:
        raise _missing()
    return report


async def snapshots_for_report(
    db: AsyncSession, report: Report
) -> tuple[dict[int, CitationView], list[dict]]:
    allowed = visible_articles(report.user_id).with_only_columns(Article.id)
    rows = (
        await db.execute(
            select(ReportArticle, ReportArticle.article_id.in_(allowed))
            .where(ReportArticle.report_id == report.id)
            .order_by(ReportArticle.citation_index)
        )
    ).all()
    citations = {
        entry.citation_index: CitationView(
            article_id=entry.article_id if accessible else None, **entry.article_snapshot
        )
        for entry, accessible in rows
    }
    return citations, [entry.article_snapshot for entry, _ in rows]


def _summary(report: Report) -> ReportListItem:
    return ReportListItem(
        id=report.id,
        title=report.title,
        template_name=report.template_snapshot["name"],
        status=report.status,
        generation_attempt=report.generation_attempt,
        synthesis_strategy=report.synthesis_strategy,
        article_count=len(report.citations_json),
        created_at=report.created_at,
        completed_at=report.completed_at,
        schedule_id=report.schedule_id,
        trigger_mode=report.trigger_mode,
    )


async def list_reports(
    db: AsyncSession, user_id: UUID, page: int, size: int
) -> Page[ReportListItem]:
    await expire_reports(db, user_id)
    select_items = select(Report).where(Report.user_id == user_id)
    total = (
        await db.scalar(select_items.with_only_columns(func.count(), maintain_column_froms=True))
        or 0
    )
    reports = await db.scalars(
        select_items.order_by(Report.created_at.desc(), Report.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    result = Page(
        items=[_summary(report) for report in reports],
        total=total,
        page=page,
        page_size=size,
        has_next=total > page * size,
    )
    await db.commit()
    return result


async def report_detail(db: AsyncSession, user_id: UUID, report_id: UUID) -> ReportDetail:
    report = await get_report(db, user_id, report_id)
    citations, _ = await snapshots_for_report(db, report)
    result = ReportDetail(
        **_summary(report).model_dump(),
        template_id=report.template_id,
        template_snapshot=report.template_snapshot,
        filter_snapshot=report.filter_snapshot,
        extra_instructions=report.extra_instructions,
        content_markdown=report.content_markdown,
        citations=citations,
        model_used=report.model_used,
        prompt_tokens=report.prompt_tokens,
        completion_tokens=report.completion_tokens,
        invalid_citations_stripped=report.invalid_citations_stripped,
        error_code=report.error_code,
        error_message=report.error_message,
    )
    await db.commit()
    return result


def error_report(report: Report, code: str, message: str, status: str = "failed") -> None:
    report.status = status
    report.error_code = code
    report.error_message = message
    report.completed_at = datetime.now(UTC)
    report.generation_deadline = None


async def cancel_report(db: AsyncSession, user_id: UUID, report_id: UUID, attempt: int) -> Report:
    report = await get_report(db, user_id, report_id, lock=True)
    if report.generation_attempt != attempt:
        raise AppError(409, "REPORT_ATTEMPT_CHANGED", "报告生成轮次已变更，请刷新后再操作。")
    if report.status not in {"pending", "streaming", "cancelled"}:
        raise AppError(409, "CONFLICT", "该报告已结束生成。")
    if report.status != "cancelled":
        error_report(report, "REPORT_CANCELLED", CANCELLED, "cancelled")
    await db.commit()
    return report


async def remove_report(db: AsyncSession, user_id: UUID, report_id: UUID) -> None:
    report = await get_report(db, user_id, report_id, lock=True)
    if report.status == "streaming":
        raise AppError(409, "CONFLICT", "请先取消生成，再删除报告。")
    await db.delete(report)
    await db.commit()


async def check_initial_quota(
    quota: Quota, user_id: UUID, llm: LLMClient, plan: ReportPlan
) -> None:
    is_direct = plan.strategy == "direct"
    charge = llm.charge(
        "report_direct" if is_direct else "report_map",
        user_id,
        tier="reasoning" if is_direct else "light",
    )
    await quota.check(charge, estimate=plan.initial_estimate)


async def _plan_generation(
    db: AsyncSession,
    report: Report,
    settings: Settings,
    quota: Quota,
    snapshots: list[dict],
    *,
    runner: CLIRunnerClient | None = None,
) -> Generation:
    if not snapshots:
        raise AppError(422, "BASKET_EMPTY", "报告没有可生成的文章快照。")
    llm = LLMClient(await default_provider(db), settings, quota, runner=runner)
    materials = materials_from(snapshots)
    plan = await asyncio.to_thread(
        plan_report,
        llm.provider.max_context_tokens,
        report.template_snapshot,
        report.extra_instructions,
        materials,
        force_map=report.synthesis_strategy == "map_reduce",
    )
    return llm, plan, materials


async def retry_report(
    db: AsyncSession,
    user: User,
    report_id: UUID,
    attempt: int,
    settings: Settings,
    quota: Quota,
) -> ReportCreated:
    report = await get_report(db, user.id, report_id, lock=True)
    if report.generation_attempt != attempt or report.status not in {"failed", "cancelled"}:
        raise AppError(409, "CONFLICT", "报告状态已变更，请查看当前轮次。")
    citations, snapshots = await snapshots_for_report(db, report)
    llm, plan, _ = await _plan_generation(db, report, settings, quota, snapshots)
    await check_initial_quota(quota, user.id, llm, plan)
    report.generation_attempt += 1
    report.status = "pending"
    report.synthesis_strategy = plan.strategy
    report.completed_at = None
    report.error_code = None
    report.error_message = None
    report.content_markdown = ""
    report.model_used = None
    report.prompt_tokens = 0
    report.completion_tokens = 0
    report.invalid_citations_stripped = 0
    await db.commit()
    return ReportCreated(
        id=report.id,
        status=report.status,
        generation_attempt=report.generation_attempt,
        synthesis_strategy=report.synthesis_strategy,
        citations=citations,
    )


async def claim_report(
    db: AsyncSession,
    user: User,
    report_id: UUID,
    settings: Settings,
    quota: Quota,
    attempt: int = 1,
    *,
    runner: CLIRunnerClient | None = None,
) -> tuple[Report, Generation | None] | None:
    report = await db.scalar(
        report_query(user.id, report_id)
        .where(Report.generation_attempt == attempt, Report.status == "pending")
        .with_for_update()
    )
    if report is None:
        return None
    generation = None
    if user.is_active:
        try:
            _, snapshots = await snapshots_for_report(db, report)
            generation = await _plan_generation(
                db, report, settings, quota, snapshots, runner=runner
            )
            llm, plan, _ = generation
            report.synthesis_strategy = plan.strategy
            report.model_used = llm.provider.reasoning_model
            report.status = "streaming"
            report.generation_deadline = datetime.now(UTC) + timedelta(
                seconds=report_generation_timeout(llm) + 20
            )
        except AppError as error:
            error_report(report, error.code, error.message)
    else:
        error_report(report, "USER_INACTIVE", "报告所属账号已停用。")
    await db.commit()
    return report, generation


async def settle_report(
    db: AsyncSession,
    user_id: UUID,
    report_id: UUID,
    attempt: int,
    *,
    result: tuple[str, int] | None = None,
    error: AppError | None = None,
) -> Report | None:
    report = await db.scalar(
        report_query(user_id, report_id)
        .where(Report.generation_attempt == attempt)
        .with_for_update()
    )
    if report is None:
        return None
    if report.status not in {"streaming", "cancelled"}:
        return report
    usage = (
        await db.execute(
            select(
                func.coalesce(func.sum(LLMUsageLog.prompt_tokens), 0),
                func.coalesce(func.sum(LLMUsageLog.completion_tokens), 0),
            ).where(
                LLMUsageLog.report_id == report.id,
                LLMUsageLog.user_id == user_id,
                func.coalesce(LLMUsageLog.report_attempt, 1) == attempt,
            )
        )
    ).one()
    report.prompt_tokens, report.completion_tokens = usage
    if report.status == "streaming":
        if result is not None:
            report.content_markdown, report.invalid_citations_stripped = result
            report.status = "completed"
            report.completed_at = datetime.now(UTC)
            report.generation_deadline = None
            if report.clear_basket_item_ids:
                await lock_basket(db, user_id)
                await db.execute(
                    delete(BasketItem).where(
                        BasketItem.user_id == user_id,
                        BasketItem.id.in_(report.clear_basket_item_ids),
                    )
                )
        else:
            error_report(
                report,
                error.code if error else "REPORT_INTERRUPTED",
                error.message if error else INTERRUPTED,
            )
    await db.commit()
    return report


def markdown_export(report: ReportDetail) -> str:
    def escape(value: str) -> str:
        return re.sub(r"([\\\x60*_[\]{}()<>#+.!|&])", r"\\\1", " ".join(value.split()))

    references = []
    for number, citation in sorted(report.citations.items()):
        title = escape(citation.title_translated or citation.title)
        url = citation.original_url
        if url.startswith(("https://", "http://")):
            url = url.replace("<", "%3C").replace(">", "%3E").replace("\r", "").replace("\n", "")
            title = f"[{title}](<{url}>)"
        published = (
            citation.published_at.date().isoformat() if citation.published_at else "发布日期未知"
        )
        references.append(f"{number}. {title} — {escape(citation.source_name)}，{published}")
    return (
        f"# {escape(report.title)}\n\n{report.content_markdown}\n\n## 参考文献\n\n"
        + "\n".join(references)
        + "\n"
    )


async def generate_report(
    sessions: async_sessionmaker[AsyncSession],
    report: Report,
    generation: Generation,
    emit: Emit,
    *,
    redis=None,
    initial_lease: CLISlotLease | None = None,
) -> Report | None:
    llm, plan, materials = generation
    result, error = None, None
    try:
        async with asyncio.timeout(report_generation_timeout(llm)):
            result = await synthesize(
                llm,
                report.id,
                report.user_id,
                plan,
                materials,
                emit,
                report_attempt=report.generation_attempt,
                redis=redis,
                initial_lease=initial_lease,
            )
    except AppError as exc:
        error = exc
    except TimeoutError:
        error = AppError(504, "REPORT_TIMEOUT", TIMED_OUT)
    except Exception as exc:
        logger.error("报告生成失败", extra={"exception_type": type(exc).__name__})
        error = AppError(500, "REPORT_FAILED", "报告生成失败，请稍后重试。")
    async with sessions() as db:
        return await settle_report(
            db, report.user_id, report.id, report.generation_attempt, result=result, error=error
        )
