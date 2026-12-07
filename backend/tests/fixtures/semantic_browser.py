"""为独立浏览器验收库写入合成报道并通过本地模型生成向量。"""

import asyncio
import os
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.db import make_engine
from app.core.security import hash_password
from app.models.accounts import User
from app.models.reader import ArticleEnrichment
from app.models.sources import Subscription
from app.schemas.ai import LLMProviderCreate
from app.services.ai.provider import save_provider
from app.workers.ai_jobs import embed_article_job
from tests.fixtures.wall_data import article, source

FIXTURES = (
    (
        "城市交通公告",
        "地铁新增机场夜间接驳班次",
        "交通部门公布了机场方向的夜间接驳计划，周五起试运行。",
    ),
    (
        "通勤观察",
        "周五起机场线加开夜间接驳",
        "通勤观察梳理了末班车时刻和三处夜间换乘站。",
    ),
    (
        "城市规划简报",
        "城市公开慢行路网征求意见稿",
        "市民可在线反馈步行与骑行路线建议。",
    ),
)


async def main():
    settings = get_settings()
    engine = make_engine(settings)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with sessions() as db:
            if await db.scalar(select(User.id).limit(1)) is not None:
                raise SystemExit("请使用没有用户的独立验收数据库。")
            editor = User(
                email="semantic@example.test",
                username="fixture-semantic",
                display_name="新闻编辑",
                role="admin",
                password_hash=await hash_password("fixture-semantic-password"),
            )
            db.add(editor)
            await db.flush()
            article_ids = []
            for index, (publisher, title, summary) in enumerate(FIXTURES):
                feed = source(publisher, health_status="paused")
                db.add(feed)
                await db.flush()
                db.add(Subscription(user_id=editor.id, source_id=feed.id))
                when = datetime.now(UTC) - timedelta(minutes=30 + index * 10)
                item = article(
                    feed,
                    title,
                    when,
                    published_at=when,
                    language="zh-CN",
                    content_text=f"{summary}\n\n后续消息和问答会由公告发布方更新。",
                    content_markdown=f"{summary}\n\n后续消息和问答会由公告发布方更新。",
                )
                db.add(item)
                await db.flush()
                db.add(
                    ArticleEnrichment(
                        article_id=item.id,
                        target_lang="zh-CN",
                        status="completed",
                        title_translated=title,
                        one_liner=summary,
                        importance_score=5 - index,
                        key_points=["公告同时列出了新安排和生效时间。"],
                    )
                )
                article_ids.append(item.id)
            await save_provider(
                db,
                settings,
                LLMProviderCreate(
                    name="本地向量验收",
                    base_url=os.environ["CORANTO_E2E_LLM_URL"],
                    light_model="fixture-light",
                    reasoning_model="fixture-reasoning",
                    embedding_model="embedding-fallback",
                    is_default=True,
                ),
            )
        for article_id in article_ids[:2]:
            await embed_article_job({"settings": settings, "sessions": sessions}, str(article_id))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
