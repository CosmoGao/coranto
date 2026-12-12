import asyncio
from datetime import UTC, datetime, timedelta
from math import hypot
from uuid import UUID

import pytest
from arq import Retry
from sqlalchemy import select, text
from sqlalchemy.orm import undefer

from app.models.clusters import EventCluster, EventClusterArticle
from app.models.providers import LLMUsageLog
from app.models.reader import ArticleEnrichment
from app.models.sources import Article, JobRun, Subscription
from app.services.clustering_service import cluster_article_for_user
from app.workers import ai_jobs
from tests.fixtures.wall_data import article, source
from tests.integration.test_accounts import AUTH, USERS
from tests.integration.test_reader import configure, configure_embedding, drain
from tests.integration.test_reader import model_server as model_server
from tests.integration.test_reader import rss_network as rss_network
from tests.integration.test_reader import worker_queue as worker_queue
from tests.integration.test_sources import SOURCES, accounts, rss

ARTICLES = "/api/v1/articles"
CLUSTERS = "/api/v1/clusters"
WALL = "/api/v1/wall/clusters"
PROVIDERS = "/api/v1/admin/embedding-providers"
USAGE = "/api/v1/admin/llm-usage"


def context(app, **extra):
    return {
        "settings": app.state.settings,
        "sessions": app.state.sessions,
        "redis": app.state.redis,
        **extra,
    }


async def seed(db, title, users, *, owner=None, importance=3, when=None, **values):
    feed = source(f"{title}来源", owner=owner)
    db.add(feed)
    await db.flush()
    item = article(feed, title, when or datetime.now(UTC), **values)
    subs = [Subscription(user_id=id_, source_id=feed.id) for id_ in users]
    db.add_all([item, *subs])
    await db.flush()
    db.add(
        ArticleEnrichment(
            article_id=item.id,
            target_lang="zh-CN",
            status="completed",
            one_liner=f"{title}简述。",
            key_points=["用于验证向量化的报道要点。"],
            importance_score=importance,
        )
    )
    return item, subs


async def get(client, path, **params):
    response = await client.get(path, params=params)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


async def test_shared_embedding_and_private_isolation_on_every_read(app, new_client, model_server):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        a, b = [UUID((await session.get(AUTH + "/me")).json()["id"]) for session in (admin, member)]
        provider = await configure_embedding(
            admin, model_server, embedding_model="embedding-fallback"
        )
        probe = await admin.post(f"{PROVIDERS}/{provider['id']}/test")
        assert probe.json()["ok"] and probe.json()["status"] == "ok"
        assert probe.json()["latency_ms"] is not None
        async with app.state.sessions() as db:
            shared, _ = await seed(db, "共享首发", [a, b], importance=4)
            comparison, comparison_subs = await seed(db, "共用比对", [a, b])
            private, (private_sub,) = await seed(db, "私有报道", [a], owner=a, importance=5)
            await db.commit()

        await asyncio.gather(
            ai_jobs.embed_article_job(context(app), str(shared.id)),
            ai_jobs.embed_article_job(context(app), str(shared.id)),
        )
        await ai_jobs.embed_article_job(context(app), str(comparison.id))
        async with app.state.sessions() as db:
            before_private = (
                await db.execute(select(EventCluster.centroid).where(EventCluster.user_id == b))
            ).scalar_one()
        await ai_jobs.embed_article_job(context(app), str(private.id))
        assert len(model_server.embedding_requests) == 8  # 探测与三篇文章，每次兼容回退各两条
        assert (
            sum(req["input"].startswith("共享首发") for req in model_server.embedding_requests) == 2
        )

        own = (await get(admin, WALL))["items"][0]
        other = (await get(member, CLUSTERS, window="72h", multi_source_only="true"))["items"][0]
        assert own["lead_article_id"] == str(private.id) and own["article_count"] == 3
        assert other["lead_article_id"] == str(shared.id)
        assert (other["article_count"], other["source_count"], other["collapsed_duplicates"]) == (
            2,
            2,
            1,
        )
        assert (await get(member, WALL))["items"] == [other]
        assert (await get(member, CLUSTERS, page=4, page_size=1))["total"] == 1
        b_detail = await get(member, f"{CLUSTERS}/{other['id']}")
        assert [item["id"] for item in b_detail["articles"]] == [str(shared.id), str(comparison.id)]
        assert (await member.get(f"{CLUSTERS}/{own['id']}")).status_code == 404
        assert (await member.get(f"{ARTICLES}/{private.id}/related")).status_code == 404
        related = await get(member, f"{ARTICLES}/{shared.id}/related")
        assert related["embedding_available"]
        assert related["cluster"]["article_count"] == 2
        assert [item["id"] for item in related["items"]] == [str(comparison.id)]
        listings = await get(member, ARTICLES, dedupe_clusters="true")
        assert [item["id"] for item in listings["items"]] == [str(shared.id)]
        assert listings["items"][0]["cluster"]["article_count"] == 2
        source_filter = await get(
            member, ARTICLES, dedupe_clusters="true", source_id=comparison.source_id
        )
        assert [item["id"] for item in source_filter["items"]] == [str(comparison.id)]

        async with app.state.sessions() as db:
            centroid = await db.scalar(
                select(EventCluster.centroid).where(EventCluster.user_id == b)
            )
            assert list(centroid) == pytest.approx(list(before_private))
            assert (
                await db.scalar(
                    select(EventClusterArticle).where(
                        EventClusterArticle.user_id == b,
                        EventClusterArticle.article_id == private.id,
                    )
                )
                is None
            )
            assert (await db.get(Article, shared.id)).embedding_status == "completed"
            vector = await db.scalar(select(Article.embedding).where(Article.id == shared.id))
            assert hypot(*vector) == pytest.approx(1)
            audits = (
                await db.scalars(
                    select(LLMUsageLog).where(
                        LLMUsageLog.task_type == "embed",
                        LLMUsageLog.status == "ok",
                    )
                )
            ).all()
            assert {(row.article_id, row.billed_scope, row.user_id) for row in audits} == {
                (None, "user", a),
                (shared.id, "system_shared", None),
                (comparison.id, "system_shared", None),
                (private.id, "user", a),
            }
            assert all(row.model_tier == "embedding" and row.total_tokens == 11 for row in audits)
            index = await db.scalar(
                text(
                    "SELECT indexdef FROM pg_indexes "
                    "WHERE indexname = 'idx_articles_embedding_hnsw'"
                )
            )
            assert "USING hnsw (embedding vector_cosine_ops)" in index

        response = await admin.delete(f"/api/v1/subscriptions/{private_sub.id}")
        assert response.status_code == 204, response.text
        remaining = await get(admin, f"{CLUSTERS}/{own['id']}")
        assert (
            remaining["article_count"],
            remaining["source_count"],
            remaining["collapsed_duplicates"],
        ) == (2, 2, 0)
        assert remaining["lead_article_id"] == str(shared.id)
        assert "私有报道" not in str(remaining)
        assert (await get(admin, ARTICLES, dedupe_clusters="true"))["total"] == 2
        response = await member.delete(f"/api/v1/subscriptions/{comparison_subs[1].id}")
        assert response.status_code == 204, response.text
        assert (await get(member, WALL))["items"] == []
        assert (await member.get(f"{CLUSTERS}/{other['id']}")).status_code == 404
        assert (await get(member, f"{ARTICLES}/{shared.id}/related"))["items"] == []
        assert (await get(member, ARTICLES, dedupe_clusters="true"))["items"][0]["cluster"] is None


@pytest.mark.parametrize(
    ("model", "limit", "probe_status", "article_status", "usage_status"),
    [
        (None, None, "not_configured", "skipped", None),
        ("embedding-404", None, "unsupported", "skipped", "error"),
        ("embedding-405", None, "unsupported", "skipped", "error"),
        ("embedding-501", None, "unsupported", "skipped", "error"),
        ("embedding-short", None, "dimension_mismatch", "skipped", "error"),
        ("embedding-429", None, "rate_limited", "failed", "error"),
        ("embedding", "member", "ok", "failed", "quota_blocked"),
        ("embedding", "shared", "ok", "failed", "quota_blocked"),
    ],
)
async def test_unavailable_embeddings_preserve_reader_and_chat(
    app, new_client, model_server, model, limit, probe_status, article_status, usage_status
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        member_id = (await member.get(AUTH + "/me")).json()["id"]
        if limit == "member":
            response = await admin.patch(f"{USERS}/{member_id}", json={"daily_token_quota": 1})
            assert response.status_code == 200, response.text
        if limit == "shared":
            app.state.settings.coranto_shared_daily_token_quota = 1
        chat = await configure(admin, model_server)
        if model:
            provider = await configure_embedding(admin, model_server, model)
            probe = await admin.post(f"{PROVIDERS}/{provider['id']}/test")
            assert probe.json()["ok"] == (probe_status == "ok")
            assert probe.json()["status"] == probe_status
            if model == "embedding-short":
                assert probe.json()["dimensions"] == 2
        assert not model_server.calls
        chat_probe = await admin.post(f"/api/v1/admin/llm-providers/{chat['id']}/test")
        assert chat_probe.json().keys() == {"ok", "latency_ms"}
        assert chat_probe.json()["ok"]
        async with app.state.sessions() as db:
            owner = None if limit == "shared" else UUID(member_id)
            item, _ = await seed(db, "仍然可读", [UUID(member_id)], owner=owner)
            await db.commit()
        await ai_jobs.embed_article_job(context(app), str(item.id))
        await ai_jobs.embed_article_job(context(app), str(item.id))
        link = f"{ARTICLES}/{item.id}"
        assert (await get(member, link))["enrichment"]["status"] == "completed"
        assert (await get(member, link + "/related")) == {
            "embedding_available": False,
            "cluster": None,
            "items": [],
        }
        async with app.state.sessions() as db:
            record = await db.get(Article, item.id, options=[undefer(Article.embedding)])
            assert record.embedding_status == article_status and record.embedding is None
            usage = (
                await db.scalars(
                    select(LLMUsageLog).where(
                        LLMUsageLog.article_id == item.id, LLMUsageLog.task_type == "embed"
                    )
                )
            ).all()
            assert [row.status for row in usage] == ([usage_status] if usage_status else [])
            if limit:
                run = await db.scalar(select(JobRun).where(JobRun.article_id == item.id))
                assert run.error_code == "QUOTA_EXCEEDED"
                assert usage[0].billed_scope == ("system_shared" if limit == "shared" else "user")
        expected_requests = 0 if not model else 1 if limit else 2
        assert len(model_server.embedding_requests) == expected_requests


async def test_enrichment_enqueues_worker_and_recovery_reuses_persisted_vector(
    app, new_client, model_server, worker_queue, rss_network, monkeypatch
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await configure(admin, model_server)
        await configure_embedding(admin, model_server, embedding_model="embedding")
        assert (await admin.post(SOURCES, json=rss())).status_code == 201
        await drain(app, worker_queue)
        async with app.state.sessions() as db:
            item_id = await db.scalar(select(Article.id))
            item = await db.get(Article, item_id)
            assert item.embedding_status == "completed"
        assert len(model_server.embedding_requests) == 1

        async with app.state.sessions() as db:
            uid = UUID((await admin.get(AUTH + "/me")).json()["id"])
            second, _ = await seed(db, "待恢复向量", [uid])
            second.embedding_status = "skipped"
            await db.commit()
        await ai_jobs.recover_ai_queue_cron(context(app))
        queued = await app.state.redis.queued_jobs(queue_name=worker_queue)
        assert [job.args for job in queued if job.function == "embed_article_job"] == [
            (str(second.id),)
        ]

        cluster = ai_jobs.cluster_for_subscribers

        async def interrupted(*_):
            raise RuntimeError("模拟向量提交后的归簇中断")

        monkeypatch.setattr(ai_jobs, "cluster_for_subscribers", interrupted)
        with pytest.raises(Retry):
            await ai_jobs.embed_article_job(context(app), str(second.id))
        async with app.state.sessions() as db:
            record = await db.get(Article, second.id, options=[undefer(Article.embedding)])
            assert record.embedding_status == "pending" and record.embedding is not None
            record.embedding_status = "processing"
            db.add(
                JobRun(
                    job_type="embed_article",
                    article_id=second.id,
                    status="running",
                    started_at=datetime.now(UTC) - timedelta(minutes=5),
                )
            )
            await db.commit()
        monkeypatch.setattr(ai_jobs, "cluster_for_subscribers", cluster)
        await drain(app, worker_queue)
        assert len(model_server.embedding_requests) == 2
        async with app.state.sessions() as db:
            assert (await db.get(Article, second.id)).embedding_status == "completed"
            states = (
                await db.scalars(select(JobRun.status).where(JobRun.article_id == second.id))
            ).all()
            assert set(states) == {"failed", "skipped", "succeeded"}


async def test_semantic_thresholds_use_event_time_and_ignore_other_models(app, new_client):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        uid = UUID((await admin.get(AUTH + "/me")).json()["id"])
        now = datetime.now(UTC)
        async with app.state.sessions() as db:

            async def item(title, x, *, model="one", published_at=now, importance=3):
                record, _ = await seed(
                    db,
                    title,
                    [uid],
                    importance=importance,
                    published_at=published_at,
                    embedding=[x, (1 - x**2) ** 0.5] + [0] * 1534,
                    embedding_model=model,
                )
                return record

            anchor = await item("主报道", 1, importance=5)
            peer = await item("同一事件", 0.85)
            related = await item("仅关联", 0.75)
            await item("阈值外", 0.69)
            await item("窗口外", 1, published_at=now - timedelta(hours=73))
            await item("不同模型", 1, model="two")
            await cluster_article_for_user(db, uid, anchor)
            await db.commit()

        summary = (await get(admin, CLUSTERS))["items"][0]
        assert (summary["article_count"], summary["collapsed_duplicates"]) == (2, 0)
        items = (await get(admin, f"{ARTICLES}/{anchor.id}/related"))["items"]
        assert [entry["id"] for entry in items] == [str(peer.id), str(related.id)]
        assert [entry["similarity"] for entry in items] == pytest.approx([0.85, 0.75])
