from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.reader import ArticleEnrichment
from app.models.sources import Article
from app.services.ai.language import DEFAULT_LANG
from app.services.ai.provider import default_provider_query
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


def blocking_enrichments():
    # 正在运行的摘要始终优先。等待对话服务的记录保留给后续补算，不阻塞向量化。
    return select(ArticleEnrichment.id).where(
        ArticleEnrichment.article_id == Article.id,
        or_(
            ArticleEnrichment.status == "processing",
            and_(ArticleEnrichment.status == "pending", default_provider_query().exists()),
        ),
    )


async def embedding_input(db: AsyncSession, article: Article) -> str | None:
    """None 表示等待摘要，空字符串表示文章没有可向量化的内容。"""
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
        if await db.scalar(blocking_enrichments().where(Article.id == article.id).limit(1)):
            return None
        body = article.content_text.strip() or plain_markdown(article.content_markdown).strip()
        return "\n".join(filter(None, (article.title.strip(), body)))[:1500]
    paragraph = (article.content_text[:1500].strip().split("\n\n", 1))[0]
    fields = (
        summary.title_translated or article.title,
        summary.one_liner,
        *summary.key_points[:5],
        paragraph,
    )
    return "\n".join(value for value in fields if value)[:1500]
