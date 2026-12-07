import asyncio
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.models.providers import LLMUsageLog
from app.models.sources import Article, ExtractorSpec, JobRun, ScraperStudioSession, Source
from app.services.ingest.urls import credential_values
from app.services.source_service import source_credentials
from app.workers import jobs
from tests.fixtures.studio_network import (
    BASE,
    COOKIE,
    HEADER,
    HTML_SPEC,
    MODEL,
    TOKEN,
    StudioNetwork,
)
from tests.integration.test_accounts import USERS, setup
from tests.integration.test_sources import accounts, make_due, run_queue

SOURCES = "/api/v1/sources"
STUDIO = SOURCES + "/studio/sessions"


@pytest.fixture
def studio_network(monkeypatch, app):
    app.state.redis.default_queue_name = f"studio:fixture:{uuid4()}"
    return StudioNetwork(monkeypatch)


async def model(client):
    response = await client.post(
        "/api/v1/admin/llm-providers",
        json={
            "name": "工作室夹具",
            "base_url": MODEL,
            "is_default": True,
            "light_model": "fixture-light",
            "reasoning_model": "fixture-reasoning",
        },
    )
    assert response.status_code == 201, response.text


async def draft(client, **fields):
    response = await client.post(
        STUDIO,
        json={
            "url": BASE + "/news",
            "requirement": "采集公告标题和正文",
            **fields,
        },
    )
    assert response.status_code == 201, response.text
    data = response.json()
    return f"{STUDIO}/{data['id']}", data


async def generate(client, path):
    response = await client.post(path + "/generate")
    assert response.status_code == 200, response.text
    return response.json()


async def save(client, path, **fields):
    return await client.post(
        path + "/save",
        json={
            "title": "观测新闻",
            "visibility": "shared",
            "fetch_interval_minutes": 20,
            **fields,
        },
    )


async def test_private_studio_refine_save_queue_and_token_audit(app, new_client, studio_network):
    queue = app.state.redis.default_queue_name
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await model(admin)
        path, probed = await draft(
            member,
            url=f"{BASE}/news?token={TOKEN}",
            requirement=f"标题及正文 {HEADER}",
            credentials={"headers": {"X-Access": HEADER}, "cookies": {"session": COOKIE}},
        )
        session_id = UUID(probed["id"])
        assert probed["forced_private"] and probed["target_url"] is None
        assert (await admin.get(path)).status_code == 404
        assert (await admin.post(path + "/generate")).status_code == 404
        generated = await generate(member, path)
        assert len(generated["last_preview"]["samples"]) == 5
        assert generated["current_spec"]["entry_url"] == BASE + "/news"

        responses = [probed, generated]
        for count in (2, 3):
            studio_network.spec = {**HTML_SPEC, "max_items": count}
            response = await member.post(
                path + "/refine", json={"instruction": f"取前 {count} 篇 {COOKIE}"}
            )
            assert response.status_code == 200, response.text
            view = response.json()
            assert len(view["last_preview"]["samples"]) == count
            responses.append(view)
        assert len(view["messages"]) == 3
        assert len(studio_network.prompts) == 3
        assert all(item["model"] == "fixture-reasoning" for item in studio_network.prompts)
        assert "untrusted_page" in studio_network.prompts[0]["messages"][1]["content"]
        assert str((await save(member, path)).json()["error"]["code"]) == "PRIVATE_REQUIRED"
        assert (await save(admin, path, visibility="private")).status_code == 404

        before = await app.state.redis.zcard(queue)
        created, duplicate = await asyncio.gather(
            *(save(member, path, visibility="private", title=f"私有新闻 {TOKEN}") for _ in range(2))
        )
        assert created.status_code == duplicate.status_code == 201, (created.text, duplicate.text)
        assert created.json()["id"] == duplicate.json()["id"]
        source_id = created.json()["id"]
        assert source_id == str(session_id)
        assert await app.state.redis.zcard(queue) == before + 1
        await run_queue(app, queue)

        listing = await member.get(SOURCES + "?source_type=ai_declarative")
        assert listing.json()["total"] == 1
        assert listing.json()["items"][0]["article_count"] == 3
        assert (await admin.get(SOURCES + f"/{source_id}")).status_code == 404
        assert (await admin.get(SOURCES + f"/{source_id}/extractor-specs")).status_code == 404
        assert (
            await admin.post(SOURCES + f"/{source_id}/extractor-specs/1/rollback")
        ).status_code == 404
        detail = await member.get(SOURCES + f"/{source_id}")
        assert detail.json()["job_runs"][0]["status"] == "succeeded"
        assert detail.json()["site_url"] is None and detail.json()["credential_configured"]

        assert (await member.post(path + "/preview")).status_code == 409
        responses += [
            created.json(),
            listing.json(),
            detail.json(),
            (await member.get(path)).json(),
            (await member.get(SOURCES + f"/{source_id}/extractor-specs")).json(),
            (await member.get(SOURCES + f"/{source_id}/articles")).json(),
            *studio_network.prompts,
        ]
        for secret in (TOKEN, COOKIE, HEADER, "encrypted_credentials"):
            assert secret not in json.dumps(responses, ensure_ascii=False)

        async with app.state.sessions() as db:
            working = await db.get(ScraperStudioSession, session_id)
            source = await db.get(Source, UUID(source_id))
            assert working.status == "saved" and working.encrypted_credentials is None
            assert TOKEN not in source.encrypted_credentials
            assert {TOKEN, COOKIE, HEADER}.issubset(
                credential_values(source_credentials(source, app.state.settings))
            )
            runs = list(await db.scalars(select(JobRun).where(JobRun.source_id == source.id)))
            assert [(job.job_type, job.items_new) for job in runs] == [("fetch_ai_declarative", 3)]
            article = await db.scalar(
                select(Article).where(Article.source_id == source.id).limit(1)
            )
            assert article.owner_user_id == working.user_id and article.visibility == "private"
            assert HEADER not in article.content_markdown and COOKIE not in article.content_text
            records = list(await db.scalars(select(LLMUsageLog).order_by(LLMUsageLog.created_at)))
            assert [row.task_type for row in records] == [
                "scraper_generate",
                "scraper_refine",
                "scraper_refine",
            ]
            assert all(
                row.source_id == source.id
                and row.user_id == working.user_id
                and row.total_tokens == 20
                and row.model_tier == "reasoning"
                and row.status == "ok"
                for row in records
            )
        audit = await admin.get("/api/v1/admin/llm-usage?task_type=scraper_refine")
        assert audit.json()["total"] == 2
        assert audit.json()["items"][0]["source_id"] == source_id
        await make_due(app, source_id)
        assert (
            await jobs.poll_due_sources_cron(
                {"sessions": app.state.sessions, "redis": app.state.redis}
            )
            == 1
        )


async def test_shared_source_reuse_roles_and_concurrent_rollback(app, new_client, studio_network):
    queue = app.state.redis.default_queue_name
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await model(admin)
        path, _ = await draft(member)
        await generate(member, path)
        source = await save(member, path)
        assert source.status_code == 201, source.text
        source_id = source.json()["id"]
        version = f"{SOURCES}/{source_id}/extractor-specs"
        assert (await member.get(version)).status_code == 200
        assert (await member.post(version + "/1/rollback")).status_code == 403
        assert (await admin.get(version)).status_code == 404

        another, _ = await draft(admin)
        await generate(admin, another)
        reused = await save(admin, another)
        assert reused.status_code == 201, reused.text
        assert reused.json()["id"] == source_id
        await run_queue(app, queue)

        # 模拟已有多个版本，旧规范仍引用原来的字段规则和预览快照。
        async with app.state.sessions() as db:
            first = await db.scalar(
                select(ExtractorSpec).where(ExtractorSpec.source_id == UUID(source_id))
            )
            first.is_active = False
            await db.flush()
            db.add(
                ExtractorSpec(
                    source_id=first.source_id,
                    version=2,
                    tier=first.tier,
                    spec_json={**first.spec_json, "max_items": 1},
                    is_active=True,
                    origin="manual_edited",
                    parent_version=1,
                )
            )
            await db.commit()

        responses = await asyncio.gather(
            admin.post(version + "/1/rollback"), admin.post(version + "/2/rollback")
        )
        assert [response.status_code for response in responses] == [200, 200]
        history = (await admin.get(version)).json()
        assert [row["version"] for row in history] == [4, 3, 2, 1]
        assert [row["is_active"] for row in history] == [True, False, False, False]
        for row in history[:2]:
            parent = next(item for item in history if item["version"] == row["parent_version"])
            assert row["origin"] == "rollback" and row["spec_json"] == parent["spec_json"]
        assert history[-1]["spec_json"]["max_items"] == 30
        assert history[2]["spec_json"]["max_items"] == 1
        assert any(":spec:4" in str(job) for job in await app.state.redis.zrange(queue, 0, -1))
        assert (await admin.post(version + "/100/rollback")).status_code == 404
        await run_queue(app, queue)

        assert (await admin.patch(SOURCES + f"/{source_id}", json={"paused": True})).is_success
        checked = await admin.post(version + "/1/rollback")
        assert checked.status_code == 200 and checked.json()["version"] == 5
        assert await app.state.redis.zcard(queue) == 1
        await run_queue(app, queue)
        detail = (await admin.get(SOURCES + f"/{source_id}")).json()
        assert detail["health_status"] == "paused" and detail["next_fetch_at"] is None
        assert detail["job_runs"][0]["status"] == "succeeded"


async def test_invalid_model_target_does_not_make_network_request(app, new_client, studio_network):
    async with new_client() as admin:
        assert (await setup(admin)).status_code == 201
        await model(admin)
        path, data = await draft(admin)
        studio_network.spec = {**HTML_SPEC, "entry_url": "https://outside.coranto.test/news"}
        response = await admin.post(path + "/generate")
        assert response.status_code == 502
        assert response.json()["error"]["code"] == "INVALID_MODEL_OUTPUT"
        assert all(req.url.host != "outside.coranto.test" for req in studio_network.requests)
        assert (await admin.get(path)).json()["current_spec"] is None
        async with app.state.sessions() as db:
            records = list(await db.scalars(select(LLMUsageLog)))
            assert len(records) == 2
            assert all(
                row.status == "error" and str(row.source_id) == data["id"] for row in records
            )


async def test_studio_quota_is_checked_and_logged_before_model_call(
    app, new_client, studio_network
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await model(admin)
        member_id = (await member.get("/api/v1/auth/me")).json()["id"]
        assert (
            await admin.patch(f"{USERS}/{member_id}", json={"daily_token_quota": 1})
        ).status_code == 200

        path, data = await draft(member)
        blocked = await member.post(path + "/generate")
        assert blocked.status_code == 429 and blocked.json()["error"]["code"] == "QUOTA_EXCEEDED"
        assert not studio_network.prompts
        assert (await member.get(path)).json()["current_spec"] is None
        async with app.state.sessions() as db:
            row = await db.scalar(select(LLMUsageLog))
            assert row.status == "quota_blocked"
            assert str(row.source_id) == data["id"] and str(row.user_id) == member_id


async def test_studio_manual_preview_round_limit_and_expiration(app, new_client, studio_network):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        path, data = await draft(member)
        unsafe = {**HTML_SPEC, "entry_url": "https://outside.coranto.test/news"}
        refusal = await member.post(path + "/preview", json={"spec": unsafe})
        assert refusal.status_code == 422 and refusal.json()["error"]["code"] == "SPEC_INVALID"
        preview = await member.post(path + "/preview", json={"spec": HTML_SPEC})
        assert preview.status_code == 200 and preview.json()["samples"]
        assert (await member.get(path)).json()["current_spec"] is None

        for _ in range(10):
            assert (
                await member.post(path + "/refine", json={"spec": HTML_SPEC})
            ).status_code == 200
        blocked = await member.post(path + "/refine", json={"spec": HTML_SPEC})
        assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "REFINEMENT_LIMIT"
        assert not studio_network.prompts
        # 限频包含不消耗 Token 的独立试跑。
        for _ in range(6):
            assert (await member.post(path + "/preview")).status_code == 200
        assert (await member.post(path + "/preview")).status_code == 429

        async with app.state.sessions() as db:
            session = await db.get(ScraperStudioSession, UUID(data["id"]))
            session.expires_at = datetime.now(UTC) - timedelta(seconds=1)
            await db.commit()
        assert (await member.get(path)).status_code == 404
        assert (
            await jobs.cleanup_expired_studio_sessions_cron({"sessions": app.state.sessions}) == 1
        )
        async with app.state.sessions() as db:
            assert await db.scalar(select(func.count()).select_from(ScraperStudioSession)) == 0
