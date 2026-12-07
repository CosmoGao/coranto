from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, Field, StrictBool, model_validator

from app.schemas.accounts import InputModel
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


def _integer_literal(value):
    if type(value) is not int:
        raise ValueError("请输入整数")
    return value


RefreshInterval = Annotated[Literal[15, 30, 60, 120, 300], BeforeValidator(_integer_literal)]
PreviewLimit = Annotated[int, Field(ge=3, le=12, strict=True)]
Importance = Annotated[int, Field(ge=1, le=5, strict=True)]
RefList = Annotated[list[UUID], Field(max_length=10)]
RequiredRefs = Annotated[list[UUID], Field(min_length=1, max_length=10)]
FeedTagMode = Literal["and", "or"]


class PresentationSettings(InputModel):
    refresh_interval_seconds: RefreshInterval = 30
    show_clock: StrictBool = True
    density: Literal["comfortable", "compact"] = "comfortable"


class OverviewConfig(InputModel):
    pass


class ColumnsConfig(InputModel):
    group_by: GroupBy = "tag"
    limit_per_col: PreviewLimit = 6


class ClustersConfig(InputModel):
    window: ClusterWindow = "72h"
    limit: PreviewLimit = 6
    multi_source_only: StrictBool = True


class StreamConfig(InputModel):
    limit: Annotated[int, Field(ge=4, le=20, strict=True)] = 6


class TrendsConfig(InputModel):
    window: TrendWindow = "24h"
    view: Literal["chart", "table"] = "chart"


class SourceHealthConfig(InputModel):
    limit: Annotated[int, Field(ge=4, le=12, strict=True)] = 6
    unhealthy_only: StrictBool = False


class FeedOptions(InputModel):
    min_importance: Importance | None = None
    limit: PreviewLimit = 6


class TagFeedConfigView(FeedOptions):
    tag_ids: RefList
    tag_mode: FeedTagMode = "or"


class SourceFeedConfigView(FeedOptions):
    source_ids: RefList


class TagFeedConfig(TagFeedConfigView):
    tag_ids: RequiredRefs


class SourceFeedConfig(SourceFeedConfigView):
    source_ids: RequiredRefs


class Widget[Options](InputModel):
    id: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,48}$")]
    title: Annotated[str, Field(max_length=64)] | None = None
    span: Literal["full", "wide", "narrow"]
    visible: StrictBool = True
    config: Options


class OverviewWidget(Widget[OverviewConfig]):
    type: Literal["overview"]


class ColumnsWidget(Widget[ColumnsConfig]):
    type: Literal["columns"]


class ClustersWidget(Widget[ClustersConfig]):
    type: Literal["clusters"]


class StreamWidget(Widget[StreamConfig]):
    type: Literal["stream"]


class TrendsWidget(Widget[TrendsConfig]):
    type: Literal["trends"]


class SourceHealthWidget(Widget[SourceHealthConfig]):
    type: Literal["source_health"]


class TagFeedWidget(Widget[TagFeedConfig]):
    type: Literal["tag_feed"]


class SourceFeedWidget(Widget[SourceFeedConfig]):
    type: Literal["source_feed"]


class TagFeedWidgetView(Widget[TagFeedConfigView]):
    type: Literal["tag_feed"]
    stale_refs_pruned: bool = False


class SourceFeedWidgetView(Widget[SourceFeedConfigView]):
    type: Literal["source_feed"]
    stale_refs_pruned: bool = False


StandardWidget = (
    OverviewWidget
    | ColumnsWidget
    | ClustersWidget
    | StreamWidget
    | TrendsWidget
    | SourceHealthWidget
)
WallWidget = Annotated[
    StandardWidget | TagFeedWidget | SourceFeedWidget, Field(discriminator="type")
]
WallWidgetView = Annotated[
    StandardWidget | TagFeedWidgetView | SourceFeedWidgetView, Field(discriminator="type")
]


class WallLayoutSettings(InputModel):
    schema_version: Annotated[Literal[1], BeforeValidator(_integer_literal)] = 1
    presentation: PresentationSettings


class WallLayoutConfig(WallLayoutSettings):
    widgets: Annotated[list[WallWidget], Field(min_length=1, max_length=12)]

    @model_validator(mode="after")
    def check_widgets(self):
        if len({widget.id for widget in self.widgets}) != len(self.widgets):
            raise ValueError("组件 ID 不可重复")
        if not any(widget.visible for widget in self.widgets):
            raise ValueError("至少保留一个可见组件")
        return self


class WallLayoutView(WallLayoutSettings):
    widgets: list[WallWidgetView]
    is_default: bool


class WallFeedQuery(InputModel):
    tag_ids: RefList = Field(default_factory=list)
    tag_mode: FeedTagMode = "or"
    source_ids: RefList = Field(default_factory=list)
    min_importance: Annotated[int, Field(ge=1, le=5)] | None = None
    limit: Annotated[int, Field(ge=3, le=12)] = 6


class WallFeed(BaseModel):
    items: list[WallCard]
