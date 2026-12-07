from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

ClusterWindow = Literal["24h", "72h", "7d"]


class ClusterSummary(BaseModel):
    id: UUID
    article_count: int
    source_count: int
    collapsed_duplicates: int


class ClusterView(ClusterSummary):
    title: str
    summary: str | None
    lead_article_id: UUID
    max_importance: int | None
    first_seen_at: datetime
    last_seen_at: datetime


class RelatedArticleView(BaseModel):
    id: UUID
    source_id: UUID
    source_title: str
    title: str
    title_translated: str | None
    one_liner: str | None
    published_at: datetime | None
    fetched_at: datetime
    similarity: float | None = None


class ClusterArticleView(RelatedArticleView):
    is_primary: bool
    is_near_duplicate: bool


class ClusterDetail(ClusterView):
    articles: list[ClusterArticleView]


class RelatedArticles(BaseModel):
    embedding_available: bool
    cluster: ClusterSummary | None = None
    items: list[RelatedArticleView]
