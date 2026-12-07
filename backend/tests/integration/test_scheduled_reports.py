import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, update

from app.core.crypto import CredentialCipher, credential_aad
from app.models.accounts import User
from app.models.providers import LLMUsageLog
from app.models.schedules import (
    NotificationChannel,
    ReportDelivery,
    ReportSchedule,
    ReportScheduleRun,
)
from app.models.sources import Subscription
from app.workers.schedule_jobs import (
    deliver_report_job,
    poll_due_report_schedules_cron,
    recover_deliveries_cron,
    run_scheduled_report_job,
)
from tests.fixtures.notify_servers import HOOK_HOST, mock_webhook
from tests.fixtures.report_model import USAGE
from tests.fixtures.wall_data import article, source
from tests.integration.test_reader import configure
from tests.integration.test_reports import model  # noqa: F401
from tests.integration.test_sources import accounts

SCHEDULES = "/api/v1/report-schedules"
CHANNELS = "/api/v1/notification-channels"
DELIVERIES = "/api/v1/report-deliveries"
REPORTS = "/api/v1/reports"
CREDENTIALS = {
    "webhook_url": f"https://{HOOK_HOST}/fixture-private-path?token=opaque-credential-demo",
    "signing_secret": "fixture-notify-signature",
    "headers": {"Authorization": "Bearer mock-notify-header"},
}


async def create_channel(client, name="测试 Webhook", credentials=CREDENTIALS):
    response = await client.post(
        CHANNELS,
        json={
            "name": name,
            "channel_type": "generic_webhook",
            "credentials": credentials,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def context(app):
    return {
        "sessions": app.state.sessions,
        "settings": app.state.settings,
        "redis": app.state.redis,
    }


async def test_encrypted_credentials_no_echo_and_scoped_endpoints(app, new_client, monkeypatch):
    async with new_client() as admin, new_client() as member, mock_webhook(monkeypatch) as mock:
        await accounts(admin, member)
        a = await create_channel(admin)
        b = await create_channel(member)
        assert a["credential_configured"] and a["target_hint"] == f"{HOOK_HOST}/…"
        for client, owned, foreign in ((admin, a, b), (member, b, a)):
            listing = await client.get(CHANNELS)
            assert [item["id"] for item in listing.json()] == [owned["id"]]
            assert listing.headers["Cache-Control"] == "no-store"
            assert (await client.get(f"{CHANNELS}/{foreign['id']}")).status_code == 404
            assert (await client.post(f"{CHANNELS}/{foreign['id']}/test")).status_code == 404

        async with app.state.sessions() as db:
            record = await db.get(NotificationChannel, UUID(a["id"]))
            cipher = CredentialCipher.from_settings(app.state.settings)
            aad = credential_aad("notification_channels", record.id, "encrypted_credentials")
            assert b"fixture-private-path" in cipher.decrypt(record.encrypted_credentials, aad=aad)
            assert "fixture-private-path" not in record.encrypted_credentials

        kept = await admin.patch(
            f"{CHANNELS}/{a['id']}",
            json={
                "name": "已改名",
                "credentials": {"webhook_url": "", "signing_secret": ""},
            },
        )
        assert kept.status_code == 200
        assert kept.json()["credential_updated_at"] == a["credential_updated_at"]
        assert all(
            secret not in kept.text
            for secret in ["fixture-private-path", "mock-notify-header", "fixture-notify-signature"]
        )
        requests, replies = mock
        replies.append((403, "", b"echo-secret-fixture-body"))
        test_path = f"{CHANNELS}/{a['id']}/test"
        result = await admin.post(test_path)
        assert result.status_code == 502 and "echo-secret-fixture-body" not in result.text
        for _ in range(4):
            assert (await admin.post(test_path)).status_code == 200
        assert len(requests) == 5
        assert (await admin.post(test_path)).status_code == 429

        cleared = await admin.patch(f"{CHANNELS}/{a['id']}", json={"clear_credentials": True})
        assert cleared.status_code == 200 and not cleared.json()["credential_configured"]
        assert cleared.json()["target_hint"] == ""
        assert (await member.delete(f"{CHANNELS}/{a['id']}")).status_code == 404
        assert (await admin.delete(f"{CHANNELS}/{a['id']}")).status_code == 204


async def _seed_articles(app, when):
    async with app.state.sessions() as db:
        admin = await db.scalar(select(User).where(User.role == "admin"))
        member = await db.scalar(select(User).where(User.role == "member"))
        shared = source("公开采样源")
        private = source("会员私有源", owner=member.id)
        db.add_all([shared, private])
        await db.flush()
        db.add_all(
            [
                Subscription(user_id=admin.id, source_id=shared.id),
                Subscription(user_id=member.id, source_id=private.id),
                article(shared, "公开采样记录", when, published_at=when),
                article(private, "仅限会员的私有采样记录", when, published_at=when),
                article(
                    shared,
                    "已超出回看窗口",
                    when - timedelta(days=9),
                    published_at=when - timedelta(days=9),
                ),
            ]
        )
        await db.commit()
        return admin.id


async def test_scheduled_report_run_retries_and_user_scope(app, new_client, model, monkeypatch):  # noqa: F811
    ctx = context(app)
    slot = datetime.now(UTC) - timedelta(minutes=1)
    async with new_client() as admin, new_client() as member, mock_webhook(monkeypatch) as mock:
        await accounts(admin, member)
        await configure(admin, model)
        user_id = await _seed_articles(app, slot - timedelta(minutes=15))
        channel = await create_channel(admin)
        foreign = await create_channel(member, name="他人的通道")
        data = {
            "name": "公开采样日报",
            "schedule_type": "cron",
            "schedule_config": {"expression": "0 8 * * *"},
            "timezone": "Asia/Shanghai",
            "channel_ids": [channel["id"]],
            "filter_config": {"q": "采样", "date_field": "published_at", "dedupe_clusters": True},
        }
        for patch in (
            {"timezone": "No/Such_Zone"},
            {"schedule_config": {"expression": "*/15 * * * *"}},
            {"channel_ids": [foreign["id"]]},
        ):
            assert (await admin.post(SCHEDULES, json={**data, **patch})).status_code == 422
        template = await member.post(
            "/api/v1/report-templates",
            json={
                "name": "私有模板",
                "system_prompt": "观察资料。",
                "user_prompt_template": "汇总。",
            },
        )
        assert template.status_code == 201
        refused = await admin.post(SCHEDULES, json={**data, "template_id": template.json()["id"]})
        assert refused.status_code == 422

        response = await admin.post(SCHEDULES, json=data)
        assert response.status_code == 201, response.text
        schedule_id = response.json()["id"]
        schedule_url = f"{SCHEDULES}/{schedule_id}"
        assert response.headers["Cache-Control"] == "no-store"
        assert (await member.get(SCHEDULES)).json() == []
        assert (await member.get(schedule_url)).status_code == 404
        assert (await member.get(schedule_url + "/runs")).status_code == 404
        assert (await member.post(schedule_url + "/run-now")).status_code == 404

        async def reset_slot():
            async with app.state.sessions() as db:
                await db.execute(
                    update(ReportSchedule)
                    .where(ReportSchedule.id == UUID(schedule_id))
                    .values(next_run_at=slot)
                )
                await db.commit()

        await reset_slot()
        await asyncio.gather(
            poll_due_report_schedules_cron(ctx), poll_due_report_schedules_cron(ctx)
        )
        await reset_slot()
        await poll_due_report_schedules_cron(ctx)
        runs = (await admin.get(schedule_url + "/runs")).json()
        assert len(runs) == 1 and runs[0]["status"] == "queued"
        run_id = runs[0]["id"]
        await asyncio.gather(
            run_scheduled_report_job(ctx, run_id), run_scheduled_report_job(ctx, run_id)
        )
        await run_scheduled_report_job(ctx, run_id)

        run = (await admin.get(schedule_url + "/runs")).json()[0]
        assert run["status"] == "succeeded" and run["matched_articles"] == 1
        report_id = run["report_id"]
        report_url = f"{REPORTS}/{report_id}"
        result = await admin.get(report_url)
        report = result.json()
        assert "[1]" in report["content_markdown"] and "[9999]" not in report["content_markdown"]
        assert report["trigger_mode"] == "scheduled" and report["schedule_id"] == schedule_id
        assert report["citations"]["1"]["title"] == "公开采样记录"
        assert report["prompt_tokens"] + report["completion_tokens"] == USAGE["total_tokens"]
        assert len(model.reasoning_calls) == 1
        async with app.state.sessions() as db:
            usage = await db.scalar(
                select(func.sum(LLMUsageLog.total_tokens)).where(
                    LLMUsageLog.user_id == user_id, LLMUsageLog.report_id == UUID(report_id)
                )
            )
            assert usage == USAGE["total_tokens"]

        delivery_id = run["deliveries"][0]["id"]
        delivery_url = f"{DELIVERIES}/{delivery_id}"
        assert (await member.get(report_url + "/deliveries")).status_code == 404
        assert (
            await member.post(report_url + "/deliver", json={"channel_ids": [foreign["id"]]})
        ).status_code == 404
        assert (await member.post(delivery_url + "/retry")).status_code == 404
        assert (await member.get(DELIVERIES)).json()["total"] == 0
        assert (
            await admin.post(report_url + "/deliver", json={"channel_ids": [foreign["id"]]})
        ).status_code == 422

        requests, replies = mock
        for attempt, delay in enumerate((30, 120, 300), start=1):
            replies.append((503, "", b"fixture-do-not-log"))
            await asyncio.gather(
                deliver_report_job(ctx, delivery_id), deliver_report_job(ctx, delivery_id)
            )
            assert len(requests) == attempt
            pending = (await admin.get(report_url + "/deliveries")).json()["items"][0]
            assert pending["status"] == "pending" and pending["attempt"] == attempt
            assert "fixture-do-not-log" not in pending["error_summary"]
            retry_at = datetime.fromisoformat(pending["next_retry_at"])
            assert abs((retry_at - datetime.now(UTC)).total_seconds() - delay) < 3
            async with app.state.sessions() as db:
                await db.execute(
                    update(ReportDelivery)
                    .where(ReportDelivery.id == UUID(delivery_id))
                    .values(next_retry_at=datetime.now(UTC) - timedelta(seconds=1))
                )
                await db.commit()
        replies.append((503, "", b"again"))
        await deliver_report_job(ctx, delivery_id)
        exhausted = (await admin.get(report_url + "/deliveries")).json()["items"][0]
        assert exhausted["status"] == "failed" and exhausted["attempt"] == 4
        assert exhausted["next_retry_at"] is None
        assert len(requests) == 4 and all(
            h["X-Coranto-Delivery-Id"] == delivery_id for h, _ in requests
        )

        retry = await admin.post(delivery_url + "/retry")
        assert retry.status_code == 202 and retry.json()["attempt"] == 0
        await deliver_report_job(ctx, delivery_id)
        delivered = (
            await admin.get(DELIVERIES, params={"schedule_id": schedule_id, "status": "succeeded"})
        ).json()
        assert delivered["total"] == 1 and delivered["items"][0]["attempt"] == 1

        manual = await admin.post(report_url + "/deliver", json={"channel_ids": [channel["id"]]})
        assert manual.status_code == 202
        replies.append((404, "", b"not found"))
        await deliver_report_job(ctx, manual.json()[0]["id"])
        permanent = (await admin.get(DELIVERIES, params={"status": "failed"})).json()["items"][0]
        assert permanent["attempt"] == 1 and permanent["next_retry_at"] is None


async def test_no_articles_manual_trigger_archive_and_recovery(app, new_client):
    ctx = context(app)
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        response = await admin.post(
            SCHEDULES,
            json={
                "name": "空简报",
                "schedule_type": "weekly",
                "schedule_config": {"weekdays": [3, 0], "hour": 8, "minute": 10},
            },
        )
        assert response.status_code == 201, response.text
        schedule = response.json()
        assert schedule["lookback_hours"] == 168 and schedule["next_run_at"]
        scheduled_id = schedule["id"]
        path = f"{SCHEDULES}/{scheduled_id}"
        first = await admin.post(path + "/run-now")
        assert first.status_code == 202 and first.json()["status"] == "queued"
        first_id = first.json()["id"]
        await ctx["redis"].delete(f"arq:job:report-run:{first_id}")
        await recover_deliveries_cron(ctx)
        assert await ctx["redis"].exists(f"arq:job:report-run:{first_id}")
        await run_scheduled_report_job(ctx, first_id)
        run = (await admin.get(path + "/runs")).json()[0]
        assert (
            run["status"] == "skipped_empty" and run["report_id"] is None and not run["deliveries"]
        )

        edited = await admin.patch(path, json={"skip_if_empty": False, "is_enabled": False})
        assert edited.status_code == 200 and edited.json()["next_run_at"] is None
        second = await admin.post(path + "/run-now")
        assert second.status_code == 202
        assert (await admin.post(path + "/run-now")).status_code == 429
        await run_scheduled_report_job(ctx, second.json()["id"])
        run = (await admin.get(path + "/runs")).json()[0]
        assert run["status"] == "succeeded" and run["matched_articles"] == 0
        archived = (await admin.get(f"{REPORTS}/{run['report_id']}")).json()
        assert archived["article_count"] == 0 and archived["trigger_mode"] == "schedule_manual"
        async with app.state.sessions() as db:
            assert await db.scalar(select(func.count()).select_from(LLMUsageLog)) == 0
            assert await db.scalar(select(func.count()).select_from(ReportScheduleRun)) == 2
        assert (await admin.delete(path)).status_code == 204
        archived = (await admin.get(f"{REPORTS}/{run['report_id']}")).json()
        assert archived["schedule_id"] is None and archived["trigger_mode"] == "schedule_manual"
