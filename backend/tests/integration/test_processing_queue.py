import asyncio
import os
import sys
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from uuid6 import uuid7

from app.models.providers import LLMProvider, LLMQuotaReservation, LLMUsageLog
from app.models.reader import (
    ArticleEnrichment,
    ArticleTranslation,
    EnrichmentRetryBatch,
    EnrichmentRetryBatchItem,
)
from app.models.sources import Article, JobRun, Source, Subscription
from app.services.ai.cli_slots import (
    acquire_cli_slot,
    load_job_state,
    record_slot_busy,
    release_cli_slot,
)
from app.services.ai.queue import ai_job_id
from app.workers.ai_jobs import (
    embed_article_job,
    enrich_article_job,
    recover_ai_queue_cron,
    translate_article_job,
)
from tests.integration.test_api_keys import auth_header, make_key
from tests.integration.test_cli_batch_concurrency import batch_cli_runner as batch_cli_runner
from tests.integration.test_reader import (
    ARTICLES,
    configure,
    configure_embedding,
    create_article,
    drain,
    failed_summary,
    summary_worker_context,
)
from tests.integration.test_reader import model_server as model_server
from tests.integration.test_reader import worker_queue as worker_queue
from tests.integration.test_sources import accounts

QUEUE = "/api/v1/processing-queue"
BATCHES = f"{ARTICLES}/enrichment/retry-batches"


async def _run_alembic(app, *args: str) -> None:
    await app.state.engine.dispose()
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "alembic",
        *args,
        env={
            **os.environ,
            "DATABASE_URL": app.state.settings.database_url.get_secret_value(),
            "REDIS_URL": app.state.settings.redis_url.get_secret_value(),
            "CORANTO_SECRET_KEY": app.state.settings.coranto_secret_key.get_secret_value(),
        },
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await process.communicate()
    assert process.returncode == 0, (stdout + stderr).decode(errors="replace")
    await app.state.engine.dispose()


async def _seed_article(
    app,
    *,
    owner_user_id: UUID | None,
    subscribers: list[UUID],
    title: str,
    source_title: str = "测试源",
    embedding_status: str = "completed",
    language: str | None = "en",
) -> tuple[UUID, UUID]:
    suffix = str(uuid4())
    visibility = "private" if owner_user_id is not None else "shared"
    async with app.state.sessions() as db:
        source = Source(
            source_type="rss",
            visibility=visibility,
            owner_user_id=owner_user_id,
            title=source_title,
            canonical_locator=f"https://example.test/feed/{suffix}",
            is_pinned_by_admin=(visibility == "shared" and not subscribers),
        )
        db.add(source)
        await db.flush()
        for subscriber_id in subscribers:
            db.add(Subscription(user_id=subscriber_id, source_id=source.id))
        article = Article(
            source_id=source.id,
            visibility=visibility,
            owner_user_id=owner_user_id,
            original_url=f"https://example.test/article/{suffix}",
            canonical_url=f"https://example.test/article/{suffix}",
            canonical_url_hash=uuid4().hex + uuid4().hex,
            content_hash=uuid4().hex + uuid4().hex,
            title=title,
            language=language,
            content_markdown=f"# {title}\n\nEnglish paragraph for testing processing queue.",
            content_text=f"{title}\n\nEnglish paragraph for testing processing queue.",
            word_count=12,
            embedding_status=embedding_status,
        )
        db.add(article)
        await db.commit()
        return article.id, source.id


async def test_migration_0021_upgrade_downgrade_roundtrip(app, new_client):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        admin_id = UUID((await admin.get("/api/v1/auth/me")).json()["id"])

    article_id, _ = await _seed_article(
        app,
        owner_user_id=admin_id,
        subscribers=[admin_id],
        title="迁移回退测试文章",
        embedding_status="cancelled",
    )
    batch_id = uuid7()
    async with app.state.sessions() as db:
        db.add(EnrichmentRetryBatch(id=batch_id, user_id=admin_id, target_lang="zh-CN"))
        await db.flush()
        db.add(
            EnrichmentRetryBatchItem(
                batch_id=batch_id,
                position=1,
                article_id=article_id,
                outcome="cancelled",
                reason_code="TASK_CANCELLED",
                reason_message="已在加工队列中取消。",
            )
        )
        await db.commit()

    async with app.state.engine.connect() as conn:
        indexes = set(
            (
                await conn.scalars(
                    text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
                )
            ).all()
        )
        assert {
            "idx_article_enrichments_failed",
            "idx_article_translations_failed",
            "idx_articles_embed_failed",
            "idx_job_runs_embed_failed",
        } <= indexes

    await _run_alembic(app, "downgrade", "0020_independent_embedding_providers")

    async with app.state.engine.begin() as conn:
        indexes = set(
            (
                await conn.scalars(
                    text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
                )
            ).all()
        )
        assert not (
            {
                "idx_article_enrichments_failed",
                "idx_article_translations_failed",
                "idx_articles_embed_failed",
                "idx_job_runs_embed_failed",
            }
            & indexes
        )
        status = await conn.scalar(
            text("SELECT embedding_status FROM articles WHERE id = :id"), {"id": article_id}
        )
        assert status == "skipped"
        outcome = await conn.scalar(
            text("SELECT outcome FROM enrichment_retry_batch_items WHERE batch_id = :id"),
            {"id": batch_id},
        )
        assert outcome == "skipped"
        with pytest.raises(IntegrityError):
            async with conn.begin_nested():
                await conn.execute(
                    text("UPDATE articles SET embedding_status = 'cancelled' WHERE id = :id"),
                    {"id": article_id},
                )

    await _run_alembic(app, "upgrade", "0021_processing_queue_cancel_states")
    async with app.state.engine.begin() as conn:
        await conn.execute(
            text("UPDATE articles SET embedding_status = 'cancelled' WHERE id = :id"),
            {"id": article_id},
        )


async def test_processing_queue_isolation_privacy_and_api_key_scopes(
    app, new_client, model_server, worker_queue
):
    async with new_client() as admin, new_client() as member_a, new_client() as member_b:
        await accounts(admin, member_a)
        created = await admin.post(
            "/api/v1/admin/users",
            json={
                "username": "member-b",
                "email": "member-b@example.com",
                "display_name": "成员 B",
                "password": "member-b-password",
                "role": "member",
            },
        )
        assert created.status_code == 201, created.text
        assert (
            await member_b.post(
                "/api/v1/auth/login",
                json={"identifier": "member-b", "password": "member-b-password"},
            )
        ).status_code == 200

        await configure(admin, model_server)
        await configure_embedding(admin, model_server)
        admin_id = UUID((await admin.get("/api/v1/auth/me")).json()["id"])
        member_a_id = UUID((await member_a.get("/api/v1/auth/me")).json()["id"])
        member_b_id = UUID((await member_b.get("/api/v1/auth/me")).json()["id"])

        # 共享源 S1（admin 与 member_a 均订阅）
        s1_article, _ = await _seed_article(
            app,
            owner_user_id=None,
            subscribers=[admin_id, member_a_id],
            title="共享情报 S1",
            source_title="共享信源一",
            embedding_status="failed",
        )
        # 共享源 S2（仅 member_a 订阅，admin 未订阅 -> admin 可见但 article_accessible=False）
        s2_article, _ = await _seed_article(
            app,
            owner_user_id=None,
            subscribers=[member_a_id],
            title="共享情报 S2（管理员未订阅）",
            source_title="共享信源二",
            embedding_status="completed",
        )
        # 管理员私有文章
        p_admin, _ = await _seed_article(
            app,
            owner_user_id=admin_id,
            subscribers=[admin_id],
            title="管理员私有文章",
            source_title="管理员私有源",
            embedding_status="pending",
        )
        # 成员 A 私有文章（管理员绝不可见！）
        p_a, _ = await _seed_article(
            app,
            owner_user_id=member_a_id,
            subscribers=[member_a_id],
            title="会员A绝密私有文章标题",
            source_title="会员A私密信源",
            embedding_status="failed",
        )
        # 成员 B 私有文章（管理员与成员 A 均绝不可见！）
        p_b, _ = await _seed_article(
            app,
            owner_user_id=member_b_id,
            subscribers=[member_b_id],
            title="会员B绝密私有文章标题",
            source_title="会员B私密信源",
            embedding_status="failed",
        )

        now = datetime.now(UTC)
        async with app.state.sessions() as db:
            # S1：zh-CN 共享自动失败 + en 共享自动排队（且带历史错误文本，验证排队态绝不回传）
            db.add(
                ArticleEnrichment(
                    article_id=s1_article,
                    target_lang="zh-CN",
                    status="failed",
                    trigger_mode="auto",
                    error_code="AI_TIMEOUT",
                    error_message="模型任务超时，可稍后重试。",
                )
            )
            db.add(
                ArticleEnrichment(
                    article_id=s1_article,
                    target_lang="en",
                    status="pending",
                    trigger_mode="auto",
                    retry_id=uuid7(),
                    error_code="OLD_ERR",
                    error_message="历史错误绝不能出现在排队响应中",
                )
            )
            # S1 向量失败原因
            db.add(
                JobRun(
                    job_type="embed_article",
                    article_id=s1_article,
                    status="failed",
                    error_code="EMBEDDING_RATE_LIMITED",
                    error_summary="向量模型服务限流。",
                    created_at=now,
                )
            )
            # S2：member_a 发起的全文翻译因个人配额失败（验证不向 admin 泄露配额状态）
            db.add(
                ArticleTranslation(
                    article_id=s2_article,
                    target_lang="zh-CN",
                    status="failed",
                    trigger_mode="on_demand",
                    requested_by_user_id=member_a_id,
                    error_code="QUOTA_EXCEEDED",
                    error_message="今日个人 Token 配额不足，请明日重试或联系管理员。",
                )
            )
            # 管理员私有文章：pending 摘要（使 p_admin 的 pending embed 标注为 waiting_enrichment）
            db.add(
                ArticleEnrichment(
                    article_id=p_admin,
                    target_lang="zh-CN",
                    status="pending",
                    trigger_mode="auto",
                )
            )
            # 成员 A 私有文章：failed 摘要 + failed 翻译
            db.add(
                ArticleEnrichment(
                    article_id=p_a,
                    target_lang="zh-CN",
                    status="failed",
                    trigger_mode="auto",
                    error_code="AI_FAILED",
                    error_message="成员A私有失败原因",
                )
            )
            db.add(
                ArticleTranslation(
                    article_id=p_a,
                    target_lang="zh-CN",
                    status="pending",
                    trigger_mode="on_demand",
                    requested_by_user_id=member_a_id,
                )
            )
            # 成员 B 私有文章：failed 摘要
            db.add(
                ArticleEnrichment(
                    article_id=p_b,
                    target_lang="zh-CN",
                    status="failed",
                    trigger_mode="auto",
                    error_code="AI_FAILED",
                    error_message="成员B私有失败原因",
                )
            )
            await db.commit()

        # 管理员视图验证
        admin_summary_res = await admin.get(f"{QUEUE}/summary")
        assert admin_summary_res.status_code == 200
        assert admin_summary_res.headers.get("cache-control") == "no-store"
        admin_items_res = await admin.get(f"{QUEUE}/items", params={"page_size": 50})
        assert admin_items_res.status_code == 200
        assert admin_items_res.headers.get("cache-control") == "no-store"
        raw_admin_text = admin_items_res.text
        # 隐私红线：管理员绝对看不到成员 A / B 的私有文章、源名、失败信息或任何用户 ID / 账号名
        for forbidden_text in (
            "会员A绝密私有文章标题",
            "会员A私密信源",
            "成员A私有失败原因",
            "会员B绝密私有文章标题",
            "会员B私密信源",
            "成员B私有失败原因",
            "历史错误绝不能出现在排队响应中",
            "今日个人 Token 配额不足",
            str(member_a_id),
            str(member_b_id),
            "member-b",
        ):
            assert forbidden_text not in raw_admin_text

        admin_items = admin_items_res.json()["items"]
        admin_by_key = {(i["task_type"], i["article_id"], i["target_lang"]): i for i in admin_items}
        assert set(admin_by_key) == {
            ("enrich", str(s1_article), "zh-CN"),
            ("enrich", str(s1_article), "en"),
            ("embed", str(s1_article), None),
            ("translate", str(s2_article), "zh-CN"),
            ("enrich", str(p_admin), "zh-CN"),
            ("embed", str(p_admin), None),
        }
        # pending 行绝不返回历史 error_code / error_message
        s1_en = admin_by_key[("enrich", str(s1_article), "en")]
        assert s1_en["error_code"] is None and s1_en["error_message"] is None
        # failed embed 关联最新 JobRun 原因
        s1_emb = admin_by_key[("embed", str(s1_article), None)]
        assert s1_emb["error_code"] == "EMBEDDING_RATE_LIMITED"
        assert s1_emb["error_message"] == "向量模型服务限流。"
        assert s1_emb["can_retry"] is True
        # pending embed 等待 pending enrich 标注 waiting_enrichment
        p_admin_emb = admin_by_key[("embed", str(p_admin), None)]
        assert p_admin_emb["queue_state"] == "waiting_enrichment"
        # 未订阅共享源 S2 的翻译：admin 可见但 article_accessible=False 且不可用个人配额重试
        s2_trans = admin_by_key[("translate", str(s2_article), "zh-CN")]
        assert s2_trans["article_accessible"] is False
        assert s2_trans["can_retry"] is False
        assert s2_trans["error_code"] == "TASK_FAILED"

        # 管理员越权尝试重试/取消成员 A 的私有任务 -> 统一返回 NOT_FOUND 不泄密
        leak_retry = await admin.post(
            f"{QUEUE}/retry",
            json={
                "items": [{"task_type": "enrich", "article_id": str(p_a), "target_lang": "zh-CN"}]
            },
        )
        assert leak_retry.status_code == 202
        assert leak_retry.json()["queued"] == 0
        assert leak_retry.json()["results"][0]["reason_code"] == "NOT_FOUND"
        leak_cancel = await admin.post(
            f"{QUEUE}/cancel",
            json={
                "items": [
                    {"task_type": "translate", "article_id": str(p_a), "target_lang": "zh-CN"}
                ]
            },
        )
        assert leak_cancel.status_code == 200
        assert leak_cancel.json()["cancelled"] == 0
        assert leak_cancel.json()["results"][0]["reason_code"] == "NOT_FOUND"

        # 成员 A 视图验证：仅见 S1(zh-CN), S2(zh-CN), P_a，绝不见 P_admin、P_b 或 S1(en)
        member_a_items = (await member_a.get(f"{QUEUE}/items", params={"page_size": 50})).json()[
            "items"
        ]
        member_a_keys = {
            (i["task_type"], i["article_id"], i["target_lang"]): i for i in member_a_items
        }
        assert set(member_a_keys) == {
            ("enrich", str(s1_article), "zh-CN"),
            ("embed", str(s1_article), None),
            ("translate", str(s2_article), "zh-CN"),
            ("enrich", str(p_a), "zh-CN"),
            ("translate", str(p_a), "zh-CN"),
            ("embed", str(p_a), None),
        }
        # 成员 A 看共享失败项不可重试且带提示，看自己私有失败项与本人翻译可重试
        assert member_a_keys[("enrich", str(s1_article), "zh-CN")]["can_retry"] is False
        assert member_a_keys[("enrich", str(s1_article), "zh-CN")]["action_hint"]
        assert member_a_keys[("embed", str(s1_article), None)]["can_retry"] is False
        assert member_a_keys[("enrich", str(p_a), "zh-CN")]["can_retry"] is True
        assert member_a_keys[("translate", str(s2_article), "zh-CN")]["can_retry"] is True
        assert (
            member_a_keys[("translate", str(s2_article), "zh-CN")]["error_code"] == "QUOTA_EXCEEDED"
        )

        # 成员 B 仅见自己的 P_b
        member_b_items = (await member_b.get(f"{QUEUE}/items")).json()["items"]
        assert {(i["task_type"], i["article_id"]) for i in member_b_items} == {
            ("enrich", str(p_b)),
            ("embed", str(p_b)),
        }

        # API Key 作用域校验
        _, read_only_key = await make_key(admin, "read:articles")
        _, wrong_scope_key = await make_key(admin, "read:sources")
        _, rw_key = await make_key(admin, "read:articles", "write:articles")

        assert (
            await admin.get(f"{QUEUE}/summary", headers=auth_header(wrong_scope_key))
        ).status_code == 403
        ro_summary = await admin.get(f"{QUEUE}/summary", headers=auth_header(read_only_key))
        assert ro_summary.status_code == 200 and ro_summary.json()["can_write"] is False
        ro_items = (await admin.get(f"{QUEUE}/items", headers=auth_header(read_only_key))).json()[
            "items"
        ]
        assert all(not item["can_retry"] and not item["can_cancel"] for item in ro_items)
        assert (
            await admin.post(f"{QUEUE}/retry-failed/preview", headers=auth_header(read_only_key))
        ).status_code == 200
        assert (
            await admin.post(
                f"{QUEUE}/retry",
                headers=auth_header(read_only_key),
                json={"items": [{"task_type": "embed", "article_id": str(s1_article)}]},
            )
        ).status_code == 403
        assert (
            await admin.post(f"{QUEUE}/retry-failed", headers=auth_header(read_only_key))
        ).status_code == 403
        assert (
            await admin.post(
                f"{QUEUE}/cancel",
                headers=auth_header(read_only_key),
                json={"items": [{"task_type": "embed", "article_id": str(p_admin)}]},
            )
        ).status_code == 403

        rw_summary = await admin.get(f"{QUEUE}/summary", headers=auth_header(rw_key))
        assert rw_summary.status_code == 200 and rw_summary.json()["can_write"] is True


async def test_processing_queue_cli_slots_overview_and_waiting_slot_state(
    app, new_client, batch_cli_runner
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        admin_id = UUID((await admin.get("/api/v1/auth/me")).json()["id"])
        member_id = UUID((await member.get("/api/v1/auth/me")).json()["id"])

        # 未配置服务时优雅降级
        unconfigured = (await member.get(f"{QUEUE}/summary")).json()
        assert unconfigured["runtime"] == {
            "provider_mode": "unconfigured",
            "embedding_configured": False,
            "cli_slots": None,
        }

        # 配置原生 CLI 默认服务与独立 Runner
        runner_url = batch_cli_runner.url
        app.state.settings.coranto_cli_runner_url = runner_url
        app.state.settings.coranto_cli_runner_token = SecretStr("fixture")
        provider_id = uuid7()
        async with app.state.sessions() as db:
            db.add(
                LLMProvider(
                    id=provider_id,
                    name="原生 CLI 验收",
                    provider_type="cli_native",
                    cli_engine="codex",
                    base_url="",
                    light_model="gpt-5-mini",
                    reasoning_model="gpt-5",
                    cli_config_json={"max_concurrency": 1, "timeout_seconds": 180},
                    is_enabled=True,
                    is_default=True,
                )
            )
            await db.commit()

        article_id, _ = await _seed_article(
            app,
            owner_user_id=None,
            subscribers=[admin_id, member_id],
            title="CLI 槽位排队文章",
            embedding_status="completed",
        )
        retry_id = uuid7()
        async with app.state.sessions() as db:
            db.add(
                ArticleEnrichment(
                    article_id=article_id,
                    target_lang="zh-CN",
                    status="pending",
                    trigger_mode="auto",
                    retry_id=retry_id,
                )
            )
            await db.commit()

        job_id = ai_job_id("enrich", article_id, "zh-CN", retry_id)
        await record_slot_busy(app.state.redis, job_id)
        acquired, lease = await acquire_cli_slot(
            app.state.redis,
            runner_url=runner_url,
            provider_id=provider_id,
            global_limit=2,
            provider_limit=1,
        )
        assert acquired and lease is not None
        try:
            # 普通成员也能从队列自身接口获取脱敏后的实时 CLI 并发状态（不调用管理接口、不泄密）
            member_summary_res = await member.get(f"{QUEUE}/summary")
            assert member_summary_res.status_code == 200
            assert "fixture" not in member_summary_res.text
            assert runner_url not in member_summary_res.text
            data = member_summary_res.json()
            assert data["counts"]["pending"] == 1
            assert data["counts"]["waiting_slot"] == 1
            assert data["counts"]["active"] == 1
            assert data["runtime"]["provider_mode"] == "cli_native"
            assert data["runtime"]["embedding_configured"] is False
            assert data["runtime"]["cli_slots"] == {
                "available": True,
                "global_active": 1,
                "global_limit": 2,
                "provider_active": 1,
                "provider_limit": 1,
                "degraded_reason": None,
            }

            items = (await member.get(f"{QUEUE}/items")).json()["items"]
            assert len(items) == 1
            assert items[0]["queue_state"] == "waiting_slot"
            assert items[0]["defer_count"] == 1
            assert items[0]["waiting_since"] is not None
            assert items[0]["error_code"] is None and items[0]["error_message"] is None
        finally:
            await release_cli_slot(app.state.redis, lease)

        # Runner 不可达时优雅降级
        app.state.settings.coranto_cli_runner_url = "http://127.0.0.1:1"
        degraded = (await member.get(f"{QUEUE}/summary")).json()
        assert degraded["runtime"]["provider_mode"] == "cli_native"
        assert degraded["runtime"]["cli_slots"]["available"] is False
        assert degraded["runtime"]["cli_slots"]["degraded_reason"] == "CLI_RUNNER_UNAVAILABLE"


async def test_retry_permissions_billing_retry_all_failed_cap_and_rate_limit(
    app, new_client, model_server, worker_queue, monkeypatch
):
    from app.services import processing_queue_service as svc

    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await configure(admin, model_server)
        admin_id = UUID((await admin.get("/api/v1/auth/me")).json()["id"])
        member_id = UUID((await member.get("/api/v1/auth/me")).json()["id"])

        # 共享文章 1：自动摘要失败（member 不可重试，admin 重试走 system_shared）
        shared_auto, _ = await _seed_article(
            app,
            owner_user_id=None,
            subscribers=[admin_id, member_id],
            title="共享自动失败文章",
            embedding_status="failed",
        )
        # 共享文章 2：member 按需手动摘要失败（member 可用个人配额重试，绝不转共享预算！）
        shared_manual, _ = await _seed_article(
            app,
            owner_user_id=None,
            subscribers=[admin_id, member_id],
            title="共享按需失败文章",
            embedding_status="completed",
        )
        # 成员私有文章：摘要失败
        member_private, _ = await _seed_article(
            app,
            owner_user_id=member_id,
            subscribers=[member_id],
            title="成员私有失败文章",
            embedding_status="failed",
        )
        async with app.state.sessions() as db:
            db.add(
                ArticleEnrichment(
                    article_id=shared_auto,
                    target_lang="zh-CN",
                    status="failed",
                    trigger_mode="auto",
                    error_code="AI_FAILED",
                    error_message="共享自动失败",
                )
            )
            db.add(
                ArticleEnrichment(
                    article_id=shared_manual,
                    target_lang="zh-CN",
                    status="failed",
                    trigger_mode="manual",
                    requested_by_user_id=member_id,
                    error_code="AI_FAILED",
                    error_message="按需摘要失败",
                )
            )
            db.add(
                ArticleEnrichment(
                    article_id=member_private,
                    target_lang="zh-CN",
                    status="failed",
                    trigger_mode="auto",
                    error_code="AI_FAILED",
                    error_message="私有摘要失败",
                )
            )
            await db.commit()

        # 未配置默认向量服务时，embed 返回 EMBEDDING_NOT_CONFIGURED 并计入 skipped_unavailable
        member_preview = (await member.post(f"{QUEUE}/retry-failed/preview", json={})).json()
        assert member_preview["total_failed"] == 5
        assert member_preview["eligible"] == 2  # shared_manual(enrich) + member_private(enrich)
        assert member_preview["user_billed"] == 2
        assert member_preview["shared_billed"] == 0
        assert member_preview["skipped_permission"] == 2  # shared_auto(enrich) + shared_auto(embed)
        assert member_preview["skipped_unavailable"] == 1  # member_private(embed)

        no_emb_retry = await member.post(
            f"{QUEUE}/retry",
            json={"items": [{"task_type": "embed", "article_id": str(member_private)}]},
        )
        assert no_emb_retry.status_code == 202
        assert no_emb_retry.json()["results"][0]["reason_code"] == "EMBEDDING_NOT_CONFIGURED"

        # member 尝试重试 shared_auto -> 拒绝，绝不消耗共享预算
        denied = await member.post(
            f"{QUEUE}/retry",
            json={
                "items": [
                    {"task_type": "enrich", "article_id": str(shared_auto), "target_lang": "zh-CN"}
                ]
            },
        )
        assert denied.status_code == 202
        assert denied.json()["queued"] == 0
        assert denied.json()["results"][0]["reason_code"] == "ENRICHMENT_RETRY_FORBIDDEN"

        # member 重试本人在共享文章上的 manual 失败摘要 -> 保留 manual 与本人计费
        manual_retry = await member.post(
            f"{QUEUE}/retry",
            json={
                "items": [
                    {
                        "task_type": "enrich",
                        "article_id": str(shared_manual),
                        "target_lang": "zh-CN",
                    }
                ]
            },
        )
        assert manual_retry.status_code == 202
        assert manual_retry.json()["queued"] == 1
        assert manual_retry.json()["user_billed"] == 1
        assert manual_retry.json()["shared_billed"] == 0
        assert len(manual_retry.json()["batch_ids"]) == 1
        async with app.state.sessions() as db:
            row = await db.scalar(
                select(ArticleEnrichment).where(ArticleEnrichment.article_id == shared_manual)
            )
            assert row.status == "pending"
            assert row.trigger_mode == "manual"
            assert row.requested_by_user_id == member_id

        # 确认批次列表可持久查到刚才的补跑批次
        batches = (await member.get(f"{QUEUE}/batches")).json()["items"]
        assert len(batches) == 1
        assert batches[0]["queued"] == 1 and batches[0]["remaining"] == 1

        # 突破 100 篇限制测试（105 条失败摘要）及 capped_limit / truncated 校验
        extra_ids = []
        async with app.state.sessions() as db:
            src = Source(
                source_type="rss",
                visibility="private",
                owner_user_id=admin_id,
                title="批量失败源",
                canonical_locator=f"https://example.test/bulk/{uuid4()}",
            )
            db.add(src)
            await db.flush()
            db.add(Subscription(user_id=admin_id, source_id=src.id))
            for idx in range(105):
                art = Article(
                    source_id=src.id,
                    visibility="private",
                    owner_user_id=admin_id,
                    original_url=f"https://example.test/bulk/{idx}/{uuid4()}",
                    canonical_url=f"https://example.test/bulk/{idx}/{uuid4()}",
                    canonical_url_hash=uuid4().hex + uuid4().hex,
                    content_hash=uuid4().hex + uuid4().hex,
                    title=f"批量失败文章 {idx}",
                    content_markdown="Body text",
                    content_text="Body text",
                    word_count=2,
                    embedding_status="completed",
                )
                db.add(art)
                await db.flush()
                extra_ids.append(art.id)
                db.add(
                    ArticleEnrichment(
                        article_id=art.id,
                        target_lang="zh-CN",
                        status="failed",
                        trigger_mode="auto",
                        error_code="AI_FAILED",
                        error_message="批量超时",
                    )
                )
            await db.commit()

        # 先验证默认上限 500 下可一次 preview 106 条（105 私有 + 1 共享），突破 100 篇限制
        preview_106 = (
            await admin.post(f"{QUEUE}/retry-failed/preview", json={"task_type": "enrich"})
        ).json()
        assert preview_106["eligible"] == 106
        assert preview_106["user_billed"] == 105
        assert preview_106["shared_billed"] == 1
        assert preview_106["truncated"] is False
        assert preview_106["capped_limit"] == 500

        # 模拟超过单次上限触发 truncated=True，验证仅重排 capped_limit 条
        monkeypatch.setattr(svc, "RETRY_FAILED_CAP", 102)
        preview_cap = (
            await admin.post(f"{QUEUE}/retry-failed/preview", json={"task_type": "enrich"})
        ).json()
        assert preview_cap["eligible"] == 102
        assert preview_cap["truncated"] is True
        assert preview_cap["capped_limit"] == 102

        exec_cap = await admin.post(f"{QUEUE}/retry-failed", json={"task_type": "enrich"})
        assert exec_cap.status_code == 202
        assert exec_cap.json()["queued"] == 102
        assert exec_cap.json()["truncated"] is True
        assert len(exec_cap.json()["batch_ids"]) == 1

        # 触发限频保护（每分钟最多 5 次；第 1 次已完成，再执行 4 次达上限，第 6 次返回 429）
        for _ in range(4):
            res = await admin.post(f"{QUEUE}/retry-failed", json={"task_type": "enrich"})
            assert res.status_code == 202
        limited = await admin.post(f"{QUEUE}/retry-failed", json={"task_type": "enrich"})
        assert limited.status_code == 429
        assert limited.json()["error"]["code"] == "RATE_LIMITED"
        assert limited.headers.get("retry-after") == "60"


async def test_cancel_pending_tasks_batch_convergence_worker_and_retrigger(
    app, new_client, model_server, worker_queue
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await configure(admin, model_server)
        await configure_embedding(admin, model_server)
        admin_id = UUID((await admin.get("/api/v1/auth/me")).json()["id"])

        # 1. 创建一条通过阅读器批次提交的 pending enrich
        sample = await failed_summary(app, str(admin_id))
        enrich_article_id = UUID(sample[0].rsplit("/", 1)[1])
        batch_res = await admin.post(
            BATCHES,
            json={
                "articles": [{"article_id": str(enrich_article_id), "failure_version": sample[1]}]
            },
        )
        assert batch_res.status_code == 202
        batch_id = batch_res.json()["batch_id"]
        async with app.state.sessions() as db:
            enrich_row = await db.scalar(
                select(ArticleEnrichment).where(ArticleEnrichment.article_id == enrich_article_id)
            )
            enrich_retry_id = enrich_row.retry_id
        enrich_job_id = ai_job_id("enrich", enrich_article_id, "zh-CN", enrich_retry_id)
        await record_slot_busy(app.state.redis, enrich_job_id)

        # 2. 创建一条 pending translate 与一条 pending embed（私有文章）
        trans_article_id = await create_article(app, str(admin_id), language="en")
        tr_res = await admin.post(f"{ARTICLES}/{trans_article_id}/translate")
        assert tr_res.status_code == 202
        trans_job_id = ai_job_id("translate", trans_article_id, "zh-CN")
        await record_slot_busy(app.state.redis, trans_job_id)

        # 将非本次向量测试文章标记为 completed，避免 recover_ai_queue_cron 触发无关向量调用
        async with app.state.sessions() as db:
            await db.execute(
                update(Article)
                .where(Article.id.in_([enrich_article_id, UUID(trans_article_id)]))
                .values(embedding_status="completed")
            )
            await db.commit()

        embed_article_id, _ = await _seed_article(
            app,
            owner_user_id=admin_id,
            subscribers=[admin_id],
            title="待取消向量文章",
            embedding_status="pending",
        )

        # 3. 创建三条 processing 任务，验证不可强行中止
        proc_article_id, _ = await _seed_article(
            app,
            owner_user_id=admin_id,
            subscribers=[admin_id],
            title="执行中保护文章",
            embedding_status="processing",
        )
        async with app.state.sessions() as db:
            db.add(
                JobRun(
                    job_type="embed_article",
                    article_id=proc_article_id,
                    status="running",
                    started_at=datetime.now(UTC),
                )
            )
            db.add(
                ArticleEnrichment(
                    article_id=proc_article_id,
                    target_lang="zh-CN",
                    status="processing",
                    trigger_mode="auto",
                )
            )
            db.add(
                ArticleTranslation(
                    article_id=proc_article_id,
                    target_lang="zh-CN",
                    status="processing",
                    trigger_mode="on_demand",
                    requested_by_user_id=admin_id,
                )
            )
            await db.commit()

        # 批量取消：3 条 pending 取消，3 条 processing 跳过返回 TASK_PROCESSING
        cancel_res = await admin.post(
            f"{QUEUE}/cancel",
            json={
                "items": [
                    {
                        "task_type": "enrich",
                        "article_id": str(enrich_article_id),
                        "target_lang": "zh-CN",
                    },
                    {
                        "task_type": "translate",
                        "article_id": str(trans_article_id),
                        "target_lang": "zh-CN",
                    },
                    {"task_type": "embed", "article_id": str(embed_article_id)},
                    {
                        "task_type": "enrich",
                        "article_id": str(proc_article_id),
                        "target_lang": "zh-CN",
                    },
                    {
                        "task_type": "translate",
                        "article_id": str(proc_article_id),
                        "target_lang": "zh-CN",
                    },
                    {"task_type": "embed", "article_id": str(proc_article_id)},
                ]
            },
        )
        assert cancel_res.status_code == 200, cancel_res.text
        body = cancel_res.json()
        assert body["cancelled"] == 3 and body["skipped"] == 3
        assert [r["outcome"] for r in body["results"][:3]] == ["cancelled"] * 3
        assert [r["reason_code"] for r in body["results"][3:]] == ["TASK_PROCESSING"] * 3

        # 校验关联批次项立即收敛为 cancelled 且不报 NOT_FOUND
        reader_batch = (await admin.get(f"{BATCHES}/{batch_id}")).json()
        assert reader_batch["remaining"] == 0
        assert reader_batch["cancelled"] == 1
        assert reader_batch["failed"] == 0
        assert reader_batch["entries"][0]["status"] == "cancelled"
        assert reader_batch["entries"][0]["reason_code"] == "TASK_CANCELLED"
        assert reader_batch["entries"][0]["reason_message"] == "已在加工队列中取消。"

        queue_batches = (await admin.get(f"{QUEUE}/batches")).json()["items"]
        assert queue_batches[0]["batch_id"] == batch_id
        assert queue_batches[0]["cancelled"] == 1 and queue_batches[0]["remaining"] == 0

        # Redis job_state 已清理
        assert (await load_job_state(app.state.redis, enrich_job_id)).busy_total == 0
        assert (await load_job_state(app.state.redis, trans_job_id)).busy_total == 0

        # Worker 直接消费已取消任务：零模型调用、零用量、零配额预留
        ctx = summary_worker_context(app)
        await enrich_article_job(ctx, str(enrich_article_id), "zh-CN", str(enrich_retry_id))
        await translate_article_job(ctx, str(trans_article_id), "zh-CN")
        await embed_article_job(ctx, str(embed_article_id))
        assert model_server.calls == {}
        assert model_server.embedding_requests == []
        async with app.state.sessions() as db:
            assert (await db.scalars(select(LLMUsageLog))).all() == []
            assert (await db.scalars(select(LLMQuotaReservation))).all() == []
            assert (await db.get(Article, embed_article_id)).embedding_status == "cancelled"

        # 定时恢复 cron 绝不会把 cancelled 的向量文章重新拉回队列
        await recover_ai_queue_cron(ctx)
        await drain(app, worker_queue)
        assert model_server.calls == {}
        assert model_server.embedding_requests == []
        async with app.state.sessions() as db:
            assert (await db.get(Article, embed_article_id)).embedding_status == "cancelled"

        # 摘要完成后 enricher 也不会复活已被取消的向量化
        re_enrich = await admin.post(f"{ARTICLES}/{embed_article_id}/enrichment")
        assert re_enrich.status_code == 202
        await drain(app, worker_queue)
        assert model_server.calls == {"enrich": 1}
        assert model_server.embedding_requests == []
        async with app.state.sessions() as db:
            assert (await db.get(Article, embed_article_id)).embedding_status == "cancelled"

        # 取消后仍可在阅读器重新触发摘要/翻译，并通过队列重试重新触发已取消的向量化
        assert (await admin.post(f"{ARTICLES}/{enrich_article_id}/enrichment")).status_code == 202
        assert (await admin.post(f"{ARTICLES}/{trans_article_id}/translate")).status_code == 202
        re_embed = await admin.post(
            f"{QUEUE}/retry",
            json={"items": [{"task_type": "embed", "article_id": str(embed_article_id)}]},
        )
        assert re_embed.status_code == 202 and re_embed.json()["queued"] == 1
        await drain(app, worker_queue)
        assert model_server.calls["enrich"] == 2
        assert model_server.calls["translate"] == 1
        assert len(model_server.embedding_requests) == 1
        async with app.state.sessions() as db:
            assert (await db.get(Article, embed_article_id)).embedding_status == "completed"
