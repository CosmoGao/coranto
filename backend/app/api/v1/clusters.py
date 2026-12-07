from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.core.db import DB
from app.core.security import ReadArticles
from app.schemas.clusters import ClusterDetail, ClusterView, ClusterWindow
from app.schemas.sources import Page
from app.services.clustering_service import cluster_detail, list_clusters

router = APIRouter(prefix="/clusters", tags=["clusters"])


@router.get("")
async def list_items(
    identity: ReadArticles,
    db: DB,
    window: ClusterWindow = "72h",
    multi_source_only: bool = False,
    page: Annotated[int, Query(ge=1, le=2**31 - 1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> Page[ClusterView]:
    return await list_clusters(db, identity.user, window, multi_source_only, page, page_size)


@router.get("/{cluster_id}")
async def detail(cluster_id: UUID, identity: ReadArticles, db: DB) -> ClusterDetail:
    return await cluster_detail(db, identity.user, cluster_id)
