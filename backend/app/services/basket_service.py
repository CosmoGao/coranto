from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.accounts import User
from app.models.reader import BasketItem
from app.models.sources import Article
from app.schemas.reports import BasketEntry, BasketView
from app.services.article_service import article_rows, item_view, list_item_fields, visible_articles


def basket_rows(user: User, query):
    return query.join(
        BasketItem, (BasketItem.user_id == user.id) & (BasketItem.article_id == Article.id)
    ).order_by(BasketItem.sort_order, BasketItem.added_at, BasketItem.id)


async def lock_basket(db: AsyncSession, user_id: UUID) -> None:
    await db.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"basket:{user_id}", 0)))
    )


async def read_basket(db: AsyncSession, user: User, limit: int) -> BasketView:
    query = basket_rows(user, list_item_fields(article_rows(user))).add_columns(BasketItem)
    rows = (await db.execute(query)).all()
    return BasketView(
        items=[
            BasketEntry(id=row[4].id, article=item_view(row[:4], []), added_at=row[4].added_at)
            for row in rows
        ],
        limit=limit,
    )


async def add_items(
    db: AsyncSession, user: User, article_ids: list[UUID], limit: int
) -> BasketView:
    ids = list(dict.fromkeys(article_ids))
    await lock_basket(db, user.id)
    visible = visible_articles(user.id).with_only_columns(Article.id)
    allowed = await db.scalars(
        visible.where(Article.id.in_(ids)).with_for_update(of=Article, read=True, key_share=True)
    )
    if set(allowed) != set(ids):
        raise AppError(404, "NOT_FOUND", "部分文章已不可访问，请刷新后重试。")

    # 已取消订阅的条目不可读，也不应继续占用用户的选材容量。
    await db.execute(
        delete(BasketItem).where(
            BasketItem.user_id == user.id, BasketItem.article_id.not_in(visible)
        )
    )
    current = set(
        await db.scalars(select(BasketItem.article_id).where(BasketItem.user_id == user.id))
    )
    new_ids = [article_id for article_id in ids if article_id not in current]
    if new_ids and len(current) + len(new_ids) > limit:
        raise AppError(409, "BASKET_LIMIT", f"选材篮最多容纳 {limit} 篇文章，请先移出部分文章。")
    db.add_all(BasketItem(user_id=user.id, article_id=article_id) for article_id in new_ids)
    await db.flush()
    result = await read_basket(db, user, limit)
    await db.commit()
    return result


async def remove_items(
    db: AsyncSession, user: User, limit: int, article_id: UUID | None = None
) -> BasketView:
    await lock_basket(db, user.id)
    query = delete(BasketItem).where(BasketItem.user_id == user.id)
    if article_id is not None:
        query = query.where(BasketItem.article_id == article_id)
    await db.execute(query)
    result = await read_basket(db, user, limit)
    await db.commit()
    return result
