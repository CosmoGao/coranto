from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.core.db import DB
from app.core.errors import AppError
from app.core.security import ReadSources, WriteSources
from app.schemas.sharing import (
    PackCreate,
    PackDetail,
    PackPatch,
    PackSubscribe,
    PackSubscribeResult,
    PackView,
)
from app.schemas.sources import Page
from app.services import source_pack_service as packs

router = APIRouter(prefix="/source-packs", tags=["source-packs"])


@router.get("")
async def list_packs(
    identity: ReadSources,
    db: DB,
    page: Annotated[int, Query(ge=1, le=2**31 - 1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    q: Annotated[str, Query(max_length=255)] = "",
    category: Annotated[str, Query(max_length=64)] = "",
) -> Page[PackView]:
    if page_size not in (20, 50, 100):
        raise AppError(422, "VALIDATION_ERROR", "每页条数须为 20、50 或 100。")
    return await packs.list_packs(db, identity.user, q, category, page, page_size)


@router.post("", status_code=201)
async def publish(data: PackCreate, identity: WriteSources, db: DB) -> PackDetail:
    return await packs.save_pack(db, identity.user, data)


@router.get("/{pack_id}")
async def get_pack(pack_id: UUID, identity: ReadSources, db: DB) -> PackDetail:
    return await packs.get_pack(db, identity.user, pack_id)


@router.patch("/{pack_id}")
async def edit(pack_id: UUID, data: PackPatch, identity: WriteSources, db: DB) -> PackDetail:
    return await packs.save_pack(db, identity.user, data, pack_id)


@router.delete("/{pack_id}", status_code=204)
async def delete(pack_id: UUID, identity: WriteSources, db: DB) -> None:
    await packs.delete_pack(db, identity.user, pack_id)


@router.post("/{pack_id}/subscribe")
async def subscribe(
    pack_id: UUID, data: PackSubscribe, identity: WriteSources, db: DB
) -> PackSubscribeResult:
    return await packs.subscribe_pack(db, identity.user, pack_id, data)
