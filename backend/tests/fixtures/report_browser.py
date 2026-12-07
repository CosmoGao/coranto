"""为独立的报告浏览器验收库填充可复现的合成素材。"""

import asyncio
import os
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.db import make_engine
from app.core.security import hash_password
from app.models.accounts import User
from app.models.reader import ArticleEnrichment, ArticleTag, Tag
from app.models.sources import Subscription
from app.schemas.ai import LLMProviderCreate
from app.services.ai.provider import save_provider
from tests.fixtures.llm_server import KEY
from tests.fixtures.wall_data import article, source

PASSWORD = "fixture-reports-password"
TITLES = ["北岸潮位观测公开", "城西交通增设夜班", "海湾样本追踪", "海湾样本追踪旧档"]


async def seed():
    settings = get_settings()
    engine = make_engine(settings)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            if await db.scalar(select(User.id).limit(1)) is not None:
                raise SystemExit("报告夹具只允许写入空白的独立验收库。")
            analyst = User(
                email="report-analyst@example.test",
                username="fixture-reports",
                display_name="报告验收编辑",
                role="admin",
                password_hash=await hash_password(PASSWORD),
                daily_token_quota=200000,
            )
            guest = User(
                email="report-guest@example.test",
                username="fixture-reports-empty",
                display_name="新编辑",
                role="member",
                password_hash=await hash_password(PASSWORD),
            )
            feeds = [source("海岸观测台"), source("城市交通简报")]
            now = datetime.now(UTC)
            db.add_all([analyst, guest, *feeds])
            await db.flush()
            db.add_all(Subscription(user_id=analyst.id, source_id=feed.id) for feed in feeds)
            tags = [
                Tag(user_id=analyst.id, name=label, slug=str(index))
                for index, label in enumerate(
                    ["观测", "数据公开", "旧档", "交通", "测试超长中文标签以核对窄屏表单的自然换行"]
                )
            ]
            db.add_all(tags)
            await db.flush()
            for index in range(21):
                title = (
                    TITLES[index]
                    if index < len(TITLES)
                    else (
                        f"第 {index + 1} 份天气观测记录"
                        if index % 2 == 0
                        else f"UnbrokenSampleRecordIdentifier{index:040d}"
                    )
                )
                when = now - timedelta(minutes=5 + index)
                feed = feeds[1 if index == 1 or index > 5 and index % 2 else 0]
                form = (
                    "## 现场记录\n\n"
                    "独立编辑组已发布记录。原始观测覆盖三个站点，次周将继续核对基线。\n\n"
                    + "读者可以结合图表和汇总材料比对观测窗口。\n\n"
                    * 24
                )
                item = article(
                    feed,
                    title,
                    when,
                    published_at=when if index < 19 else None,
                    content_markdown=form,
                    content_text=form,
                )
                db.add(item)
                await db.flush()
                db.add(
                    ArticleEnrichment(
                        article_id=item.id,
                        target_lang="zh-CN",
                        status="completed",
                        one_liner="独立编辑组已发布记录，样本覆盖三个站点。",
                        key_points=["记录披露采样窗口。", "次周将核对基线数据。"],
                        importance_score=4,
                    )
                )
                tag_indices = [3] if index == 1 else [0]
                if index in (2, 3):
                    tag_indices.append(1)
                if index == 3:
                    tag_indices.append(2)
                if index == 4:
                    tag_indices.append(4)
                db.add_all(
                    ArticleTag(
                        user_id=analyst.id,
                        article_id=item.id,
                        tag_id=tags[tag_index].id,
                        origin="manual",
                    )
                    for tag_index in tag_indices
                )
            await db.commit()
            await save_provider(
                db,
                settings,
                LLMProviderCreate(
                    name="报告浏览器模拟模型",
                    base_url=os.getenv(
                        "CORANTO_REPORT_FIXTURE_LLM_URL", "http://report-model:8000/v1"
                    ),
                    light_model="fixture-light",
                    reasoning_model="fixture-reasoning",
                    api_key=KEY,
                    is_default=True,
                ),
            )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed())
