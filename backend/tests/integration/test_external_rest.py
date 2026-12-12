from uuid import UUID, uuid4

from arq import func
from arq.worker import Worker
from redis.exceptions import ConnectionError
from sqlalchemy import select

from app.core.redis import make_redis
from app.models.providers import LLMUsageLog
from app.models.sources import Article, JobRun
from app.services.report_service import report_job_id
from app.workers.jobs import generate_report_job, recover_pending_reports_cron
from tests.integration.test_accounts import AUTH, USERS
from tests.integration.test_api_keys import auth_header, error, make_key
from tests.integration.test_reader import configure, configure_embedding
from tests.integration.test_reader import model_server as model_server
from tests.integration.test_reports import model as model
from tests.integration.test_reports import seed as seed_articles
from tests.integration.test_sources import accounts

SEARCH = "/api/v1/articles/search"
REPORTS = "/api/v1/reports"
EMBEDDING_MODEL = "fixture-embedding"


async def search(client, headers, **params):
    response = await client.get(SEARCH, headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


async def test_search_visibility_ranking_and_personal_usage(app, new_client, model_server):
    async with new_client() as admin, new_client() as member, new_client() as tool:
        await accounts(admin, member)
        member_id = UUID((await member.get(AUTH + "/me")).json()["id"])
        data = await seed_articles(app)
        first, second, third = data["ids"]
        _, own_key = await make_key(admin, "read:articles")
        _, other_key = await make_key(member, "read:articles")
        own, other = auth_header(own_key), auth_header(other_key)

        no_model = await search(tool, other, q="Station dispatch")
        assert no_model["mode_used"] == "keyword"
        assert no_model["semantic_available"] is False
        assert no_model["fallback_reason"] == "EMBEDDING_NOT_CONFIGURED"
        error(
            await tool.get(SEARCH, headers=other, params={"q": "Station", "mode": "semantic"}),
            503,
            "EMBEDDING_NOT_CONFIGURED",
        )
        for bad in ({}, {"q": "  "}, {"q": "a" * 501}, {"q": "x", "limit": 51}):
            error(await tool.get(SEARCH, headers=other, params=bad), 422, "VALIDATION_ERROR")

        provider = await configure_embedding(admin, model_server, embedding_model=EMBEDDING_MODEL)
        async with app.state.sessions() as db:
            for article_id in (first, second, third, data["private"]):
                article = await db.get(Article, UUID(article_id))
                article.embedding = [1.0, *([0.0] * 1535)]
                article.embedding_model = "other-model" if article_id == third else EMBEDDING_MODEL
                article.embedding_status = "completed"
            private_source = (await db.get(Article, UUID(data["private"]))).source_id
            await db.commit()

        for mode, expected in (
            ("keyword", {first, third}),
            ("semantic", {first}),
            ("hybrid", {first, third}),
        ):
            results = await search(tool, other, q="Station dispatch", mode=mode, min_similarity=1)
            assert results["mode_used"] == mode and results["fallback_reason"] is None
            assert {hit["id"] for hit in results["items"]} == expected
            assert results["semantic_available"] == (mode != "keyword")
            if mode != "keyword":
                hit = results["items"][0]
                assert (hit["id"], hit["semantic_similarity"]) == (first, 1)
                assert hit["match_type"] == mode
                if mode == "hybrid":
                    assert hit["score"] > results["items"][1]["score"]

            private = await search(
                tool, other, q="私密文章", mode=mode, source_id=str(private_source)
            )
            assert private["items"] == []
            admin_hits = await search(tool, own, q="私密文章", mode=mode)
            assert data["private"] in [hit["id"] for hit in admin_hits["items"]]
        hybrid = await search(
            tool,
            own,
            q="Station dispatch",
            mode="hybrid",
            tag_ids=data["tags"][:2],
            tag_mode="and",
            source_id=data["sources"],
            exclude_tag_ids=[data["tags"][2]],
            date_from="2026-06-01",
            date_to="2026-06-01",
            is_read=True,
            is_starred=True,
            min_importance=4,
            in_basket=False,
            dedupe_clusters=True,
            limit=1,
        )
        assert [hit["id"] for hit in hybrid["items"]] == [first]

        async with app.state.sessions() as db:
            charges = list(
                await db.scalars(
                    select(LLMUsageLog).where(
                        LLMUsageLog.user_id == member_id, LLMUsageLog.task_type == "embed"
                    )
                )
            )
            assert len(charges) == 4
            assert all(row.billed_scope == "user" and row.total_tokens == 11 for row in charges)

        updated = await admin.patch(f"{USERS}/{member_id}", json={"daily_token_quota": 1})
        assert updated.status_code == 200
        quota_fallback = await search(tool, other, q="Station dispatch")
        assert quota_fallback["fallback_reason"] == "QUOTA_EXCEEDED"
        assert quota_fallback["mode_used"] == "keyword"
        error(
            await tool.get(SEARCH, headers=other, params={"q": "Station", "mode": "semantic"}),
            429,
            "QUOTA_EXCEEDED",
        )
        updated = await admin.patch(
            f"/api/v1/admin/embedding-providers/{provider['id']}",
            json={"embedding_model": "embedding-404"},
        )
        assert updated.status_code == 200
        unsupported = await search(tool, own, q="Station dispatch")
        assert unsupported["fallback_reason"] == "EMBEDDING_UNSUPPORTED"
        assert unsupported["mode_used"] == "keyword"
        error(
            await tool.get(SEARCH, headers=own, params={"q": "Station", "mode": "semantic"}),
            502,
            "EMBEDDING_UNSUPPORTED",
        )


async def test_filtered_async_report_worker_recovery_export_and_isolation(
    app, new_client, model, monkeypatch
):
    app.state.settings.coranto_basket_limit = 1
    app.state.redis.default_queue_name = f"report:fixture:{uuid4()}"
    async with new_client() as admin, new_client() as member, new_client() as tool:
        await accounts(admin, member)
        data = await seed_articles(app)
        await configure(admin, model)
        _, raw = await make_key(member, "write:reports", "read:reports")
        tool.headers.pop("origin")
        tool.headers.update(auth_header(raw))
        payload = {
            "filters": {"q": "Station dispatch", "source_id": data["sources"]},
            "max_articles": 10,
            "execution_mode": "async",
            "extra_instructions": "汇总共享观测",
        }
        error(
            await tool.post(REPORTS, json={**payload, "article_ids": [data["ids"][0]]}),
            422,
            "VALIDATION_ERROR",
        )
        error(
            await tool.post(REPORTS, json={**payload, "filters": {"q": "私密文章"}}),
            422,
            "BASKET_EMPTY",
        )
        created = await tool.post(REPORTS, json=payload)
        assert created.status_code == 201
        result = created.json()
        assert result["status"] == "pending"
        assert len(result["citations"]) == 1
        assert result["citations"]["1"]["article_id"] in (data["ids"][0], data["ids"][2])
        first = UUID(result["id"])
        assert await app.state.redis.zscore(
            app.state.redis.default_queue_name, report_job_id(first)
        )
        error(await admin.get(f"{REPORTS}/{first}"), 404, "NOT_FOUND")

        async def redis_unavailable(*_args, **_kwargs):
            raise ConnectionError

        with monkeypatch.context() as patch:
            patch.setattr(app.state.redis, "enqueue_job", redis_unavailable)
            unqueued = await tool.post(REPORTS, json=payload)
        assert unqueued.status_code == 201
        second = UUID(unqueued.json()["id"])
        assert not await app.state.redis.zscore(
            app.state.redis.default_queue_name, report_job_id(second)
        )
        assert (await tool.get(f"{REPORTS}/{second}")).json()["status"] == "pending"

        cancelled = await tool.post(REPORTS, json=payload)
        assert cancelled.status_code == 201
        cancelled_id = cancelled.json()["id"]
        assert (await tool.post(f"{REPORTS}/{cancelled_id}/cancel")).json()["status"] == "cancelled"

        state = app.state
        ctx = {"settings": state.settings, "sessions": state.sessions, "redis": state.redis}
        await recover_pending_reports_cron(ctx)
        redis = make_redis(state.settings)
        worker = Worker(
            [func(generate_report_job, timeout=20, keep_result=0)],
            queue_name=state.redis.default_queue_name,
            redis_pool=redis,
            burst=True,
            handle_signals=False,
            poll_delay=0.01,
            ctx=ctx,
        )
        try:
            assert await worker.run_check() == 3
        finally:
            await worker.close()

        for report_id in (first, second):
            detail = (await tool.get(f"{REPORTS}/{report_id}")).json()
            assert detail["status"] == "completed"
            assert detail["trigger_mode"] == "api"
            assert detail["filter_snapshot"] == payload["filters"]
            assert (
                "[1]" in detail["content_markdown"] and "[9999]" not in detail["content_markdown"]
            )
            exported = await tool.get(f"{REPORTS}/{report_id}/export")
            assert exported.status_code == 200
            assert "[1]" in exported.text
            assert detail["citations"]["1"]["original_url"] in exported.text
            await generate_report_job(ctx, str(report_id))
        assert len(model.reasoning_calls) == 2
        assert (await tool.get(f"{REPORTS}/{cancelled_id}")).json()["status"] == "cancelled"
        async with state.sessions() as db:
            runs = list(
                await db.scalars(select(JobRun).where(JobRun.job_type == "generate_report"))
            )
            assert {run.idempotency_key: run.status for run in runs} == {
                report_job_id(first): "succeeded",
                report_job_id(second): "succeeded",
            }
        assert (await member.get("/api/v1/basket")).json()["items"] == []
