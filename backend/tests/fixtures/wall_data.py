from datetime import datetime
from uuid import UUID, uuid4

from app.models.sources import Article, Source
from app.services.ingest.urls import digest


def source(title: str, *, owner: UUID | None = None, **values) -> Source:
    url = f"https://wall.example.test/{uuid4()}/feed.xml"
    return Source(
        source_type="rss",
        visibility="private" if owner else "shared",
        owner_user_id=owner,
        title=title,
        canonical_locator=digest(url) if owner else url,
        feed_url=url,
        **values,
    )


def article(feed: Source, title: str, fetched_at: datetime, **values) -> Article:
    url = f"https://wall.example.test/articles/{uuid4()}"
    data = {
        "visibility": feed.visibility,
        "owner_user_id": feed.owner_user_id,
        "content_markdown": "用于验收的正文段落。",
        "content_text": "用于验收的正文段落。",
    } | values
    return Article(
        source_id=feed.id,
        title=title,
        original_url=url,
        canonical_url=url,
        canonical_url_hash=digest(url),
        content_hash=digest(url + title),
        fetched_at=fetched_at,
        **data,
    )
