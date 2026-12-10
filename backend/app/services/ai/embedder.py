from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.reader import ArticleEnrichment
from app.models.sources import Article
from app.services.ai.language import DEFAULT_LANG
from app.services.ingest.extractor import plain_markdown

EMBED_SKIP_CODES = {
    "EMBEDDING_NOT_CONFIGURED",
    "EMBEDDING_UNSUPPORTED",
    "EMBEDDING_DIMENSION_MISMATCH",
}


def completed_enrichments():
    return select(ArticleEnrichment).where(
        ArticleEnrichment.article_id == Article.id, ArticleEnrichment.status == "completed"
    )


def in_flight_enrichments():
    return select(ArticleEnrichment.id).where(
        ArticleEnrichment.article_id == Article.id,
        ArticleEnrichment.status.in_(("pending", "processing")),
    )


async def embedding_input(db: AsyncSession, article: Article) -> str | None:
    summary = await db.scalar(
        completed_enrichments()
        .where(Article.id == article.id)
        .order_by(
            (ArticleEnrichment.target_lang == DEFAULT_LANG).desc(),
            ArticleEnrichment.enriched_at.asc().nulls_last(),
            ArticleEnrichment.id,
        )
        .limit(1)
    )
    if summary is None:
        if await db.scalar(in_flight_enrichments().where(Article.id == article.id).limit(1)):
            return None
        body = article.content_text.strip() or plain_markdown(article.content_markdown).strip()
        return "\n".join(filter(None, (article.title.strip(), body)))[:1500] or None
    paragraph = (article.content_text[:1500].strip().split("\n\n", 1))[0]
    fields = (
        summary.title_translated or article.title,
        summary.one_liner,
        *summary.key_points[:5],
        paragraph,
    )
    return "\n".join(value for value in fields if value)[:1500]
