import re
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import AwareDatetime, BeforeValidator, Field, model_validator

from app.core.db import DB
from app.core.security import ReadArticles, WriteArticles
from app.schemas.accounts import InputModel
from app.schemas.clusters import ClusterWindow
from app.schemas.wall import (
    GroupBy,
    SourceHealth,
    StreamCursor,
    TrendWindow,
    WallClusters,
    WallColumns,
    WallFeed,
    WallFeedQuery,
    WallLayoutConfig,
    WallLayoutView,
    WallOverview,
    WallStream,
    WallTrends,
)
from app.services import wall_layout_service, wall_service

router = APIRouter(prefix="/wall", tags=["wall"])


def require_rfc3339(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
        r"(?:\.[0-9]+)?(?:[Zz]|[+-][0-9]{2}:[0-9]{2})",
        value,
    ):
        raise ValueError("游标必须是含时区的 RFC3339 时间")
    return value


CursorTime = Annotated[AwareDatetime, BeforeValidator(require_rfc3339)]


class StreamQuery(InputModel):
    since: CursorTime | None = Field(default=None, description="上一轮最新文章的入库时间")
    since_id: UUID | None = Field(
        default=None, description="上一轮最新文章的 ID，用于区分同一入库时间"
    )
    before: CursorTime | None = Field(default=None, description="向较早数据翻页的入库时间")
    before_id: UUID | None = Field(default=None, description="向较早数据翻页的文章 ID")
    limit: Annotated[int, Field(ge=1, le=100)] = 30

    @model_validator(mode="after")
    def complete_cursors(self):
        if self.since_id is not None and self.since is None:
            raise ValueError("since_id 需要与 since 一起提供")
        if (self.before is None) != (self.before_id is None):
            raise ValueError("before 与 before_id 须同时提供")
        return self


@router.get("/layout")
async def get_layout(identity: ReadArticles, db: DB) -> WallLayoutView:
    return await wall_layout_service.get_layout(db, identity.user.id)


@router.put("/layout")
async def save_layout(layout: WallLayoutConfig, identity: WriteArticles, db: DB) -> WallLayoutView:
    return await wall_layout_service.save_layout(db, identity.user.id, layout)


@router.delete("/layout")
async def reset_layout(identity: WriteArticles, db: DB) -> WallLayoutView:
    return await wall_layout_service.reset_layout(db, identity.user.id)


@router.get("/feed")
async def feed(
    query: Annotated[WallFeedQuery, Query()], identity: ReadArticles, db: DB
) -> WallFeed:
    return await wall_service.feed(db, identity.user, query)


@router.get("/overview")
async def overview(identity: ReadArticles, db: DB) -> WallOverview:
    return await wall_service.overview(db, identity.user)


@router.get("/columns")
async def columns(
    identity: ReadArticles,
    db: DB,
    group_by: GroupBy = "tag",
    limit_per_col: Annotated[int, Query(ge=1, le=50)] = 8,
) -> WallColumns:
    return await wall_service.columns(db, identity.user, group_by, limit_per_col)


@router.get("/stream")
async def stream(
    query: Annotated[StreamQuery, Query()], identity: ReadArticles, db: DB
) -> WallStream:
    """按入库时间与文章 ID 倒序返回新情报。

    使用 next_before 翻页时保留原 since 与 since_id。本轮消费完毕后，
    使用第一页的 next_since 继续轮询。空结果保留调用方已有的游标。
    """
    before = (
        StreamCursor(fetched_at=query.before, id=query.before_id)
        if query.before is not None and query.before_id is not None
        else None
    )
    return await wall_service.stream(
        db, identity.user, query.since, query.since_id, before, query.limit
    )


@router.get("/trending-tags")
async def trending_tags(identity: ReadArticles, db: DB, window: TrendWindow = "24h") -> WallTrends:
    return await wall_service.trending_tags(db, identity.user.id, window)


@router.get("/clusters")
async def clusters(
    identity: ReadArticles,
    db: DB,
    window: ClusterWindow = "72h",
    limit: Annotated[int, Query(ge=1, le=50)] = 8,
    multi_source_only: bool = True,
) -> WallClusters:
    return await wall_service.clusters(db, identity.user, window, limit, multi_source_only)


@router.get("/source-health")
async def source_health(
    identity: ReadArticles,
    db: DB,
    limit: Annotated[int, Query(ge=4, le=12)] | None = None,
    unhealthy_only: bool = False,
) -> list[SourceHealth]:
    return await wall_service.source_health(db, identity.user.id, limit, unhealthy_only)
