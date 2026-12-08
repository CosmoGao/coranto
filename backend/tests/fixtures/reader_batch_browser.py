"""为独立浏览器验收库写入四篇历史失败摘要。"""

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
from tests.fixtures.llm_server import ENGLISH_BODY, KEY
from tests.fixtures.wall_data import article, source


async def seed():
    model_url = os.environ["CORANTO_E2E_LLM_URL"]
    settings = get_settings()
    engine = make_engine(settings)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            if await db.scalar(select(User.id).limit(1)) is not None:
                raise SystemExit("摘要补跑夹具只允许写入空白的独立验收库。")
            password = await hash_password("fixture-batch-password")
            admin = User(
                email="batch-admin@example.test",
                username="fixture-batch-admin",
                display_name="验收编辑",
                role="admin",
                password_hash=password,
                daily_token_quota=0,
            )
            member = User(
                email="batch-member@example.test",
                username="fixture-batch-member",
                display_name="验收订阅者",
                role="member",
                password_hash=password,
            )
            db.add_all([admin, member])
            await db.flush()
            personal = source("个人验收源", owner=admin.id, health_status="paused")
            shared = source("共享验收源", health_status="paused")
            db.add_all([personal, shared])
            await db.flush()
            db.add_all(
                [
                    Subscription(user_id=admin.id, source_id=personal.id),
                    Subscription(user_id=admin.id, source_id=shared.id),
                    Subscription(user_id=member.id, source_id=shared.id),
                ]
            )
            now = datetime.now(UTC)
            for index, label in enumerate("ABCD"):
                item = article(
                    shared if label == "B" else personal,
                    f"补跑样本 {label}",
                    now - timedelta(minutes=index),
                    content_text=ENGLISH_BODY,
                    content_markdown=ENGLISH_BODY,
                    language="en",
                )
                db.add(item)
                await db.flush()
                db.add(
                    ArticleEnrichment(
                        article_id=item.id,
                        target_lang="zh-CN",
                        status="failed",
                        error_code="QUOTA_EXCEEDED",
                        error_message="上次摘要加工额度不足。",
                    )
                )
            await db.commit()
            await save_provider(
                db,
                settings,
                LLMProviderCreate(
                    name="摘要补跑浏览器模拟模型",
                    base_url=model_url,
                    api_key=KEY,
                    light_model="fixture-light",
                    reasoning_model="fixture-reasoning",
                    is_default=True,
                ),
            )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed())
