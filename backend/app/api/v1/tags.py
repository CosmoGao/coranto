from uuid import UUID

from fastapi import APIRouter

from app.core.db import DB
from app.core.errors import AppError
from app.core.security import ReadArticles, WriteArticles
from app.schemas.reader import TagCreate, TagMerge, TagPatch, TagView
from app.services.tag_service import list_tags, remove_tag, save_tag

router = APIRouter(prefix="/tags", tags=["tags"])


@router.get("")
async def tags(identity: ReadArticles, db: DB) -> list[TagView]:
    return await list_tags(db, identity.user.id)


@router.post("", status_code=201)
async def create(data: TagCreate, identity: WriteArticles, db: DB) -> TagView:
    return await save_tag(db, identity.user.id, data)


@router.post("/merge")
async def merge(data: TagMerge, identity: WriteArticles, db: DB) -> TagView:
    user_id = identity.user.id
    await remove_tag(db, user_id, data.source_id, data.target_id)
    return await get_tag(data.target_id, identity, db)


@router.get("/{tag_id}")
async def get_tag(tag_id: UUID, identity: ReadArticles, db: DB) -> TagView:
    matches = await list_tags(db, identity.user.id, tag_id)
    if not matches:
        raise AppError(404, "NOT_FOUND", "找不到指定的个人标签。")
    return matches[0]


@router.patch("/{tag_id}")
async def patch(tag_id: UUID, data: TagPatch, identity: WriteArticles, db: DB) -> TagView:
    return await save_tag(db, identity.user.id, data, tag_id)


@router.delete("/{tag_id}", status_code=204)
async def delete(tag_id: UUID, identity: WriteArticles, db: DB) -> None:
    await remove_tag(db, identity.user.id, tag_id)
