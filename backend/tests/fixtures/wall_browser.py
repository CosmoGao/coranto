"""为独立浏览器验收库写入情报大屏的合成数据。"""

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.db import make_engine
from app.core.security import hash_password
from app.models.accounts import User
from app.models.clusters import EventCluster, EventClusterArticle
from app.models.reader import ArticleEnrichment, ArticleTag, Tag
from app.models.sources import EMBEDDING_DIMENSIONS, JobRun, Subscription, UserArticleState
from tests.fixtures.wall_data import article, source

PASSWORD = "fixture-wall-password"

FIXTURES = [
    (
        0,
        "港区新增夜间货运班次",
        "Port adds overnight freight services",
        "港区将试运行三条夜间线路，并在月底复核货车通行时间。",
        5,
    ),
    (
        1,
        "街区开放雨水花园监测数据",
        "District opens rain garden monitoring data",
        "新增六处监测点的数据涵盖排水量、土壤湿度与降雨记录。",
        4,
    ),
    (2, "订阅静默验证文章", "Muted source sample", "这篇文章用于核对静默订阅仍计入大屏概览。", 2),
    (
        0,
        "两条公交线路调整站点",
        "Two bus routes adjust stops",
        "工作日早高峰增加与地铁换乘的停靠站。",
        3,
    ),
    (
        1,
        "河道生态调查进入第二轮",
        "River ecology survey enters second round",
        "调查团队更新断面取样范围与观察安排。",
        4,
    ),
    (
        0,
        "城市慢行路线公布试行方案",
        "City publishes a walking network pilot",
        "试行方案公布四个街区的步行连接线。",
        3,
    ),
    (
        1,
        "试验林发布新一轮样本",
        "Research forest releases new samples",
        "研究小组开放用于跨季节比较的观测样本。",
        2,
    ),
    (
        0,
        "交通信号灯完成例行审计",
        "Traffic signals complete scheduled audit",
        "审计记录列出十二个路口的通行情况。",
        2,
    ),
]


async def main():
    engine = make_engine(get_settings())
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            if await db.scalar(select(User.id).limit(1)) is not None:
                raise SystemExit("请使用没有用户的独立验收数据库。")
            user = User(
                email="wall@example.test",
                username="fixture-wall",
                display_name="值班编辑",
                role="admin",
                password_hash=await hash_password(PASSWORD),
            )
            empty = User(
                email="wall-empty@example.test",
                username="fixture-wall-empty",
                display_name="新编辑",
                role="member",
                password_hash=await hash_password(PASSWORD),
            )
            now = datetime.now(UTC)
            feeds = [
                source(
                    "港口与交通简报",
                    health_status="failing",
                    consecutive_failures=3,
                    last_error_summary="验收用上游错误",
                    last_success_at=now - timedelta(days=1),
                ),
                source("城市生态通讯", last_success_at=now - timedelta(minutes=30)),
                source(
                    "社区纪事",
                    health_status="degraded",
                    consecutive_failures=1,
                    last_error_summary="验收用旧采集错误",
                ),
                source("开放数据公告", health_status="paused"),
            ]
            db.add_all([user, empty, *feeds])
            await db.flush()
            db.add_all(
                Subscription(source_id=feed.id, user_id=user.id, is_muted=index == 2)
                for index, feed in enumerate(feeds)
            )
            db.add(
                JobRun(
                    source_id=feeds[0].id,
                    job_type="fetch_rss",
                    status="failed",
                    error_code="FETCH_TIMEOUT",
                )
            )
            tag_names = [
                "城市交通",
                "雨洪管理",
                "公共数据",
                "生态调查",
                "街区规划",
                "工程运维",
                "长标签用于检查正文缩放与窄屏时信息源及主题列能否完整换行",
            ]
            tags = [
                Tag(user_id=user.id, name=name, slug=f"topic-{index}", sort_order=index)
                for index, name in enumerate(tag_names)
            ]
            db.add_all(tags)
            await db.flush()
            manuscript = (
                "## Field bulletin\n\nThe editorial team published an observation record. "
                "The full report includes measurements and a schedule for follow-up testing.\n\n"
                "<b data-fixture-raw>Raw markup sample</b>\n\n"
                "[Read the update](https://wall.example.test/update)\n\n"
                + "The readings are available with notes about the measurement window.\n\n"
                * 40
            )
            articles = []
            for index, (feed, translated, title, summary, score) in enumerate(FIXTURES):
                elapsed = (
                    timedelta(minutes=15 * (index + 1)) if index < 6 else timedelta(days=index - 5)
                )
                item = article(
                    feeds[feed],
                    title,
                    now - elapsed,
                    published_at=now - elapsed,
                    language="en",
                    content_markdown=manuscript,
                    content_text=manuscript,
                )
                db.add(item)
                articles.append(item)
                await db.flush()
                db.add(
                    ArticleEnrichment(
                        article_id=item.id,
                        target_lang="zh-CN",
                        status="completed",
                        title_translated=translated,
                        one_liner=summary,
                        importance_score=score,
                        key_points=[
                            "观测与运行记录对应同一统计周期。",
                            "下一次复核会比较样本变化。",
                        ],
                    )
                )
                primary = tags[0 if feed == 0 else 1 if feed == 1 else 2]
                db.add(
                    ArticleTag(
                        user_id=user.id,
                        article_id=item.id,
                        tag_id=primary.id,
                        origin="manual",
                        created_at=now - elapsed,
                    )
                )
                if index < 5:
                    extra = tags[index + 2]
                    db.add(
                        ArticleTag(
                            user_id=user.id,
                            article_id=item.id,
                            tag_id=extra.id,
                            origin="ai",
                            created_at=now - elapsed,
                        )
                    )
                if index == 0:
                    db.add(UserArticleState(user_id=user.id, article_id=item.id, is_starred=True))
            lead, related = articles[:2]
            cluster = EventCluster(
                user_id=user.id,
                centroid=[1.0] + [0.0] * (EMBEDDING_DIMENSIONS - 1),
                title="街区与港区运行观察",
                lead_article_id=lead.id,
                article_count=2,
                source_count=2,
                first_seen_at=related.fetched_at,
                last_seen_at=lead.fetched_at,
            )
            db.add(cluster)
            await db.flush()
            db.add_all(
                EventClusterArticle(
                    cluster_id=cluster.id,
                    user_id=user.id,
                    article_id=item.id,
                    similarity=1.0,
                    is_primary=index == 0,
                )
                for index, item in enumerate((lead, related))
            )
            await db.commit()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
