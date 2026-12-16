import asyncio
from datetime import UTC, date, datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import delete, select
from uuid6 import uuid7

from app.core import timezone as tz_core
from app.core.errors import AppError
from app.core.timezone import DEFAULT_QUOTA_TIMEZONE, local_day_end_utc, local_day_start_utc
from app.models.accounts import User
from app.models.providers import LLMUsageLog, SystemSetting
from app.services.ai.quota import Charge, Quota
from app.services.system_settings_service import (
    QUOTA_TIMEZONE_KEY,
    SHARED_QUOTA_KEY,
    set_quota_timezone,
)
from tests.integration.test_accounts import AUTH, USERS
from tests.integration.test_api_keys import auth_header, make_key
from tests.integration.test_reader import PROVIDERS, USAGE
from tests.integration.test_shared_quota import SHARED_QUOTA, SYSTEM_SETTINGS
from tests.integration.test_sources import accounts

QUOTA_TIMEZONE = "/api/v1/admin/quota-timezone"


async def _insert_usage_log(
    app,
    *,
    created_at: datetime,
    billed_scope: str,
    user_id: UUID | None = None,
    provider_id: UUID | None = None,
    task_type: str = "enrich",
    model_tier: str = "light",
    total_tokens: int = 100,
    status: str = "ok",
) -> UUID:
    log_id = uuid7()
    async with app.state.sessions() as db:
        db.add(
            LLMUsageLog(
                id=log_id,
                user_id=user_id,
                billed_scope=billed_scope,
                provider_id=provider_id,
                task_type=task_type,
                model_tier=model_tier,
                model_name="fixture-light",
                prompt_tokens=total_tokens,
                completion_tokens=0,
                total_tokens=total_tokens,
                status=status,
                created_at=created_at,
            )
        )
        await db.commit()
    return log_id


async def test_quota_timezone_permissions_csrf_validation_pg_check_deleted_operator_and_compat(
    app, new_client, monkeypatch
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

        # 未登录 401 UNAUTHORIZED + Cache-Control: no-store
        for method in ("get", "put", "delete"):
            kwargs = {"json": {"timezone": "UTC"}} if method == "put" else {}
            res = await getattr(anon, method)(QUOTA_TIMEZONE, **kwargs)
            assert res.status_code == 401
            assert res.json()["error"]["code"] == "UNAUTHORIZED"
            assert res.headers.get("cache-control") == "no-store"

        # 普通成员 403 FORBIDDEN
        for method in ("get", "put", "delete"):
            kwargs = {"json": {"timezone": "UTC"}} if method == "put" else {}
            res = await getattr(member, method)(QUOTA_TIMEZONE, **kwargs)
            assert res.status_code == 403
            assert res.json()["error"]["code"] == "FORBIDDEN"

        # 管理员 API Key 403 SESSION_REQUIRED
        for method in ("get", "put", "delete"):
            kwargs = {"json": {"timezone": "UTC"}} if method == "put" else {}
            res = await getattr(anon, method)(
                QUOTA_TIMEZONE, headers=auth_header(admin_key), **kwargs
            )
            assert res.status_code == 403
            assert res.json()["error"]["code"] == "SESSION_REQUIRED"

        # 缺失或非法 Origin 写请求 403 CSRF_REJECTED
        for bad_headers in ({}, {"Origin": "https://evil.example.test"}):
            async with new_client() as csrf_client:
                csrf_client.cookies.update(admin.cookies)
                csrf_client.headers.clear()
                csrf_client.headers.update(bad_headers)
                put_res = await csrf_client.put(QUOTA_TIMEZONE, json={"timezone": "UTC"})
                assert put_res.status_code == 403
                assert put_res.json()["error"]["code"] == "CSRF_REJECTED"
                del_res = await csrf_client.delete(QUOTA_TIMEZONE)
                assert del_res.status_code == 403
                assert del_res.json()["error"]["code"] == "CSRF_REJECTED"

        # 环境变量优先级：CORANTO_QUOTA_TIMEZONE > TZ > Asia/Shanghai
        app.state.settings.coranto_quota_timezone = ""
        app.state.settings.tz = ""
        default_res = await admin.get(QUOTA_TIMEZONE)
        assert default_res.status_code == 200
        assert default_res.headers.get("cache-control") == "no-store"
        default_body = default_res.json()
        assert default_body["timezone"] == DEFAULT_QUOTA_TIMEZONE
        assert default_body["utc_offset"] == "+08:00"
        assert default_body["source"] == "environment"
        assert default_body["env_default_timezone"] == DEFAULT_QUOTA_TIMEZONE
        assert default_body["updated_at"] is None
        assert default_body["updated_by"] is None

        app.state.settings.tz = "Europe/London"
        tz_fallback = (await admin.get(QUOTA_TIMEZONE)).json()
        assert tz_fallback["timezone"] == "Europe/London"
        assert tz_fallback["env_default_timezone"] == "Europe/London"
        assert tz_fallback["source"] == "environment"

        app.state.settings.coranto_quota_timezone = "Asia/Tokyo"
        explicit_env = (await admin.get(QUOTA_TIMEZONE)).json()
        assert explicit_env["timezone"] == "Asia/Tokyo"
        assert explicit_env["utc_offset"] == "+09:00"
        assert explicit_env["env_default_timezone"] == "Asia/Tokyo"
        app.state.settings.coranto_quota_timezone = ""
        app.state.settings.tz = ""

        # 422 严格校验：非法 IANA、偏移、缩写、小写、超长、类型错误、extra 字段
        invalid_payloads = [
            {},
            {"timezone": ""},
            {"timezone": "   "},
            {"timezone": "+08:00"},
            {"timezone": "UTC+8"},
            {"timezone": "GMT+8"},
            {"timezone": "Etc/GMT+8"},
            {"timezone": "CST"},
            {"timezone": "EST"},
            {"timezone": "PST"},
            {"timezone": "CET"},
            {"timezone": "GMT"},
            {"timezone": "PRC"},
            {"timezone": "asia/shanghai"},
            {"timezone": "localtime"},
            {"timezone": "Factory"},
            {"timezone": "posix/Asia/Shanghai"},
            {"timezone": "right/Asia/Shanghai"},
            {"timezone": "Mars/Phobos"},
            {"timezone": "A" * 65},
            {"timezone": 8},
            {"timezone": True},
            {"timezone": "UTC", "extra": "unexpected"},
        ]
        for payload in invalid_payloads:
            bad = await admin.put(QUOTA_TIMEZONE, json=payload)
            assert bad.status_code == 422, payload
            body = bad.json()["error"]
            assert body["code"] == "VALIDATION_ERROR", payload
            if "extra" not in payload:
                assert "timezone" in body["details"].get("fields", {}), payload

        # PostgreSQL pg_timezone_names 双向校验：模拟 PG 未识别的时区名返回 422
        from app.services import system_settings_service as settings_svc

        orig_validate = settings_svc.validate_quota_timezone_update
        monkeypatch.setattr(
            settings_svc,
            "validate_quota_timezone_update",
            lambda data: "Asia/Not_In_Postgres_TZ",
        )
        pg_bad = await admin.put(QUOTA_TIMEZONE, json={"timezone": "Asia/Shanghai"})
        assert pg_bad.status_code == 422
        assert pg_bad.json()["error"]["code"] == "VALIDATION_ERROR"
        assert "timezone" in pg_bad.json()["error"]["details"].get("fields", {})
        monkeypatch.setattr(settings_svc, "validate_quota_timezone_update", orig_validate)

        # 正常保存并刷新 updated_at
        saved = await admin.put(QUOTA_TIMEZONE, json={"timezone": "  America/New_York  "})
        assert saved.status_code == 200
        assert saved.headers.get("cache-control") == "no-store"
        saved_body = saved.json()
        assert saved_body["timezone"] == "America/New_York"
        assert saved_body["utc_offset"] in ("-05:00", "-04:00")
        assert saved_body["source"] == "database"
        assert saved_body["updated_at"] is not None
        assert saved_body["updated_by"] == {
            "id": admin_me["id"],
            "display_name": admin_me["display_name"],
            "username": admin_me["username"],
        }

        first_updated_at = saved_body["updated_at"]
        await asyncio.sleep(0.02)
        same_put = await admin.put(QUOTA_TIMEZONE, json={"timezone": "America/New_York"})
        assert same_put.status_code == 200
        assert datetime.fromisoformat(same_put.json()["updated_at"]) > datetime.fromisoformat(
            first_updated_at
        )

        # 与 system-settings 及 shared-quota 完全隔离
        patch_sys = await admin.patch(SYSTEM_SETTINGS, json={"auto_enrich_enabled": False})
        assert patch_sys.status_code == 200
        assert patch_sys.json() == {"auto_enrich_enabled": False}
        assert (
            await admin.put(SHARED_QUOTA, json={"mode": "limited", "daily_token_quota": 500_000})
        ).status_code == 200
        assert (await admin.get(QUOTA_TIMEZONE)).json()["timezone"] == "America/New_York"

        # 操作人删除后优雅回退 updated_by=null
        created_admin2 = await admin.post(
            USERS,
            json={
                "email": "tz-admin2@example.com",
                "username": "tzadmin2",
                "display_name": "时区管理员",
                "password": "second-admin-password",
                "role": "admin",
            },
        )
        assert created_admin2.status_code == 201
        admin2_id = UUID(created_admin2.json()["id"])
        assert (
            await second_admin.post(
                f"{AUTH}/login",
                json={"identifier": "tzadmin2", "password": "second-admin-password"},
            )
        ).status_code == 200
        by_admin2 = await second_admin.put(QUOTA_TIMEZONE, json={"timezone": "Europe/London"})
        assert by_admin2.status_code == 200
        assert by_admin2.json()["updated_by"]["username"] == "tzadmin2"

        async with app.state.sessions() as db:
            await db.execute(delete(User).where(User.id == admin2_id))
            await db.commit()

        after_delete = await admin.get(QUOTA_TIMEZONE)
        assert after_delete.status_code == 200
        assert after_delete.json()["source"] == "database"
        assert after_delete.json()["timezone"] == "Europe/London"
        assert after_delete.json()["updated_by"] is None

        # 并发写/重置串行化，且 DELETE 幂等并保留其他 system_settings 键
        concurrent_results = await asyncio.gather(
            admin.put(QUOTA_TIMEZONE, json={"timezone": "Asia/Tokyo"}),
            admin.put(QUOTA_TIMEZONE, json={"timezone": "UTC"}),
            admin.delete(QUOTA_TIMEZONE),
        )
        assert all(r.status_code == 200 for r in concurrent_results)

        reset1 = await admin.delete(QUOTA_TIMEZONE)
        assert reset1.status_code == 200
        assert reset1.headers.get("cache-control") == "no-store"
        assert reset1.json()["source"] == "environment"
        assert reset1.json()["timezone"] == DEFAULT_QUOTA_TIMEZONE
        assert reset1.json()["updated_at"] is None
        assert reset1.json()["updated_by"] is None

        reset2 = await admin.delete(QUOTA_TIMEZONE)
        assert reset2.status_code == 200
        assert reset2.json()["source"] == "environment"

        assert (await admin.get(SYSTEM_SETTINGS)).json() == {"auto_enrich_enabled": False}
        assert (await admin.get(SHARED_QUOTA)).json()["source"] == "database"
        async with app.state.sessions() as db:
            assert await db.get(SystemSetting, QUOTA_TIMEZONE_KEY) is None
            assert await db.get(SystemSetting, SHARED_QUOTA_KEY) is not None
            assert callable(set_quota_timezone)


async def test_quota_timezone_beijing_00_08_window_five_surfaces_and_multiprocess_live_switch(
    app, new_client, monkeypatch
):
    # 固定时刻：UTC 2026-06-15 18:30:00 = 北京时间 2026-06-16 02:30:00（关键 00:00–07:59 窗口）
    fixed_now = datetime(2026, 6, 15, 18, 30, 0, tzinfo=UTC)
    monkeypatch.setattr(tz_core, "utc_now", lambda: fixed_now)

    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        member_id = UUID((await member.get(f"{AUTH}/me")).json()["id"])

        cli_res = await admin.post(
            PROVIDERS,
            json={
                "name": "cli-tz-window",
                "provider_type": "cli_native",
                "cli_engine": "codex",
                "light_model": "codex-light",
                "reasoning_model": "codex-reason",
                "is_default": True,
                "cli_config": {"daily_call_limit": 1},
            },
        )
        assert cli_res.status_code == 201, cli_res.text
        cli_provider_id = UUID(cli_res.json()["id"])

        # 写入跨越北京午夜（2026-06-15T16:00:00Z）的 6 条记录：
        # 前 3 条在 UTC 2026-06-15 15:xx（北京时间 2026-06-15 23:xx，昨日）
        # 后 3 条在 UTC 2026-06-15 17:xx（北京时间 2026-06-16 01:xx，今日）
        t_bj_yesterday_user = datetime(2026, 6, 15, 15, 10, 0, tzinfo=UTC)
        t_bj_today_user = datetime(2026, 6, 15, 17, 10, 0, tzinfo=UTC)
        t_bj_yesterday_shared = datetime(2026, 6, 15, 15, 20, 0, tzinfo=UTC)
        t_bj_today_shared = datetime(2026, 6, 15, 17, 20, 0, tzinfo=UTC)
        t_bj_yesterday_cli = datetime(2026, 6, 15, 15, 30, 0, tzinfo=UTC)
        t_bj_today_cli = datetime(2026, 6, 15, 17, 30, 0, tzinfo=UTC)

        log_ids = [
            await _insert_usage_log(
                app,
                created_at=t_bj_yesterday_user,
                billed_scope="user",
                user_id=member_id,
                total_tokens=400,
            ),
            await _insert_usage_log(
                app,
                created_at=t_bj_today_user,
                billed_scope="user",
                user_id=member_id,
                total_tokens=600,
            ),
            await _insert_usage_log(
                app,
                created_at=t_bj_yesterday_shared,
                billed_scope="system_shared",
                total_tokens=300,
            ),
            await _insert_usage_log(
                app,
                created_at=t_bj_today_shared,
                billed_scope="system_shared",
                total_tokens=700,
            ),
            await _insert_usage_log(
                app,
                created_at=t_bj_yesterday_cli,
                billed_scope="system_shared",
                provider_id=cli_provider_id,
                total_tokens=50,
            ),
            await _insert_usage_log(
                app,
                created_at=t_bj_today_cli,
                billed_scope="system_shared",
                provider_id=cli_provider_id,
                total_tokens=50,
            ),
        ]

        # 独立 Settings 快照模拟另一进程（如未重启的 Worker）
        worker_settings = app.state.settings.model_copy(
            update={"coranto_quota_timezone": "", "tz": ""}
        )
        worker_quota = Quota(app.state.sessions, worker_settings)

        # === 场景 A：默认 Asia/Shanghai（今日为 2026-06-16）===
        # 1. 个人日配额 used_today = 600，限额设为 600 触发 429
        assert (
            await admin.patch(f"{USERS}/{member_id}", json={"daily_token_quota": 600})
        ).status_code == 200
        assert (await member.get(f"{AUTH}/me")).json()["used_today"] == 600
        users_items = (await admin.get(USERS)).json()["items"]
        assert next(u for u in users_items if u["id"] == str(member_id))["used_today"] == 600
        user_charge = Charge(
            provider_id=None,
            model_name="fixture-light",
            task_type="translate_full",
            model_tier="light",
            user_id=member_id,
        )
        with pytest.raises(AppError) as user_blocked:
            await worker_quota.check(user_charge)
        assert user_blocked.value.status == 429
        assert user_blocked.value.details == {"daily_quota": 600, "used_today": 600}

        # 2. 共享加工日配额 used_today = 700 + 50 = 750，限额设为 750 触发 429
        shared_view = (
            await admin.put(SHARED_QUOTA, json={"mode": "limited", "daily_token_quota": 750})
        ).json()
        assert shared_view["used_today"] == 750
        assert shared_view["usage_date"] == "2026-06-16"
        assert shared_view["timezone"] == "Asia/Shanghai"
        assert shared_view["usage_date_utc"] == "2026-06-15"
        shared_charge = Charge(
            provider_id=None,
            model_name="fixture-light",
            task_type="enrich",
            model_tier="light",
            user_id=None,
        )
        with pytest.raises(AppError) as shared_blocked:
            await worker_quota.check(shared_charge)
        assert shared_blocked.value.status == 429
        assert shared_blocked.value.details == {"daily_quota": 750, "used_today": 750}

        # 3. 原生 CLI 每日调用上限：北京时间今日已有 1 次调用，上限 1 立即拦截
        assert (
            await admin.put(SHARED_QUOTA, json={"mode": "unlimited", "daily_token_quota": None})
        ).status_code == 200
        cli_charge = Charge(
            provider_id=cli_provider_id,
            model_name="codex-light",
            task_type="enrich",
            model_tier="light",
            user_id=None,
            cli_native=True,
        )
        with pytest.raises(AppError) as cli_blocked:
            await worker_quota.reserve(cli_charge, estimate=10)
        assert cli_blocked.value.status == 429
        assert cli_blocked.value.code == "PROVIDER_CALL_LIMIT_EXCEEDED"

        # 4 & 5. Token 用量审计按日筛选与 groups[].day 与配额 100% 一致
        # 清理上面的 quota_blocked 记录，保持断言聚焦 6 条原始样本
        async with app.state.sessions() as db:
            await db.execute(delete(LLMUsageLog).where(LLMUsageLog.status == "quota_blocked"))
            await db.commit()

        bj_today = (
            await admin.get(USAGE, params={"date_from": "2026-06-16", "date_to": "2026-06-16"})
        ).json()
        assert bj_today["timezone"] == "Asia/Shanghai"
        assert bj_today["usage_date"] == "2026-06-16"
        assert bj_today["summary"]["total_tokens"] == 600 + 700 + 50
        assert bj_today["total"] == 3
        assert {g["day"] for g in bj_today["groups"]} == {"2026-06-16"}

        bj_yesterday = (
            await admin.get(USAGE, params={"date_from": "2026-06-15", "date_to": "2026-06-15"})
        ).json()
        assert bj_yesterday["summary"]["total_tokens"] == 400 + 300 + 50
        assert bj_yesterday["total"] == 3
        assert {g["day"] for g in bj_yesterday["groups"]} == {"2026-06-15"}

        # === 场景 B：动态切至 UTC（免重启，不改 worker_settings）===
        switched_utc = await admin.put(QUOTA_TIMEZONE, json={"timezone": "UTC"})
        assert switched_utc.status_code == 200
        assert switched_utc.json()["usage_date"] == "2026-06-15"
        assert switched_utc.json()["utc_offset"] == "+00:00"

        # 独立进程 Quota 立即看到个人当日 1000（400+600）、共享当日 1100（300+700+50+50）
        assert (await member.get(f"{AUTH}/me")).json()["used_today"] == 1000
        shared_utc = (await admin.get(SHARED_QUOTA)).json()
        assert shared_utc["used_today"] == 1100
        assert shared_utc["usage_date"] == "2026-06-15"
        assert shared_utc["timezone"] == "UTC"
        assert shared_utc["usage_date_utc"] == "2026-06-15"

        # 将 CLI 每日上限调为 2：在 UTC 下已有 2 次（15:30 与 17:30），立即拦截
        assert (
            await admin.patch(
                f"{PROVIDERS}/{cli_provider_id}",
                json={"cli_config": {"daily_call_limit": 2}},
            )
        ).status_code == 200
        with pytest.raises(AppError) as cli_utc_blocked:
            await worker_quota.reserve(cli_charge, estimate=10)
        assert cli_utc_blocked.value.code == "PROVIDER_CALL_LIMIT_EXCEEDED"

        async with app.state.sessions() as db:
            await db.execute(delete(LLMUsageLog).where(LLMUsageLog.status == "quota_blocked"))
            await db.commit()

        utc_today = (
            await admin.get(USAGE, params={"date_from": "2026-06-15", "date_to": "2026-06-15"})
        ).json()
        assert utc_today["timezone"] == "UTC"
        assert utc_today["usage_date"] == "2026-06-15"
        assert utc_today["total"] == 6
        assert utc_today["summary"]["total_tokens"] == 2100
        assert {g["day"] for g in utc_today["groups"]} == {"2026-06-15"}

        # === 场景 C：再动态切至 America/New_York（UTC-4，6 条均属 2026-06-15）===
        switched_ny = await admin.put(QUOTA_TIMEZONE, json={"timezone": "America/New_York"})
        assert switched_ny.status_code == 200
        assert switched_ny.json()["utc_offset"] == "-04:00"
        assert switched_ny.json()["usage_date"] == "2026-06-15"
        ny_page = (
            await admin.get(USAGE, params={"date_from": "2026-06-15", "date_to": "2026-06-15"})
        ).json()
        assert ny_page["timezone"] == "America/New_York"
        assert ny_page["usage_date"] == "2026-06-15"
        assert ny_page["total"] == 6

        # 验证历史原始 created_at 未被篡改
        async with app.state.sessions() as db:
            rows = (await db.scalars(select(LLMUsageLog).where(LLMUsageLog.id.in_(log_ids)))).all()
            by_id = {row.id: row.created_at for row in rows}
            assert by_id[log_ids[0]] == t_bj_yesterday_user
            assert by_id[log_ids[1]] == t_bj_today_user
            assert by_id[log_ids[2]] == t_bj_yesterday_shared
            assert by_id[log_ids[3]] == t_bj_today_shared
            assert by_id[log_ids[4]] == t_bj_yesterday_cli
            assert by_id[log_ids[5]] == t_bj_today_cli


@pytest.mark.parametrize(
    ("tz_name", "dst_day"),
    [
        ("America/New_York", date(2026, 3, 8)),
        ("America/New_York", date(2026, 11, 1)),
        ("Europe/London", date(2026, 3, 29)),
        ("Europe/London", date(2026, 10, 25)),
        ("America/Havana", date(2025, 3, 9)),
    ],
)
async def test_quota_timezone_dst_boundaries_seamless_in_postgres(
    app, new_client, monkeypatch, tz_name: str, dst_day: date
):
    tz = ZoneInfo(tz_name)
    prev_day = dst_day - timedelta(days=1)
    next_day = dst_day + timedelta(days=1)
    start_utc = local_day_start_utc(dst_day, tz)
    end_utc = local_day_end_utc(dst_day, tz)
    assert start_utc is not None and end_utc is not None

    # 将“当前时刻”钉在 DST 转换日中段，检验 used_today 与审计筛选完全吻合
    mid_utc = start_utc + (end_utc - start_utc) / 2
    monkeypatch.setattr(tz_core, "utc_now", lambda: mid_utc)

    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        put_res = await admin.put(QUOTA_TIMEZONE, json={"timezone": tz_name})
        assert put_res.status_code == 200

        # 精确在边界前后 1 秒与转换日中段写入 5 条共享加工记录
        samples = [
            (start_utc - timedelta(seconds=1), 10, prev_day.isoformat()),
            (start_utc, 20, dst_day.isoformat()),
            (mid_utc, 30, dst_day.isoformat()),
            (end_utc - timedelta(seconds=1), 40, dst_day.isoformat()),
            (end_utc, 50, next_day.isoformat()),
        ]
        for ts, tokens, _ in samples:
            await _insert_usage_log(
                app, created_at=ts, billed_scope="system_shared", total_tokens=tokens
            )

        prev_res = (
            await admin.get(
                USAGE, params={"date_from": prev_day.isoformat(), "date_to": prev_day.isoformat()}
            )
        ).json()
        dst_res = (
            await admin.get(
                USAGE, params={"date_from": dst_day.isoformat(), "date_to": dst_day.isoformat()}
            )
        ).json()
        next_res = (
            await admin.get(
                USAGE, params={"date_from": next_day.isoformat(), "date_to": next_day.isoformat()}
            )
        ).json()

        # 连续三日严格无缝拼接、不重不漏
        prev_ids = {item["id"] for item in prev_res["items"]}
        dst_ids = {item["id"] for item in dst_res["items"]}
        next_ids = {item["id"] for item in next_res["items"]}
        assert prev_ids.isdisjoint(dst_ids)
        assert dst_ids.isdisjoint(next_ids)
        assert len(prev_ids | dst_ids | next_ids) == 5

        assert prev_res["summary"]["total_tokens"] == 10
        assert dst_res["summary"]["total_tokens"] == 20 + 30 + 40
        assert next_res["summary"]["total_tokens"] == 50

        # PostgreSQL groups[].day 与 Python 边界过滤 100% 吻合
        assert [g["day"] for g in prev_res["groups"]] == [prev_day.isoformat()]
        assert [g["day"] for g in dst_res["groups"]] == [dst_day.isoformat()]
        assert [g["day"] for g in next_res["groups"]] == [next_day.isoformat()]

        # shared-quota 的 used_today 与 DST 当日汇总完全一致
        shared_view = (await admin.get(SHARED_QUOTA)).json()
        assert shared_view["timezone"] == tz_name
        assert shared_view["usage_date"] == dst_day.isoformat()
        assert shared_view["used_today"] == 90


async def test_usage_page_extreme_date_bounds_no_overflow(app, new_client):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        # 默认 Asia/Shanghai（正偏移）下查询 0001-01-01 到 9999-12-31 不溢出
        res = await admin.get(USAGE, params={"date_from": "0001-01-01", "date_to": "9999-12-31"})
        assert res.status_code == 200
        assert res.json()["timezone"] == DEFAULT_QUOTA_TIMEZONE
        # 起止逆序仍返回 422 与原中文提示
        bad = await admin.get(USAGE, params={"date_from": "2026-12-20", "date_to": "2026-12-10"})
        assert bad.status_code == 422
        assert bad.json()["error"]["message"] == "开始日期须早于或等于结束日期。"
