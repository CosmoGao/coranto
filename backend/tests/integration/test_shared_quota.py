import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import delete, func, select

from app.core.errors import AppError
from app.core.timezone import DEFAULT_QUOTA_TIMEZONE
from app.models.accounts import User
from app.models.providers import LLMQuotaReservation, LLMUsageLog, SystemSetting
from app.models.sources import Article
from app.services.ai.quota import Charge, Quota, Tokens
from app.services.system_settings_service import MAX_SHARED_QUOTA, SHARED_QUOTA_KEY
from tests.integration.test_accounts import AUTH, USERS
from tests.integration.test_api_keys import auth_header, make_key
from tests.integration.test_reader import (
    ARTICLES,
    PROVIDERS,
    SOURCES,
    configure,
    configure_embedding,
    drain,
)
from tests.integration.test_reader import model_server as model_server
from tests.integration.test_reader import rss_network as rss_network
from tests.integration.test_reader import worker_queue as worker_queue
from tests.integration.test_sources import accounts, rss

SHARED_QUOTA = "/api/v1/admin/shared-quota"
SYSTEM_SETTINGS = "/api/v1/admin/system-settings"
PAUSE_MESSAGE = "共享加工已暂停（当前共享日限额为 0），请联系管理员调整后再试。"
EXHAUSTED_MESSAGE = "今日共享加工 Token 预算已用尽。"


async def test_shared_quota_permissions_csrf_validation_deleted_operator_and_compat(
    app, new_client
):
    async with (
        new_client() as anon,
        new_client() as admin,
        new_client() as member,
        new_client() as second_admin,
    ):
        await accounts(admin, member)
        admin_me = (await admin.get(f"{AUTH}/me")).json()
        _, admin_key = await make_key(admin, "read:articles")

        # 未登录返回 401 UNAUTHORIZED
        for method in ("get", "put", "delete"):
            kwargs = {"json": {"mode": "unlimited"}} if method == "put" else {}
            res = await getattr(anon, method)(SHARED_QUOTA, **kwargs)
            assert res.status_code == 401
            assert res.json()["error"]["code"] == "UNAUTHORIZED"
            assert res.headers.get("cache-control") == "no-store"

        # 普通成员返回 403 FORBIDDEN
        for method in ("get", "put", "delete"):
            kwargs = {"json": {"mode": "unlimited"}} if method == "put" else {}
            res = await getattr(member, method)(SHARED_QUOTA, **kwargs)
            assert res.status_code == 403
            assert res.json()["error"]["code"] == "FORBIDDEN"

        # 管理员 API Key 返回 403 SESSION_REQUIRED
        for method in ("get", "put", "delete"):
            kwargs = {"json": {"mode": "unlimited"}} if method == "put" else {}
            res = await getattr(anon, method)(
                SHARED_QUOTA, headers=auth_header(admin_key), **kwargs
            )
            assert res.status_code == 403
            assert res.json()["error"]["code"] == "SESSION_REQUIRED"

        # 缺失或非法 Origin 写请求返回 403 CSRF_REJECTED
        for bad_headers in ({}, {"Origin": "https://evil.example.test"}):
            async with new_client() as csrf_client:
                csrf_client.cookies.update(admin.cookies)
                csrf_client.headers.clear()
                csrf_client.headers.update(bad_headers)
                put_res = await csrf_client.put(SHARED_QUOTA, json={"mode": "unlimited"})
                assert put_res.status_code == 403
                assert put_res.json()["error"]["code"] == "CSRF_REJECTED"
                del_res = await csrf_client.delete(SHARED_QUOTA)
                assert del_res.status_code == 403
                assert del_res.json()["error"]["code"] == "CSRF_REJECTED"

        # 初始回退环境变量（默认 2,000,000，默认时区 Asia/Shanghai）
        initial = await admin.get(SHARED_QUOTA)
        assert initial.status_code == 200
        assert initial.headers.get("cache-control") == "no-store"
        now_utc = datetime.now(UTC)
        today_utc = now_utc.date().isoformat()
        today_quota = now_utc.astimezone(ZoneInfo(DEFAULT_QUOTA_TIMEZONE)).date().isoformat()
        assert initial.json() == {
            "mode": "limited",
            "daily_token_quota": 2_000_000,
            "used_today": 0,
            "usage_date": today_quota,
            "timezone": DEFAULT_QUOTA_TIMEZONE,
            "usage_date_utc": today_utc,
            "source": "environment",
            "env_default_mode": "limited",
            "env_default_quota": 2_000_000,
            "updated_at": None,
            "updated_by": None,
        }

        # 环境变量为 0 且无 DB 记录时反映为 disabled
        app.state.settings.coranto_shared_daily_token_quota = 0
        env_zero = await admin.get(SHARED_QUOTA)
        assert env_zero.status_code == 200
        assert env_zero.json() == {
            "mode": "disabled",
            "daily_token_quota": 0,
            "used_today": 0,
            "usage_date": today_quota,
            "timezone": DEFAULT_QUOTA_TIMEZONE,
            "usage_date_utc": today_utc,
            "source": "environment",
            "env_default_mode": "disabled",
            "env_default_quota": 0,
            "updated_at": None,
            "updated_by": None,
        }
        app.state.settings.coranto_shared_daily_token_quota = 2_000_000

        # 422 参数与跨字段严格校验
        invalid_payloads = [
            {"mode": "limited"},
            {"mode": "limited", "daily_token_quota": None},
            {"mode": "limited", "daily_token_quota": 0},
            {"mode": "limited", "daily_token_quota": -5},
            {"mode": "limited", "daily_token_quota": MAX_SHARED_QUOTA + 1},
            {"mode": "limited", "daily_token_quota": True},
            {"mode": "limited", "daily_token_quota": False},
            {"mode": "limited", "daily_token_quota": "1000"},
            {"mode": "limited", "daily_token_quota": 1.5},
            {"mode": "limited", "daily_token_quota": 1.0},
            {"mode": "unlimited", "daily_token_quota": 0},
            {"mode": "unlimited", "daily_token_quota": 500},
            {"mode": "disabled", "daily_token_quota": 1},
            {"mode": "disabled", "daily_token_quota": 100},
            {"mode": "unknown", "daily_token_quota": 100},
            {"mode": "unlimited", "extra": "unexpected"},
        ]
        for payload in invalid_payloads:
            bad = await admin.put(SHARED_QUOTA, json=payload)
            assert bad.status_code == 422, payload
            body = bad.json()["error"]
            assert body["code"] == "VALIDATION_ERROR", payload
            if (
                payload.get("mode") in ("limited", "unlimited", "disabled")
                and "extra" not in payload
            ):
                assert "daily_token_quota" in body["details"].get("fields", {}), payload

        # 正常保存三种模式与边界值
        saved = await admin.put(
            SHARED_QUOTA, json={"mode": "limited", "daily_token_quota": 500_000}
        )
        assert saved.status_code == 200
        assert saved.headers.get("cache-control") == "no-store"
        saved_body = saved.json()
        assert saved_body["mode"] == "limited"
        assert saved_body["daily_token_quota"] == 500_000
        assert saved_body["source"] == "database"
        assert saved_body["updated_at"] is not None
        assert saved_body["updated_by"] == {
            "id": admin_me["id"],
            "display_name": admin_me["display_name"],
            "username": admin_me["username"],
        }

        max_ok = await admin.put(
            SHARED_QUOTA, json={"mode": "limited", "daily_token_quota": MAX_SHARED_QUOTA}
        )
        assert max_ok.status_code == 200
        assert max_ok.json()["daily_token_quota"] == MAX_SHARED_QUOTA

        # 同值重复 PUT 显式刷新 updated_at
        first_updated_at = max_ok.json()["updated_at"]
        await asyncio.sleep(0.02)
        same_put = await admin.put(
            SHARED_QUOTA, json={"mode": "limited", "daily_token_quota": MAX_SHARED_QUOTA}
        )
        assert same_put.status_code == 200
        assert datetime.fromisoformat(same_put.json()["updated_at"]) > datetime.fromisoformat(
            first_updated_at
        )

        # 不限与暂停模式（含 null/省略/0）
        for payload, expected_mode, expected_quota in (
            ({"mode": "unlimited"}, "unlimited", None),
            ({"mode": "unlimited", "daily_token_quota": None}, "unlimited", None),
            ({"mode": "disabled"}, "disabled", 0),
            ({"mode": "disabled", "daily_token_quota": 0}, "disabled", 0),
        ):
            res = await admin.put(SHARED_QUOTA, json=payload)
            assert res.status_code == 200
            assert res.json()["mode"] == expected_mode
            assert res.json()["daily_token_quota"] == expected_quota
            assert res.json()["source"] == "database"

        # system-settings 100% 向后兼容且与 shared_daily_token_quota 隔离
        patch_sys = await admin.patch(SYSTEM_SETTINGS, json={"auto_enrich_enabled": False})
        assert patch_sys.status_code == 200
        assert patch_sys.json() == {"auto_enrich_enabled": False}
        assert (await admin.get(SHARED_QUOTA)).json()["mode"] == "disabled"
        assert (await admin.get(SHARED_QUOTA)).json()["source"] == "database"

        # 操作人账号被删除后优雅回退 updated_by=null
        created_admin2 = await admin.post(
            USERS,
            json={
                "email": "admin2@example.com",
                "username": "admin2",
                "display_name": "轮值管理员",
                "password": "second-admin-password",
                "role": "admin",
            },
        )
        assert created_admin2.status_code == 201
        admin2_id = UUID(created_admin2.json()["id"])
        login2 = await second_admin.post(
            f"{AUTH}/login",
            json={"identifier": "admin2", "password": "second-admin-password"},
        )
        assert login2.status_code == 200
        by_admin2 = await second_admin.put(
            SHARED_QUOTA, json={"mode": "limited", "daily_token_quota": 888_000}
        )
        assert by_admin2.status_code == 200
        assert by_admin2.json()["updated_by"]["username"] == "admin2"

        async with app.state.sessions() as db:
            await db.execute(delete(User).where(User.id == admin2_id))
            await db.commit()

        after_delete = await admin.get(SHARED_QUOTA)
        assert after_delete.status_code == 200
        assert after_delete.json()["source"] == "database"
        assert after_delete.json()["daily_token_quota"] == 888_000
        assert after_delete.json()["updated_by"] is None

        # 并发写/重置串行化不报错，且 DELETE 幂等并保留 ai_enrichment 配置
        concurrent_results = await asyncio.gather(
            admin.put(SHARED_QUOTA, json={"mode": "limited", "daily_token_quota": 123_456}),
            admin.put(SHARED_QUOTA, json={"mode": "unlimited", "daily_token_quota": None}),
            admin.delete(SHARED_QUOTA),
        )
        assert all(r.status_code == 200 for r in concurrent_results)

        reset1 = await admin.delete(SHARED_QUOTA)
        assert reset1.status_code == 200
        assert reset1.headers.get("cache-control") == "no-store"
        assert reset1.json()["source"] == "environment"
        assert reset1.json()["daily_token_quota"] == 2_000_000
        assert reset1.json()["updated_at"] is None
        assert reset1.json()["updated_by"] is None

        # 再次 DELETE 幂等
        reset2 = await admin.delete(SHARED_QUOTA)
        assert reset2.status_code == 200
        assert reset2.json()["source"] == "environment"
        # ai_enrichment 未受影响
        assert (await admin.get(SYSTEM_SETTINGS)).json() == {"auto_enrich_enabled": False}
        async with app.state.sessions() as db:
            assert await db.get(SystemSetting, SHARED_QUOTA_KEY) is None


async def test_shared_quota_live_effect_across_processes_and_worker_jobs(
    app, new_client, model_server, rss_network, worker_queue
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await configure(admin, model_server)
        await configure_embedding(admin, model_server)

        # 独立 Settings 副本，模拟另一进程（如未重启的 Worker / 另一 Backend 实例）
        worker_settings_snapshot = app.state.settings.model_copy(
            update={"coranto_shared_daily_token_quota": 2_000_000}
        )
        shared_charge = Charge(
            provider_id=None,
            model_name="fixture-light",
            task_type="enrich",
            model_tier="light",
            user_id=None,
        )

        # 1. 页面切至暂停后，不重启且未修改 worker_settings_snapshot，独立 Quota 与 Worker 立即拦截
        paused = await admin.put(SHARED_QUOTA, json={"mode": "disabled", "daily_token_quota": 0})
        assert paused.status_code == 200
        fresh_quota = Quota(app.state.sessions, worker_settings_snapshot)
        with pytest.raises(AppError) as paused_err:
            await fresh_quota.check(shared_charge)
        assert paused_err.value.status == 429
        assert paused_err.value.code == "QUOTA_EXCEEDED"
        assert paused_err.value.message == PAUSE_MESSAGE
        assert paused_err.value.details == {"daily_quota": 0, "used_today": 0}

        # 新共享信息源入库触发的后台摘要与向量化均被暂停拦截
        assert (await admin.post(SOURCES, json=rss())).status_code == 201
        await drain(app, worker_queue)
        assert model_server.calls == {}
        assert model_server.embedding_requests == []
        (article,) = (await admin.get(ARTICLES)).json()["items"]
        article_path = f"{ARTICLES}/{article['id']}"
        detail = (await admin.get(article_path)).json()
        assert detail["enrichment"]["status"] == "failed"
        assert detail["enrichment"]["error_code"] == "QUOTA_EXCEEDED"
        assert detail["enrichment"]["error_message"] == PAUSE_MESSAGE

        # 2. 页面调高为按日限额 23（刚好够一次摘要，之后预算用尽）：失败重试立即可执行
        raised = await admin.put(SHARED_QUOTA, json={"mode": "limited", "daily_token_quota": 23})
        assert raised.status_code == 200
        retry = await admin.post(
            f"{article_path}/enrichment/retry",
            json={"failure_version": detail["enrichment"]["failure_version"]},
        )
        assert retry.status_code == 202
        await drain(app, worker_queue)
        assert model_server.calls == {"enrich": 1}
        after_retry = (await admin.get(article_path)).json()
        assert after_retry["enrichment"]["status"] == "completed"

        # 此时今日已用 23 / 23，独立 Quota 立即返回「已用尽」（而非暂停文案）
        quota_after_use = Quota(app.state.sessions, worker_settings_snapshot)
        with pytest.raises(AppError) as exhausted_err:
            await quota_after_use.check(shared_charge)
        assert exhausted_err.value.status == 429
        assert exhausted_err.value.code == "QUOTA_EXCEEDED"
        assert exhausted_err.value.message == EXHAUSTED_MESSAGE
        assert exhausted_err.value.details == {"daily_quota": 23, "used_today": 23}

        view_after_use = (await admin.get(SHARED_QUOTA)).json()
        assert view_after_use["used_today"] == 23
        assert view_after_use["daily_token_quota"] == 23

        # 3. 切为不限模式：后续新共享源摘要与向量化免重启立即恢复执行
        unlimited = await admin.put(
            SHARED_QUOTA, json={"mode": "unlimited", "daily_token_quota": None}
        )
        assert unlimited.status_code == 200
        assert (await admin.post(SOURCES, json=rss("atom.xml"))).status_code == 201
        await drain(app, worker_queue)
        assert model_server.calls == {"enrich": 2}
        assert len(model_server.embedding_requests) == 1
        async with app.state.sessions() as db:
            completed_embeds = await db.scalar(
                select(func.count())
                .select_from(Article)
                .where(Article.embedding_status == "completed")
            )
            assert completed_embeds == 1

        # 4. 恢复环境变量默认：立即回退到环境变量（设为 0 验证立即拦截）
        zero_env_settings = app.state.settings.model_copy(
            update={"coranto_shared_daily_token_quota": 0}
        )
        app.state.settings.coranto_shared_daily_token_quota = 0
        restored = await admin.delete(SHARED_QUOTA)
        assert restored.status_code == 200
        assert restored.json()["source"] == "environment"
        assert restored.json()["mode"] == "disabled"
        with pytest.raises(AppError) as fallback_err:
            await Quota(app.state.sessions, zero_env_settings).check(shared_charge)
        assert fallback_err.value.code == "QUOTA_EXCEEDED"
        assert fallback_err.value.message == PAUSE_MESSAGE


async def test_shared_quota_inflight_reservations_unlimited_logging_and_cli_call_limit(
    app, new_client
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        # 创建原生 CLI 服务（每日调用次数上限 1）
        cli_provider_res = await admin.post(
            PROVIDERS,
            json={
                "name": "cli-shared-quota",
                "provider_type": "cli_native",
                "cli_engine": "codex",
                "light_model": "codex-light",
                "reasoning_model": "codex-reason",
                "is_default": True,
                "cli_config": {"daily_call_limit": 1},
            },
        )
        assert cli_provider_res.status_code == 201, cli_provider_res.text
        cli_provider_id = UUID(cli_provider_res.json()["id"])

        http_charge = Charge(
            provider_id=None,
            model_name="fixture-light",
            task_type="enrich",
            model_tier="light",
            user_id=None,
        )
        cli_charge = Charge(
            provider_id=cli_provider_id,
            model_name="codex-light",
            task_type="enrich",
            model_tier="light",
            user_id=None,
            cli_native=True,
        )

        # 1. 按日限额下获取在途 reservation；随后暂停，新请求被拦，在途任务正常结算不泄露预留
        assert (
            await admin.put(SHARED_QUOTA, json={"mode": "limited", "daily_token_quota": 1_000})
        ).status_code == 200
        quota_a = Quota(app.state.sessions, app.state.settings)
        inflight_finish = await quota_a.reserve(http_charge, estimate=200)
        inflight_release = await quota_a.reserve(http_charge, estimate=200)
        assert inflight_finish is not None and inflight_release is not None

        assert (
            await admin.put(SHARED_QUOTA, json={"mode": "disabled", "daily_token_quota": 0})
        ).status_code == 200

        # 后续新 check / reserve 立即拦截
        quota_b = Quota(app.state.sessions, app.state.settings)
        with pytest.raises(AppError) as blocked:
            await quota_b.reserve(http_charge, estimate=10)
        assert blocked.value.code == "QUOTA_EXCEEDED"
        assert blocked.value.message == PAUSE_MESSAGE

        # 在途任务正常 finish / release，释放全部预留且保留历史用量记录
        await quota_a.finish(http_charge, inflight_finish, "ok", Tokens(30, 20, 50), 120)
        await quota_a.release(http_charge, inflight_release)
        async with app.state.sessions() as db:
            remaining_res = await db.scalar(select(func.count()).select_from(LLMQuotaReservation))
            assert remaining_res == 0

        # 2. 切为不限模式：不受旧预留阻塞、照常写 LLMUsageLog，且保留 cli_native 调用上限
        async with app.state.sessions() as db:
            db.add(
                LLMQuotaReservation(
                    budget_key="llm:system_shared",
                    tokens=999_999,
                    expires_at=datetime.now(UTC) + timedelta(minutes=5),
                )
            )
            await db.commit()

        assert (
            await admin.put(SHARED_QUOTA, json={"mode": "unlimited", "daily_token_quota": None})
        ).status_code == 200

        # HTTP 共享调用：不创建 LLMQuotaReservation、不受旧预留阻塞、正常落库 LLMUsageLog
        http_res = await quota_b.reserve(http_charge, estimate=500)
        assert http_res is None
        await quota_b.finish(http_charge, None, "ok", Tokens(40, 10, 50), 80)

        view = (await admin.get(SHARED_QUOTA)).json()
        assert view["mode"] == "unlimited"
        assert view["used_today"] == 100

        # 原生 CLI 共享调用：跳过 Token 预留，但仍走 running 预登记与 daily_call_limit 限流
        cli_res = await quota_b.reserve(cli_charge, estimate=500)
        assert cli_res is not None
        with pytest.raises(AppError) as cli_limit_err:
            await quota_b.reserve(cli_charge, estimate=500)
        assert cli_limit_err.value.status == 429
        assert cli_limit_err.value.code == "PROVIDER_CALL_LIMIT_EXCEEDED"

        await quota_b.finish(cli_charge, cli_res, "ok", Tokens(25, 15, 40), 90)
        async with app.state.sessions() as db:
            cli_logs = (
                await db.scalars(
                    select(LLMUsageLog)
                    .where(LLMUsageLog.provider_id == cli_provider_id)
                    .order_by(LLMUsageLog.created_at.asc(), LLMUsageLog.id.asc())
                )
            ).all()
            assert [(row.status, row.total_tokens) for row in cli_logs] == [
                ("ok", 40),
                ("quota_blocked", 0),
            ]
        assert (await admin.get(SHARED_QUOTA)).json()["used_today"] == 140
