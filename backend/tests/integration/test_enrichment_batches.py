import asyncio
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from arq import Retry
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import select

from app.models.providers import LLMUsageLog
from app.models.reader import ArticleEnrichment, EnrichmentRetryBatch, EnrichmentRetryBatchItem
from app.models.sources import Article, JobRun, Subscription
from app.services.ai.provider import LLMClient
from app.services.ai.queue import ai_job_id
from app.workers.ai_jobs import enrich_article_job, recover_ai_queue_cron
from tests.integration.test_api_keys import auth_header, make_key
from tests.integration.test_reader import (
    ARTICLES,
    configure,
    drain,
    failed_summary,
    summary_worker_context,
)
from tests.integration.test_reader import model_server as model_server
from tests.integration.test_reader import worker_queue as worker_queue
from tests.integration.test_sources import accounts

BATCHES = f"{ARTICLES}/enrichment/retry-batches"


def selection(sample):
    path, version = sample
    return {"article_id": path.rsplit("/", 1)[1], "failure_version": version}


async def test_enrichment_batch_partial_results_and_visibility(
    app, new_client, model_server, worker_queue
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await configure(admin, model_server)
        uid = UUID((await admin.get("/api/v1/auth/me")).json()["id"])
        member_id = UUID((await member.get("/api/v1/auth/me")).json()["id"])
        a = await failed_summary(app, str(uid))
        b = await failed_summary(app, str(uid), shared=True)
        c = await failed_summary(app, str(uid))
        d = await failed_summary(app, str(uid))
        hidden = await failed_summary(app, str(member_id), shared=True)
        private = await failed_summary(app, str(member_id))
        other_lang = await failed_summary(app, str(uid), target_lang="en")
        a_id, b_id, c_id, d_id = [UUID(selection(sample)["article_id"]) for sample in (a, b, c, d)]
        async with app.state.sessions() as db:
            source_id = (await db.get(Article, b_id)).source_id
            db.add(Subscription(user_id=member_id, source_id=source_id))
            await db.commit()

        query = {"enrichment_status": "failed", "page_size": 20}
        page = (await admin.get(ARTICLES, params=query)).json()
        assert page["total"] == 4 and page["has_next"] is False
        assert {UUID(item["id"]) for item in page["items"]} == {a_id, b_id, c_id, d_id}
        second = (await admin.get(ARTICLES, params={**query, "page": 2})).json()
        assert second["total"] == 4 and second["items"] == []
        admin_rows = {item["id"]: item["enrichment_summary"] for item in page["items"]}
        for sample, scope in [(a, "user"), (b, "system_shared"), (c, "user")]:
            requested = selection(sample)
            assert admin_rows[requested["article_id"]] == {
                "status": "failed",
                "billed_scope": scope,
                "failure_version": requested["failure_version"],
                "can_retry": True,
            }
        member_rows = {
            item["id"]: item["enrichment_summary"]
            for item in (await member.get(ARTICLES, params=query)).json()["items"]
        }
        assert set(member_rows) == {
            selection(sample)["article_id"] for sample in (b, hidden, private)
        }
        assert member_rows[str(b_id)] == {**admin_rows[str(b_id)], "can_retry": False}
        assert member_rows[selection(private)["article_id"]]["can_retry"]

        _, key = await make_key(admin, "read:articles")
        read_only = auth_header(key)
        page = (await admin.get(ARTICLES, params=query, headers=read_only)).json()
        assert all(not item["enrichment_summary"]["can_retry"] for item in page["items"])
        assert (
            await admin.post(BATCHES, headers=read_only, json={"articles": [selection(a)]})
        ).status_code == 403
        assert (await admin.post(BATCHES, json={"filters": query})).status_code == 422

        denied = await member.post(BATCHES, json={"articles": [selection(b), selection(a)]})
        assert denied.status_code == 202 and denied.json()["queued"] == 0
        denied_path = f"{BATCHES}/{denied.json()['batch_id']}"
        forbidden, concealed = (await member.get(denied_path)).json()["entries"]
        assert forbidden["reason_code"] == "ENRICHMENT_RETRY_FORBIDDEN"
        assert forbidden["status"] == "skipped" and forbidden["title"]
        assert (await admin.get(denied_path)).status_code == 404

        unavailable = await admin.post(
            BATCHES,
            json={
                "articles": [
                    selection(hidden),
                    selection(private),
                    {"article_id": str(uuid4()), "failure_version": str(uuid4())},
                    selection(other_lang),
                ]
            },
        )
        assert unavailable.status_code == 202 and unavailable.json()["skipped"] == 4
        result = (await admin.get(f"{BATCHES}/{unavailable.json()['batch_id']}")).json()
        assert result["remaining"] == 0
        for entry in result["entries"][:3]:
            assert entry == {**concealed, "position": entry["position"]}
            assert (
                entry["article_id"],
                entry["status"],
                entry["title"],
                entry["billed_scope"],
            ) == (None,) * 4
        assert result["entries"][3]["reason_code"] == "ENRICHMENT_NOT_REQUESTED"
        assert await app.state.redis.zcard(worker_queue) == 0 and model_server.calls == {}

        async with app.state.sessions() as db:
            (await db.get(ArticleEnrichment, UUID(c[1]))).status = "completed"
            await db.commit()
        accepted = await admin.post(
            BATCHES, json={"articles": [selection(sample) for sample in (a, b, c, a)]}
        )
        assert accepted.status_code == 202, accepted.text
        batch_id = UUID(accepted.json()["batch_id"])
        assert accepted.json() == {"batch_id": str(batch_id), "queued": 2, "skipped": 1}
        path = f"{BATCHES}/{batch_id}"
        assert (await member.get(path)).status_code == 404
        pending = (await admin.get(path)).json()
        assert pending["remaining"] == 2
        assert [entry["status"] for entry in pending["entries"]] == [
            "pending",
            "pending",
            "skipped",
        ]
        assert pending["entries"][2]["reason_message"] == "摘要已完成。"
        assert await app.state.redis.zcard(worker_queue) == 2 and model_server.calls == {}

        # 模拟确认后调额。共享预算 0 拦截，个人加工继续。
        app.state.settings.coranto_shared_daily_token_quota = 0
        await drain(app, worker_queue)
        final = (await admin.get(path)).json()
        assert (final["succeeded"], final["failed"], final["skipped"], final["remaining"]) == (
            1,
            1,
            1,
            0,
        )
        successful, failure, skipped = final["entries"]
        assert successful["article_id"] == str(a_id) and successful["status"] == "succeeded"
        assert failure["article_id"] == str(b_id) and failure["status"] == "failed"
        assert failure["reason_code"] == "QUOTA_EXCEEDED"
        assert (
            failure["reason_message"]
            == "共享加工已暂停（当前共享日限额为 0），请联系管理员调整后再试。"
        )
        assert skipped["article_id"] == str(c_id) and skipped["reason_code"] == "ALREADY_COMPLETED"
        assert model_server.calls == {"enrich": 1}

        async with app.state.sessions() as db:
            batch = await db.get(EnrichmentRetryBatch, batch_id)
            assert batch.user_id == uid and batch.target_lang == "zh-CN"
            items = (
                await db.scalars(
                    select(EnrichmentRetryBatchItem)
                    .where(EnrichmentRetryBatchItem.batch_id == batch_id)
                    .order_by(EnrichmentRetryBatchItem.position)
                )
            ).all()
            assert [item.outcome for item in items] == ["succeeded", "failed", "skipped"]
            a_retry, b_retry, c_retry = [item.retry_id for item in items]
            assert a_retry and b_retry and c_retry is None
            rows = {row.article_id: row for row in await db.scalars(select(ArticleEnrichment))}
            assert (rows[a_id].status, rows[a_id].retry_id) == ("completed", a_retry)
            assert (rows[b_id].status, rows[b_id].retry_id) == ("failed", b_retry)
            assert (rows[d_id].status, rows[d_id].retry_id) == ("failed", None)
            usage = {row.article_id: row for row in await db.scalars(select(LLMUsageLog))}
            assert set(usage) == {a_id, b_id}
            assert (
                usage[a_id].billed_scope,
                usage[a_id].user_id,
                usage[a_id].total_tokens,
                usage[a_id].status,
            ) == ("user", uid, 23, "ok")
            assert (
                usage[b_id].billed_scope,
                usage[b_id].user_id,
                usage[b_id].total_tokens,
                usage[b_id].status,
            ) == ("system_shared", None, 0, "quota_blocked")

        outdated = await admin.post(BATCHES, json={"articles": [selection(b)]})
        stale = (await admin.get(f"{BATCHES}/{outdated.json()['batch_id']}")).json()
        assert stale["entries"][0]["reason_code"] == "FAILURE_VERSION_CHANGED"
        app.state.settings.coranto_shared_daily_token_quota = 23
        retried = await admin.post(
            b[0] + "/enrichment/retry", json={"failure_version": str(b_retry)}
        )
        assert retried.status_code == 202 and retried.json()["retry_id"] != str(b_retry)
        await drain(app, worker_queue)
        assert model_server.calls == {"enrich": 2}
        assert (await admin.get(b[0])).json()["enrichment"]["status"] == "completed"
        assert (await admin.get(path)).json() == final

        async with app.state.sessions() as db:
            subscription = await db.scalar(
                select(Subscription).where(
                    Subscription.user_id == uid, Subscription.source_id == source_id
                )
            )
            subscription.deleted_at = datetime.now(UTC)
            await db.commit()
        redacted = (await admin.get(path)).json()
        assert redacted == {**final, "entries": [successful, {**concealed, "position": 2}, skipped]}


async def test_overlapping_batches_and_single_retry_claim_each_version_once(
    app, new_client, model_server, worker_queue
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await configure(admin, model_server)
        uid = (await member.get("/api/v1/auth/me")).json()["id"]
        a, b, c = [await failed_summary(app, uid) for _ in range(3)]
        first_body = {"articles": [selection(sample) for sample in (a, b, a)]}
        second_body = {"articles": [selection(sample) for sample in (c, b, a)]}
        first, second, single = await asyncio.gather(
            member.post(BATCHES, json=first_body),
            member.post(BATCHES, json=second_body),
            member.post(c[0] + "/enrichment/retry", json={"failure_version": c[1]}),
        )
        assert first.status_code == second.status_code == 202
        assert single.status_code in (202, 409)
        assert first.json()["queued"] + second.json()["queued"] + (single.status_code == 202) == 3
        repeat = await member.post(BATCHES, json=first_body)
        assert repeat.status_code == 202 and repeat.json()["queued"] == 0
        assert repeat.json()["skipped"] == 2
        repeat_progress = (await member.get(f"{BATCHES}/{repeat.json()['batch_id']}")).json()
        assert {entry["reason_code"] for entry in repeat_progress["entries"]} == {"ALREADY_PENDING"}
        assert await app.state.redis.zcard(worker_queue) == 3 and model_server.calls == {}
        await drain(app, worker_queue)
        for response in (first, second):
            receipt = response.json()
            progress = (await member.get(f"{BATCHES}/{receipt['batch_id']}")).json()
            assert (
                progress["succeeded"] == receipt["queued"]
                and progress["skipped"] == receipt["skipped"]
            )
            assert progress["remaining"] == progress["failed"] == 0
        assert model_server.calls == {"enrich": 3}
        async with app.state.sessions() as db:
            runs = (await db.scalars(select(JobRun))).all()
            assert len(runs) == 3 and all(
                run.status == "succeeded" and run.user_id == UUID(uid) for run in runs
            )
            assert {str(run.article_id) for run in runs} == {
                selection(sample)["article_id"] for sample in (a, b, c)
            }


async def test_batch_timeout_and_queue_recovery_preserve_attempt(
    app, new_client, model_server, worker_queue, monkeypatch
):
    async with new_client() as admin, new_client() as owner:
        await accounts(admin, owner)
        await configure(admin, model_server)
        uid = (await owner.get("/api/v1/auth/me")).json()["id"]
        sample = await failed_summary(app, uid)
        chosen = selection(sample)
        seen = asyncio.Event()
        timeout = asyncio.Event()
        structured = LLMClient.structured

        async def first_attempt(client, *args, **kwargs):
            if not seen.is_set():
                seen.set()
                await timeout.wait()
                raise TimeoutError
            return await structured(client, *args, **kwargs)

        async def unavailable(*args, **kwargs):
            raise RedisConnectionError("fixture")

        monkeypatch.setattr(LLMClient, "structured", first_attempt)
        with monkeypatch.context() as offline:
            offline.setattr(app.state.redis, "enqueue_job", unavailable)
            accepted = await owner.post(BATCHES, json={"articles": [chosen]})
        assert accepted.status_code == 202 and accepted.json()["queued"] == 1
        path = f"{BATCHES}/{accepted.json()['batch_id']}"
        assert await app.state.redis.zcard(worker_queue) == 0
        retry_id = (await owner.get(sample[0])).json()["enrichment"]["retry_id"]
        ctx = summary_worker_context(app)
        task = asyncio.create_task(enrich_article_job(ctx, chosen["article_id"], "zh-CN", retry_id))
        try:
            await asyncio.wait_for(seen.wait(), timeout=5)
            processing = (await owner.get(path)).json()
            assert (
                processing["remaining"] == 1 and processing["entries"][0]["status"] == "processing"
            )
            overlap = await owner.post(BATCHES, json={"articles": [chosen]})
            skipped = (await owner.get(f"{BATCHES}/{overlap.json()['batch_id']}")).json()
            assert skipped["entries"][0]["reason_code"] == "ALREADY_PROCESSING"
        finally:
            timeout.set()
            with pytest.raises(Retry):
                await task
        pending = (await owner.get(path)).json()
        assert pending["remaining"] == 1 and pending["entries"][0]["status"] == "pending"
        assert pending["failed"] == 0 and model_server.calls == {}
        async with app.state.sessions() as db:
            item = await db.get(EnrichmentRetryBatchItem, (UUID(accepted.json()["batch_id"]), 1))
            assert item.retry_id == UUID(retry_id) and item.outcome is None

        await recover_ai_queue_cron(ctx)
        assert await app.state.redis.zcard(worker_queue) == 1
        await drain(app, worker_queue)
        final = (await owner.get(path)).json()
        assert final["succeeded"] == 1 and final["failed"] == final["remaining"] == 0
        assert model_server.calls == {"enrich": 1}
        async with app.state.sessions() as db:
            runs = (await db.scalars(select(JobRun))).all()
            assert {(run.status, run.error_code) for run in runs} == {
                ("failed", "AI_TIMEOUT"),
                ("succeeded", None),
            }
            assert {run.idempotency_key for run in runs} == {
                ai_job_id("enrich", UUID(chosen["article_id"]), "zh-CN", UUID(retry_id))
            }
