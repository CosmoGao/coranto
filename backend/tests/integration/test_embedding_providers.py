import asyncio
from uuid import UUID

import pytest
from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy import select, update

from app.models.providers import EmbeddingProvider, LLMUsageLog
from app.models.reader import ArticleEnrichment
from app.models.sources import Article
from app.workers import ai_jobs
from tests.fixtures.llm_server import KEY
from tests.integration.test_accounts import AUTH, USERS
from tests.integration.test_api_keys import auth_header, make_key
from tests.integration.test_external_rest import search
from tests.integration.test_reader import (
    PROVIDERS,
    SOURCES,
    USAGE,
    configure,
    configure_embedding,
    drain,
)
from tests.integration.test_reader import model_server as model_server
from tests.integration.test_reader import rss_network as rss_network
from tests.integration.test_reader import worker_queue as worker_queue
from tests.integration.test_semantic_clusters import context, seed
from tests.integration.test_sources import accounts, rss

VECTORS = "/api/v1/admin/embedding-providers"


@pytest.mark.parametrize("mode", ["vector_only", "vector_late", "chat_disabled", "chat_deleted"])
async def test_auto_summary_without_chat_does_not_block_rss_embeddings(
    app, new_client, model_server, rss_network, worker_queue, mode
):
    async with new_client() as admin, new_client() as member, new_client() as tool:
        await accounts(admin, member)
        _, key = await make_key(member, "read:articles")
        if mode != "vector_late":
            await configure_embedding(admin, model_server)
        if mode in {"chat_disabled", "chat_deleted"}:
            chat = await configure(admin, model_server, name="旧对话")
            path = PROVIDERS + "/" + chat["id"]
            if mode == "chat_disabled":
                assert (await admin.patch(path, json={"is_enabled": False})).status_code == 200
            else:
                assert (await admin.delete(path)).status_code == 204

        assert (await member.post(SOURCES, json=rss())).json()["effective_auto_enrich"]
        await drain(app, worker_queue)
        async with app.state.sessions() as db:
            article = (await db.scalars(select(Article))).one()
            assert await db.scalar(select(ArticleEnrichment.status)) == "pending"
            if mode == "vector_late":
                assert article.embedding_status == "skipped" and article.embedding_model is None
            else:
                assert article.embedding_status == "completed"
        if mode == "vector_late":
            await configure_embedding(admin, model_server)
        for _ in range(2):
            await ai_jobs.recover_ai_queue_cron(context(app))
            await drain(app, worker_queue)
        assert not model_server.calls
        (request,) = model_server.embedding_requests
        assert article.title in request["input"]

        # 对话服务恢复后只补摘要，必须复用已写入的向量。
        await configure(admin, model_server)
        await ai_jobs.recover_ai_queue_cron(context(app))
        await drain(app, worker_queue)
        async with app.state.sessions() as db:
            assert await db.scalar(select(ArticleEnrichment.status)) == "completed"
            assert await db.scalar(select(Article.embedding_status)) == "completed"
            usage = await db.scalars(select(LLMUsageLog).where(LLMUsageLog.task_type == "embed"))
            assert usage.one().article_id == article.id
        assert len(model_server.embedding_requests) == 1
        hits = await search(tool, auth_header(key), q="field", mode="semantic")
        assert [hit["id"] for hit in hits["items"]] == [str(article.id)]


async def test_catalog_and_write_only_credentials(app, new_client, model_server):
    model_server.base_url += "/catalog"
    requests = []
    fallback_status = 200
    status = 200
    payload = {"data": [{"id": "z"}, "a", "z", KEY]}

    @model_server.app.get("/v1/catalog/embeddings/models")
    async def catalog(request: Request):
        requests.append(request.url.path)
        assert request.headers.get("authorization") == f"Bearer {KEY}"
        return JSONResponse(payload, status_code=status)

    @model_server.app.get("/v1/catalog/models")
    async def track_fallback(request: Request):
        requests.append(request.url.path)
        return JSONResponse(
            {
                "data": [
                    *[f"aaa-{i}" for i in range(550)],
                    {"id": "zeta", "architecture": {"output_modalities": ["embeddings"]}},
                    {"id": "vector-b", "type": "embedding"},
                    {"id": "vector-a", "object": "embedding"},
                    "text-embedding-small",
                    "voyage-preview",
                    "BGE-base",
                    KEY,
                ]
            },
            status_code=fallback_status,
        )

    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        assert (await member.get(VECTORS)).status_code == 403
        assert (
            await admin.post(
                VECTORS + "/models",
                headers={"Origin": "https://bad.example"},
                json={"base_url": model_server.base_url},
            )
        ).status_code == 403
        presets = (await admin.get(VECTORS + "/presets")).json()
        assert {item["id"] for item in presets} >= {
            "openrouter",
            "openai",
            "gemini",
            "custom",
            "dashscope",
            "siliconflow",
            "bigmodel",
            "ark",
        }
        saved = await configure_embedding(admin, model_server)
        path = VECTORS + "/" + saved["id"]
        assert saved["credential_configured"] and saved["credential_updated_at"]
        assert "api_key" not in saved and KEY not in (await admin.get(path)).text
        assert (await admin.patch(path, json={"name": "向量目录"})).status_code == 200
        body = {"base_url": model_server.base_url + "/", "provider_id": saved["id"]}

        async def discover():
            response = await admin.post(VECTORS + "/models", json=body)
            assert KEY not in response.text
            return response.json()

        assert (await discover())["models"] == ["a", "z"]
        assert requests == ["/v1/catalog/embeddings/models"]
        for status in [400, 403, 404, 405, 501, 200]:
            payload = {} if status == 200 else None
            models = (await discover())["models"]
            assert requests[-2:] == ["/v1/catalog/embeddings/models", "/v1/catalog/models"]
            assert len(models) == 500 and models[:6] == [
                "BGE-base",
                "text-embedding-small",
                "vector-a",
                "vector-b",
                "voyage-preview",
                "zeta",
            ]
        status, payload, fallback_status = 200, [], 404
        assert (await discover())["models"] == []
        for upstream, code in [
            (401, "AUTH_FAILED"),
            (408, "TIMEOUT"),
            (504, "TIMEOUT"),
            (500, "UNAVAILABLE"),
        ]:
            status = upstream
            assert (await discover())["error"]["code"] == "MODEL_LIST_" + code
            assert requests[-1] == "/v1/catalog/embeddings/models"
        body["base_url"] = "https://changed.example/v1"
        assert (await discover())["error"]["code"] == "MODEL_LIST_KEY_REQUIRED"
        for patch in [
            {"base_url": body["base_url"]},
            {"name": KEY},
            {"embedding_model": KEY},
            {"api_key": "has space"},
            {"clear_credentials": True, "api_key": KEY},
            {"is_default": True, "is_enabled": False},
            {"light_model": "chat"},
        ]:
            response = await admin.patch(path, json=patch)
            assert response.status_code == 422 and KEY not in response.text
        for repair in [{"api_key": KEY}, {"clear_credentials": True, "base_url": body["base_url"]}]:
            async with app.state.sessions() as db:
                await db.execute(update(EmbeddingProvider).values(encrypted_api_key="corrupt"))
                await db.commit()
            updated = await admin.patch(path, json=repair)
            assert updated.status_code == 200 and updated.json()["credential_configured"] == (
                "api_key" in repair
            )
        blocked = await admin.post(VECTORS + "/models", json={"base_url": "http://169.254.169.254"})
        assert blocked.json()["error"]["code"] == "SSRF_BLOCKED"


async def test_concurrent_defaults_probes_quota_and_delete_history(app, new_client, model_server):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        chat = await configure(admin, model_server)
        first = await configure_embedding(admin, model_server)
        second = await configure_embedding(admin, model_server, name="备用")
        path = VECTORS + "/" + first["id"]
        other = VECTORS + "/" + second["id"]
        assert (await admin.patch(other, json={"name": first["name"]})).status_code == 409
        replies = await asyncio.gather(
            *(admin.patch(p, json={"is_default": True}) for p in (path, other))
        )
        assert all(r.status_code == 200 for r in replies)
        assert sum(row["is_default"] for row in (await admin.get(VECTORS)).json()) == 1
        assert not (await admin.patch(path, json={"is_enabled": False})).json()["is_default"]
        assert (await admin.patch(path, json={"is_enabled": True, "is_default": True})).json()[
            "is_default"
        ]
        assert (await member.post(path + "/test")).status_code == 403
        for model, status in [
            ("embedding-401", "auth_failed"),
            ("embedding-403", "auth_failed"),
            ("embedding-429", "rate_limited"),
            ("embedding-500", "error"),
            ("embedding", "ok"),
        ]:
            assert (await admin.patch(path, json={"embedding_model": model})).status_code == 200
            response = await admin.post(path + "/test")
            assert response.json()["status"] == status and KEY not in response.text
            if status == "ok":
                assert response.json()["dimensions"] == 1536
        uid = (await admin.get(AUTH + "/me")).json()["id"]
        assert (
            await admin.patch(f"{USERS}/{uid}", json={"daily_token_quota": 1})
        ).status_code == 200
        limited = await admin.post(path + "/test")
        assert limited.status_code == 429 and limited.json()["error"]["code"] == "QUOTA_EXCEEDED"
        assert not model_server.calls and len(model_server.embedding_requests) == 5
        params = {"task_type": "embed", "model_tier": "embedding"}
        usage = (await admin.get(USAGE, params=params)).json()
        assert usage["summary"]["calls"] == 5 and usage["summary"]["total_tokens"] == 11
        assert usage["summary"]["quota_blocked"] == 1 and usage["groups"][0]["errors"] == 4
        assert all(
            row["provider_id"] is None and row["embedding_provider_id"] == first["id"]
            for row in usage["items"]
        )
        assert (await admin.delete(path)).status_code == 204
        assert (await admin.get(PROVIDERS + "/" + chat["id"])).json()["is_default"]
        after = (await admin.get(USAGE, params=params)).json()
        assert after["total"] == 6 and after["summary"] == usage["summary"]
        assert all(row["embedding_provider_id"] is None for row in after["items"])


async def test_independent_routing_and_backfill(
    app, new_client, model_server, rss_network, worker_queue
):
    async with new_client() as admin, new_client() as member, new_client() as tool:
        await accounts(admin, member)
        uid = UUID((await member.get(AUTH + "/me")).json()["id"])
        _, key = await make_key(member, "read:articles")
        await admin.patch("/api/v1/admin/system-settings", json={"auto_enrich_enabled": False})
        await member.post(SOURCES, json=rss())
        await drain(app, worker_queue)
        async with app.state.sessions() as db:
            item = (await db.scalars(select(Article))).one()
            assert item.embedding_status == "skipped" and item.embedding_model is None
        vectors = await configure_embedding(admin, model_server)
        await ai_jobs.recover_ai_queue_cron(context(app))
        await drain(app, worker_queue)
        async with app.state.sessions() as db:
            assert (await db.get(Article, item.id)).embedding_status == "completed"
        http = await configure(admin, model_server)
        for mode in ["http", "cli", "none"]:
            if mode == "cli":
                native = (
                    await admin.post(
                        PROVIDERS,
                        json={
                            "name": "订阅",
                            "provider_type": "cli_native",
                            "cli_engine": "codex",
                            "light_model": "light",
                            "reasoning_model": "reason",
                            "is_default": True,
                        },
                    )
                ).json()
                assert native["is_default"]
                assert (await admin.delete(PROVIDERS + "/" + http["id"])).status_code == 204
            if mode == "none":
                result = await admin.patch(
                    PROVIDERS + "/" + native["id"], json={"is_enabled": False}
                )
                assert not result.json()["is_default"]
            async with app.state.sessions() as db:
                current, _ = await seed(db, mode, [uid])
                await db.commit()
            await ai_jobs.recover_ai_queue_cron(context(app))
            await drain(app, worker_queue)
            hits = await search(tool, auth_header(key), q=mode, mode="semantic")
            assert {str(item.id), str(current.id)} <= {hit["id"] for hit in hits["items"]}
        async with app.state.sessions() as db:
            logs = list(await db.scalars(select(LLMUsageLog)))
            assert len(logs) == 7 and all(
                str(row.embedding_provider_id) == vectors["id"] for row in logs
            )
        assert not model_server.calls
