import asyncio
import json
from datetime import UTC, datetime
from socket import AF_INET, SOCK_STREAM, socket
from uuid import UUID, uuid4

import pytest
from arq.jobs import Job
from httpx import AsyncClient
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import select, update
from uvicorn import Config, Server

from app.models.accounts import User
from app.models.clusters import EventCluster, EventClusterArticle
from app.models.providers import LLMUsageLog
from app.models.reader import ArticleTranslation
from app.models.sources import Article, Source
from app.services.report_service import report_job_id
from app.workers.jobs import generate_report_job
from tests.integration.conftest import ORIGIN
from tests.integration.conftest import app as app
from tests.integration.conftest import new_client as new_client
from tests.integration.test_accounts import USERS
from tests.integration.test_api_keys import KEYS, auth_header, error, make_key, verify_secret
from tests.integration.test_reader import configure, configure_embedding
from tests.integration.test_reader import model_server as model_server
from tests.integration.test_reports import TEMPLATES, seed
from tests.integration.test_reports import model as model
from tests.integration.test_sources import accounts

PATH = "/api/v1/mcp"
VERSION = "2025-11-25"
SCOPES = ("mcp", "read:articles", "read:sources", "read:reports", "write:reports")
TOOLS = {
    "search_articles",
    "list_articles",
    "get_article",
    "list_sources",
    "list_tags",
    "list_clusters",
    "get_cluster",
    "list_reports",
    "get_report",
    "list_report_templates",
    "generate_report",
}


def envelope(method, params=None, *, id_=1):
    return {"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}


def tool(name, **args):
    return envelope("tools/call", {"name": name, "arguments": args})


def resource(uri):
    return envelope("resources/read", {"uri": uri})


async def post(client, key, payload, *, accept="application/json", headers=None):
    return await client.post(
        PATH,
        json=payload,
        headers={
            **auth_header(key),
            "Accept": accept,
            "MCP-Protocol-Version": VERSION,
            **(headers or {}),
        },
    )


async def rpc(client, key, payload):
    response = await post(client, key, payload)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    decoded = response.json()
    assert decoded["id"] == payload["id"] and decoded["jsonrpc"] == "2.0"
    return decoded


async def call(client, key, name, **args):
    return (await rpc(client, key, tool(name, **args)))["result"]


async def result(client, key, name, **args):
    output = await call(client, key, name, **args)
    assert not output.get("isError"), output
    assert json.loads(output["content"][0]["text"]) == output["structuredContent"]
    return output["structuredContent"]


async def resource_content(client, key, uri, mime):
    contents = (await rpc(client, key, resource(uri)))["result"]["contents"]
    assert len(contents) == 1
    assert contents[0]["uri"] == uri and contents[0]["mimeType"] == mime
    return contents[0]["text"]


@pytest.fixture
async def live_mcp(app):
    ready = asyncio.Event()

    class TestServer(Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            ready.set()

    server = TestServer(Config(app, lifespan="off", log_level="error", access_log=False))
    with socket(AF_INET, SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(5):
                await ready.wait()
            yield url
        finally:
            server.should_exit = True
            await task


async def test_official_client_and_standalone_sse(new_client, live_mcp):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        key_id, key = await make_key(member, *SCOPES)

        async with AsyncClient(base_url=live_mcp, headers=auth_header(key), timeout=5) as http:
            async with streamable_http_client(live_mcp + PATH, http_client=http) as transport:
                read, write, session_id = transport
                async with ClientSession(read, write) as session:
                    handshake = await session.initialize()
                    assert handshake.protocolVersion == VERSION
                    assert handshake.serverInfo.name == "Coranto"
                    assert handshake.capabilities.tools and handshake.capabilities.resources
                    assert session_id() is None
                    assert {item.name for item in (await session.list_tools()).tools} == TOOLS
                    assert not (await session.call_tool("list_articles", {})).isError

            async with http.stream(
                "GET",
                PATH,
                headers={"Accept": "text/event-stream", "MCP-Protocol-Version": VERSION},
            ) as response:
                assert response.status_code == 200
                assert response.headers["content-type"].startswith("text/event-stream")
                assert response.headers["x-accel-buffering"] == "no"
                assert response.headers["mcp-protocol-version"] == VERSION
                assert response.headers["cache-control"] == "no-store"

            deletion = await http.delete(PATH, headers={"MCP-Protocol-Version": VERSION})
            assert deletion.status_code == 204 and not deletion.content
            assert deletion.headers["mcp-protocol-version"] == VERSION
            assert (await member.delete(f"{KEYS}/{key_id}")).status_code == 204
            for method in ("GET", "POST", "DELETE"):
                error(await http.request(method, PATH), 401, "UNAUTHORIZED")


async def test_transport_negotiation_and_bad_requests(new_client):
    async with new_client() as admin, new_client() as member, new_client() as client:
        await accounts(admin, member)
        _, key = await make_key(member, "mcp")
        init = envelope(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "fixture", "version": "1"},
            },
        )
        json_response = await post(
            client, key, init, accept="application/json, text/event-stream;q=0"
        )
        assert json_response.headers["content-type"].startswith("application/json")
        assert json_response.json()["result"]["protocolVersion"] == "2025-06-18"
        assert json_response.headers["mcp-protocol-version"] == "2025-06-18"
        assert json_response.headers["x-accel-buffering"] == "no"
        sse = await post(client, key, init, accept="text/event-stream")
        assert sse.headers["content-type"].startswith("text/event-stream")
        assert sse.headers["mcp-protocol-version"] == "2025-06-18"
        data = next(
            line.removeprefix("data: ")
            for line in sse.text.splitlines()
            if line.startswith("data: ")
        )
        assert json.loads(data) == json_response.json()
        notice = await post(client, key, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        assert notice.status_code == 202 and notice.content == b""
        assert (await rpc(client, key, envelope("ping")))["result"] == {}

        error(
            await post(client, key, init, headers={"MCP-Protocol-Version": "2000-01-01"}),
            400,
            "UNSUPPORTED_PROTOCOL_VERSION",
        )
        error(await post(client, key, init, accept="text/plain"), 406, "NOT_ACCEPTABLE")
        error(
            await client.post(PATH, headers=auth_header(key), content="not JSON"),
            415,
            "UNSUPPORTED_MEDIA_TYPE",
        )
        bad = await client.post(
            PATH, content="{", headers={"Content-Type": "application/json", **auth_header(key)}
        )
        assert bad.status_code == 400 and bad.json()["error"]["code"] == types.PARSE_ERROR
        batch = await post(client, key, [init])
        assert batch.status_code == 400 and batch.json()["error"]["code"] == types.INVALID_REQUEST
        unknown = await rpc(client, key, envelope("not-a-method"))
        assert unknown["error"]["code"] == types.METHOD_NOT_FOUND
        verification = await rpc(client, key, envelope("tools/call", {"name": "no-tool"}))
        assert verification["error"]["code"] == types.INVALID_PARAMS

        headers = {"Content-Type": "application/json", **auth_header(key)}
        large = await client.post(PATH, content=b" " * (1024 * 1024 + 1), headers=headers)
        error(large, 413, "REQUEST_TOO_LARGE")


async def test_cookie_origin_and_scopes_all_methods(new_client):
    async with new_client() as admin, new_client() as member, new_client() as clean:
        await accounts(admin, member)
        _, unrelated = await make_key(member, "read:articles")
        _, key = await make_key(member, "mcp", "read:articles")
        request = envelope("tools/list")
        for method in ("GET", "POST", "DELETE"):
            for client in (clean, member):
                denied = await client.request(method, PATH, json=request)
                error(denied, 401, "UNAUTHORIZED")
                assert denied.headers["www-authenticate"] == "Bearer"
                error(
                    await client.request(
                        method, PATH, json=request, headers=auth_header(unrelated)
                    ),
                    403,
                    "INSUFFICIENT_SCOPE",
                )
            for origin in ("https://unrelated.example.test", "null", ""):
                denied = await member.request(
                    method, PATH, json=request, headers={**auth_header(key), "Origin": origin}
                )
                error(denied, 403, "ORIGIN_REJECTED")
        repeated = await member.post(
            PATH,
            json=request,
            headers=[*auth_header(key).items(), ("Origin", ORIGIN), ("Origin", ORIGIN)],
        )
        error(repeated, 403, "ORIGIN_REJECTED")
        denied = await member.post(PATH, json=request, headers=auth_header("invalid"))
        error(denied, 401, "UNAUTHORIZED")
        for payload in (
            tool("list_sources"),
            tool("list_reports"),
            tool("generate_report"),
            resource("coranto://sources"),
            resource(f"coranto://reports/{uuid4()}"),
        ):
            error(await post(member, key, payload), 403, "INSUFFICIENT_SCOPE")
        invalid = await call(member, key, "get_article", article_id=key)
        assert (
            invalid["isError"]
            and invalid["structuredContent"]["error"]["code"] == "VALIDATION_ERROR"
        )
        verify_secret(key not in json.dumps(invalid), "MCP 校验响应中出现凭据原文")
        assert not (await call(member, key, "list_tags")).get("isError")

        member_id = (await member.get("/api/v1/auth/me")).json()["id"]
        assert (
            await admin.patch(f"{USERS}/{member_id}", json={"is_active": False})
        ).status_code == 200
        error(await post(clean, key, request), 401, "UNAUTHORIZED")


async def _seed_cluster_and_translation(app, workspace):
    primary = UUID(workspace["ids"][0])
    private = UUID(workspace["private"])
    now = datetime.now(UTC)
    async with app.state.sessions() as db:
        await db.execute(
            update(Article)
            .where(Article.id.in_([primary, private]))
            .values(fetched_at=now, published_at=now, content_markdown="正文段落。" * 400)
        )
        cluster = EventCluster(
            user_id=workspace["user_id"],
            centroid=[1.0] + [0.0] * 1535,
            title="合成事件",
            lead_article_id=private,
            first_seen_at=now,
            last_seen_at=now,
            source_count=2,
            article_count=2,
        )
        db.add(cluster)
        await db.flush()
        db.add_all(
            EventClusterArticle(
                cluster_id=cluster.id,
                user_id=cluster.user_id,
                article_id=id_,
                similarity=1.0,
                is_primary=id_ == private,
            )
            for id_ in (primary, private)
        )
        db.add(
            ArticleTranslation(
                article_id=primary,
                target_lang="zh-CN",
                status="completed",
                trigger_mode="on_demand",
                translated_markdown="验收译文。" * 400,
            )
        )
        await db.commit()
        return str(cluster.id)


async def test_tools_resources_and_private_isolation(app, new_client, model):
    async with new_client() as admin, new_client() as member, new_client() as client:
        await accounts(admin, member)
        workspace = await seed(app)
        cluster_id = await _seed_cluster_and_translation(app, workspace)
        a, b = [
            item[1] for item in (await make_key(admin, *SCOPES), await make_key(member, *SCOPES))
        ]
        article_id = workspace["ids"][0]
        private_id = workspace["private"]
        await configure(admin, model)
        template = await admin.post(
            TEMPLATES,
            json={
                "name": "私有模板",
                "system_prompt": "撰写简报。",
                "user_prompt_template": "总结 {{article_count}} 篇。",
            },
        )
        assert template.status_code == 201
        template_id = template.json()["id"]

        generated = await result(
            client, a, "generate_report", article_ids=[article_id], template_id=template_id
        )
        report_id = generated["id"]
        assert generated["status"] == "completed" and generated["trigger_mode"] == "mcp"
        assert generated["citations"]["1"]["original_url"] == workspace["urls"][0]
        assert (
            "[1]" in generated["content_markdown"] and "[9999]" not in generated["content_markdown"]
        )

        async with app.state.sessions() as db:
            private_feed = (await db.get(Article, UUID(private_id))).source_id
            await db.execute(
                update(Source)
                .where(Source.id == private_feed)
                .values(
                    encrypted_credentials="fixture-ciphertext",
                )
            )
            await db.commit()
        own_sources, member_sources = await asyncio.gather(
            result(client, a, "list_sources", q="私人", source_type="rss"),
            result(client, b, "list_sources"),
        )
        assert own_sources["total"] == 1 and own_sources["items"][0]["id"] == str(private_feed)
        assert "credential" not in json.dumps(own_sources) and "feed_url" not in json.dumps(
            own_sources
        )
        assert member_sources["total"] == 1
        assert (await result(client, a, "list_tags"))["items"][0]["article_count"] > 0
        assert (await result(client, b, "list_tags"))["items"][0]["id"] == workspace["foreign_tag"]
        assert (await result(client, b, "list_clusters"))["items"] == []
        assert (await result(client, a, "list_clusters", window="24h"))["items"][0][
            "id"
        ] == cluster_id
        detail = await result(client, a, "get_cluster", cluster_id=cluster_id)
        assert {item["id"] for item in detail["articles"]} == {article_id, private_id}

        assert (await result(client, b, "list_articles", source_id=str(private_feed)))["total"] == 0
        listed = await result(
            client, a, "list_articles", source_id=[workspace["sources"][0]], page_size=1
        )
        assert listed["total"] == 2 and listed["items"][0]["cluster"]["id"] == cluster_id
        assert (await result(client, b, "search_articles", q="私密文章", mode="keyword"))[
            "items"
        ] == []
        found = await result(client, a, "search_articles", q="私密文章", limit=1)
        assert (
            found["mode_used"] == "keyword"
            and found["fallback_reason"] == "EMBEDDING_NOT_CONFIGURED"
        )
        assert found["items"][0]["id"] == private_id
        metadata = await result(
            client, b, "get_article", article_id=article_id, include_content=False
        )
        assert (
            metadata["key_points"]
            and "content_markdown" not in metadata
            and "translation" not in metadata
        )
        bounded = await result(
            client,
            a,
            "get_article",
            article_id=article_id,
            max_content_chars=1000,
            include_translation=True,
        )
        assert bounded["content_truncated"] and len(bounded["content_markdown"]) == 1000
        assert bounded["translation"]["content_truncated"]
        assert len(bounded["translation"]["translated_markdown"]) == 1000

        assert (await result(client, a, "list_reports"))["items"][0]["id"] == report_id
        assert (await result(client, b, "list_reports"))["items"] == []
        assert (await result(client, a, "get_report", report_id=report_id)) == generated
        assert template_id in {
            item["id"] for item in (await result(client, a, "list_report_templates"))["items"]
        }
        assert template_id not in {
            item["id"] for item in (await result(client, b, "list_report_templates"))["items"]
        }

        static = (await rpc(client, a, envelope("resources/list")))["result"]["resources"]
        templates = (await rpc(client, a, envelope("resources/templates/list")))["result"][
            "resourceTemplates"
        ]
        assert {entry["uri"] for entry in static} == {
            "coranto://tags",
            "coranto://sources",
            "coranto://clusters/recent",
            "coranto://reports/recent",
        }
        assert {entry["uriTemplate"] for entry in templates} == {
            "coranto://articles/{article_id}",
            "coranto://reports/{report_id}",
        }
        for uri in {entry["uri"] for entry in static}:
            payload = json.loads(await resource_content(client, a, uri, "application/json"))
            assert payload
        assert article_id not in await resource_content(
            client, b, "coranto://reports/recent", "application/json"
        )
        text = await resource_content(
            client, b, f"coranto://articles/{article_id}", "text/markdown"
        )
        assert "样本观测记录" in text and "正文段落" in text
        markdown = (await result(client, a, "get_report", report_id=report_id, format="markdown"))[
            "markdown"
        ]
        assert "[1]" in markdown and workspace["urls"][0] in markdown
        assert markdown == await resource_content(
            client, a, f"coranto://reports/{report_id}", "text/markdown"
        )

        for name, argument, id_ in (
            ("get_article", "article_id", private_id),
            ("get_cluster", "cluster_id", cluster_id),
            ("get_report", "report_id", report_id),
        ):
            denied = await call(client, b, name, **{argument: id_})
            missing = await call(client, b, name, **{argument: str(uuid4())})
            assert denied == missing and denied["isError"]
            assert denied["structuredContent"]["error"]["code"] == "NOT_FOUND"
        denied = await call(
            client, b, "generate_report", article_ids=[private_id], extra_instructions="整理"
        )
        assert denied["structuredContent"]["error"]["code"] == "NOT_FOUND"
        denied = await call(
            client, b, "generate_report", article_ids=[article_id], template_id=template_id
        )
        assert denied["structuredContent"]["error"]["code"] == "NOT_FOUND"
        shared = await admin.patch(f"{TEMPLATES}/{template_id}", json={"visibility": "shared"})
        assert shared.status_code == 200
        templates_for_member = (await result(client, b, "list_report_templates"))["items"]
        shared_view = next(item for item in templates_for_member if item["id"] == template_id)
        assert shared_view["visibility"] == "shared" and not shared_view["can_edit"]
        member_report = await result(
            client, b, "generate_report", article_ids=[article_id], template_id=template_id
        )
        assert (
            member_report["status"] == "completed" and member_report["template_id"] == template_id
        )
        for uri in ("coranto://articles/" + private_id, "coranto://reports/" + report_id):
            denied = (await rpc(client, b, resource(uri)))["error"]
            unknown = (await rpc(client, b, resource(f"coranto://missing/{uuid4()}")))["error"]
            assert denied == unknown and denied["data"]["code"] == "NOT_FOUND"


async def test_mcp_async_worker_and_report_quota(app, new_client, model):
    async with new_client() as admin, new_client() as member, new_client() as client:
        await accounts(admin, member)
        workspace = await seed(app)
        await configure(admin, model)
        _, key = await make_key(admin, *SCOPES)
        _, write_only = await make_key(admin, "mcp", "write:reports")
        kwargs = {
            "extra_instructions": "按编号整理观测。",
            "filters": {"q": "Station dispatch"},
            "max_articles": 1,
        }
        app.state.redis.default_queue_name = f"mcp:fixture:{uuid4()}"
        queued = await result(client, write_only, "generate_report", **kwargs, wait=False)
        report_id = queued["report_id"]
        assert queued["status"] == "pending" and not model.reasoning_calls
        job = Job(
            report_job_id(UUID(report_id)),
            app.state.redis,
            _queue_name=app.state.redis.default_queue_name,
        )
        assert (await job.info()).args == (report_id,)

        await generate_report_job(
            {key: getattr(app.state, key) for key in ("sessions", "settings", "redis")}, report_id
        )
        archived = await result(client, key, "get_report", report_id=report_id)
        assert archived["trigger_mode"] == "mcp" and archived["status"] == "completed"
        assert len(archived["citations"]) == 1 and "[1]" in archived["content_markdown"]
        async with app.state.sessions() as db:
            audit = await db.scalar(
                select(LLMUsageLog).where(LLMUsageLog.report_id == UUID(report_id))
            )
            assert audit.user_id == workspace["user_id"] and audit.total_tokens > 0
            await db.execute(
                update(User).where(User.id == workspace["user_id"]).values(daily_token_quota=1)
            )
            await db.commit()
        for wait in (True, False):
            denied = await call(client, write_only, "generate_report", **kwargs, wait=wait)
            assert (
                denied["isError"]
                and denied["structuredContent"]["error"]["code"] == "QUOTA_EXCEEDED"
            )
        assert len(model.reasoning_calls) == 1
        assert (await result(client, key, "list_reports"))["total"] == 1


async def test_semantic_search_accounts_for_user_quota_without_private_hits(
    app, new_client, model_server
):
    async with new_client() as admin, new_client() as member, new_client() as client:
        await accounts(admin, member)
        workspace = await seed(app)
        await configure_embedding(admin, model_server, embedding_model="embedding")
        _, key = await make_key(member, "mcp", "read:articles")
        member_id = UUID((await member.get("/api/v1/auth/me")).json()["id"])
        article_id = workspace["ids"][0]
        async with app.state.sessions() as db:
            await db.execute(
                update(Article)
                .where(
                    Article.id.in_(
                        [
                            UUID(article_id),
                            UUID(workspace["private"]),
                        ]
                    )
                )
                .values(
                    embedding=[1.0] + [0.0] * 1535,
                    embedding_model="embedding",
                    embedding_status="completed",
                )
            )
            await db.commit()

        data = await result(client, key, "search_articles", mode="semantic", q="样本")
        assert [item["id"] for item in data["items"]] == [article_id]
        async with app.state.sessions() as db:
            usage = await db.scalar(select(LLMUsageLog).where(LLMUsageLog.user_id == member_id))
            assert usage.model_tier == "embedding" and usage.total_tokens == 11
            await db.execute(update(User).where(User.id == member_id).values(daily_token_quota=1))
            await db.commit()
        denied = await call(client, key, "search_articles", mode="semantic", q="样本")
        assert (
            denied["isError"] and denied["structuredContent"]["error"]["code"] == "QUOTA_EXCEEDED"
        )
        fallback = await result(client, key, "search_articles", mode="hybrid", q="私密文章")
        assert (
            fallback["mode_used"] == "keyword" and fallback["fallback_reason"] == "QUOTA_EXCEEDED"
        )
        assert fallback["items"] == [] and len(model_server.embedding_requests) == 1
