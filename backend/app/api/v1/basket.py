from uuid import UUID

from fastapi import APIRouter, Request

from app.core.db import DB
from app.core.security import ReadArticles, WriteArticles
from app.schemas.reports import BasketAdd, BasketBatchAdd, BasketView
from app.services.basket_service import add_items, read_basket, remove_items

router = APIRouter(prefix="/basket", tags=["basket"])


@router.get("")
async def get_basket(request: Request, identity: ReadArticles, db: DB) -> BasketView:
    return await read_basket(db, identity.user, request.app.state.settings.coranto_basket_limit)


@router.post("/items")
async def add_one(request: Request, data: BasketAdd, identity: WriteArticles, db: DB) -> BasketView:
    return await add_items(
        db, identity.user, [data.article_id], request.app.state.settings.coranto_basket_limit
    )


@router.post("/items/batch")
async def add_many(
    request: Request, data: BasketBatchAdd, identity: WriteArticles, db: DB
) -> BasketView:
    return await add_items(
        db, identity.user, data.article_ids, request.app.state.settings.coranto_basket_limit
    )


@router.delete("/items/{article_id}")
async def remove_one(
    request: Request, article_id: UUID, identity: WriteArticles, db: DB
) -> BasketView:
    return await remove_items(
        db, identity.user, request.app.state.settings.coranto_basket_limit, article_id
    )


@router.delete("")
async def clear_basket(request: Request, identity: WriteArticles, db: DB) -> BasketView:
    return await remove_items(db, identity.user, request.app.state.settings.coranto_basket_limit)
