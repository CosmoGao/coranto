import asyncio
from unittest.mock import AsyncMock
from uuid import UUID

from sqlalchemy import select
from uuid6 import uuid7

from app.models.providers import LLMUsageLog
from app.models.reader import ArticleEnrichment
from app.models.sources import Article
from app.services.ai.embedder import embedding_input
from app.workers.ai_jobs import enrich_article_job, recover_ai_queue_cron
from tests.integration.test_api_keys import auth_header, make_key
from tests.integration.test_reader import (
    ARTICLES,
    SOURCES,
    USERS,
    configure,
    configure_embedding,
    create_article,
    drain,
    failed_summary,
    summary_worker_context,
)
from tests.integration.test_reader import model_server as model_server
from tests.integration.test_reader import rss_network as rss_network
from tests.integration.test_reader import worker_queue as worker_queue
from tests.integration.test_sources import accounts, rss

SETTINGS = "/api/v1/admin/system-settings"
OFF = {"auto_enrich_enabled": False}


async def test_disabled_ingest_embeds_and_manual_generation_bills_subscriber(
    app, new_client, model_server, rss_network, worker_queue
):
    async with new_client() as admin, new_client() as member, new_client() as reader:
        await accounts(admin, member)
        uid = (await member.get("/api/v1/auth/me")).json()["id"]
        assert (await admin.get(SETTINGS)).json() == {"auto_enrich_enabled": True}
        assert (await member.get(SETTINGS)).status_code == 403
        assert (await member.patch(SETTINGS, json=OFF)).status_code == 403
        assert (await admin.patch(SETTINGS, json=OFF)).json() == OFF
        await configure_embedding(admin, model_server)
        source = (await member.post(SOURCES, json=rss())).json()
        assert source["auto_enrich_mode"] == "inherit" and not source["effective_auto_enrich"]
        await drain(app, worker_queue)
        assert not model_server.calls["enrich"]
        assert len(model_server.embedding_requests) == 1
        await configure(admin, model_server)
        (article,) = (await member.get(ARTICLES)).json()["items"]
        path = f"{ARTICLES}/{article['id']}"
        detail = (await member.get(path)).json()
        assert detail["enrichment"] is None and detail["can_generate_enrichment"]
        (embedding,) = model_server.embedding_requests
        assert article["title"] in embedding["input"]
        async with app.state.sessions() as db:
            assert (await db.get(Article, UUID(article["id"]))).embedding_status == "completed"
        generate = path + "/enrichment"
        assert (await admin.post(generate)).status_code == 404
        _, key = await make_key(member, "read:articles")
        assert not (await reader.get(path, headers=auth_header(key))).json()[
            "can_generate_enrichment"
        ]
        assert (await reader.post(generate, headers=auth_header(key))).status_code == 403
        replies = await asyncio.gather(*(member.post(generate) for _ in range(4)))
        assert {r.status_code for r in replies} == {202}
        assert len({r.json()["retry_id"] for r in replies}) == 1
        assert replies[0].json()["previous_error_message"] is None
        assert await app.state.redis.zcard(worker_queue) == 1
        await drain(app, worker_queue)
        cached = await member.post(generate)
        assert cached.status_code == 200 and cached.json()["status"] == "completed"
        assert model_server.calls["enrich"] == 1
        async with app.state.sessions() as db:
            row = await db.scalar(select(ArticleEnrichment))
            usage = await db.scalar(select(LLMUsageLog).where(LLMUsageLog.task_type == "enrich"))
            assert row.trigger_mode == "manual" and row.requested_by_user_id == UUID(uid)
            assert usage.user_id == UUID(uid) and usage.billed_scope == "user"
        failed, _ = await failed_summary(app, uid, shared=True)
        await admin.patch(f"{USERS}/{uid}", json={"daily_token_quota": 1})
        limited = await member.post(failed + "/enrichment")
        assert limited.status_code == 429 and limited.json()["error"]["code"] == "QUOTA_EXCEEDED"
        await admin.patch(f"{USERS}/{uid}", json={"daily_token_quota": 0})
        await app.state.redis.set(f"coranto:manual-enrich:{uid}", 20, ex=60)
        limited = await member.post(failed + "/enrichment")
        assert limited.status_code == 429 and limited.json()["error"]["code"] == "RATE_LIMITED"
        assert int(limited.headers["Retry-After"]) > 0
        assert (await member.get(failed)).json()["enrichment"]["status"] == "failed"
        await app.state.redis.delete(f"coranto:manual-enrich:{uid}")
        assert (await member.post(failed + "/enrichment")).status_code == 202
        pending = (await member.get(failed)).json()["enrichment"]
        assert pending["billed_scope"] == "user"
        async with app.state.sessions() as db:
            record = await db.scalar(
                select(ArticleEnrichment).where(
                    ArticleEnrichment.retry_id == UUID(pending["retry_id"])
                )
            )
            record.status = "failed"
            await db.commit()
        failed_view = (await member.get(failed)).json()["enrichment"]
        assert (
            failed_view["billed_scope"] == "user"
            and failed_view["retry_billed_scope"] == "system_shared"
        )
        items = (await member.get(ARTICLES, params={"enrichment_status": "failed"})).json()["items"]
        summary = next(
            item["enrichment_summary"] for item in items if item["id"] == str(record.article_id)
        )
        assert summary["billed_scope"] == "user"
        assert summary["retry_billed_scope"] == "system_shared" and not summary["can_retry"]


async def test_source_overrides_and_subscription_permissions(
    app, new_client, model_server, rss_network, worker_queue
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await admin.patch(SETTINGS, json=OFF)
        await configure(admin, model_server)
        mode = {"auto_enrich_mode": "enabled"}
        assert (await member.post(SOURCES, json=rss(**mode))).status_code == 403
        shared = (await admin.post(SOURCES, json=rss(**mode))).json()
        assert shared["effective_auto_enrich"]
        own_sub = (await member.post(SOURCES, json=rss())).json()["subscription"]["id"]
        assert (
            await member.patch(f"/api/v1/subscriptions/{own_sub}", json=mode)
        ).status_code == 403
        assert (await member.patch(f"{SOURCES}/{shared['id']}", json=mode)).status_code == 403
        private = (await member.post(SOURCES, json=rss(visibility="private"))).json()
        sub = f"/api/v1/subscriptions/{private['subscription']['id']}"
        assert (await member.patch(sub, json=mode)).status_code == 200
        path = f"{SOURCES}/{private['id']}"
        assert (await member.get(path)).json()["effective_auto_enrich"]
        assert (await admin.patch(path, json=mode)).status_code == 404
        assert not (await member.patch(path, json={"auto_enrich_mode": "disabled"})).json()[
            "effective_auto_enrich"
        ]
        await drain(app, worker_queue)
        assert model_server.calls["enrich"] == 1
        (result,) = (await admin.get(ARTICLES)).json()["items"]
        assert result["source_id"] == shared["id"] and result["one_liner"]


async def test_pending_cleanup_and_worker_recheck(app, new_client):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        uid = (await admin.get("/api/v1/auth/me")).json()["id"]
        aid = UUID(await create_article(app, uid))
        url = f"{ARTICLES}/{aid}"
        assert (await admin.post(url + "/enrichment")).status_code == 503
        async with app.state.sessions() as db:
            assert await db.scalar(select(ArticleEnrichment)) is None
            source_id = (await db.get(Article, aid)).source_id
            for lang, status, mode, retry in [
                ("zh-CN", "pending", "auto", None),
                ("de", "pending", "auto", uuid7()),
                ("en", "pending", "manual", uuid7()),
                ("fr", "completed", "auto", None),
                ("it", "failed", "auto", None),
                ("es", "processing", "auto", None),
            ]:
                db.add(
                    ArticleEnrichment(
                        article_id=aid,
                        target_lang=lang,
                        status=status,
                        trigger_mode=mode,
                        retry_id=retry,
                    )
                )
            await db.commit()
        await admin.patch(SETTINGS, json=OFF)
        ctx = summary_worker_context(app)
        ctx["redis"] = AsyncMock()
        async with app.state.sessions() as db:
            assert set(await db.scalars(select(ArticleEnrichment.target_lang))) == {
                "de",
                "en",
                "fr",
                "it",
                "es",
            }
            db.add_all(
                [ArticleEnrichment(article_id=aid, target_lang=lang) for lang in ["zh-CN", "ja"]]
            )
            await db.commit()
        await enrich_article_job(ctx, str(aid), "zh-CN")
        await recover_ai_queue_cron(ctx)
        async with app.state.sessions() as db:
            assert set(await db.scalars(select(ArticleEnrichment.target_lang))) == {
                "de",
                "en",
                "fr",
                "it",
                "es",
            }
        await admin.patch(f"{SOURCES}/{source_id}", json={"auto_enrich_mode": "enabled"})
        async with app.state.sessions() as db:
            db.add(ArticleEnrichment(article_id=aid, target_lang="zh-CN"))
            await db.commit()
        await admin.patch(f"{SOURCES}/{source_id}", json={"auto_enrich_mode": "inherit"})
        assert (await admin.get(url)).json()["enrichment"] is None


async def test_embedding_fallback_waits_for_active_languages(app, new_client, model_server):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        uid = (await member.get("/api/v1/auth/me")).json()["id"]
        aid = UUID(await create_article(app, uid))
        async with app.state.sessions() as db:
            article = await db.get(Article, aid)
            article.content_text = " "
            article.content_markdown = "**首段**\n\n" + "后文" * 1000
            row = ArticleEnrichment(article_id=aid, target_lang="en", status="processing")
            db.add(row)
            assert await embedding_input(db, article) is None
            row.status = "pending"
            fallback = await embedding_input(db, article)
            assert fallback.startswith(article.title + "\n首段") and len(fallback) == 1500
            await configure(admin, model_server)
            assert await embedding_input(db, article) is None
            row.status = "failed"
            assert await embedding_input(db, article) == fallback
            article.title = article.content_markdown = ""
            assert await embedding_input(db, article) == ""


async def test_recovery_embeds_failed_summary_and_skips_empty_article(
    app, new_client, model_server, worker_queue
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        uid = (await member.get("/api/v1/auth/me")).json()["id"]
        await configure_embedding(admin, model_server)
        failed, _ = await failed_summary(app, uid)
        empty_id = UUID(await create_article(app, uid))
        async with app.state.sessions() as db:
            empty = await db.get(Article, empty_id)
            empty.content_markdown = empty.content_text = empty.title = ""
            await db.commit()
        await recover_ai_queue_cron(summary_worker_context(app))
        await drain(app, worker_queue)
        async with app.state.sessions() as db:
            assert (await db.get(Article, empty_id)).embedding_status == "skipped"
            assert (
                await db.get(Article, UUID(failed.rsplit("/", 1)[-1]))
            ).embedding_status == "completed"
        await recover_ai_queue_cron(summary_worker_context(app))
        assert await app.state.redis.zcard(worker_queue) == 0
        assert len(model_server.embedding_requests) == 1
