from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.accounts import User
from app.models.providers import SystemSetting
from app.models.reader import ArticleEnrichment
from app.models.sources import Article, Source

KEY = "ai_enrichment"


def effective_auto_enrich(global_enabled: bool, auto_enrich_mode: str) -> bool:
    return global_enabled if auto_enrich_mode == "inherit" else auto_enrich_mode == "enabled"


async def global_auto_enrich(db: AsyncSession, *, lock: bool = False) -> bool:
    if lock:
        # 设置行可能尚不存在。入库事务共享此锁，关闭事务等待已开始的入库提交再清队列。
        await db.execute(select(func.pg_advisory_xact_lock_shared(func.hashtext(KEY))))
    value = await db.scalar(select(SystemSetting.value_json).where(SystemSetting.key == KEY))
    return (value or {}).get("auto_enrich_enabled", True)


async def cancel_pending_auto(db: AsyncSession, source_filter) -> None:
    article_ids = (
        select(Article.id).join(Source, Source.id == Article.source_id).where(source_filter)
    )
    await db.execute(
        delete(ArticleEnrichment)
        .where(
            ArticleEnrichment.status == "pending",
            ArticleEnrichment.trigger_mode == "auto",
            ArticleEnrichment.retry_id.is_(None),
            ArticleEnrichment.article_id.in_(article_ids),
        )
        .execution_options(synchronize_session=False)
    )


async def set_global_auto_enrich(db: AsyncSession, user: User, enabled: bool) -> None:
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtext(KEY))))
    previous = await global_auto_enrich(db)
    await db.merge(
        SystemSetting(
            key=KEY, value_json={"auto_enrich_enabled": enabled}, updated_by_user_id=user.id
        )
    )
    if previous and not enabled:
        await cancel_pending_auto(db, Source.auto_enrich_mode == "inherit")


async def set_source_mode(db: AsyncSession, source: Source, user: User, mode: str) -> None:
    if source.visibility == "shared" and user.role != "admin":
        raise AppError(403, "FORBIDDEN", "共享信息源的摘要策略由管理员维护。")
    enabled = await global_auto_enrich(db, lock=True)
    previous = effective_auto_enrich(enabled, source.auto_enrich_mode)
    source.auto_enrich_mode = mode
    if previous and not effective_auto_enrich(enabled, mode):
        await cancel_pending_auto(db, Source.id == source.id)
