from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import select, update

from app.models.providers import LLMProvider, LLMUsageLog
from app.models.reader import ArticleEnrichment
from app.models.sources import JobRun
from app.workers.ai_jobs import _start, embed_article_job, enrich_article_job, recover_ai_queue_cron
from tests.integration.test_reader import (
    accounts,
    configure,
    configure_embedding,
    create_article,
    drain,
    summary_worker_context,
)
from tests.integration.test_reader import model_server as model_server
from tests.integration.test_reader import worker_queue as worker_queue


@pytest.mark.parametrize("provider_enabled", [True, False])
async def test_interrupted_automatic_run_reaches_terminal_state(
    app, new_client, model_server, worker_queue, provider_enabled
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await configure(admin, model_server)
        uid = (await member.get("/api/v1/auth/me")).json()["id"]
        aid = UUID(await create_article(app, uid))
        async with app.state.sessions() as db:
            db.add(ArticleEnrichment(article_id=aid, target_lang="zh-CN"))
            await db.commit()
        ctx = summary_worker_context(app)
        row, run, _, _ = await _start(ctx, "enrich", aid, "zh-CN", None)
        assert run.status == "running"
        assert (
            await admin.patch("/api/v1/admin/system-settings", json={"auto_enrich_enabled": False})
        ).status_code == 200
        await enrich_article_job(ctx, str(aid), "zh-CN")
        # 模拟 Worker 在认领已提交后停止，已超过可恢复时间。
        async with app.state.sessions() as db:
            assert (await db.get(JobRun, run.id)).status == "running"
            await db.execute(
                update(ArticleEnrichment)
                .where(ArticleEnrichment.id == row.id)
                .values(updated_at=datetime.now(UTC) - timedelta(minutes=5))
            )
            await db.execute(update(LLMProvider).values(is_enabled=provider_enabled))
            await db.commit()
        await recover_ai_queue_cron(ctx)
        await drain(app, worker_queue)
        async with app.state.sessions() as db:
            assert await db.get(ArticleEnrichment, row.id) is None
        await enrich_article_job(ctx, str(aid), "zh-CN")
        assert not model_server.calls["enrich"]
        async with app.state.sessions() as db:
            assert not await db.scalar(
                select(ArticleEnrichment.id).where(ArticleEnrichment.article_id == aid)
            )
            history = await db.get(JobRun, run.id)
            assert (history.status, history.finished_at is not None) == ("skipped", True)
            assert history.error_code == "INTERRUPTED"


async def test_shared_manual_summary_reports_personal_charge(app, new_client, model_server):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await configure(admin, model_server)
        uid = (await member.get("/api/v1/auth/me")).json()["id"]
        aid = await create_article(app, uid, shared=True)
        path = "/api/v1/articles/" + aid
        requested = await member.post(path + "/enrichment")
        assert requested.status_code == 202
        task = requested.json()
        await enrich_article_job(
            summary_worker_context(app), aid, task["target_lang"], task["retry_id"]
        )
        detail = (await member.get(path)).json()["enrichment"]
        listing = (await member.get("/api/v1/articles")).json()["items"]
        summary = next(item["enrichment_summary"] for item in listing if item["id"] == aid)
        async with app.state.sessions() as db:
            charge = await db.scalar(
                select(LLMUsageLog).where(
                    LLMUsageLog.article_id == UUID(aid), LLMUsageLog.task_type == "enrich"
                )
            )
            assert charge.user_id == UUID(uid) and charge.billed_scope == "user"
        assert detail["status"] == summary["status"] == "completed"
        assert detail["billed_scope"] == "user"
        assert summary["billed_scope"] == detail["billed_scope"]


async def test_two_unenriched_articles_can_join_same_cluster(app, new_client, model_server):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await configure(admin, model_server)
        await configure_embedding(admin, model_server)
        assert (
            await admin.patch("/api/v1/admin/system-settings", json={"auto_enrich_enabled": False})
        ).status_code == 200
        uid = (await member.get("/api/v1/auth/me")).json()["id"]
        articles = [await create_article(app, uid) for _ in range(2)]
        for aid in articles:
            await embed_article_job(summary_worker_context(app), aid)
            assert (await member.get("/api/v1/articles/" + aid)).json()["enrichment"] is None
        related = (await member.get("/api/v1/articles/" + articles[0] + "/related")).json()
        assert related["embedding_available"] and related["cluster"]["article_count"] == 2
        assert articles[1] in {item["id"] for item in related["items"]}
