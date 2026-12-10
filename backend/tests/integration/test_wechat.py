import asyncio
import json
from collections import Counter
from ipaddress import ip_address
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest
from arq import Retry, func
from arq.worker import Worker
from redis.exceptions import RedisError
from sqlalchemy import select

from app.core import ssrf
from app.core.crypto import CredentialCipher, CredentialDecryptionError, credential_aad
from app.core.redis import make_redis
from app.models.providers import LLMUsageLog, WechatBridgeProvider
from app.models.reader import ArticleEnrichment
from app.models.sources import Article, JobRun, Source
from app.workers import jobs
from tests.fixtures.source_network import PUBLIC_ADDRESS, rss_xml
from tests.integration.test_reader import configure
from tests.integration.test_reader import model_server as model_server
from tests.integration.test_sources import accounts, make_due, try_job
from tests.integration.test_sources import queue as queue
from tests.unit.test_wechat_adapters import ARTICLE_FIXTURE, BASE

ADMIN = "/api/v1/admin/wechat-bridges"
SOURCES = "/api/v1/sources"
IMPORT = "/api/v1/wechat/import"
ARTICLES = "/api/v1/articles"
HOST = "bridge.coranto.test"
BRIDGE = f"http://{HOST}:4000/service"
TOKEN = "fixture-bridge-key+sample"
SHORT = BASE + "/s/localFixture"
LONG = BASE + "/s?__biz=fixture&mid=10045&idx=1&sn=fixtureA"
ETAG = '"wechat-fixture"'


@pytest.fixture
def network(app, monkeypatch):
    app.state.settings.coranto_bridge_host_allowlist = f"{HOST},other.coranto.test,169.254.169.254"
    counts = Counter()
    requests = []
    original_read = ssrf.SafeHttpClient._read

    async def resolve(host, _port):
        if host in {HOST, "other.coranto.test"}:
            return (ip_address("10.0.0.8"),)
        if host in {"mp.weixin.qq.com", "public.coranto.test"}:
            return (PUBLIC_ADDRESS,)
        return (ip_address(host),)

    async def read(client, request, address):
        url = request.url
        if url.host == "127.0.0.1" and url.path.startswith("/v1/"):
            return await original_read(client, request, address)
        requests.append(request)
        counts[url.path] += 1
        if url.path == "/s/Restricted":
            return httpx.Response(200, text="<title>环境异常</title>", request=request)
        if url.path == "/s/Deleted":
            return httpx.Response(404, text="<title>内容已被发布者删除</title>", request=request)
        if url.path == "/s/FlakyFixture" and counts[url.path] == 1:
            return httpx.Response(503, request=request)
        if url.path == "/s/PrivateRedirect":
            return httpx.Response(
                302, headers={"Location": f"https://{HOST}/article"}, request=request
            )
        if url.path.startswith("/s/") or url.path == "/s":
            assert url.host == "mp.weixin.qq.com" and address == PUBLIC_ADDRESS
            assert (
                "authorization" not in request.headers and "x-bridge-token" not in request.headers
            )
            markup = ARTICLE_FIXTURE
            if url.path == "/s/SecondFixture":
                markup = markup.replace("气候与降水", "风速与能见度")
            return httpx.Response(200, text=markup, request=request)
        if url.path == "/service/feeds/external.atom":
            return httpx.Response(
                302, headers={"Location": "https://public.coranto.test/feed"}, request=request
            )
        if url.path == "/service/feeds/wrong-origin.atom":
            return httpx.Response(
                302, headers={"Location": "http://other.coranto.test:4000/feed"}, request=request
            )
        if url.path == "/service/feeds/metadata.atom":
            return httpx.Response(
                302, headers={"Location": "http://169.254.169.254/"}, request=request
            )
        if url.path == "/service/feeds/body-private.atom":
            # 完整正文也要求文章链接通过普通公网策略。
            item = "<p>" + "观测文章正文。" * 120 + "</p>"
            return httpx.Response(
                200,
                text=f"""
                <feed xmlns="http://www.w3.org/2005/Atom">
                  <id>urn:fixture</id><title>观测</title>
                  <entry><id>urn:item</id><title>观测</title>
                    <link href="https://{HOST}/article"/>
                    <content type="html"><![CDATA[{item}]]></content>
                  </entry>
                </feed>
            """,
                request=request,
            )
        if url.path == "/service/feeds/all.atom" or url.path == "/service/":
            return httpx.Response(200, text="Fixture", request=request)
        if url.path == "/service/feeds/MP_fixture.json":
            assert url.params.get("bridge_auth") == TOKEN
            if request.headers.get("if-none-match") == ETAG:
                return httpx.Response(304, request=request)
            return httpx.Response(
                200,
                headers={"ETag": ETAG},
                json={
                    "version": "https://jsonfeed.org/version/1.1",
                    "items": [
                        {"id": "1", "url": SHORT, "title": "观测 " + TOKEN, "summary": "样例"}
                    ],
                },
                request=request,
            )
        if url.path == "/service/feeds/MP_fixture.atom":
            return httpx.Response(
                200,
                text=f"""
                <feed xmlns="http://www.w3.org/2005/Atom">
                  <id>urn:fixture</id><title>观测</title>
                  <entry><id>urn:item</id><title>观测</title><link href="{SHORT}" /></entry>
                </feed>
            """,
                request=request,
            )
        if url.path in {"/service/wechat/mp/album", "/service/feeds/MP_fixture.rss", "/feed"}:
            return httpx.Response(200, text=rss_xml([("观测", SHORT)]), request=request)
        raise AssertionError("夹具未配置此网络请求")

    monkeypatch.setattr(ssrf, "_resolve", resolve)
    monkeypatch.setattr(ssrf.SafeHttpClient, "_read", read)
    return counts, requests


async def run_jobs(app, queue, *, limit=-1):
    redis = make_redis(app.state.settings)
    redis.default_queue_name = queue
    worker = Worker(
        [
            func(jobs.fetch_source_job, timeout=15),
            func(jobs.import_wechat_article_job, timeout=15, keep_result=0),
            func(jobs.enrich_article_job, timeout=15, keep_result=0),
            func(jobs.translate_article_job, timeout=15, keep_result=0),
        ],
        queue_name=queue,
        redis_pool=redis,
        burst=True,
        max_burst_jobs=limit,
        handle_signals=False,
        poll_delay=0.01,
        ctx={"settings": app.state.settings, "sessions": app.state.sessions},
    )
    try:
        async with asyncio.timeout(25):
            await worker.run_check()
    finally:
        await worker.close()


def source_payload(**config):
    return {"title": "观测通讯", "source_type": "wechat_bridge", "wechat_config": config}


async def new_bridge(admin, **values):
    response = await admin.post(
        ADMIN,
        json={
            "name": "本地桥接",
            "provider_type": "wewe_rss",
            "base_url": BRIDGE,
            **values,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_admin_managed_bridges_feed_formats_credentials_and_conflicts(
    app, new_client, network, queue
):
    counts, requests = network
    async with new_client() as admin, new_client() as member, new_client() as anonymous:
        await accounts(admin, member)
        assert (await anonymous.get(SOURCES + "/wechat-bridges")).status_code == 401
        assert (await member.get(ADMIN)).status_code == 403
        first = await new_bridge(
            admin,
            auth_mode="query_key",
            auth_token=TOKEN,
            is_default=True,
            config_json={"feed_format": "json", "query_param_name": "bridge_auth"},
        )
        other = await new_bridge(admin, name="路由桥接", provider_type="rsshub", is_default=True)
        first_url = f"{ADMIN}/{first['id']}"
        assert first["credential_configured"] and first["credential_updated_at"]
        assert (await admin.get(first_url)).json()["is_default"] is False
        assert (await admin.post(first_url + "/test")).json()["ok"]
        assert (await admin.post(f"{ADMIN}/{other['id']}/test")).json()["ok"]
        choices = (await member.get(SOURCES + "/wechat-bridges")).json()
        assert choices[0]["id"] == other["id"]
        assert all(set(item) == {"id", "name", "provider_type", "is_default"} for item in choices)
        for response in (
            await admin.get(ADMIN),
            await admin.get(first_url),
            await member.get(ADMIN),
        ):
            assert TOKEN not in response.text and "encrypted_auth_token" not in response.text
        async with app.state.sessions() as db:
            provider = await db.get(WechatBridgeProvider, UUID(first["id"]))
            encrypted = provider.encrypted_auth_token
            assert encrypted.startswith("v1:") and TOKEN not in encrypted
            cipher = CredentialCipher.from_settings(app.state.settings)

            def aad(identifier):
                return credential_aad(
                    "wechat_bridge_providers", UUID(identifier), "encrypted_auth_token"
                )

            assert cipher.decrypt(encrypted, aad=aad(first["id"])).decode() == TOKEN
            with pytest.raises(CredentialDecryptionError):
                cipher.decrypt(encrypted, aad=aad(other["id"]))

        json_source = await member.post(
            SOURCES,
            json=source_payload(
                mode="provider",
                bridge_provider_id=first["id"],
                feed_identifier="MP_fixture",
            ),
        )
        rsshub_source = await member.post(
            SOURCES,
            json=source_payload(
                mode="provider",
                bridge_provider_id=other["id"],
                route_path="/wechat/mp/album",
            ),
        )
        assert json_source.status_code == rsshub_source.status_code == 201, (
            json_source.text,
            rsshub_source.text,
        )
        source_id = json_source.json()["id"]
        assert json_source.json()["config_json"]["feed_format"] == "json"
        assert BRIDGE not in json_source.text and TOKEN not in json_source.text
        assert (await admin.delete(first_url)).status_code == 409
        unused = await new_bridge(admin, name="备用桥接")
        unused_url = f"{ADMIN}/{unused['id']}"
        assert (await admin.delete(unused_url)).status_code == 204
        assert (await admin.get(unused_url)).status_code == 404
        assert (
            await member.patch(f"{SOURCES}/{source_id}", json={"paused": True})
        ).status_code == 403
        await run_jobs(app, queue)
        rows = (await member.get(ARTICLES)).json()["items"]
        assert len(rows) == 2 and TOKEN not in json.dumps(rows)
        assert counts["/service/feeds/MP_fixture.json"] == counts["/service/wechat/mp/album"] == 1
        assert all(
            TOKEN not in str(req.url) for req in requests if req.url.host == "mp.weixin.qq.com"
        )
        health = (await member.get(f"{SOURCES}/{source_id}/health")).json()
        assert health["job_runs"][0]["parse_rate"] == 1.0
        assert health["job_runs"][0]["items_new"] == 1
        assert (await member.get("/api/v1/wall/source-health")).json()[0][
            "source_type"
        ] == "wechat_bridge"

        # 保留凭据的普通编辑、切换各 Feed 格式、显式清空和停用。
        updated = await admin.patch(first_url, json={"name": "已更新的桥接"})
        assert updated.json()["credential_configured"] and TOKEN not in updated.text
        await make_due(app, source_id)
        await try_job(app, source_id, 1)
        skipped = (await member.get(f"{SOURCES}/{source_id}/health")).json()["job_runs"][0]
        assert skipped["status"] == "skipped" and skipped["parse_rate"] is None
        for suffix in ("atom", "rss"):
            created = await member.post(
                SOURCES,
                json=source_payload(
                    mode="provider",
                    bridge_provider_id=first["id"],
                    feed_identifier="MP_fixture",
                    feed_format=suffix,
                ),
            )
            assert created.status_code == 201, created.text
        await run_jobs(app, queue)
        assert (
            counts["/service/feeds/MP_fixture.atom"] == counts["/service/feeds/MP_fixture.rss"] == 1
        )
        cleared = await admin.patch(
            first_url, json={"clear_credentials": True, "is_enabled": False}
        )
        assert cleared.status_code == 200 and not cleared.json()["credential_configured"]
        assert len((await member.get(SOURCES + "/wechat-bridges")).json()) == 1
        assert (await admin.delete(first_url)).status_code == 409


async def test_bridge_only_uses_private_access_for_managed_feed_and_same_origin(
    new_client, app, network, queue
):
    _, requests = network
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        provider = await new_bridge(
            admin, auth_mode="header_key", auth_header_name="X-Bridge-Token", auth_token=TOKEN
        )
        for denied in (
            f"https://{HOST}/feed",
            f"http://{HOST}:4000/feed",
            "https://169.254.169.254/feed",
        ):
            direct = await member.post(
                SOURCES, json={**source_payload(mode="direct_url"), "feed_url": denied}
            )
            assert direct.json()["error"]["code"] == "SSRF_BLOCKED"
        denied = await member.post(IMPORT, json={"url": f"https://{HOST}/s/fixture"})
        assert denied.json()["error"]["code"] == "SSRF_BLOCKED"
        signed_url = f"https://public.coranto.test/feed?code={TOKEN}"
        direct = await member.post(
            SOURCES, json={**source_payload(mode="direct_url"), "feed_url": signed_url}
        )
        assert direct.status_code == 201 and direct.json()["visibility"] == "private"
        assert direct.json()["feed_url"] is None and TOKEN not in direct.text
        await run_jobs(app, queue)
        assert (await member.get(f"{SOURCES}/{direct.json()['id']}/articles")).json()["total"] == 1
        mark = len(requests)
        for target in ("external", "wrong-origin", "metadata", "body-private"):
            created = await member.post(
                SOURCES,
                json=source_payload(
                    mode="provider",
                    bridge_provider_id=provider["id"],
                    feed_identifier=target,
                ),
            )
            assert created.status_code == 201, created.text
            source_id = created.json()["id"]
            with pytest.raises(Retry):
                await try_job(app, source_id, 1)
            detail = (await member.get(f"{SOURCES}/{source_id}")).json()
            assert detail["job_runs"][0]["error_code"] == "SSRF_BLOCKED"
            assert TOKEN not in json.dumps(detail)
        assert len(requests[mark:]) == 4
        assert all(
            req.url.host == HOST and req.headers["X-Bridge-Token"] == TOKEN
            for req in requests[mark:]
        )
        redirected = await member.post(IMPORT, json={"url": BASE + "/s/PrivateRedirect"})
        assert redirected.status_code == 202
        await run_jobs(app, queue)
        body = (await member.get(f"{IMPORT}s/{redirected.json()['job_id']}")).json()
        assert body["status"] == "failed" and body["error_code"] == "SSRF_BLOCKED"
        assert requests[-1].url.host == "mp.weixin.qq.com"


async def test_import_deduplicates_and_enriches_with_personal_quota(
    app, new_client, network, queue, model_server
):
    counts, _ = network
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await configure(admin, model_server)
        member_id = (await member.get("/api/v1/auth/me")).json()["id"]
        admin_id = (await admin.get("/api/v1/auth/me")).json()["id"]
        group = (await member.post("/api/v1/subscription-groups", json={"name": "已收藏"})).json()
        submits = await asyncio.gather(
            *(
                member.post(
                    IMPORT, json={"url": SHORT + "?sessionid=fixture", "group_id": group["id"]}
                )
                for _ in range(3)
            )
        )
        assert {item.status_code for item in submits} == {202}
        (job_id,) = {item.json()["job_id"] for item in submits}
        await run_jobs(app, queue)
        job = (await member.get(f"{IMPORT}s/{job_id}")).json()
        assert (
            job["status"] == "succeeded" and not job["duplicate"] and counts["/s/localFixture"] == 1
        )
        article_id = job["article_id"]
        assert (await member.get(f"{ARTICLES}/{article_id}")).status_code == 200
        assert (await admin.get(f"{ARTICLES}/{article_id}")).status_code == 404
        assert (await admin.get(f"{IMPORT}s/{job_id}")).status_code == 404
        assert (await admin.get(f"{IMPORT}s")).json() == []

        duplicate = await member.post(IMPORT, json={"url": SHORT + "?scene=20#end"})
        assert duplicate.status_code == 200 and duplicate.json() == {
            "status": "duplicate",
            "duplicate": True,
            "article_id": article_id,
        }
        aliases = await member.post(IMPORT, json={"url": LONG})
        assert aliases.status_code == 202
        await run_jobs(app, queue)
        alias_job = (await member.get(f"{IMPORT}s/{aliases.json()['job_id']}")).json()
        assert alias_job["status"] == "succeeded" and alias_job["duplicate"]
        assert alias_job["article_id"] == article_id
        assert (await member.post(IMPORT, json={"url": LONG})).status_code == 200
        assert counts["/s/localFixture"] == counts["/s"] == 1 and model_server.calls == {
            "enrich": 1
        }

        for path, code in (
            ("Restricted", "WECHAT_ACCESS_RESTRICTED"),
            ("Deleted", "ARTICLE_DELETED"),
        ):
            failed = await member.post(IMPORT, json={"url": BASE + "/s/" + path})
            await run_jobs(app, queue)
            status = (await member.get(f"{IMPORT}s/{failed.json()['job_id']}")).json()
            assert status["status"] == "failed" and status["error_code"] == code
        (container,) = (await member.get(SOURCES)).json()["items"]
        assert container["health_status"] == "paused" and container["next_fetch_at"] is None
        assert (
            container["subscription"]["group_id"] == group["id"] and container["article_count"] == 1
        )
        assert (
            await member.patch(f"{SOURCES}/{container['id']}", json={"paused": False})
        ).status_code == 409
        assert len((await member.get(f"{IMPORT}s")).json()) == 4

        updated = await admin.patch(
            f"/api/v1/admin/users/{member_id}", json={"daily_token_quota": 1}
        )
        assert updated.status_code == 200
        blocked_import = await member.post(IMPORT, json={"url": BASE + "/s/SecondFixture"})
        await run_jobs(app, queue)
        blocked_job = (await member.get(f"{IMPORT}s/{blocked_import.json()['job_id']}")).json()
        assert blocked_job["status"] == "succeeded" and model_server.calls == {"enrich": 1}
        other = await admin.post(IMPORT, json={"url": SHORT})
        assert other.status_code == 202
        await run_jobs(app, queue)
        own = (await admin.get(f"{IMPORT}s/{other.json()['job_id']}")).json()
        assert own["article_id"] != article_id and not own["duplicate"]
        assert (await member.get(f"{ARTICLES}/{own['article_id']}")).status_code == 404
        assert model_server.calls == {"enrich": 2}
        async with app.state.sessions() as db:
            article = await db.get(Article, UUID(article_id))
            assert article.canonical_url == SHORT and str(article.owner_user_id) == member_id
            assert article.raw_metadata == {
                "import_mode": "wechat_single",
                "account_name": "气象观测刊",
            }
            assert len(list(await db.scalars(select(Source)))) == 2
            outcomes = {
                (str(row.user_id), row.billed_scope, row.status)
                for row in await db.scalars(select(LLMUsageLog))
            }
            assert outcomes == {
                (member_id, "user", "ok"),
                (member_id, "user", "quota_blocked"),
                (admin_id, "user", "ok"),
            }
            enrichment = await db.scalar(
                select(ArticleEnrichment).where(
                    ArticleEnrichment.article_id == UUID(blocked_job["article_id"]),
                )
            )
            assert enrichment.status == "failed" and enrichment.error_code == "QUOTA_EXCEEDED"


async def test_single_import_without_auto_enrichment(app, new_client, network, queue):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await admin.patch("/api/v1/admin/system-settings", json={"auto_enrich_enabled": False})
        response = await member.post(IMPORT, json={"url": SHORT})
        await run_jobs(app, queue)
        job = (await member.get(f"{IMPORT}s/{response.json()['job_id']}")).json()
        assert job["status"] == "succeeded" and job["article_id"]
        detail = (await member.get(f"{ARTICLES}/{job['article_id']}")).json()
        assert detail["enrichment"] is None and detail["can_generate_enrichment"]
        source = f"{SOURCES}/{detail['source_id']}"
        assert (await member.patch(source, json={"auto_enrich_mode": "enabled"})).json()[
            "effective_auto_enrich"
        ]
        assert (await member.post(IMPORT, json={"url": SHORT})).json()["article_id"] == job[
            "article_id"
        ]


async def test_enqueue_failure_can_retry_without_creating_another_import(
    app, new_client, network, queue, monkeypatch
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        with monkeypatch.context() as patch:
            patch.setattr(app.state.redis, "enqueue_job", AsyncMock(side_effect=RedisError))
            failed = await member.post(IMPORT, json={"url": SHORT})
            assert failed.status_code == 503
        retried = await member.post(IMPORT, json={"url": SHORT})
        assert retried.status_code == 202
        await run_jobs(app, queue)
        async with app.state.sessions() as db:
            (row,) = await db.scalars(
                select(JobRun).where(JobRun.job_type == "import_wechat_article")
            )
            assert row.status == "succeeded" and str(row.id) == retried.json()["job_id"]


async def test_transient_import_failure_retries_the_same_job(app, new_client, network, queue):
    counts, _ = network
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        url = BASE + "/s/FlakyFixture"
        submitted = await member.post(IMPORT, json={"url": url})
        job_id = submitted.json()["job_id"]
        await run_jobs(app, queue, limit=1)
        assert (await member.get(f"{IMPORT}s/{job_id}")).json()["status"] == "queued"
        assert (await member.post(IMPORT, json={"url": url})).json()["job_id"] == job_id
        # 推进这条夹具任务的执行时间，无需实际等待退避。
        await app.state.redis.zadd(queue, {f"wechat:{job_id}": 1})
        await run_jobs(app, queue)
        assert (await member.get(f"{IMPORT}s/{job_id}")).json()["status"] == "succeeded"
        assert counts["/s/FlakyFixture"] == 2
