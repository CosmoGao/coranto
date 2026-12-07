import json
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.models.sources import ExtractorSpec, JobRun, ScraperStudioSession, Source
from app.services.ingest.sandbox_client import SandboxClient
from app.services.source_service import source_credentials
from app.workers import jobs
from tests.fixtures.studio_network import (
    BASE,
    COOKIE,
    HEADER,
    HTML_SPEC,
    SANDBOX_SPEC,
    TOKEN,
    StudioNetwork,
)
from tests.integration.test_drift import DriftNetwork, capture, health
from tests.integration.test_scraper_studio import STUDIO, draft, generate, model, save
from tests.integration.test_sources import SOURCES, accounts, make_due, run_queue

CAPABILITIES = SOURCES + "/studio/capabilities"


class SandboxFixture:
    def __init__(self):
        self.health = 200
        self.markup = "article"
        self.calls = []

    def reply(self, request):
        if request.url.path == "/healthz":
            return httpx.Response(self.health)
        assert request.url.path == "/v1/render"
        assert request.headers["x-sandbox-token"] == "sandbox-fixture"
        body = json.loads(request.content)
        self.calls.append(body)
        html = "<main>"
        if self.markup:
            tag = self.markup
            html += "".join(
                f'<{tag} class="story"><a href="/detail/{index}">渲染公告 {index}</a>'
                f"<p>正文 {index} {HEADER} {COOKIE} {TOKEN}</p></{tag}>"
                for index in range(1, 4)
            )
        signed = "token=" in body["url"]
        return httpx.Response(
            200,
            json={
                "final_url": body["url"].partition("?")[0],
                "status_code": 200,
                "sensitive_url": signed,
                "html": html + "</main>",
                "xhr": [
                    {
                        "url": BASE + "/items",
                        "body": json.dumps(
                            {
                                "entries": [{"title": "XHR 公告", "key": HEADER}],
                            }
                        ),
                    }
                ]
                if body["capture_xhr"]
                else [],
            },
        )


@pytest.fixture
def sandbox(app, monkeypatch):
    fixture = SandboxFixture()
    app.state.settings.coranto_sandbox_url = "http://sandbox:8090"
    app.state.settings.coranto_sandbox_token = SecretStr("sandbox-fixture")
    app.state.sandbox = SandboxClient(app.state.settings)
    app.state.redis.default_queue_name = f"sandbox:fixture:{uuid4()}"
    transport = httpx.MockTransport(fixture.reply)
    monkeypatch.setattr(
        SandboxClient,
        "_client",
        lambda self, timeout: httpx.AsyncClient(
            transport=transport,
            follow_redirects=False,
            trust_env=False,
        ),
    )
    return fixture


async def test_disabled_sandbox_preserves_tier_one(app, new_client, monkeypatch):
    StudioNetwork(monkeypatch)
    async with new_client() as admin, new_client() as member:
        assert (await member.get(CAPABILITIES)).status_code == 401
        await accounts(admin, member)
        assert (await member.get(CAPABILITIES)).json() == {
            "sandbox_enabled": False,
            "sandbox_healthy": False,
        }
        response = await member.post(
            STUDIO,
            json={
                "url": BASE + "/spa",
                "requirement": "标题",
                "tier": "sandbox_t2",
            },
        )
        assert (
            response.status_code == 503 and response.json()["error"]["code"] == "SANDBOX_DISABLED"
        )
        path, before = await draft(member, url=BASE + "/spa")
        assert before["scraper_tier"] == "declarative_t1"
        assert (await member.post(path + "/probe-sandbox")).status_code == 503
        assert (await member.get(path)).json() == before


async def test_unhealthy_sandbox_capability(new_client, sandbox):
    sandbox.health = 503
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        assert (await member.get(CAPABILITIES)).json() == {
            "sandbox_enabled": True,
            "sandbox_healthy": False,
        }


async def test_tier_two_upgrade_schedule_drift_apply_and_rollback(
    app, new_client, sandbox, monkeypatch
):
    network = DriftNetwork(monkeypatch)
    spec = {
        **SANDBOX_SPEC,
        "entry_url": BASE + "/spa",
        "detail_fetch": {"enabled": False},
    }
    network.spec = spec
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await model(admin)
        path, first = await draft(member, url=BASE + "/spa")
        assert first["probe_result"]["detected_kind"] == "js_render_likely"
        assert (await admin.post(path + "/probe-sandbox")).status_code == 404
        upgraded = await member.post(path + "/probe-sandbox")
        assert upgraded.status_code == 200, upgraded.text
        assert upgraded.json()["scraper_tier"] == "sandbox_t2"
        assert "XHR 公告" in upgraded.json()["probe_result"]["xhr_structure"]

        generated = await generate(member, path)
        assert generated["current_spec"]["mode"] == "playwright_html"
        assert generated["last_preview"]["diagnostics"]["items_parsed"] == 3
        assert (await member.post(path + "/probe-sandbox")).json() == generated
        wrong_mode = await member.post(path + "/refine", json={"spec": HTML_SPEC})
        assert (
            wrong_mode.status_code == 422 and wrong_mode.json()["error"]["code"] == "SPEC_INVALID"
        )
        network.spec = {**spec, "max_items": 2}
        refined = await member.post(path + "/refine", json={"instruction": "保留两篇公告"})
        assert refined.status_code == 200, refined.text
        assert refined.json()["last_preview"]["diagnostics"]["items_parsed"] == 2
        retry = await member.post(path + "/preview")
        assert retry.status_code == 200 and retry.json()["samples"]

        created = await save(member, path, visibility="private")
        assert created.status_code == 201, created.text
        source_id = created.json()["id"]
        location = f"{SOURCES}/{source_id}"
        await run_queue(app, app.state.redis.default_queue_name)
        listed = (
            await member.get(SOURCES, params={"source_type": "ai_sandbox", "q": "/spa"})
        ).json()
        assert listed["total"] == 1 and listed["items"][0]["article_count"] == 2
        async with app.state.sessions() as db:
            run = await db.scalar(select(JobRun).where(JobRun.source_id == UUID(source_id)))
            assert (run.job_type, run.status, run.items_parsed) == (
                "fetch_ai_sandbox",
                "succeeded",
                2,
            )

        sandbox.markup = ""
        for _ in range(3):
            await capture(app, source_id)
        data = await health(member, location)
        assert data["active_spec_version"] == 1
        assert data["drift_alert"]["signal_type"] == "consecutive_empty"
        sandbox.markup = "section"
        network.repair = {**spec, "list_selector": "main > section.story"}
        proposed = await member.post(location + "/drift/diagnose")
        assert proposed.status_code == 200, proposed.text
        assert proposed.json()["status"] == "proposal_ready"
        assert proposed.json()["proposed_spec"]["mode"] == "playwright_html"
        assert proposed.json()["spec_diff"][0]["path"] == "list_selector"
        confirmed = await member.post(
            location + "/drift/apply",
            json={
                "alert_id": proposed.json()["id"],
                "expected_from_version": 1,
            },
        )
        assert confirmed.status_code == 200 and confirmed.json()["applied_spec_version"] == 2
        rolled = await member.post(location + "/extractor-specs/1/rollback")
        assert rolled.status_code == 200 and rolled.json()["version"] == 3
        assert rolled.json()["spec_json"] == refined.json()["current_spec"]
        async with app.state.sessions() as db:
            specs = list(
                await db.scalars(
                    select(ExtractorSpec).where(ExtractorSpec.source_id == UUID(source_id))
                )
            )
            assert {row.tier for row in specs} == {"sandbox_t2"}
        await make_due(app, source_id)
        assert (
            await jobs.poll_due_sources_cron(
                {"redis": app.state.redis, "sessions": app.state.sessions}
            )
            == 1
        )


async def test_direct_tier_two_uses_private_credentials_without_returning_them(
    app, new_client, sandbox, monkeypatch
):
    network = StudioNetwork(monkeypatch)
    network.spec = {**SANDBOX_SPEC, "detail_fetch": {"enabled": False}}
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await model(admin)
        path, probed = await draft(
            member,
            tier="sandbox_t2",
            url=f"{BASE}/news?token={TOKEN}",
            credentials={"headers": {"X-Access": HEADER}, "cookies": {"session": COOKIE}},
        )
        assert probed["forced_private"] and probed["target_url"] is None
        result = await generate(member, path)
        assert (await save(member, path)).json()["error"]["code"] == "PRIVATE_REQUIRED"
        source = await save(member, path, visibility="private")
        assert source.status_code == 201 and source.json()["credential_configured"]
        assert sandbox.calls[0]["credentials"] == {
            "headers": {"X-Access": HEADER},
            "cookies": {"session": COOKIE},
        }
        assert TOKEN in sandbox.calls[0]["url"]
        assert (await admin.get(f"{SOURCES}/{source.json()['id']}")).status_code == 404
        outbound = json.dumps([probed, result, source.json(), *network.prompts])
        for secret in (TOKEN, COOKIE, HEADER):
            assert secret not in outbound
        async with app.state.sessions() as db:
            saved = await db.get(Source, UUID(source.json()["id"]))
            session = await db.get(ScraperStudioSession, UUID(probed["id"]))
            assert session.encrypted_credentials is None
            assert saved.site_url is None and TOKEN not in saved.encrypted_credentials
            assert source_credentials(saved, app.state.settings)["entry_url"].endswith(TOKEN)
