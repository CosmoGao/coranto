import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from arq import Retry, func
from arq.worker import Worker
from sqlalchemy import func as sqlfunc
from sqlalchemy import select

from app.core import ssrf
from app.core.redis import make_redis
from app.models.providers import SearchProvider
from app.models.sources import Article, Source
from app.services.ingest.search import MockSearchAdapter, SearchResult
from app.workers import jobs
from tests.fixtures.source_network import ETAG, KEY, MODIFIED, ORIGIN, TOKEN, FixtureNetwork
from tests.integration.test_accounts import MEMBER, USERS, login, setup

SOURCES = "/api/v1/sources"
GROUPS = "/api/v1/subscription-groups"
PROVIDERS = "/api/v1/admin/search-providers"


@pytest.fixture
def network(monkeypatch):
    fixture = FixtureNetwork()

    async def read(_client, request, address):
        return await fixture.read(request, address)

    monkeypatch.setattr(ssrf, "_resolve", fixture.resolve)
    monkeypatch.setattr(ssrf.SafeHttpClient, "_read", read)
    return fixture


@pytest.fixture
def queue(app):
    app.state.redis.default_queue_name = f"queue:fixture:{uuid4()}"
    return app.state.redis.default_queue_name


async def run_queue(app, queue, limit=-1):
    worker = Worker(
        [func(jobs.fetch_source_job, timeout=12)],
        queue_name=queue,
        redis_pool=make_redis(app.state.settings),
        burst=True,
        max_burst_jobs=limit,
        handle_signals=False,
        poll_delay=0.01,
        ctx={"settings": app.state.settings, "sessions": app.state.sessions},
    )
    try:
        async with asyncio.timeout(15):
            await worker.run_check()
    finally:
        await worker.close()


async def try_job(app, source_id, attempt, job_id=None):
    await jobs.fetch_source_job(
        {
            "settings": app.state.settings,
            "sessions": app.state.sessions,
            "redis": app.state.redis,
            "job_id": job_id or f"test:{uuid4()}",
            "job_try": attempt,
        },
        source_id,
    )


async def make_due(app, source_id):
    async with app.state.sessions() as db:
        source = await db.get(Source, UUID(source_id))
        source.next_fetch_at = datetime.now(UTC) - timedelta(minutes=2)
        source.last_fetched_at = None
        await db.commit()


def rss(url="feed.xml", **extra):
    return {"source_type": "rss", "title": "轨道观测通讯", "feed_url": f"{ORIGIN}/{url}", **extra}


async def accounts(admin, member):
    assert (await setup(admin)).status_code == 201
    assert (await admin.post(USERS, json=MEMBER)).status_code == 201
    assert (await login(member, MEMBER["username"], MEMBER["password"])).status_code == 200


async def test_shared_source_fetch_conditional_and_dedup(app, new_client, network, queue):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        found = await admin.post(SOURCES + "/discover", json={"url": ORIGIN})
        assert found.status_code == 200, found.text
        assert found.json()["candidates"][0]["feed_url"] == ORIGIN + "/feed.xml"
        atom = (await admin.post(SOURCES + "/discover", json={"url": ORIGIN + "/atom.xml"})).json()
        assert atom["candidates"][0]["format"] == "atom"

        created, reused = await asyncio.gather(
            admin.post(SOURCES, json=rss()),
            member.post(SOURCES, json=rss("feed.xml?utm_source=test#fragment", title="值班通讯")),
        )
        assert created.status_code == reused.status_code == 201, (created.text, reused.text)
        source_id = created.json()["id"]
        assert source_id == reused.json()["id"]
        assert created.json()["subscription"]["id"] != reused.json()["subscription"]["id"]
        assert (
            await member.patch(f"{SOURCES}/{source_id}", json={"fetch_interval_minutes": 60})
        ).status_code == 403
        assert await app.state.redis.zcard(queue) == 1
        await run_queue(app, queue)

        listing = (await member.get(SOURCES)).json()["items"]
        assert listing[0]["article_count"] == listing[0]["unread_count"] == 1, listing
        preview = (await member.get(f"{SOURCES}/{source_id}/articles")).json()["items"]
        assert "观测记录" in preview[0]["preview"]
        async with app.state.sessions() as db:
            article = await db.scalar(select(Article))
            assert article.canonical_url == ORIGIN + "/article"
            assert article.visibility == "shared" and article.owner_user_id is None
            assert "观测记录" in article.content_markdown
            assert await db.scalar(select(sqlfunc.count()).select_from(Source)) == 1
        assert network.seen["/article"] == network.seen["/mirror"] == 1

        await make_due(app, source_id)
        await try_job(app, source_id, 1)
        feed_request = [request for request in network.requests if request.url.path == "/feed.xml"][
            -1
        ]
        assert feed_request.headers["if-none-match"] == ETAG
        assert feed_request.headers["if-modified-since"] == MODIFIED
        details = (await admin.get(f"{SOURCES}/{source_id}")).json()
        assert details["article_count"] == 1
        assert [run["status"] for run in details["job_runs"]] == ["skipped", "succeeded"]
        assert details["job_runs"][-1]["items_new"] == 1

        for client, response in ((admin, created), (member, reused)):
            sub_id = response.json()["subscription"]["id"]
            assert (await client.delete(f"/api/v1/subscriptions/{sub_id}")).status_code == 204
        await make_due(app, source_id)
        assert (
            await jobs.poll_due_sources_cron(
                {"sessions": app.state.sessions, "redis": app.state.redis}
            )
            == 0
        )


async def test_private_secrets_and_group_isolation(app, new_client, network, queue, caplog):
    private_header = "fixture-private-header"
    cookie = "fixture-private-cookie"
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        group = (await admin.post(GROUPS, json={"name": "内部观测"})).json()
        assert (await member.get(f"{GROUPS}/{group['id']}")).status_code == 404
        assert (
            await member.patch(f"{GROUPS}/{group['id']}", json={"name": "越权"})
        ).status_code == 404
        assert (await member.delete(f"{GROUPS}/{group['id']}")).status_code == 404

        url = ORIGIN + "/private.xml?to%6ben=local-feed-fixture%2Bvalue"
        discovery = await admin.post(SOURCES + "/discover", json={"url": url})
        assert discovery.status_code == 200, discovery.text
        assert discovery.json()["candidates"][0]["use_input_url"]
        assert TOKEN not in discovery.text
        created = await admin.post(
            SOURCES,
            json={
                "source_type": "rss",
                "visibility": "shared",
                "title": "内部信息",
                "feed_url": url,
                "group_id": group["id"],
                "credentials": {
                    "headers": {"X-Private-Access": private_header},
                    "cookies": {"session": cookie},
                },
            },
        )
        assert created.status_code == 201, created.text
        data = created.json()
        assert data["visibility"] == "private"
        assert data["credential_configured"] and data["credential_updated_at"]
        assert data["feed_url"] is None and "encrypted_credentials" not in data
        source_id = data["id"]
        await run_queue(app, queue)
        assert (await admin.get(f"{SOURCES}/{source_id}/articles")).json()["total"] == 1
        async with app.state.sessions() as db:
            row = await db.get(Source, UUID(source_id))
            stored = row.encrypted_credentials + row.canonical_locator
            assert row.owner_user_id == UUID((await admin.get("/api/v1/auth/me")).json()["id"])
            article = await db.scalar(select(Article))
            assert article.visibility == "private"
            stored += article.content_markdown + article.title
        parts = [
            created.text,
            stored,
            (await admin.get(f"{SOURCES}/{source_id}")).text,
            (await admin.get(f"{SOURCES}/{source_id}/articles")).text,
            (await admin.get(SOURCES + "/opml/export")).text,
            caplog.text,
        ]
        assert all(
            secret not in part for part in parts for secret in (TOKEN, private_header, cookie)
        )
        assert not (await member.get(SOURCES)).json()["items"]
        path = f"{SOURCES}/{source_id}"
        assert (await member.get(path)).status_code == 404
        assert (await member.get(path + "/articles")).status_code == 404
        assert (await member.patch(path, json={"title": "篡改"})).status_code == 404
        assert (await member.post(path + "/fetch")).status_code == 404
        sub_id = data["subscription"]["id"]
        assert (await member.delete(f"/api/v1/subscriptions/{sub_id}")).status_code == 404
        article_request = next(
            request for request in network.requests if request.url.path == "/article"
        )
        assert article_request.headers["X-Private-Access"] == private_header
        assert article_request.headers["Cookie"] == f"session={cookie}"

        retained = (await admin.patch(path, json={"title": "已改名"})).json()
        assert retained["credential_configured"]
        cleared = await admin.patch(
            path,
            json={
                "clear_credentials": True,
                "feed_url": ORIGIN + "/private.xml",
                "visibility": "shared",
            },
        )
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["visibility"] == "private"
        assert cleared.json()["credential_configured"] is False
        assert (await admin.delete(f"{GROUPS}/{group['id']}")).status_code == 204
        assert (await admin.get(path)).json()["subscription"]["group_id"] is None


async def test_shared_subscription_can_move_to_private_without_changing_shared_source(
    app, new_client, network, queue
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        common = (await admin.post(SOURCES, json=rss())).json()
        assert (await member.post(SOURCES, json=rss())).json()["id"] == common["id"]
        await run_queue(app, queue)
        path = f"{SOURCES}/{common['id']}"
        fork = await member.patch(
            path, json={"credentials": {"headers": {"Authorization": "opaque-fixture"}}}
        )
        assert fork.status_code == 200, fork.text
        private = fork.json()
        assert private["id"] != common["id"] and private["visibility"] == "private"
        assert (await member.get(path)).status_code == 404
        assert (await admin.get(path)).json()["visibility"] == "shared"
        assert (await admin.get(path + "/articles")).json()["total"] == 1
        assert (await admin.post(f"{SOURCES}/{private['id']}/fetch")).status_code == 404
        await run_queue(app, queue)
        assert (await member.get(f"{SOURCES}/{private['id']}/articles")).json()["total"] == 1


async def test_opml_import_export_roundtrip_and_coalesced_subscriptions(app, new_client, queue):
    with_groups = f'''<opml version="2.0"><head><title>观测</title></head><body>
      <outline text="天文"><outline text="观测台" type="rss" xmlUrl="{ORIGIN}/feed.xml"/></outline>
      <outline text="Atom" xmlUrl="{ORIGIN}/atom.xml"/>
      <outline text="无效协议" xmlUrl="file:///not-allowed"/>
      </body></opml>'''.encode()
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        path = SOURCES + "/opml/import"
        data = {"file": ("observations.opml", with_groups, "application/xml")}
        r = await admin.post(path, files=data)
        assert r.status_code == 200, r.text
        assert r.json() == {"subscribed": 2, "existing": 0, "skipped": 1}
        assert (await admin.post(path, files=data)).json() == {
            "subscribed": 0,
            "existing": 2,
            "skipped": 1,
        }
        exported = await admin.get(SOURCES + "/opml/export")
        assert exported.headers["content-disposition"].startswith("attachment;")
        assert 'version="2.0"' in exported.text
        assert "天文" in exported.text and "无效协议" not in exported.text
        imported = await member.post(path, files={"file": ("exported.opml", exported.content)})
        assert imported.json() == {"subscribed": 2, "existing": 0, "skipped": 0}
        assert await app.state.redis.zcard(queue) == 2


@pytest.mark.parametrize(
    "target",
    [
        "http://127.0.0.1/private",
        "http://10.0.0.5/feed",
        "http://169.254.169.254/latest",
        ORIGIN + "/redirect-private",
        ORIGIN + "/discovery-private",
    ],
)
async def test_discovery_ssrf(app, new_client, network, target):
    async with new_client() as admin:
        assert (await setup(admin)).status_code == 201
        response = await admin.post(SOURCES + "/discover", json={"url": target})
        assert response.status_code == 400, response.text
        assert response.json()["error"]["code"] == "SSRF_BLOCKED"


@pytest.mark.parametrize("case", ["local", "private", "metadata", "redirect"])
async def test_rss_article_ssrf(app, new_client, network, queue, case):
    async with new_client() as admin:
        assert (await setup(admin)).status_code == 201
        created = await admin.post(SOURCES, json=rss("blocked.xml?case=" + case))
        source_id = created.json()["id"]
        with pytest.raises(Retry):
            await try_job(app, source_id, 1)
        details = (await admin.get(f"{SOURCES}/{source_id}")).json()
        assert details["article_count"] == 0
        assert details["job_runs"][0]["error_code"] == "SSRF_BLOCKED"


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/rss",
        "http://172.16.0.10/rss",
        "http://169.254.169.254/rss",
    ],
)
async def test_worker_rejects_blocked_feed_before_dial(app, new_client, network, queue, url):
    async with new_client() as admin:
        assert (await setup(admin)).status_code == 201
        row = await admin.post(SOURCES, json={**rss(), "feed_url": url})
        assert row.status_code == 201, row.text
        with pytest.raises(Retry):
            await try_job(app, row.json()["id"], 1)
        details = (await admin.get(SOURCES + "/" + row.json()["id"])).json()
        assert details["job_runs"][0]["error_code"] == "SSRF_BLOCKED"
        assert not network.requests


async def test_search_mock_results_and_provider_admin(
    app, new_client, network, queue, caplog, monkeypatch
):
    adapter_for = jobs.adapter_for

    def fake_adapter(provider, settings):
        if provider.provider_type == "mock":
            return MockSearchAdapter(
                [
                    SearchResult("http://127.0.0.1/article", "环回地址"),
                    SearchResult("http://192.168.0.10/article", "私网地址"),
                    SearchResult("http://169.254.169.254/article", "元数据"),
                    SearchResult(ORIGIN + "/redirect-private", "重定向"),
                    SearchResult(ORIGIN + "/second?utm_campaign=fixture", "新的观测批次"),
                    SearchResult(ORIGIN + "/second", "重复"),
                ]
            ), None
        return adapter_for(provider, settings)

    monkeypatch.setattr(jobs, "adapter_for", fake_adapter)
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        provider = await admin.post(
            PROVIDERS,
            json={
                "name": "内部搜索",
                "base_url": "https://search.coranto.test",
                "provider_type": "searxng",
                "is_default": True,
                "api_key": KEY,
            },
        )
        assert provider.status_code == 201, provider.text
        data = provider.json()
        provider_id = data["id"]
        assert (
            data["credential_configured"]
            and data["credential_updated_at"]
            and KEY not in provider.text
        )
        async with app.state.sessions() as db:
            row = await db.get(SearchProvider, UUID(provider_id))
            assert KEY not in row.encrypted_api_key
        assert (await member.get(PROVIDERS)).status_code == 403
        assert "base_url" not in (await member.get(SOURCES + "/search-providers")).text
        probe = await admin.post(f"{PROVIDERS}/{provider_id}/test")
        assert probe.status_code == 200, probe.text
        assert probe.json()["ok"]
        assert KEY not in probe.text + caplog.text
        search = {
            "source_type": "search",
            "title": "天文新闻",
            "config_json": {
                "keywords": "观测",
                "site_domains": ["feed.coranto.test"],
                "search_provider_id": provider_id,
            },
        }
        source = await member.post(SOURCES, json=search)
        assert source.status_code == 201, source.text
        await run_queue(app, queue)
        path = f"{SOURCES}/{source.json()['id']}"
        assert (await member.get(path)).json()["article_count"] == 1
        assert KEY not in (await member.get(path + "/articles")).text
        assert (await admin.delete(f"{PROVIDERS}/{provider_id}")).status_code == 409
        cleared = await admin.patch(f"{PROVIDERS}/{provider_id}", json={"clear_credentials": True})
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["credential_configured"] is False

        async with app.state.sessions() as db:
            mock = SearchProvider(
                name="夹具", base_url=ORIGIN, provider_type="mock", is_enabled=True
            )
            db.add(mock)
            await db.commit()
        search["config_json"] = {"keywords": "fixture", "search_provider_id": str(mock.id)}
        source = await member.post(SOURCES, json=search)
        assert source.status_code == 201, source.text
        await run_queue(app, queue)
        details = (await member.get(f"{SOURCES}/{source.json()['id']}")).json()
        assert details["article_count"] == details["job_runs"][0]["items_new"] == 1
        assert details["job_runs"][0]["items_fetched"] == 6
        assert network.seen["/redirect-private"] == 1


async def test_keyed_provider_requires_key_and_disables_on_clear(app, new_client):
    async with new_client() as admin:
        assert (await setup(admin)).status_code == 201
        body = {"name": "Brave", "provider_type": "brave", "is_default": True}
        missing = await admin.post(PROVIDERS, json=body)
        assert missing.status_code == 422
        assert "api_key" in missing.json()["error"]["details"]["fields"]
        created = await admin.post(PROVIDERS, json={**body, "api_key": KEY})
        assert created.status_code == 201, created.text
        path = f"{PROVIDERS}/{created.json()['id']}"
        cleared = await admin.patch(path, json={"clear_credentials": True, "is_default": True})
        assert cleared.status_code == 200, cleared.text
        data = cleared.json()
        assert (
            not data["credential_configured"] and not data["is_enabled"] and not data["is_default"]
        )
        assert (await admin.get(SOURCES + "/search-providers")).json() == []
        assert (await admin.delete(path)).status_code == 204


async def test_retry_health_pause_and_recovery(app, new_client, queue, network):
    async with new_client() as admin:
        assert (await setup(admin)).status_code == 201
        row = await admin.post(SOURCES, json=rss("redirect-private"))
        source_id = row.json()["id"]
        path = f"{SOURCES}/{source_id}"
        job_id = f"fixture-{uuid4()}"
        for attempt, expected in enumerate(["degraded", "degraded", "failing", "failing"], start=1):
            if attempt <= 3:
                with pytest.raises(Retry) as retry:
                    await try_job(app, source_id, attempt, job_id)
                assert retry.value.defer_score == jobs.RETRY_DELAYS[attempt - 1] * 1000
            else:
                await try_job(app, source_id, attempt, job_id)
            assert (await admin.get(path)).json()["health_status"] == expected
        assert (await admin.patch(path, json={"paused": True})).json()["health_status"] == "paused"
        assert (await admin.post(path + "/fetch")).status_code == 409
        await make_due(app, source_id)
        assert (
            await jobs.poll_due_sources_cron(
                {"sessions": app.state.sessions, "redis": app.state.redis}
            )
            == 0
        )
        changed = await admin.patch(path, json={"paused": False, "feed_url": ORIGIN + "/atom.xml"})
        assert changed.status_code == 200, changed.text
        await try_job(app, source_id, 1)
        details = (await admin.get(path)).json()
        assert details["health_status"] == "healthy" and details["consecutive_failures"] == 0
        assert details["article_count"] == 1
        assert details["job_runs"][0]["status"] == "succeeded"
