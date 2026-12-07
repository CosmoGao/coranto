from uuid import UUID

from fastapi import APIRouter

from app.core.db import DB
from app.core.security import SessionSignedIn
from app.schemas.api_keys import ApiKeyCreate, ApiKeyCreated, ApiKeyView
from app.services.api_key_service import create_api_key, list_api_keys, revoke_api_key

router = APIRouter(prefix="/api-keys", tags=["api-keys"])


@router.get("")
async def list_keys(identity: SessionSignedIn, db: DB) -> list[ApiKeyView]:
    return await list_api_keys(db, identity.user.id)


@router.post("", status_code=201)
async def add_key(data: ApiKeyCreate, identity: SessionSignedIn, db: DB) -> ApiKeyCreated:
    return await create_api_key(db, identity.user.id, data)


@router.delete("/{key_id}", status_code=204)
async def revoke_key(key_id: UUID, identity: SessionSignedIn, db: DB) -> None:
    await revoke_api_key(db, identity.user.id, key_id)
