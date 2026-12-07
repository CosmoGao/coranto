import asyncio
from socket import AF_INET, SOCK_STREAM, socket
from uuid import UUID, uuid4

import pytest
from arq import func
from arq.worker import Worker
from sqlalchemy import select
from uvicorn import Config, Server

from app.core import ssrf
from app.core.redis import make_redis
from app.models.providers import LLMProvider
from app.models.reader import Tag
from app.models.sources import Article, Source, Subscription
from app.services.ai.enricher import EnrichedArticle
from app.services.ai.provider import LLMClient
from app.services.ai.quota import Quota
from app.services.ai.translator import markdown_blocks
from app.services.ingest.urls import digest
from app.workers import jobs
from app.workers.ai_jobs import embed_article_job, recover_ai_queue_cron
from tests.fixtures.llm_server import ENGLISH_BODY, ENGLISH_HTML, ENGLISH_NEXT, KEY, MockLLM
from tests.fixtures.source_network import FixtureNetwork
from tests.integration.test_accounts import USERS
from tests.integration.test_sources import accounts, rss

ARTICLES = "/api/v1/articles"
TAGS = "/api/v1/tags"
PROVIDERS = "/api/v1/admin/llm-providers"
USAGE = "/api/v1/admin/llm-usage"
SOURCES = "/api/v1/sources"


@pytest.fixture
async def model_server(app):
    mock = MockLLM()
    ready = asyncio.Event()

    class FixtureServer(Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            ready.set()

    server = FixtureServer(Config(mock.app, log_level="error", access_log=False))
    with socket(AF_INET, SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        mock.base_url = f"http://127.0.0.1:{listener.getsockname()[1]}/v1"
        app.state.settings.coranto_provider_host_allowlist = "127.0.0.1"
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(5):
                await ready.wait()
            yield mock
        finally:
            server.should_exit = True
            await task


@pytest.fixture
def rss_network(monkeypatch):
    fixture = FixtureNetwork()
    read = ssrf.SafeHttpClient._read

    async def route(client, request, address):
        if not request.url.host.endswith(".coranto.test"):
            return await read(client, request, address)
        if request.url.path in ("/article", "/mirror"):
            return fixture.response(request, ENGLISH_HTML)
        return await fixture.read(request, address)

    monkeypatch.setattr(ssrf, "_resolve", fixture.resolve)
    monkeypatch.setattr(ssrf.SafeHttpClient, "_read", route)


@pytest.fixture
def worker_queue(app):
    app.state.redis.default_queue_name = f"reader:fixture:{uuid4()}"
    return app.state.redis.default_queue_name


async def drain(app, name):
    redis = make_redis(app.state.settings)
    redis.default_queue_name = name
    worker = Worker(
        [
            func(jobs.fetch_source_job, timeout=15),
            func(jobs.enrich_article_job, timeout=15, keep_result=0),
            func(jobs.translate_article_job, timeout=15, keep_result=0),
            func(embed_article_job, timeout=15, keep_result=0),
        ],
        queue_name=name,
        redis_pool=redis,
        burst=True,
        handle_signals=False,
        poll_delay=0.01,
        ctx={"settings": app.state.settings, "sessions": app.state.sessions},
    )
    try:
        async with asyncio.timeout(25):
            await worker.run_check()
    finally:
        await worker.close()


async def configure(admin, model_server, **extra):
    response = await admin.post(
        PROVIDERS,
        json={
            "name": "验收模型",
            "base_url": model_server.base_url,
            "api_key": KEY,
            "light_model": "fixture-light",
            "reasoning_model": "fixture-reasoning",
            "is_default": True,
            **extra,
        },
    )
    assert response.status_code == 201, response.text
    assert KEY not in response.text
    return response.json()


async def create_article(app, user_id, language=None, *, shared=False):
    suffix = str(uuid4())
    url = f"https://example.test/{suffix}"
    async with app.state.sessions() as db:
        source = Source(
            source_type="rss",
            visibility="shared" if shared else "private",
            owner_user_id=None if shared else UUID(user_id),
            title="自设观测简报",
            canonical_locator=url,
            feed_url=url,
        )
        db.add(source)
        await db.flush()
        article = Article(
            source_id=source.id,
            visibility=source.visibility,
            owner_user_id=source.owner_user_id,
            title="Field notes " + suffix,
            original_url=url,
            canonical_url=url,
            canonical_url_hash=digest(url),
            content_hash=digest(suffix),
            language=language,
            content_markdown=f"{ENGLISH_BODY}\n\n```txt\nstation=1\n\nreading=10\n```\n\n{ENGLISH_NEXT}",
            content_text=f"{ENGLISH_BODY}\n\n{ENGLISH_NEXT}",
        )
        db.add_all([article, Subscription(user_id=UUID(user_id), source_id=source.id)])
        await db.commit()
        return str(article.id)


async def test_ingest_once_translate_on_demand_and_shared_cache(
    app,
    new_client,
    model_server,
    rss_network,
    worker_queue,
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await configure(admin, model_server)
        admin_source = await admin.post(SOURCES, json=rss())
        member_source = await member.post(SOURCES, json=rss())
        assert admin_source.status_code == member_source.status_code == 201
        assert admin_source.json()["id"] == member_source.json()["id"]
        assert not admin_source.json()["subscription"]["auto_translate_full"]
        await drain(app, worker_queue)
        assert model_server.calls == {"enrich": 1}

        listing = await admin.get(ARTICLES, params={"q": "观测台", "sort": "importance_desc"})
        assert listing.status_code == 200, listing.text
        (article,) = listing.json()["items"]
        assert article["title_translated"] == "观测台现场笔记"
        assert {tag["name"] for tag in article["tags"]} == {"天文", "现场记录"}
        url = f"{ARTICLES}/{article['id']}"
        assert (await member.get(url + "/translation")).json()["status"] == "not_requested"

        first, second = await asyncio.gather(
            admin.post(url + "/translate"), member.post(url + "/translate")
        )
        assert first.status_code == second.status_code == 202, (first.text, second.text)
        await drain(app, worker_queue)
        translation = (await member.get(url + "/translation")).json()
        assert translation["status"] == "completed", translation
        assert all(
            segment["original_md"] and segment["translated_md"]
            for segment in translation["segments_json"]
        )
        assert len(translation["segments_json"]) >= 2
        cached = await member.post(url + "/translate")
        assert cached.status_code == 200 and cached.json() == translation
        assert model_server.calls == {"enrich": 1, "translate": 1}
        summary = await admin.get(
            USAGE, params={"task_type": "translate_full", "model_tier": "light"}
        )
        assert summary.status_code == 200, summary.text
        assert summary.json()["summary"] == {
            "prompt_tokens": 17,
            "completion_tokens": 6,
            "total_tokens": 23,
            "calls": 1,
            "errors": 0,
            "quota_blocked": 0,
        }
        assert summary.json()["groups"][0]["billed_scope"] == "user"
        assert (await member.get(USAGE)).status_code == 403


async def test_whitelist_skips_over_quota_candidate_and_checks_shared_budget(
    app,
    new_client,
    model_server,
    rss_network,
    worker_queue,
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await configure(admin, model_server)
        uid = (await admin.get("/api/v1/auth/me")).json()["id"]
        assert (
            await admin.patch(f"{USERS}/{uid}", json={"daily_token_quota": 1})
        ).status_code == 200
        probe_id = (await admin.get(PROVIDERS)).json()[0]["id"]
        assert (await admin.post(f"{PROVIDERS}/{probe_id}/test")).status_code == 200
        for client in (admin, member):
            source = (await client.post(SOURCES, json=rss())).json()
            subscription = source["subscription"]["id"]
            assert (
                await client.patch(
                    f"/api/v1/subscriptions/{subscription}", json={"auto_translate_full": True}
                )
            ).status_code == 200
        await drain(app, worker_queue)
        assert model_server.calls == {"probe": 1, "enrich": 1, "translate": 1}
        items = (await admin.get(USAGE, params={"task_type": "translate_full"})).json()["items"]
        assert {item["status"] for item in items} == {"quota_blocked", "ok"}
        assert next(item for item in items if item["status"] == "quota_blocked")["user_id"] == uid
        current = (await admin.get(ARTICLES)).json()["items"][0]
        assert (await admin.get(f"{ARTICLES}/{current['id']}/translation")).json()[
            "status"
        ] == "completed"

        untranslated = await create_article(app, uid, "en")
        blocked = await admin.post(f"{ARTICLES}/{untranslated}/translate")
        assert blocked.status_code == 429 and blocked.json()["error"]["code"] == "QUOTA_EXCEEDED"
        already = await create_article(app, uid, "zh")
        skip = await admin.post(f"{ARTICLES}/{already}/translate")
        assert skip.status_code == 200 and skip.json()["status"] == "already_target_language"
        assert model_server.calls["translate"] == 1

        app.state.settings.coranto_shared_daily_token_quota = 0
        assert (await admin.post(SOURCES, json=rss("manual.xml"))).status_code == 201
        await drain(app, worker_queue)
        shared_usage = (await admin.get(USAGE, params={"billed_scope": "system_shared"})).json()
        assert shared_usage["summary"]["quota_blocked"] == 1
        assert model_server.calls["enrich"] == 1


async def test_tag_tree_and_states_are_personal(app, new_client):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        uid = (await admin.get("/api/v1/auth/me")).json()["id"]
        member_id = (await member.get("/api/v1/auth/me")).json()["id"]
        private = await create_article(app, uid)
        shared = await create_article(app, uid, shared=True)
        async with app.state.sessions() as db:
            article = await db.get(Article, UUID(shared))
            db.add(Subscription(user_id=UUID(member_id), source_id=article.source_id))
            await db.commit()

        root = (await admin.post(TAGS, json={"name": "大类"})).json()["id"]
        branch = (await admin.post(TAGS, json={"name": "分支", "parent_id": root})).json()["id"]
        leaf = (await admin.post(TAGS, json={"name": "叶子", "parent_id": branch})).json()["id"]
        other = (await admin.post(TAGS, json={"name": "目标"})).json()["id"]
        assert (await admin.post(TAGS, json={"name": "超深", "parent_id": leaf})).status_code == 422
        assert (await admin.patch(f"{TAGS}/{root}", json={"parent_id": leaf})).status_code == 422
        assert (await member.get(TAGS)).json() == []
        assert (await member.patch(f"{TAGS}/{root}", json={"name": "他人"})).status_code == 404
        assert (await member.get(f"{ARTICLES}/{private}")).status_code == 404
        assert (await member.get(f"{ARTICLES}/{private}/translation")).status_code == 404
        assert (
            await member.put(f"{ARTICLES}/{shared}/tags", json={"tag_ids": [branch]})
        ).status_code == 404
        assert (
            await member.post(
                f"{ARTICLES}/batch-state",
                json={
                    "article_ids": [shared, private],
                    "is_read": True,
                },
            )
        ).status_code == 404
        article_url = f"{ARTICLES}/{shared}"
        patched = await admin.patch(article_url + "/state", json={"is_read": True})
        assert patched.status_code == 200 and patched.json()["is_read"], patched.text
        assert (
            await admin.post(
                f"{ARTICLES}/batch-state",
                json={
                    "filters": {"is_read": True},
                    "is_starred": True,
                },
            )
        ).json() == {"updated": 1}
        assert (
            await admin.put(article_url + "/tags", json={"tag_ids": [branch, other]})
        ).status_code == 200
        assert (await admin.get(ARTICLES, params={"tag_ids": branch, "is_starred": "true"})).json()[
            "total"
        ] == 1
        assert (await member.get(ARTICLES, params={"tag_ids": branch})).json()["total"] == 0
        member_view = (await member.get(article_url)).json()
        assert (
            member_view["tags"] == []
            and not member_view["state"]["is_read"]
            and not member_view["state"]["is_starred"]
        )
        assert (
            await admin.post(TAGS + "/merge", json={"source_id": branch, "target_id": other})
        ).status_code == 200
        assert (await admin.get(f"{TAGS}/{leaf}")).json()["parent_id"] == root
        assert len((await admin.get(article_url)).json()["tags"]) == 1
        assert (await admin.delete(f"{TAGS}/{other}")).status_code == 204
        assert (await admin.get(article_url)).json()["tags"] == []


async def test_provider_fallback_repair_audits_and_never_echoes_credentials(
    app,
    new_client,
    model_server,
    caplog,
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        saved = await configure(admin, model_server, reasoning_model="fallback")
        provider_url = f"{PROVIDERS}/{saved['id']}"
        assert saved["credential_configured"] and "api_key" not in saved
        assert (await member.get(provider_url)).status_code == 403
        async with app.state.sessions() as db:
            provider = await db.scalar(select(LLMProvider))
            assert provider.encrypted_api_key and KEY not in provider.encrypted_api_key
        uid = UUID((await admin.get("/api/v1/auth/me")).json()["id"])
        client = LLMClient(
            provider, app.state.settings, Quota(app.state.sessions, app.state.settings)
        )
        result = await client.structured(
            client.charge("enrich", uid, tier="reasoning"),
            [{"role": "user", "content": '{"content":"Fixture astronomy article."}'}],
            EnrichedArticle,
            max_tokens=1300,
        )
        assert result.importance_score == 4
        assert model_server.models["fallback"] == 3
        assert model_server.formats == {"json_schema": 1, "json_object": 2}
        assert model_server.authorized == 3

        assert (await admin.patch(provider_url, json={"light_model": "reject"})).status_code == 200
        failed = await admin.post(provider_url + "/test")
        assert failed.status_code == 502 and KEY not in failed.text
        page = await admin.get(
            USAGE, params={"user_id": str(uid), "task_type": "enrich", "model_tier": "reasoning"}
        )
        assert page.status_code == 200 and KEY not in page.text
        assert page.json()["total"] == 3
        assert page.json()["summary"]["errors"] == 2
        assert page.json()["summary"]["total_tokens"] == 46
        assert KEY not in caplog.text
        cleared = await admin.patch(provider_url, json={"clear_credentials": True})
        assert not cleared.json()["credential_configured"]
        assert (await admin.delete(provider_url)).status_code == 204


async def test_pending_rows_recover_after_provider_is_configured(
    app,
    new_client,
    model_server,
    rss_network,
    worker_queue,
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await admin.post(SOURCES, json=rss())
        await drain(app, worker_queue)
        assert not model_server.calls
        await configure(admin, model_server)
        await recover_ai_queue_cron({"sessions": app.state.sessions, "redis": app.state.redis})
        await drain(app, worker_queue)
        assert model_server.calls == {"enrich": 1}


def test_markdown_blocks_keep_code_and_tables_and_preserve_overlong_prose():
    text = "开" * 700 + "\n\n```txt\na\n\nb\n```\n\n| Q |\n| --- |\n| $$x$$ |\n\n$$\nx=1\n\ny=2\n$$"
    blocks = markdown_blocks(text, 220)
    assert "".join(block.text for block in blocks if block.translate) == "开" * 700
    assert blocks[-3].text == "```txt\na\n\nb\n```" and not blocks[-3].translate
    assert blocks[-2].text == "| Q |\n| --- |\n| $$x$$ |" and not blocks[-2].translate
    assert blocks[-1].text == "$$\nx=1\n\ny=2\n$$" and not blocks[-1].translate


async def test_auto_tag_cap_and_match_only_can_adopt_suggestions(
    app,
    new_client,
    model_server,
    rss_network,
    worker_queue,
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await configure(admin, model_server, light_model="echo")
        uid = UUID((await admin.get("/api/v1/auth/me")).json()["id"])
        async with app.state.sessions() as db:
            db.add_all(
                Tag(user_id=uid, name=f"旧标签{index}", slug=f"旧标签{index}", auto_created=True)
                for index in range(49)
            )
            await db.commit()
        assert (
            await member.patch(
                "/api/v1/auth/me/preferences",
                json={"tag_auto_create_mode": "match_only"},
            )
        ).status_code == 200
        tag = (await member.post(TAGS, json={"name": "天文"})).json()
        for actor in (admin, member):
            assert (await actor.post(SOURCES, json=rss())).status_code == 201
        await drain(app, worker_queue)

        admin_tags = (await admin.get(TAGS)).json()
        assert len(admin_tags) == 50
        assert "现场记录" not in {item["name"] for item in admin_tags}
        listing = await member.get(ARTICLES)
        assert KEY not in listing.text
        article = listing.json()["items"][0]
        assert article["tags"] == [{"id": tag["id"], "name": "天文", "origin": "ai"}]
        url = f"{ARTICLES}/{article['id']}"
        assert "现场记录" in (await member.get(url)).json()["enrichment"]["suggested_tags"]
        result = await member.put(
            url + "/tags",
            json={
                "tag_ids": [tag["id"]],
                "adopt_suggestions": ["现场记录"],
            },
        )
        assert result.status_code == 200
        assert {item["name"] for item in result.json()} == {"天文", "现场记录"}
        assert all(item["origin"] == "manual" for item in result.json())
        assert len((await admin.get(TAGS)).json()) == 50
