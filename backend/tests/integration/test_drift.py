import asyncio
import json
from uuid import UUID, uuid4

import httpx
import pytest
from arq import Retry
from sqlalchemy import select

from app.models.accounts import User
from app.models.providers import LLMUsageLog
from app.models.sources import Source
from tests.fixtures.source_network import rss_xml
from tests.fixtures.studio_network import BASE, COOKIE, HEADER, HTML_SPEC, TOKEN, StudioNetwork
from tests.integration.test_scraper_studio import draft, generate, model, save
from tests.integration.test_sources import SOURCES, accounts, make_due, try_job

ALERTS = "/api/v1/drift-alerts"


class DriftNetwork(StudioNetwork):
    feed = "valid"
    layout = "original"
    repair = None
    model_timeout = False

    async def read(self, request, address):
        path = request.url.path
        if path == "/drift-feed":
            if self.feed in {304, 503}:
                return httpx.Response(self.feed, request=request)
            if self.feed == "html":
                return httpx.Response(200, request=request, text="<main>站点停止发布订阅。</main>")
            entries = (
                []
                if self.feed == "empty"
                else [
                    ("观测原文", BASE + "/detail/1"),
                    ("同一 URL", BASE + "/detail/1"),
                ]
            )
            if self.feed == "incomplete":
                entries.append(("缺少 URL", ""))
            return httpx.Response(200, request=request, text=rss_xml(entries))
        if path == "/news" and self.layout != "original":
            if self.layout == "updated":
                markup = "".join(
                    f'<section class="story"><a href="/detail/{index}">新布局 {index}</a>'
                    f"<p>试跑正文 {COOKIE}</p></section>"
                    for index in range(1, 5)
                )
            else:
                markup = '<article><a href="/detail/1">保留原文</a></article>'
                markup += '<article><a href="/detail/2"></a></article>' * 7
            return httpx.Response(200, request=request, text="<main>" + markup + "</main>")
        if request.url.host == "model.coranto.test" and self.repair is not None:
            self.prompts.append(json.loads(request.content))
            if self.model_timeout:
                self.model_timeout = False
                raise httpx.ReadTimeout("fixture timeout")
            output = {
                "diagnosis_summary": f"条目迁至新的列表节点。{HEADER}",
                "can_repair_declaratively": True,
                "proposed_spec": self.repair,
                "change_summary": "更新列表选择器",
                "warnings": [],
            }
            return httpx.Response(
                200,
                request=request,
                json={
                    "choices": [{"message": {"content": json.dumps(output)}}],
                    "usage": {"prompt_tokens": 14, "completion_tokens": 6, "total_tokens": 20},
                },
            )
        return await super().read(request, address)


@pytest.fixture
def upstream(app, monkeypatch):
    app.state.redis.default_queue_name = f"drift:fixture:{uuid4()}"
    return DriftNetwork(monkeypatch)


async def rss_source(client, url=f"{BASE}/drift-feed"):
    response = await client.post(
        SOURCES,
        json={
            "source_type": "rss",
            "title": "观测 RSS",
            "feed_url": url,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def capture(app, source_id):
    await make_due(app, source_id)
    await try_job(app, source_id, 1)


async def health(client, path):
    response = await client.get(path + "/health")
    assert response.status_code == 200, response.text
    return response.json()


async def test_empty_feed_304_dedup_escalation_dismiss_and_auto_recovery(app, new_client, upstream):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        source_id = await rss_source(admin)
        path = f"{SOURCES}/{source_id}"
        upstream.feed = "empty"
        for _ in range(3):
            await capture(app, source_id)
        assert (await health(admin, path))["drift_alert"] is None

        upstream.feed = "valid"
        await capture(app, source_id)
        await capture(app, source_id)
        data = await health(admin, path)
        assert data["job_runs"][0]["items_matched"] == data["job_runs"][0]["items_parsed"] == 2
        assert data["job_runs"][0]["items_new"] == 0
        assert data["baseline_parse_rate"] == 1 and upstream.paths["/detail/1"] == 1
        upstream.feed = "incomplete"
        await capture(app, source_id)
        run = (await health(admin, path))["job_runs"][0]
        assert run["items_matched"] == 3 and run["items_parsed"] == 2

        upstream.feed = "empty"
        await capture(app, source_id)
        await capture(app, source_id)
        upstream.feed = 304
        await capture(app, source_id)
        data = await health(admin, path)
        assert data["job_runs"][0]["status"] == "skipped"
        assert data["job_runs"][0]["parse_rate"] is None
        assert data["consecutive_empty_runs"] == 2 and data["drift_alert"] is None

        upstream.feed = "empty"
        await capture(app, source_id)
        warning = (await health(admin, path))["drift_alert"]
        assert (warning["signal_type"], warning["severity"]) == ("consecutive_empty", "warning")
        await capture(app, source_id)
        await capture(app, source_id)
        data = await health(admin, path)
        assert (data["health_status"], data["drift_state"]) == ("failing", "alerting")
        assert data["drift_alert"]["id"] == warning["id"]
        assert data["drift_alert"]["severity"] == "critical"
        assert data["drift_alert"]["metrics_json"]["trigger"]["consecutive_empty_runs"] == 3
        assert data["drift_alert"]["metrics_json"]["consecutive_empty_runs"] == 5

        upstream.feed = 304
        await capture(app, source_id)
        assert (await health(admin, path))["drift_alert"]["id"] == warning["id"]
        assert (await admin.post(path + "/drift/dismiss")).json()["status"] == "dismissed"
        upstream.feed = "empty"
        await capture(app, source_id)
        data = await health(admin, path)
        assert data["drift_alert"] is None and data["consecutive_empty_runs"] == 6

        upstream.feed = "valid"
        await capture(app, source_id)
        upstream.feed = "empty"
        for _ in range(3):
            await capture(app, source_id)
        fresh = (await health(admin, path))["drift_alert"]["id"]
        assert fresh != warning["id"]
        upstream.feed = "valid"
        await capture(app, source_id)
        data = await health(admin, path)
        assert data["health_status"] == "healthy" and data["drift_state"] == "none"
        assert data["consecutive_empty_runs"] == 0 and data["drift_alert"] is None
        resolved = (await admin.get(ALERTS, params={"status": "resolved"})).json()["items"]
        assert [alert["id"] for alert in resolved] == [fresh]


async def test_failures_surface_across_lists_and_rss_diagnoses_without_llm(
    app, new_client, upstream
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        healthy_id = await rss_source(admin, BASE + "/healthy-feed")
        source_id = await rss_source(admin)
        assert await rss_source(member) == source_id
        path = f"{SOURCES}/{source_id}"
        upstream.feed = 503
        job_id = f"failure:{uuid4()}"
        await make_due(app, source_id)
        for attempt in (1, 2, 3):
            with pytest.raises(Retry):
                await try_job(app, source_id, attempt, job_id)
        data = await health(member, path)
        alert = data["drift_alert"]
        assert (alert["signal_type"], alert["severity"]) == ("consecutive_failures", "critical")
        assert data["job_runs"][0]["parse_rate"] is None and not data["can_repair"]
        listed = (await member.get(SOURCES, params={"drift_only": True})).json()
        assert listed["total"] == 1 and listed["items"][0]["active_alert"]["id"] == alert["id"]
        wall = (await admin.get("/api/v1/wall/source-health")).json()
        assert [entry["source_id"] for entry in wall] == [source_id, healthy_id]
        assert wall[0]["active_alert"]["id"] == alert["id"]
        for operation, body in (
            ("diagnose", None),
            ("dismiss", None),
            ("apply", {"alert_id": alert["id"]}),
        ):
            assert (await member.post(path + "/drift/" + operation, json=body)).status_code == 403

        upstream.feed = "html"
        diagnosis = await admin.post(path + "/drift/diagnose")
        assert diagnosis.status_code == 200, diagnosis.text
        assert diagnosis.json()["studio_url"] == BASE + "/drift-feed"
        assert "RSS 或 Atom" in diagnosis.json()["diagnosis_summary"]
        assert not upstream.prompts


async def test_ai_diagnosis_apply_concurrency_and_rollback(app, new_client, upstream):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await model(admin)
        studio, _ = await draft(
            member,
            url=f"{BASE}/news?token={TOKEN}",
            credentials={
                "headers": {"X-Access": HEADER},
                "cookies": {"session": COOKIE},
            },
        )
        await generate(member, studio)
        created = await save(member, studio, visibility="private")
        assert created.status_code == 201, created.text
        source_id = created.json()["id"]
        path = f"{SOURCES}/{source_id}"

        await capture(app, source_id)
        upstream.layout = "partial"
        await capture(app, source_id)
        assert (await health(member, path))["drift_alert"] is None
        await capture(app, source_id)
        data = await health(member, path)
        assert data["last_parse_rate"] == 0.125 and data["baseline_parse_rate"] == 1
        alert = data["drift_alert"]
        assert (alert["signal_type"], alert["severity"]) == ("parse_rate_drop", "warning")
        assert data["active_spec_version"] == 1 and data["can_repair"]
        assert (await admin.get(path + "/health")).status_code == 404
        assert (await admin.get(ALERTS)).json()["total"] == 0
        for operation, body in (
            ("diagnose", None),
            ("dismiss", None),
            ("apply", {"alert_id": alert["id"]}),
        ):
            assert (await admin.post(path + "/drift/" + operation, json=body)).status_code == 404

        upstream.layout = "updated"
        upstream.repair = {**HTML_SPEC, "list_selector": "main > section.story"}
        upstream.model_timeout = True
        result = await member.post(path + "/drift/diagnose")
        assert result.status_code == 200, result.text
        proposal = result.json()
        assert proposal["status"] == "proposal_ready"
        assert proposal["proposed_from_version"] == 1
        assert proposal["spec_diff"] == [
            {
                "path": "list_selector",
                "op": "replace",
                "old_value": HTML_SPEC["list_selector"],
                "new_value": "main > section.story",
            }
        ]
        assert 1 <= len(proposal["preview_samples"]) <= 5
        for secret in (TOKEN, COOKIE, HEADER):
            assert secret not in result.text and secret not in json.dumps(upstream.prompts[-2:])
        async with app.state.sessions() as db:
            usage = list(
                await db.scalars(
                    select(LLMUsageLog)
                    .where(LLMUsageLog.task_type == "scraper_repair")
                    .order_by(LLMUsageLog.created_at)
                )
            )
            assert [(row.status, row.total_tokens) for row in usage] == [("error", 0), ("ok", 20)]
            assert all(
                row.model_tier == "reasoning" and str(row.source_id) == source_id for row in usage
            )
            owner = (await db.get(Source, UUID(source_id))).owner_user_id
            assert all(row.user_id == owner for row in usage)
        audit = await admin.get("/api/v1/admin/llm-usage", params={"task_type": "scraper_repair"})
        assert audit.status_code == 200 and audit.json()["total"] == 2

        upstream.layout = "original"
        await capture(app, source_id)
        data = await health(member, path)
        assert data["health_status"] == "healthy" and data["drift_state"] == "repair_proposed"

        versions = path + "/extractor-specs"
        rollback = await member.post(versions + "/1/rollback")
        assert rollback.json()["version"] == 2
        apply_path = path + "/drift/apply"
        stale = await member.post(
            apply_path, json={"alert_id": alert["id"], "expected_from_version": 1}
        )
        assert stale.status_code == 409
        upstream.layout = "updated"
        renewed = await member.post(path + "/drift/diagnose")
        assert renewed.status_code == 200, renewed.text
        payload = {
            "alert_id": alert["id"],
            "expected_from_version": 2,
            "expected_diagnosed_at": renewed.json()["diagnosed_at"],
        }
        outcomes = await asyncio.gather(*(member.post(apply_path, json=payload) for _ in range(2)))
        assert sorted(response.status_code for response in outcomes) == [200, 409]
        applied = next(response.json() for response in outcomes if response.status_code == 200)
        assert applied["status"] == "resolved" and applied["applied_spec_version"] == 3
        rows = (await member.get(versions)).json()
        assert [(row["version"], row["is_active"]) for row in rows] == [
            (3, True),
            (2, False),
            (1, False),
        ]
        assert rows[0]["origin"] == "ai_repaired" and rows[0]["parent_version"] == 2
        assert rows[0]["sample_preview_json"] == applied["preview_samples"]
        assert await app.state.redis.zscore(
            app.state.redis.default_queue_name, f"fetch:{source_id}:spec:3"
        )
        assert (await health(member, path))["drift_state"] == "none"
        assert (await member.post(versions + "/1/rollback")).json()["version"] == 4
        restored = (await member.get(versions)).json()
        assert (
            restored[0]["spec_json"] == rows[-1]["spec_json"]
            and restored[0]["origin"] == "rollback"
        )


async def test_declarative_empty_quota_blocks_before_model_and_rejects_cross_origin(
    app, new_client, upstream
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await model(admin)
        studio, _ = await draft(admin)
        await generate(admin, studio)
        created = await save(admin, studio)
        source_id = created.json()["id"]
        path = f"{SOURCES}/{source_id}"
        upstream.layout = "updated"
        for _ in range(3):
            await capture(app, source_id)
        data = await health(admin, path)
        assert data["drift_alert"]["signal_type"] == "consecutive_empty"
        assert data["baseline_parse_rate"] is None and data["last_parse_rate"] == 0
        upstream.repair = {**HTML_SPEC, "entry_url": "https://outside.coranto.test/news"}
        result = await admin.post(path + "/drift/diagnose")
        assert (
            result.status_code == 502 and result.json()["error"]["code"] == "INVALID_MODEL_OUTPUT"
        )
        assert (await health(admin, path))["drift_alert"]["status"] == "open"

        async with app.state.sessions() as db:
            user = await db.scalar(select(User).where(User.role == "admin"))
            user.daily_token_quota = 1
            await db.commit()
        count = len(upstream.prompts)
        upstream.repair = {**HTML_SPEC, "list_selector": "main > section.story"}
        result = await admin.post(path + "/drift/diagnose")
        assert result.status_code == 429 and result.json()["error"]["code"] == "QUOTA_EXCEEDED"
        assert len(upstream.prompts) == count
        async with app.state.sessions() as db:
            log = await db.scalar(select(LLMUsageLog).where(LLMUsageLog.status == "quota_blocked"))
            assert log.task_type == "scraper_repair" and str(log.source_id) == source_id
            assert log.user_id == user.id


@pytest.mark.parametrize("url", ["http://127.0.0.1/feed", BASE + "/redirect-private"])
async def test_drift_probe_reuses_ssrf_policy(app, new_client, upstream, url):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        source_id = await rss_source(admin, url)
        with pytest.raises(Retry):
            await try_job(app, source_id, 1)
        upstream.requests.clear()
        result = await admin.post(f"{SOURCES}/{source_id}/drift/diagnose")
        assert result.status_code == 400 and result.json()["error"]["code"] == "SSRF_BLOCKED"
        assert all(request.url.host == "studio.coranto.test" for request in upstream.requests)
