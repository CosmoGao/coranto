from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.schemas.clusters import ClusterView, ClusterWindow
from app.schemas.reader import ArticleCard
from app.schemas.sources import DriftAlertSummary, DriftState, Health, SourceType

GroupBy = Literal["tag", "source"]
TrendWindow = Literal["24h", "7d"]
MetricKey = Literal[
    "ingested_24h", "high_importance_24h", "unread_total", "unhealthy_sources_count"
]


class TimeWindow(BaseModel):
    start: datetime
    end: datetime


class WallOverview(BaseModel):
    ingested_24h: int
    high_importance_24h: int
    unread_total: int
    unhealthy_sources_count: int
    window_24h: TimeWindow
    definitions: dict[MetricKey, str]


class WallArticleState(BaseModel):
    is_read: bool
    is_starred: bool


class WallCard(ArticleCard):
    state: WallArticleState
    in_basket: bool


class WallColumn(BaseModel):
    id: UUID
    title: str
    items: list[WallCard]


class WallColumns(BaseModel):
    group_by: GroupBy
    columns: list[WallColumn]


class StreamCursor(BaseModel):
    fetched_at: datetime
    id: UUID


class WallStream(BaseModel):
    items: list[WallCard]
    # 头部用于下次轮询，尾部用原 since 继续向前翻页。
    next_since: StreamCursor | None
    next_before: StreamCursor | None


class TrendingTag(BaseModel):
    tag_id: UUID
    name: str
    article_count: int
    previous_count: int
    change: int


class WallTrends(BaseModel):
    window: TrendWindow
    current: TimeWindow
    previous: TimeWindow
    items: list[TrendingTag]


class WallClusters(BaseModel):
    window: ClusterWindow
    items: list[ClusterView]


class SourceHealth(BaseModel):
    source_id: UUID
    source_type: SourceType
    title: str
    health_status: Health
    last_success_at: datetime | None
    consecutive_failures: int
    last_error_summary: str | None
    drift_state: DriftState
    last_parse_rate: float | None
    active_alert: DriftAlertSummary | None
