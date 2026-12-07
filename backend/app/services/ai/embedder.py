from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.reader import ArticleEnrichment
from app.models.sources import Article
from app.services.ai.language import DEFAULT_LANG

EMBED_SKIP_CODES = {
    "EMBEDDING_NOT_CONFIGURED",
    "EMBEDDING_UNSUPPORTED",
    "EMBEDDING_DIMENSION_MISMATCH",
}


def completed_enrichments():
    return select(ArticleEnrichment).where(
        ArticleEnrichment.article_id == Article.id, ArticleEnrichment.status == "completed"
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
        return None
    paragraph = (article.content_text[:1500].strip().split("\n\n", 1))[0]
    fields = (
        summary.title_translated or article.title,
        summary.one_liner,
        *summary.key_points[:5],
        paragraph,
    )
    return "\n".join(value for value in fields if value)[:1500]
