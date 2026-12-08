import asyncio
import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from socket import AF_INET, SOCK_STREAM, socket
from uuid import UUID, uuid4

import pytest
from arq import func
from arq.worker import Worker
from redis.exceptions import ConnectionError
from sqlalchemy import select
from uvicorn import Config, Server

from app.core.redis import make_redis
from app.models.accounts import User
from app.models.providers import LLMUsageLog
from app.models.reader import ArticleEnrichment, ArticleTag, Tag
from app.models.sources import Article, Subscription, UserArticleState
from app.services import report_stream
from app.services.report_service import report_job_id, settle_report
from app.workers.jobs import generate_report_job, recover_pending_reports_cron
from tests.fixtures.llm_server import KEY
from tests.fixtures.report_model import USAGE, MockReportModel
from tests.fixtures.wall_data import article, source
from tests.integration.test_api_keys import auth_header, error, make_key
from tests.integration.test_reader import configure
from tests.integration.test_sources import accounts

ARTICLES = "/api/v1/articles"
BASKET = "/api/v1/basket"
TEMPLATES = "/api/v1/report-templates"
REPORTS = "/api/v1/reports"
NOW = datetime(2026, 6, 1, 23, 59, tzinfo=UTC)


@pytest.fixture
async def model(app):
    mock = MockReportModel()
    ready = asyncio.Event()

    class FixtureServer(Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            ready.set()

    server = FixtureServer(Config(mock.app, log_level="error", access_log=False))
    with socket(AF_INET, SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        mock.base_url = f"http://127.0.0.1:{listener.getsockname()[1]}/v1"
        app.state.settings.coranto_provider_host_allowlist = "127.0.0.1"
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(5):
                await ready.wait()
            yield mock
        finally:
            mock.release.set()
            server.should_exit = True
            await task


@pytest.fixture
def worker_context(app):
    state = app.state
    state.redis.default_queue_name = f"report:fixture:{uuid4()}"
    return {"settings": state.settings, "sessions": state.sessions, "redis": state.redis}


@pytest.fixture
def run_worker(worker_context):
    async def run():
        worker = Worker(
            [func(generate_report_job, timeout=15, keep_result=0)],
            queue_name=worker_context["redis"].default_queue_name,
            redis_pool=make_redis(worker_context["settings"]),
            burst=True,
            handle_signals=False,
            poll_delay=0.01,
            ctx={**worker_context},
        )
        try:
            return await worker.run_check()
        finally:
            await worker.close()

    return run


async def stream_with_worker(client, url, run_worker):
    async with asyncio.timeout(12), asyncio.TaskGroup() as tasks:
        tasks.create_task(run_worker())
        return await client.get(url + "/stream")


async def seed(app, count=3, *, long=False):
    async with app.state.sessions() as db:
        admin = await db.scalar(select(User).where(User.role == "admin"))
        member = await db.scalar(select(User).where(User.role == "member"))
        first, second, private = (
            source("公开观测"),
            source("共享通讯"),
            source("私人速报", owner=admin.id),
        )
        db.add_all([first, second, private])
        await db.flush()
        db.add_all(
            Subscription(user_id=user.id, source_id=feed.id)
            for user, feed in [(admin, first), (admin, second), (admin, private), (member, first)]
        )
        tags = [Tag(user_id=admin.id, name=name, slug=name) for name in ("气候", "数据", "归档")]
        foreign = Tag(user_id=member.id, name="成员标签", slug="member")
        db.add_all([foreign, *tags])
        await db.flush()
        rows = [
            article(
                first if index % 2 == 0 else second,
                f"Station dispatch {index + 1}",
                NOW + timedelta(days=index),
                published_at=NOW if index < 2 else None,
                content_text=(
                    "The water quality council published detailed notes. 深夜样本数据。 " * 1200
                    if long
                    else "The water quality council published detailed notes. 深夜样本数据。"
                ),
            )
            for index in range(count)
        ]
        secret = article(private, "私密文章", NOW)
        db.add_all([*rows, secret])
        await db.flush()
        for index, row in enumerate(rows):
            db.add(
                ArticleEnrichment(
                    article_id=row.id,
                    target_lang="zh-CN",
                    status="completed",
                    title_translated=f"样本观测记录 {index + 1}",
                    one_liner="气候样本公开。",
                    importance_score=4,
                    key_points=["第一轮观测数据已发布。"],
                )
            )
            if index < 3:
                db.add(
                    ArticleTag(
                        user_id=admin.id, article_id=row.id, tag_id=tags[0].id, origin="manual"
                    )
                )
            if index < 2:
                db.add(
                    ArticleTag(
                        user_id=admin.id, article_id=row.id, tag_id=tags[1].id, origin="manual"
                    )
                )
            if index == 1:
                db.add(
                    ArticleTag(
                        user_id=admin.id, article_id=row.id, tag_id=tags[2].id, origin="manual"
                    )
                )
        db.add(
            UserArticleState(user_id=admin.id, article_id=rows[0].id, is_read=True, is_starred=True)
        )
        db.add(
            ArticleTag(user_id=member.id, article_id=rows[0].id, tag_id=foreign.id, origin="manual")
        )
        await db.commit()
        return {
            "ids": [str(row.id) for row in rows],
            "urls": [row.original_url for row in rows],
            "tags": [str(tag.id) for tag in tags],
            "sources": [str(first.id), str(second.id)],
            "foreign_tag": str(foreign.id),
            "private": str(secret.id),
            "user_id": admin.id,
        }


def basket_ids(response):
    return [item["article"]["id"] for item in response.json()["items"]]


async def search(client, **filters):
    result = await client.get(ARTICLES, params=filters)
    assert result.status_code == 200, result.text
    return {item["id"] for item in result.json()["items"]}


async def test_combined_filters_persistent_basket_isolation_and_atomic_limit(app, new_client):
    app.state.settings.coranto_basket_limit = 2
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        data = await seed(app)
        first, second, third = data["ids"]
        climate, lab, archive = data["tags"]
        assert await search(admin, tag_ids=[climate, lab, lab], tag_mode="and") == {first, second}
        assert await search(admin, tag_ids=[lab, archive], tag_mode="or") == {first, second}
        assert await search(admin, tag_ids=[climate], exclude_tag_ids=[archive]) == {first, third}
        assert await search(admin, tag_ids=[data["foreign_tag"]]) == set()
        assert await search(member, exclude_tag_ids=[lab]) == {first, third}
        assert await search(
            admin,
            source_id=data["sources"],
            date_field="published_at",
            date_from="2026-06-01",
            date_to="2026-06-01",
            q="样本",
            tag_ids=[lab],
            is_read=True,
            is_starred=True,
            min_importance=4,
        ) == {first}
        assert await search(
            admin,
            source_id=data["sources"],
            date_field="fetched_at",
            date_from="2026-06-02T00:00:00Z",
            date_to="2026-06-03",
            q="water council",
            is_read=False,
        ) == {second, third}
        assert await search(admin, q="气候样本", min_importance=5) == set()
        assert (
            await admin.get(ARTICLES, params={"date_from": "2026-06-02", "date_to": "2026-06-01"})
        ).status_code == 422

        assert basket_ids(await admin.post(BASKET + "/items", json={"article_id": first})) == [
            first
        ]
        writes = await asyncio.gather(
            *[
                admin.post(BASKET + "/items", json={"article_id": article_id})
                for article_id in (second, third)
            ]
        )
        assert sorted(r.status_code for r in writes) == [200, 409]
        selected = next(r for r in writes if r.status_code == 200)
        assert basket_ids(await admin.get(BASKET)) == basket_ids(selected)
        assert await search(admin, in_basket=True) == set(basket_ids(selected))
        assert first not in await search(admin, in_basket=False)
        assert basket_ids(await member.get(BASKET)) == []
        assert (
            await member.post(
                BASKET + "/items/batch", json={"article_ids": [first, data["private"]]}
            )
        ).status_code == 404
        assert basket_ids(await member.get(BASKET)) == []
        assert (
            await member.post(
                REPORTS, json={"article_ids": [data["private"]], "extra_instructions": "合成测试"}
            )
        ).status_code == 404
        assert (await member.delete(BASKET + "/items/" + first)).status_code == 200
        assert basket_ids(await admin.get(BASKET)) == basket_ids(selected)
        assert basket_ids(await admin.delete(BASKET)) == []
        assert basket_ids(
            await admin.post(BASKET + "/items/batch", json={"article_ids": [third, first, third]})
        ) == [third, first]


def parse_events(response):
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "text/event-stream; charset=utf-8"
    assert response.headers["x-accel-buffering"] == "no"
    result = []
    for frame in response.text.strip().split("\n\n"):
        if frame.startswith("event:"):
            event, _, payload = frame.partition("\ndata: ")
            result.append((event.removeprefix("event: "), json.loads(payload)))
    return result


@pytest.mark.parametrize(
    "origin", ["https://coranto.example.com", "https://coranto.example.com:5443"]
)
async def test_direct_isolated_templates_replay_citation_cleanup_and_snapshot_export(
    app, new_client, model, run_worker, origin
):
    async with new_client(origin=origin) as admin, new_client() as member:
        await accounts(admin, member)
        await configure(admin, model)
        data = await seed(app)
        article_id = data["ids"][0]
        builtins = (await member.get(TEMPLATES)).json()
        assert len(builtins) == 4 and all(template["is_system"] for template in builtins)
        builtin = TEMPLATES + "/" + builtins[0]["id"]
        assert (await admin.patch(builtin, json={"name": "篡改模板"})).status_code == 403
        assert (await admin.delete(builtin)).status_code == 403
        own = await admin.post(
            TEMPLATES,
            json={
                "name": "观测合成",
                "system_prompt": "保持证据和推断的边界。",
                "user_prompt_template": "为 {{article_count}} 篇记录撰稿。{{extra_requirements}}",
            },
        )
        assert own.status_code == 201, own.text
        template_id = own.json()["id"]
        template_url = TEMPLATES + "/" + template_id
        for request in (
            member.get(template_url),
            member.patch(template_url, json={"name": "隔离"}),
            member.delete(template_url),
        ):
            assert (await request).status_code == 404
        assert len((await member.get(TEMPLATES)).json()) == 4

        added = await admin.post(BASKET + "/items/batch", json={"article_ids": data["ids"][:2]})
        assert basket_ids(added) == data["ids"][:2]
        creation = await admin.post(
            REPORTS,
            json={
                "template_id": template_id,
                "extra_instructions": "流式核验。验证碎片凭据，只引用观测。",
                "filter_snapshot": {"q": "样本"},
                "clear_basket_after": True,
            },
        )
        assert creation.status_code == 201, creation.text
        assert creation.json()["synthesis_strategy"] == "direct"
        assert creation.json()["citations"]["1"]["article_id"] == article_id
        url = REPORTS + "/" + creation.json()["id"]
        assert (
            await admin.patch(template_url, json={"name": "修改后的模板名称"})
        ).status_code == 200
        assert (await admin.delete(template_url)).status_code == 204
        for path in ("", "/stream", "/export?format=markdown"):
            assert (await member.get(url + path)).status_code == 404
        assert (await member.post(url + "/cancel")).status_code == 404
        assert (await member.delete(url)).status_code == 404

        # 原条目移出后重新加入，生成成功只清理创建报告时冻结的条目。
        await admin.delete(BASKET + "/items/" + article_id)
        await admin.post(BASKET + "/items", json={"article_id": article_id})
        live = await stream_with_worker(admin, url, run_worker)
        assert live.headers["access-control-allow-origin"] == origin
        events = parse_events(live)
        assert KEY not in live.text
        assert events[0][0] == "meta" and events[0][1]["synthesis_strategy"] == "direct"
        assert sum(event == "delta" for event, _ in events) > 1
        archived = (await admin.get(url)).json()
        assert archived["template_snapshot"]["name"] == "观测合成"
        assert archived["filter_snapshot"] == {"q": "样本"}
        assert archived["prompt_tokens"] == USAGE["prompt_tokens"]
        assert (
            "[1]" in archived["content_markdown"] and "[9999]" not in archived["content_markdown"]
        )
        assert (
            KEY not in archived["content_markdown"] and "[已隐藏]" in archived["content_markdown"]
        )
        assert events[-1][0] == "done" and events[-1][1]["invalid_citations_stripped"] == 1
        assert events[-1][1]["content_markdown"] == archived["content_markdown"]
        assert basket_ids(await admin.get(BASKET)) == [article_id]

        assert len(model.reasoning_calls) == model.authorized == 1
        messages = model.reasoning_calls[0][0]["messages"]
        assert any("为 2 篇记录撰稿" in part["content"] for part in messages)
        await app.state.redis.delete(report_stream.preview_key(UUID(creation.json()["id"]), 1))
        replay = parse_events(await admin.get(url + "/stream"))
        assert [event for event, _ in replay] == ["meta", "delta", "done"]
        assert replay[1][1]["text"] == archived["content_markdown"]
        assert len(model.reasoning_calls) == 1

        async with app.state.sessions() as db:
            await db.delete(await db.get(Article, UUID(article_id)))
            await db.commit()
        snapshot = (await admin.get(url)).json()
        assert snapshot["citations"]["1"]["article_id"] is None
        assert snapshot["citations"]["1"]["title"] == "Station dispatch 1"
        exported = await admin.get(url + "/export?format=markdown")
        assert exported.headers["content-disposition"].endswith('.md"')
        assert "## 参考文献\n\n1. [样本观测记录 1]" in exported.text
        assert data["urls"][0] in exported.text
        assert (await member.get(REPORTS)).json()["total"] == 0
        assert (await admin.get(REPORTS, params={"page_size": 50})).json()["items"][0][
            "article_count"
        ] == 2
        assert (await admin.delete(url)).status_code == 204
        assert (await admin.get(url)).status_code == 404


@pytest.mark.parametrize(("count", "long", "window"), [(17, False, 128000), (2, True, 4096)])
async def test_map_reduce_preserves_every_article_and_audits_each_call(
    app, new_client, model, run_worker, count, long, window
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await configure(admin, model, max_context_tokens=window)
        data = await seed(app, count, long=long)
        creation = await admin.post(
            REPORTS, json={"article_ids": data["ids"], "extra_instructions": "流式核验。要点综合。"}
        )
        assert creation.status_code == 201, creation.text
        assert creation.json()["synthesis_strategy"] == "map_reduce"
        url = REPORTS + "/" + creation.json()["id"]
        events = parse_events(await stream_with_worker(admin, url, run_worker))
        map_events = [
            data for event, data in events if event == "progress" and data["stage"] == "map"
        ]
        assert map_events[-1]["completed_batches"] == len(model.map_calls)
        assert any(event == "progress" and data["stage"] == "reduce" for event, data in events)
        expected = [f"[{i}]" for i in range(1, count + 1)]
        # Map 并发发起，校验覆盖与去重，综合阶段再校验全局编号顺序。
        assert Counter(
            row["source"] for _, batch in model.map_calls for row in batch["articles"]
        ) == Counter(expected)
        assert all(payload["model"] == "fixture-light" for payload, _ in model.map_calls)
        reasoning, material = model.reasoning_calls[0]
        assert reasoning["model"] == "fixture-reasoning"
        assert [row["source"] for batch in material["batches"] for row in batch] == expected
        assert material["high_signal_excerpts"]
        assert events[-1][0] == "done", events[-1]
        async with app.state.sessions() as db:
            usage = (
                await db.scalars(
                    select(LLMUsageLog).where(LLMUsageLog.report_id == UUID(creation.json()["id"]))
                )
            ).all()
        assert sum(row.task_type == "report_map" for row in usage) == len(model.map_calls)
        assert sum(row.task_type == "report_reduce" for row in usage) == 1
        assert events[-1][1]["prompt_tokens"] == sum(row.prompt_tokens for row in usage)


async def test_cancel_stops_upstream_replay_and_preserves_basket(
    app, new_client, model, run_worker, monkeypatch
):
    monkeypatch.setattr(report_stream, "HEARTBEAT_SECONDS", 0.02)
    monkeypatch.setattr(report_stream, "POLL_SECONDS", 0.03)
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await configure(admin, model)
        data = await seed(app)
        await admin.post(BASKET + "/items", json={"article_id": data["ids"][0]})
        response = await admin.post(
            REPORTS, json={"extra_instructions": "总结。", "clear_basket_after": True}
        )
        assert response.status_code == 201, response.text
        url = REPORTS + "/" + response.json()["id"]
        model.release.clear()
        async with asyncio.timeout(8):
            async with asyncio.TaskGroup() as tasks:
                owner = tasks.create_task(admin.get(url + "/stream"))
                tasks.create_task(run_worker())
                await model.started.wait()
                observer = tasks.create_task(admin.get(url + "/stream"))
                await asyncio.sleep(0.1)
                cancel = await admin.post(url + "/cancel")
                assert cancel.status_code == 200 and cancel.json()["status"] == "cancelled"
        assert ": ping" in owner.result().text
        assert parse_events(owner.result())[-1][1]["code"] == "REPORT_CANCELLED"
        assert parse_events(observer.result())[-1][1]["code"] == "REPORT_CANCELLED"
        assert len(model.reasoning_calls) == 1
        assert model.cancelled == 1
        assert await app.state.redis.exists(
            report_stream.cancel_key(UUID(response.json()["id"]), 1)
        )
        assert (await admin.get(url)).json()["status"] == "cancelled"
        assert (await admin.get(url + "/export")).status_code == 409
        assert basket_ids(await admin.get(BASKET)) == [data["ids"][0]]


async def test_daily_quota_blocks_creation_and_worker_if_limit_changes(
    app, new_client, model, run_worker
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await configure(admin, model)
        data = await seed(app)
        body = {"article_ids": data["ids"], "extra_instructions": "总结。"}
        original = await admin.post(REPORTS, json=body)
        assert original.status_code == 201, original.text
        async with app.state.sessions() as db:
            user = await db.get(User, data["user_id"])
            user.daily_token_quota = 1
            await db.commit()
        blocked = await admin.post(REPORTS, json=body)
        assert blocked.status_code == 429 and blocked.json()["error"]["code"] == "QUOTA_EXCEEDED"
        url = REPORTS + "/" + original.json()["id"]
        events = parse_events(await stream_with_worker(admin, url, run_worker))
        assert events[-1][0] == "error" and events[-1][1]["code"] == "QUOTA_EXCEEDED"
        assert (await admin.get(url)).json()["status"] == "failed"
        assert not model.reasoning_calls


async def test_worker_recovers_pending_manual_report(
    app, new_client, model, run_worker, worker_context, monkeypatch
):
    redis = app.state.redis

    async def unavailable(*_args, **_kwargs):
        raise ConnectionError

    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await configure(admin, model)
        data = await seed(app)
        with monkeypatch.context() as patch:
            patch.setattr(redis, "enqueue_job", unavailable)
            created = await admin.post(
                REPORTS, json={"article_ids": data["ids"], "extra_instructions": "补投递。"}
            )
        assert created.status_code == 201
        report_id = UUID(created.json()["id"])
        assert not await redis.zscore(redis.default_queue_name, report_job_id(report_id))
        await recover_pending_reports_cron(worker_context)
        assert await redis.zscore(redis.default_queue_name, report_job_id(report_id))
        assert await run_worker() == 1
        archived = (await admin.get(f"{REPORTS}/{report_id}")).json()
        assert (archived["trigger_mode"], archived["status"], archived["generation_attempt"]) == (
            "manual",
            "completed",
            1,
        )
        assert len(model.reasoning_calls) == 1


@pytest.mark.parametrize("ending", ["failed", "cancelled"])
async def test_retry_is_round_scoped_and_reuses_frozen_material(
    app, new_client, model, run_worker, worker_context, monkeypatch, ending
):
    monkeypatch.setattr(report_stream, "POLL_SECONDS", 0.03)
    async with new_client() as admin, new_client() as member, new_client() as tool:
        tool.headers.pop("origin")
        await accounts(admin, member)
        await configure(admin, model)
        data = await seed(app)
        _, reader = await make_key(admin, "read:reports")
        _, writer = await make_key(admin, "write:reports")
        template = (
            await admin.post(
                TEMPLATES,
                json={
                    "name": "冻结版",
                    "system_prompt": "核对观测时间。",
                    "user_prompt_template": "依次处理每篇材料。{{extra_requirements}}",
                },
            )
        ).json()
        title_order = [data["ids"][1], data["ids"][0]]
        await admin.post(BASKET + "/items/batch", json={"article_ids": title_order})
        created = await admin.post(
            REPORTS,
            json={
                "template_id": template["id"],
                "extra_instructions": "保留原始时区。",
            },
        )
        assert created.status_code == 201
        report_id = UUID(created.json()["id"])
        url = f"{REPORTS}/{report_id}"
        retry = {"generation_attempt": 1}
        error(await admin.post(url + "/retry", json=retry), 409, "CONFLICT")
        if ending == "failed":
            model.fail_next = True
            assert await run_worker() == 1
        else:
            model.release.clear()
            async with asyncio.timeout(8), asyncio.TaskGroup() as tasks:
                tasks.create_task(run_worker())
                await model.started.wait()
                assert (await admin.post(url + "/cancel")).json()["status"] == "cancelled"
            assert model.cancelled == 1
        assert (await admin.get(url)).json()["status"] == ending
        assert len(model.reasoning_calls) == 1
        await admin.delete(BASKET)
        await admin.post(BASKET + "/items", json={"article_id": data["ids"][2]})
        changed = await admin.patch(
            TEMPLATES + "/" + template["id"], json={"system_prompt": "用后来的材料重写。"}
        )
        assert changed.status_code == 200

        error(await member.post(url + "/retry", json=retry), 404, "NOT_FOUND")
        error(
            await tool.post(url + "/retry", headers=auth_header(reader), json=retry),
            403,
            "INSUFFICIENT_SCOPE",
        )
        async with app.state.sessions() as db:
            user = await db.get(User, data["user_id"])
            limit = user.daily_token_quota
            user.daily_token_quota = 1
            await db.commit()
        error(await admin.post(url + "/retry", json=retry), 429, "QUOTA_EXCEEDED")
        after_denial = (await admin.get(url)).json()
        assert (after_denial["status"], after_denial["generation_attempt"]) == (ending, 1)
        redis = app.state.redis
        assert not await redis.zscore(redis.default_queue_name, report_job_id(report_id, 2))
        assert len(model.reasoning_calls) == 1

        async with app.state.sessions() as db:
            user = await db.get(User, data["user_id"])
            user.daily_token_quota = limit
            await db.commit()
        responses = await asyncio.gather(
            admin.post(url + "/retry", json=retry),
            tool.post(url + "/retry", headers=auth_header(writer), json=retry),
        )
        assert sorted(response.status_code for response in responses) == [202, 409]
        accepted = next(response.json() for response in responses if response.status_code == 202)
        assert (accepted["id"], accepted["generation_attempt"], accepted["status"]) == (
            str(report_id),
            2,
            "pending",
        )

        await generate_report_job(worker_context, str(report_id))
        assert (await admin.get(url)).json()["status"] == "pending"
        model.started.clear()
        model.release.clear()
        key = report_stream.preview_key(report_id, 2)
        async with asyncio.timeout(8), asyncio.TaskGroup() as tasks:
            tasks.create_task(run_worker())
            await model.started.wait()
            error(await admin.post(url + "/cancel"), 409, "REPORT_ATTEMPT_CHANGED")
            await report_stream.signal_cancel(redis, report_id, 1)
            async with app.state.sessions() as db:
                assert await settle_report(db, data["user_id"], report_id, 1) is None
            for _ in range(60):
                if await redis.delete(key):
                    break
                await asyncio.sleep(0.025)
            else:
                pytest.fail("新轮次未写入预览缓存")
            observer = tasks.create_task(admin.get(url + "/stream"))
            await asyncio.sleep(0.12)
            assert (await admin.get(url)).json()["status"] == "streaming"
            model.release.set()
        events = parse_events(observer.result())
        assert events[0][1]["generation_attempt"] == 2 and events[-1][0] == "done"

        archived = (await admin.get(url)).json()
        assert archived["status"] == "completed"
        assert archived["prompt_tokens"] == USAGE["prompt_tokens"]
        assert archived["template_snapshot"]["system_prompt"] == "核对观测时间。"
        assert archived["extra_instructions"] == "保留原始时区。"
        assert archived["citations"] == created.json()["citations"]
        assert len(model.reasoning_calls) == 2
        assert model.reasoning_calls[0] == model.reasoning_calls[1]
        async with app.state.sessions() as db:
            attempts = await db.scalars(
                select(LLMUsageLog.report_attempt).where(LLMUsageLog.report_id == report_id)
            )
            assert sorted(attempts) == [1, 2]
