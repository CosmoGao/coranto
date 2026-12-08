"""为独立浏览器验收库写入合成的订阅、文章和摘要。"""

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.db import make_engine
from app.core.security import hash_password
from app.models.accounts import User
from app.models.reader import ArticleEnrichment
from app.models.sources import Article, Source, Subscription, SubscriptionGroup
from app.services.ingest.urls import digest
from tests.fixtures.llm_server import ENGLISH_BODY, ENGLISH_NEXT

USERNAME = "fixture-reader"
PASSWORD = "fixture-reader-password"


async def main():
    engine = make_engine(get_settings())
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            if await db.scalar(select(User.id).limit(1)) is not None:
                raise SystemExit("请使用没有用户的独立验收数据库。")
            user = User(
                email="reader@example.test",
                username=USERNAME,
                display_name="验收编辑",
                role="admin",
                password_hash=await hash_password(PASSWORD),
            )
            subscriber = User(
                email="subscriber@example.test",
                username="fixture-subscriber",
                display_name="验收订阅者",
                role="member",
                password_hash=user.password_hash,
            )
            db.add_all([user, subscriber])
            await db.flush()
            source = Source(
                source_type="rss",
                visibility="shared",
                title="轨道观测通讯",
                canonical_locator="https://observer.example.test/feed.xml",
                health_status="paused",
            )
            group = SubscriptionGroup(user_id=user.id, name="科学观察")
            db.add_all([source, group])
            await db.flush()
            db.add(Subscription(user_id=user.id, source_id=source.id, group_id=group.id))
            db.add(Subscription(user_id=subscriber.id, source_id=source.id))
            now = datetime.now(UTC)
            articles = []
            for index in range(25):
                url = f"https://observer.example.test/notes-{index}"
                body = (
                    f"## Field report\n\n{ENGLISH_BODY}\n\n"
                    f"<b data-fixture-raw>raw-HTML-fixture</b>\n\n"
                    f"{ENGLISH_NEXT}\n\n"
                    "| Station | Sample |\n| --- | --- |\n| North | 42 |\n\n"
                    f"The report number is {index + 100}.\n\n" + f"{ENGLISH_BODY}\n\n" * 14
                )
                article = Article(
                    source_id=source.id,
                    visibility="shared",
                    title=f"Observatory field notes {index + 1:02d}",
                    original_url=url,
                    canonical_url=url,
                    canonical_url_hash=digest(url),
                    content_hash=digest(body),
                    language="en",
                    published_at=now - timedelta(days=index),
                    content_markdown=body,
                    content_text=f"{ENGLISH_BODY}\n\n{ENGLISH_NEXT}",
                )
                articles.append(article)
                db.add(article)
            await db.flush()
            db.add_all(
                ArticleEnrichment(
                    article_id=article.id,
                    target_lang="zh-CN",
                    status="completed",
                    title_translated=f"观测台现场笔记 {index + 1:02d}",
                    one_liner="独立团队发布三个观测点的夜间数据，下一批会增加天气记录和参照测量。",
                    key_points=["覆盖三个观测点。", "测量持续四周。", "次月发布对比结果。"],
                    suggested_tags=["天文", "观测记录"],
                    importance_score=4,
                )
                for index, article in enumerate(articles[:23])
            )
            db.add_all(
                ArticleEnrichment(
                    article_id=article.id,
                    target_lang="zh-CN",
                    status="failed",
                    error_code="QUOTA_EXCEEDED",
                    error_message="上次共享加工 Token 预算不足。",
                )
                for article in articles[23:]
            )
            await db.commit()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
