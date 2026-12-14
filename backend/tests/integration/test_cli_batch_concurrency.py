import asyncio
import json
import os
import socket
import sys
import textwrap
from contextlib import suppress
from pathlib import Path
from time import monotonic
from uuid import UUID, uuid4

import httpx
import pytest
from arq import func
from arq.worker import Worker
from pydantic import SecretStr
from sqlalchemy import select

from app.core.errors import AppError
from app.core.redis import make_redis
from app.models.providers import LLMProvider, LLMQuotaReservation, LLMUsageLog
from app.models.reader import ArticleEnrichment, ArticleTranslation
from app.models.schedules import ReportScheduleRun
from app.models.sources import Article, JobRun
from app.services import report_stream
from app.services.ai import cli_slots, reporter
from app.services.ai.cli_runner_client import CLIRunnerClient
from app.services.ai.cli_runner_client import error as cli_error
from app.services.ai.cli_slots import (
    REPORT_CLI_SLOT_MAX_DEFERRALS,
    acquire_cli_slot,
    cli_slot_keys,
    hold_cli_slot,
    inspect_cli_slots,
    job_state_key,
    load_job_state,
    release_cli_slot,
    renew_cli_slot,
)
from app.services.ai.provider import LLMClient, default_provider
from app.services.ai.queue import ENRICH_MAX_TRIES, TRANSLATE_MAX_TRIES, ai_job_id
from app.services.ai.quota import Quota
from app.services.ai.reporter import MapBatch, Material, ReportPlan, synthesize
from app.services.report_service import report_job_id
from app.workers import ai_jobs
from app.workers.ai_jobs import (
    embed_article_job,
    enrich_article_job,
    recover_ai_queue_cron,
    translate_article_job,
)
from app.workers.jobs import generate_report_job
from app.workers.schedule_jobs import run_scheduled_report_job
from tests.fixtures.studio_network import BASE as STUDIO_BASE
from tests.fixtures.studio_network import HTML_SPEC, StudioNetwork
from tests.integration.test_drift import DriftNetwork, capture
from tests.integration.test_enrichment_batches import BATCHES, selection
from tests.integration.test_reader import (
    ARTICLES,
    PROVIDERS,
    configure_embedding,
    create_article,
    failed_summary,
)
from tests.integration.test_reader import model_server as model_server
from tests.integration.test_reader import worker_queue as worker_queue
from tests.integration.test_reports import REPORTS, parse_events
from tests.integration.test_scheduled_reports import SCHEDULES
from tests.integration.test_scraper_studio import draft, generate, save
from tests.integration.test_sources import SOURCES, accounts

RUNNER = Path(__file__).resolve().parents[3] / "cli-runner"


def _make_stub_script(metrics_path: Path, lock_path: Path) -> str:
    return textwrap.dedent(
        f"""\
        #!/usr/bin/env python3
        import fcntl
        import json
        import sys
        import time
        from pathlib import Path

        args = sys.argv[1:]
        if args == ["--version"]:
            print("fixture 1.5.29")
            sys.exit(0)

        metrics_path = Path({str(metrics_path)!r})
        lock_path = Path({str(lock_path)!r})
        model = args[args.index("--model") + 1] if "--model" in args else "fixture-light"
        raw_stdin = sys.stdin.read()
        prompt = raw_stdin
        if raw_stdin.strip().startswith("{{"):
            try:
                parsed = json.loads(raw_stdin)
                if isinstance(parsed, dict) and isinstance(parsed.get("message"), dict):
                    prompt = str(parsed["message"].get("content", ""))
            except ValueError:
                pass

        def extract_json(marker):
            pos = prompt.rfind(marker)
            if pos < 0:
                raise ValueError(f"missing marker: {{marker}}")
            obj, _ = json.JSONDecoder().raw_decode(prompt, pos)
            return obj

        def mutate(delta):
            with lock_path.open("a+") as handle:
                fcntl.flock(handle, fcntl.LOCK_EX)
                data = json.loads(metrics_path.read_text())
                data["active"] += delta
                if delta > 0:
                    data["total"] += 1
                    if data["active"] > data["peak"]:
                        data["peak"] = data["active"]
                delay = float(data.get("delay", 0.05))
                metrics_path.write_text(json.dumps(data))
                fcntl.flock(handle, fcntl.LOCK_UN)
            return delay

        delay = mutate(1)
        try:
            if delay > 0:
                time.sleep(delay)
            if model == "fail502":
                sys.stderr.write("upstream execution failed\\n")
                sys.exit(1)
            if model == "unauth":
                sys.stderr.write("Authentication required.\\n")
                sys.exit(1)
            if model == "badjson":
                print(json.dumps({{"event": "init"}}))
                print(
                    json.dumps(
                        {{
                            "event": "result",
                            "result": {{
                                "structured_output": {{}},
                                "usage": {{"input_tokens": 6, "output_tokens": 2}},
                            }},
                        }}
                    )
                )
                sys.exit(0)
            if model == "stream" and "--json-schema" not in args:
                for part in ("## 综合简报\\n\\n", "要点汇总 [1]。"):
                    delta = {{"step_type": "agent_response", "text_delta": part}}
                    print(
                        json.dumps({{"event": "step_update", "step_update": delta}}),
                        flush=True,
                    )
                print(
                    json.dumps(
                        {{
                            "event": "result",
                            "result": {{"usage": {{"input_tokens": 12, "output_tokens": 6}}}},
                        }}
                    )
                )
                sys.exit(0)

            if "Reply with OK." in prompt:
                answer = "OK"
            elif '"previous_spec"' in prompt and '"recent_runs"' in prompt:
                answer = {{
                    "diagnosis_summary": "条目迁至新的列表节点。",
                    "can_repair_declaratively": True,
                    "proposed_spec": {{
                        "mode": "html_list",
                        "entry_url": "https://studio.coranto.test/news",
                        "list_selector": "main > section.story",
                        "fields": {{
                            "title": {{"selector": "a", "required": True}},
                            "link": {{"selector": "a", "attr": "href", "required": True}},
                            "published_at": {{"selector": "time", "attr": "datetime"}},
                            "summary": {{"selector": "p", "attr": "html"}},
                        }},
                        "detail_fetch": {{"enabled": True, "body_selector": "main .article-body"}},
                    }},
                    "change_summary": "更新列表选择器",
                    "warnings": [],
                }}
            elif '"user_requirement"' in prompt and '"entry_url"' in prompt:
                answer = {{
                    "spec": {{
                        "mode": "html_list",
                        "entry_url": "https://studio.coranto.test/news",
                        "list_selector": "main > article:not(.ad)",
                        "fields": {{
                            "title": {{"selector": "a", "required": True}},
                            "link": {{"selector": "a", "attr": "href", "required": True}},
                            "published_at": {{"selector": "time", "attr": "datetime"}},
                            "summary": {{"selector": "p", "attr": "html"}},
                        }},
                        "detail_fetch": {{"enabled": True, "body_selector": "main .article-body"}},
                    }},
                    "summary": "定位观测新闻并保留原始时间",
                    "suggested_title": "观测新闻",
                    "warnings": [],
                }}
            elif '"segments"' in prompt and '"original_md"' in prompt:
                payload = extract_json('{{"target_lang"')
                answer = {{
                    "segments": [
                        {{
                            "index": item["index"],
                            "translated_md": f"译文段落 {{item['index']}}",
                        }}
                        for item in payload["segments"]
                    ]
                }}
            elif '"articles"' in prompt and "revisit" in prompt:
                payload = extract_json('{{"articles"')
                answer = {{
                    "notes": [
                        {{
                            "source": item["source"],
                            "finding": f"来自 {{item['source']}} 的核验要点",
                            "revisit": False,
                        }}
                        for item in payload["articles"]
                    ]
                }}
            else:
                answer = {{
                    "detected_language": "en",
                    "title_translated": "CLI 批量加工标题",
                    "one_liner": "CLI 批量摘要结果。",
                    "key_points": ["要点一", "要点二", "要点三"],
                    "suggested_tags": ["观测"],
                    "importance_score": 4,
                }}

            print(json.dumps({{"event": "init"}}))
            print(
                json.dumps(
                    {{
                        "event": "result",
                        "result": {{
                            "structured_output": answer,
                            "usage": {{"input_tokens": 10, "output_tokens": 5}},
                        }},
                    }}
                )
            )
        finally:
            mutate(-1)
        """
    )


class RunnerControl:
    def __init__(self, url: str, metrics_path: Path, lock_path: Path) -> None:
        self.url = url
        self.metrics_path = metrics_path
        self.lock_path = lock_path

    def set_delay(self, delay: float) -> None:
        self.reset(delay=delay)

    def reset(self, *, delay: float = 0.08) -> None:
        self.metrics_path.write_text(
            json.dumps({"active": 0, "peak": 0, "total": 0, "delay": delay})
        )

    def read(self) -> dict:
        return json.loads(self.metrics_path.read_text())


@pytest.fixture
async def batch_cli_runner(tmp_path):
    homes = tmp_path / "homes"
    homes.mkdir()
    metrics_path = tmp_path / "metrics.json"
    lock_path = tmp_path / "metrics.lock"
    metrics_path.write_text(json.dumps({"active": 0, "peak": 0, "total": 0, "delay": 0.08}))
    script = _make_stub_script(metrics_path, lock_path).encode()
    for binary in ("codex", "agy", "codebuddy", "grok"):
        path = tmp_path / binary
        path.write_bytes(script)
        path.chmod(0o755)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        bootstrap = (
            "import sys,uvicorn; from pathlib import Path; from app import executor; "
            "executor.HOMES=Path(sys.argv[1]); "
            "uvicorn.run('app.main:app',fd=int(sys.argv[2]),access_log=False)"
        )
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            bootstrap,
            str(homes),
            str(listener.fileno()),
            pass_fds=(listener.fileno(),),
            cwd=RUNNER,
            env={
                "PATH": str(tmp_path) + os.pathsep + os.defpath,
                "CORANTO_CLI_RUNNER_TOKEN": "fixture",
                "CORANTO_CLI_RUNNER_MAX_CONCURRENCY": "2",
            },
        )
    try:
        async with httpx.AsyncClient(trust_env=False) as client, asyncio.timeout(10):
            while True:
                try:
                    if (await client.get(url + "/healthz")).is_success:
                        break
                except httpx.ConnectError:
                    pass
                await asyncio.sleep(0.05)
        yield RunnerControl(url, metrics_path, lock_path)
    finally:
        if proc.returncode is None:
            proc.terminate()
        await proc.wait()


async def _configure_cli_provider(
    admin,
    app,
    runner_url: str,
    *,
    name: str = "cli-batch",
    max_concurrency: int = 8,
    daily_call_limit: int | None = None,
    light_model: str = "fixture-light",
    reasoning_model: str = "stream",
) -> dict:
    app.state.settings.coranto_cli_runner_url = runner_url
    app.state.settings.coranto_cli_runner_token = SecretStr("fixture")
    cli_config: dict = {"max_concurrency": max_concurrency, "timeout_seconds": 60}
    if daily_call_limit is not None:
        cli_config["daily_call_limit"] = daily_call_limit
    response = await admin.post(
        PROVIDERS,
        json={
            "name": name,
            "provider_type": "cli_native",
            "cli_engine": "agy",
            "light_model": light_model,
            "reasoning_model": reasoning_model,
            "is_default": True,
            "cli_config": cli_config,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _make_worker(app, queue_name: str, *, runner: CLIRunnerClient | None = None) -> Worker:
    redis = make_redis(app.state.settings)
    redis.default_queue_name = queue_name
    ctx = {
        "settings": app.state.settings,
        "sessions": app.state.sessions,
        "cli_runner": runner or CLIRunnerClient(app.state.settings),
    }
    return Worker(
        [
            func(enrich_article_job, timeout=30, max_tries=ENRICH_MAX_TRIES, keep_result=0),
            func(translate_article_job, timeout=30, max_tries=TRANSLATE_MAX_TRIES, keep_result=0),
            func(embed_article_job, timeout=30, max_tries=3, keep_result=0),
            func(
                generate_report_job,
                timeout=60,
                max_tries=REPORT_CLI_SLOT_MAX_DEFERRALS + 2,
                keep_result=0,
            ),
            func(
                run_scheduled_report_job,
                timeout=60,
                max_tries=REPORT_CLI_SLOT_MAX_DEFERRALS + 2,
                keep_result=0,
            ),
        ],
        queue_name=queue_name,
        redis_pool=redis,
        max_jobs=16,
        burst=True,
        handle_signals=False,
        poll_delay=0.01,
        ctx=ctx,
    )


async def _drain_cli_worker(
    app,
    queue_name: str,
    *,
    runner: CLIRunnerClient | None = None,
    limit_seconds: float = 30.0,
    on_poll=None,
) -> None:
    worker = _make_worker(app, queue_name, runner=runner)
    poller = None
    try:
        if on_poll is not None:

            async def _loop():
                while True:
                    await asyncio.sleep(0.15)
                    await on_poll()

            poller = asyncio.create_task(_loop())
        async with asyncio.timeout(limit_seconds):
            await worker.run_check()
    finally:
        if poller is not None:
            poller.cancel()
            with suppress(asyncio.CancelledError):
                await poller
        await worker.close()


async def test_cli_batch_enrich_and_translate_drain_within_runner_limit(
    app, new_client, worker_queue, batch_cli_runner, monkeypatch
):
    monkeypatch.setattr(cli_slots, "CLI_SLOT_BACKOFF_STEPS", (0.04, 0.06, 0.08))
    batch_cli_runner.reset(delay=0.1)

    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        saved = await _configure_cli_provider(
            admin,
            app,
            batch_cli_runner.url,
            max_concurrency=8,
            daily_call_limit=32,
        )
        provider_id = UUID(saved["id"])
        uid = (await admin.get("/api/v1/auth/me")).json()["id"]

        # 通过 enrichment_batch_service 提交 20 篇并发补跑。
        samples = [await failed_summary(app, uid) for _ in range(20)]
        batch_resp = await admin.post(
            BATCHES, json={"articles": [selection(sample) for sample in samples]}
        )
        assert batch_resp.status_code == 202, batch_resp.text
        batch_id = batch_resp.json()["batch_id"]
        assert batch_resp.json()["queued"] == 20

        # 同时提交 6 篇长文并发翻译（每篇拆成 2 批，验证 CLI 1:1 槽位映射与多篇并行）。
        translate_ids = []
        long_markdown = "\n\n".join([f"Paragraph {idx} " + ("alpha " * 250) for idx in range(2)])
        for _ in range(6):
            aid = await create_article(app, uid, language="en")
            async with app.state.sessions() as db:
                article = await db.get(Article, UUID(aid))
                article.content_markdown = long_markdown
                article.content_text = long_markdown
                await db.commit()
            tr_resp = await admin.post(f"{ARTICLES}/{aid}/translate")
            assert tr_resp.status_code == 202, tr_resp.text
            translate_ids.append(UUID(aid))

        recover_runs = 0

        async def run_recovery():
            nonlocal recover_runs
            # 验证 recover_ai_queue_cron 兼容无 settings 的 ctx，且不误判 INTERRUPTED。
            await recover_ai_queue_cron({"sessions": app.state.sessions, "redis": app.state.redis})
            recover_runs += 1

        await _drain_cli_worker(app, worker_queue, limit_seconds=45.0, on_poll=run_recovery)
        assert recover_runs >= 1

        # 所有 20 篇摘要与 6 篇翻译全部稳定完成。
        progress = (await admin.get(f"{BATCHES}/{batch_id}")).json()
        assert (
            progress["succeeded"],
            progress["failed"],
            progress["skipped"],
            progress["remaining"],
        ) == (20, 0, 0, 0)

        metrics = batch_cli_runner.read()
        assert metrics["active"] == 0
        assert metrics["peak"] <= 2
        assert metrics["total"] == 32

        async with app.state.sessions() as db:
            translations = (
                await db.scalars(
                    select(ArticleTranslation).where(
                        ArticleTranslation.article_id.in_(translate_ids)
                    )
                )
            ).all()
            assert len(translations) == 6
            assert all(
                row.status == "completed" and row.translated_markdown for row in translations
            )

            reservations = (await db.scalars(select(LLMQuotaReservation))).all()
            assert reservations == []

            logs = (
                await db.scalars(select(LLMUsageLog).where(LLMUsageLog.provider_id == provider_id))
            ).all()
            assert all(row.status == "ok" for row in logs)
            assert len(logs) == metrics["total"]

            runs = (await db.scalars(select(JobRun))).all()
            assert len(runs) == 26
            assert all(run.status == "succeeded" for run in runs)

        global_key, provider_key = cli_slot_keys(batch_cli_runner.url, provider_id)
        assert await app.state.redis.zcard(global_key) == 0
        assert await app.state.redis.zcard(provider_key) == 0


async def test_non_cli_embed_jobs_not_starved_during_cli_batch_queue(
    app, new_client, model_server, worker_queue, batch_cli_runner, monkeypatch
):
    monkeypatch.setattr(cli_slots, "CLI_SLOT_BACKOFF_STEPS", (0.05, 0.08))
    batch_cli_runner.reset(delay=0.25)

    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        await _configure_cli_provider(
            admin, app, batch_cli_runner.url, name="cli-slow", max_concurrency=8
        )
        await configure_embedding(admin, model_server, name="embed-fast")
        uid = (await admin.get("/api/v1/auth/me")).json()["id"]

        # 先投递 20 篇慢 CLI 摘要（超过 Worker max_jobs=16），在全局并发 2 下需要至少 ~2.5 秒消化。
        samples = [await failed_summary(app, uid) for _ in range(20)]
        batch_resp = await admin.post(
            BATCHES, json={"articles": [selection(sample) for sample in samples]}
        )
        assert batch_resp.status_code == 202 and batch_resp.json()["queued"] == 20
        batch_id = batch_resp.json()["batch_id"]

        # 随后向同一队列投递 6 篇非 CLI HTTP 向量化任务。
        embed_ids = [UUID(await create_article(app, uid, language="zh-CN")) for _ in range(6)]
        for aid in embed_ids:
            await app.state.redis.enqueue_job("embed_article_job", str(aid), _job_id=f"embed:{aid}")

        embed_done_at: float | None = None
        cli_remaining_when_embeds_done: int | None = None

        async def observe():
            nonlocal embed_done_at, cli_remaining_when_embeds_done
            if embed_done_at is not None:
                return
            async with app.state.sessions() as db:
                statuses = (
                    await db.scalars(
                        select(Article.embedding_status).where(Article.id.in_(embed_ids))
                    )
                ).all()
                if all(status == "completed" for status in statuses):
                    embed_done_at = monotonic()
                    remaining = (
                        await db.scalars(
                            select(ArticleEnrichment.id).where(
                                ArticleEnrichment.status.in_(("pending", "processing"))
                            )
                        )
                    ).all()
                    cli_remaining_when_embeds_done = len(remaining)

        worker = _make_worker(app, worker_queue)

        async def fast_observer():
            while embed_done_at is None:
                await observe()
                await asyncio.sleep(0.03)

        observer_task = asyncio.create_task(fast_observer())
        try:
            async with asyncio.timeout(35):
                await worker.run_check()
        finally:
            observer_task.cancel()
            with suppress(asyncio.CancelledError):
                await observer_task
            await worker.close()

        assert embed_done_at is not None
        # 所有 HTTP 向量任务必须在 CLI 批量队列远未清空前即并发完成（绝不被 20 篇 CLI 阻塞）。
        assert cli_remaining_when_embeds_done is not None and cli_remaining_when_embeds_done >= 10

        final = (await admin.get(f"{BATCHES}/{batch_id}")).json()
        assert (final["succeeded"], final["failed"], final["remaining"]) == (20, 0, 0)
        assert batch_cli_runner.read()["peak"] <= 2


async def test_cli_busy_bounded_exit_and_real_error_retry_semantics(
    app, new_client, worker_queue, batch_cli_runner, monkeypatch
):
    monkeypatch.setattr(cli_slots, "CLI_SLOT_BACKOFF_STEPS", (0.02,))
    monkeypatch.setattr(cli_slots, "CLI_SLOT_MAX_DEFERRALS", 2)
    monkeypatch.setattr(cli_slots, "CLI_RUNNER_BUSY_BACKOFF_STEPS", (0.02,))
    monkeypatch.setattr(cli_slots, "CLI_RUNNER_BUSY_MAX_DEFERRALS", 3)
    monkeypatch.setattr(
        ai_jobs, "RETRIES", {"enrich": (0.02, 0.02, 0.02), "translate": (0.02, 0.02)}
    )
    batch_cli_runner.reset(delay=0.01)

    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        saved = await _configure_cli_provider(
            admin,
            app,
            batch_cli_runner.url,
            name="cli-bounds",
            max_concurrency=8,
            daily_call_limit=1,
        )
        provider_id = UUID(saved["id"])
        uid = (await admin.get("/api/v1/auth/me")).json()["id"]

        # 1) 槽位占满达上限 -> 终态 failed(CLI_RUNNER_BUSY)，批次收敛，1 条 JobRun，0 用量。
        ok1, lease1 = await acquire_cli_slot(
            app.state.redis,
            runner_url=batch_cli_runner.url,
            provider_id=provider_id,
            global_limit=2,
            provider_limit=2,
        )
        ok2, lease2 = await acquire_cli_slot(
            app.state.redis,
            runner_url=batch_cli_runner.url,
            provider_id=provider_id,
            global_limit=2,
            provider_limit=2,
        )
        assert ok1 and ok2 and lease1 is not None and lease2 is not None
        try:
            sample_slot = await failed_summary(app, uid)
            slot_batch = await admin.post(BATCHES, json={"articles": [selection(sample_slot)]})
            assert slot_batch.status_code == 202
            slot_batch_id = slot_batch.json()["batch_id"]
            await _drain_cli_worker(app, worker_queue, limit_seconds=15)
        finally:
            await cli_slots.release_cli_slot(app.state.redis, lease1)
            await cli_slots.release_cli_slot(app.state.redis, lease2)

        slot_progress = (await admin.get(f"{BATCHES}/{slot_batch_id}")).json()
        assert (slot_progress["failed"], slot_progress["remaining"]) == (1, 0)
        assert slot_progress["entries"][0]["reason_code"] == "CLI_RUNNER_BUSY"
        slot_aid = UUID(selection(sample_slot)["article_id"])
        async with app.state.sessions() as db:
            slot_runs = (
                await db.scalars(select(JobRun).where(JobRun.article_id == slot_aid))
            ).all()
            assert len(slot_runs) == 1
            assert (slot_runs[0].status, slot_runs[0].error_code) == ("failed", "CLI_RUNNER_BUSY")
            assert (await db.scalars(select(LLMUsageLog))).all() == []
            assert (await db.scalars(select(LLMQuotaReservation))).all() == []

        # 2) Runner 持续繁忙达上限 -> 终态 failed，0 error 用量，不扣 daily_call_limit。
        busy_calls = 0

        async def always_busy(self, path, body=None, *, method=None):
            nonlocal busy_calls
            if path == "/v1/capabilities":
                return {"max_concurrency": 2, "engines": []}
            busy_calls += 1
            raise cli_error("CLI_RUNNER_BUSY")

        sample_busy = await failed_summary(app, uid)
        busy_batch = await admin.post(BATCHES, json={"articles": [selection(sample_busy)]})
        busy_batch_id = busy_batch.json()["batch_id"]
        with monkeypatch.context() as busy_patch:
            busy_patch.setattr(CLIRunnerClient, "request", always_busy)
            await _drain_cli_worker(app, worker_queue, limit_seconds=15)

        assert busy_calls == 4  # 初始 1 次 + 3 次 runner_busy 退避
        busy_progress = (await admin.get(f"{BATCHES}/{busy_batch_id}")).json()
        assert (busy_progress["failed"], busy_progress["remaining"]) == (1, 0)
        assert busy_progress["entries"][0]["reason_code"] == "CLI_RUNNER_BUSY"
        busy_aid = UUID(selection(sample_busy)["article_id"])
        async with app.state.sessions() as db:
            busy_runs = (
                await db.scalars(select(JobRun).where(JobRun.article_id == busy_aid))
            ).all()
            assert len(busy_runs) == 1
            assert (busy_runs[0].status, busy_runs[0].error_code) == ("failed", "CLI_RUNNER_BUSY")
            assert (await db.scalars(select(LLMUsageLog))).all() == []
            assert (await db.scalars(select(LLMQuotaReservation))).all() == []
            row = await db.scalar(
                select(ArticleEnrichment).where(ArticleEnrichment.article_id == busy_aid)
            )
            assert (
                await app.state.redis.exists(
                    job_state_key(ai_job_id("enrich", busy_aid, "zh-CN", row.retry_id))
                )
                == 0
            )

        # 验证 daily_call_limit = 1 完好保留：紧接着 1 次 probe 仍成功，再调即 429。
        ok_probe = await admin.post(f"{PROVIDERS}/{saved['id']}/test")
        assert ok_probe.status_code == 200, ok_probe.text
        blocked_probe = await admin.post(f"{PROVIDERS}/{saved['id']}/test")
        assert blocked_probe.status_code == 429
        assert blocked_probe.json()["error"]["code"] == "PROVIDER_CALL_LIMIT_EXCEEDED"

        # 放宽 daily_call_limit 供后续错误重试语义验证。
        async with app.state.sessions() as db:
            provider = await db.get(LLMProvider, provider_id)
            provider.cli_config_json = {"max_concurrency": 8, "timeout_seconds": 60}
            await db.commit()

        # 3) 前置 2 次 CLI_RUNNER_BUSY 后转真实 CLI_EXECUTION_FAILED：
        #    enrich 严格执行 4 次真实尝试，translate 严格执行 3 次真实尝试。
        enrich_calls = 0

        async def busy_then_exec_fail_enrich(self, path, body=None, *, method=None):
            nonlocal enrich_calls
            if path == "/v1/capabilities":
                return {"max_concurrency": 2, "engines": []}
            enrich_calls += 1
            if enrich_calls <= 2:
                raise cli_error("CLI_RUNNER_BUSY")
            raise cli_error("CLI_EXECUTION_FAILED")

        sample_exec = await failed_summary(app, uid)
        exec_aid = UUID(selection(sample_exec)["article_id"])
        exec_batch = await admin.post(BATCHES, json={"articles": [selection(sample_exec)]})
        exec_batch_id = exec_batch.json()["batch_id"]
        with monkeypatch.context() as exec_patch:
            exec_patch.setattr(CLIRunnerClient, "request", busy_then_exec_fail_enrich)
            await _drain_cli_worker(app, worker_queue, limit_seconds=15)

        assert enrich_calls == 6  # 2 次 busy + 4 次真实执行失败
        exec_progress = (await admin.get(f"{BATCHES}/{exec_batch_id}")).json()
        assert (exec_progress["failed"], exec_progress["remaining"]) == (1, 0)
        assert exec_progress["entries"][0]["reason_code"] == "CLI_EXECUTION_FAILED"
        async with app.state.sessions() as db:
            exec_runs = (
                await db.scalars(
                    select(JobRun).where(JobRun.article_id == exec_aid).order_by(JobRun.attempt)
                )
            ).all()
            assert [(r.status, r.error_code, r.attempt) for r in exec_runs] == [
                ("failed", "CLI_EXECUTION_FAILED", 1),
                ("failed", "CLI_EXECUTION_FAILED", 2),
                ("failed", "CLI_EXECUTION_FAILED", 3),
                ("failed", "CLI_EXECUTION_FAILED", 4),
            ]

        tr_calls = 0

        async def busy_then_exec_fail_translate(self, path, body=None, *, method=None):
            nonlocal tr_calls
            if path == "/v1/capabilities":
                return {"max_concurrency": 2, "engines": []}
            tr_calls += 1
            if tr_calls <= 2:
                raise cli_error("CLI_RUNNER_BUSY")
            raise cli_error("CLI_EXECUTION_FAILED")

        tr_aid = UUID(await create_article(app, uid, language="en"))
        assert (await admin.post(f"{ARTICLES}/{tr_aid}/translate")).status_code == 202
        with monkeypatch.context() as tr_patch:
            tr_patch.setattr(CLIRunnerClient, "request", busy_then_exec_fail_translate)
            await _drain_cli_worker(app, worker_queue, limit_seconds=15)

        assert tr_calls == 5  # 2 次 busy + 3 次真实执行失败
        async with app.state.sessions() as db:
            tr_runs = (
                await db.scalars(
                    select(JobRun).where(JobRun.article_id == tr_aid).order_by(JobRun.attempt)
                )
            ).all()
            assert [(r.status, r.error_code, r.attempt) for r in tr_runs] == [
                ("failed", "CLI_EXECUTION_FAILED", 1),
                ("failed", "CLI_EXECUTION_FAILED", 2),
                ("failed", "CLI_EXECUTION_FAILED", 3),
            ]

        # 4) 不可重试真实错误严格在第 1 次尝试即落终态失败。
        immediate_cases = [
            ("CLI_AUTH_REQUIRED", cli_error("CLI_AUTH_REQUIRED")),
            ("CLI_RUNNER_TIMEOUT", cli_error("CLI_RUNNER_TIMEOUT")),
            ("QUOTA_EXCEEDED", AppError(429, "QUOTA_EXCEEDED", "今日配额已用尽。")),
            (
                "PROVIDER_CALL_LIMIT_EXCEEDED",
                AppError(429, "PROVIDER_CALL_LIMIT_EXCEEDED", "今日调用次数已用尽。"),
            ),
            ("INVALID_MODEL_OUTPUT", None),
        ]
        for expected_code, exc in immediate_cases:
            sample = await failed_summary(app, uid)
            aid = UUID(selection(sample)["article_id"])
            resp = await admin.post(BATCHES, json={"articles": [selection(sample)]})
            assert resp.status_code == 202
            bid = resp.json()["batch_id"]

            async def fail_once(self, path, body=None, *, method=None, _exc=exc):
                if path == "/v1/capabilities":
                    return {"max_concurrency": 2, "engines": []}
                if _exc is None:
                    # 返回空对象，经一次 schema 修复后仍报 INVALID_MODEL_OUTPUT。
                    return {"structured_output": {}}
                raise _exc

            with monkeypatch.context() as case_patch:
                case_patch.setattr(CLIRunnerClient, "request", fail_once)
                await _drain_cli_worker(app, worker_queue, limit_seconds=15)

            case_progress = (await admin.get(f"{BATCHES}/{bid}")).json()
            assert (case_progress["failed"], case_progress["remaining"]) == (1, 0)
            assert case_progress["entries"][0]["reason_code"] == expected_code
            async with app.state.sessions() as db:
                case_runs = (await db.scalars(select(JobRun).where(JobRun.article_id == aid))).all()
                assert len(case_runs) == 1
                assert (case_runs[0].status, case_runs[0].error_code, case_runs[0].attempt) == (
                    "failed",
                    expected_code,
                    1,
                )


async def test_cli_slots_real_redis_and_report_busy_recovery(
    app, new_client, batch_cli_runner, monkeypatch
):
    monkeypatch.setattr(reporter, "REPORT_CLI_BUSY_BACKOFF_STEPS", (0.02, 0.02, 0.02))
    batch_cli_runner.reset(delay=0.05)

    # 1) 真实 Redis 7 验证 Lua 脚本：租约过期回收、续约不复活已释放租约、取消立即释放。
    provider_id = uuid4()
    url = f"http://127.0.0.1:19999/{uuid4().hex}"
    global_key, provider_key = cli_slot_keys(url, provider_id)
    ok1, lease1 = await acquire_cli_slot(
        app.state.redis,
        runner_url=url,
        provider_id=provider_id,
        global_limit=1,
        provider_limit=1,
        lease_ttl=0.15,
    )
    assert ok1 and lease1 is not None
    assert await inspect_cli_slots(app.state.redis, runner_url=url, provider_id=provider_id) == (
        1,
        1,
    )
    ok_blocked, _ = await acquire_cli_slot(
        app.state.redis,
        runner_url=url,
        provider_id=provider_id,
        global_limit=1,
        provider_limit=1,
        lease_ttl=10,
    )
    assert ok_blocked is False

    await asyncio.sleep(0.2)
    # 过期租约被纯只读过滤为 0，且 ZSET 原成员未被 inspect_cli_slots 改动。
    assert await inspect_cli_slots(app.state.redis, runner_url=url, provider_id=provider_id) == (
        0,
        0,
    )
    assert await app.state.redis.zcard(global_key) == 1
    ok2, lease2 = await acquire_cli_slot(
        app.state.redis,
        runner_url=url,
        provider_id=provider_id,
        global_limit=1,
        provider_limit=1,
        lease_ttl=10,
    )
    assert ok2 and lease2 is not None
    # 已过期并被回收的 lease1 续约返回 False 且不得复活。
    assert await renew_cli_slot(app.state.redis, lease1) is False
    assert await app.state.redis.zcard(global_key) == 1

    # 取消任务时 hold_cli_slot 立即释放真实 Redis 槽位，随后延迟续约不复活。
    entered = asyncio.Event()

    async def hold_until_cancel():
        async with hold_cli_slot(app.state.redis, lease2, renew_interval=10):
            entered.set()
            await asyncio.sleep(30)

    task = asyncio.create_task(hold_until_cancel())
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await app.state.redis.zcard(global_key) == 0
    assert await app.state.redis.zcard(provider_key) == 0
    assert await renew_cli_slot(app.state.redis, lease2) is False
    assert await app.state.redis.zcard(global_key) == 0

    # 2) reporter Map 并发受 Runner 全局上限约束，短时 CLI_RUNNER_BUSY 退避恢复且零污染。
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        saved = await _configure_cli_provider(
            admin,
            app,
            batch_cli_runner.url,
            name="cli-report",
            max_concurrency=8,
            daily_call_limit=5,
        )
        cli_provider_id = UUID(saved["id"])
        uid = UUID((await admin.get("/api/v1/auth/me")).json()["id"])
        async with app.state.sessions() as db:
            provider = await default_provider(db)
            assert provider.id == cli_provider_id

        runner = CLIRunnerClient(app.state.settings)
        quota = Quota(app.state.sessions, app.state.settings)
        client = LLMClient(provider, app.state.settings, quota, runner=runner)

        orig_request = runner.request
        orig_frames = runner.frames
        map_busy_left = 2
        stream_busy_left = 2

        async def flaky_request(path, body=None, *, method=None):
            nonlocal map_busy_left
            if path.endswith("/execute") and map_busy_left > 0:
                map_busy_left -= 1
                raise cli_error("CLI_RUNNER_BUSY")
            return await orig_request(path, body, method=method)

        async def flaky_frames(path, body=None, *, stream=False, method=None):
            nonlocal stream_busy_left
            if stream and stream_busy_left > 0:
                stream_busy_left -= 1
                raise cli_error("CLI_RUNNER_BUSY")
            async for frame in orig_frames(path, body, stream=stream, method=method):
                yield frame

        monkeypatch.setattr(runner, "request", flaky_request)
        monkeypatch.setattr(runner, "frames", flaky_frames)

        materials = [
            Material(idx, f"Title {idx}", "Source", "2026-12-14", "One", [], "Lead", "Body")
            for idx in range(1, 5)
        ]
        batches = [
            MapBatch(
                materials=[mat],
                messages=[
                    {"role": "system", "content": "输出 notes 含 revisit 布尔值。"},
                    {
                        "role": "user",
                        "content": json.dumps({"articles": [{"source": mat.reference}]}),
                    },
                ],
                output_tokens=100,
            )
            for mat in materials
        ]
        plan = ReportPlan(
            strategy="map_reduce",
            context_window=64000,
            material_budget=16000,
            output_tokens=200,
            instructions=[{"role": "user", "content": "综合要点并保留引用编号。"}],
            direct=None,
            batches=batches,
        )

        async def emit(event: str, payload: dict) -> None:
            return None

        text, invalid = await synthesize(
            client, uuid4(), uid, plan, materials, emit, report_attempt=1
        )
        assert "[1]" in text and invalid == 0
        assert map_busy_left == 0 and stream_busy_left == 0
        # 4 批 Map 并发受 Runner 全局上限 2 约束。
        assert batch_cli_runner.read()["peak"] <= 2

        # 4 次 Map + 1 次 Reduce 恰好消耗 5 次 daily_call_limit，4 次繁忙退避零误差、零 error 日志。
        async with app.state.sessions() as db:
            reservations = (await db.scalars(select(LLMQuotaReservation))).all()
            logs = (
                await db.scalars(
                    select(LLMUsageLog).where(LLMUsageLog.provider_id == cli_provider_id)
                )
            ).all()
            assert reservations == []
            assert len(logs) == 5
            assert all(row.status == "ok" for row in logs)


async def test_cli_batch_mixed_with_manual_and_scheduled_reports_unified_slots(
    app, new_client, worker_queue, batch_cli_runner, monkeypatch
):
    monkeypatch.setattr(cli_slots, "CLI_SLOT_BACKOFF_STEPS", (0.04, 0.06, 0.08))
    monkeypatch.setattr(cli_slots, "REPORT_CLI_SLOT_DEFER_STEPS", (0.04, 0.06, 0.08))
    monkeypatch.setattr(reporter, "REPORT_SLOT_WAIT_BACKOFF_STEPS", (0.04, 0.06))
    batch_cli_runner.reset(delay=0.12)

    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        saved = await _configure_cli_provider(
            admin, app, batch_cli_runner.url, name="cli-unified", max_concurrency=8
        )
        provider_id = UUID(saved["id"])
        uid = (await admin.get("/api/v1/auth/me")).json()["id"]

        # 1) 8 篇批量摘要 + 3 篇全文翻译。
        samples = [await failed_summary(app, uid) for _ in range(8)]
        batch_resp = await admin.post(
            BATCHES, json={"articles": [selection(sample) for sample in samples]}
        )
        assert batch_resp.status_code == 202 and batch_resp.json()["queued"] == 8
        batch_id = batch_resp.json()["batch_id"]

        translate_ids = []
        for _ in range(3):
            aid = await create_article(app, uid, language="en")
            tr_resp = await admin.post(f"{ARTICLES}/{aid}/translate")
            assert tr_resp.status_code == 202, tr_resp.text
            translate_ids.append(UUID(aid))

        # 2) 17 篇文章分别用于手动 Direct、手动 Map-Reduce 与定时报告。
        report_aids = [await create_article(app, uid, language="zh-CN") for _ in range(17)]
        direct_resp = await admin.post(
            REPORTS,
            json={"article_ids": report_aids[:2], "extra_instructions": "直接综合要点。"},
        )
        assert direct_resp.status_code == 201, direct_resp.text
        assert direct_resp.json()["synthesis_strategy"] == "direct"
        direct_id = UUID(direct_resp.json()["id"])

        mr_resp = await admin.post(
            REPORTS,
            json={"article_ids": report_aids, "extra_instructions": "分层综合全部观测。"},
        )
        assert mr_resp.status_code == 201, mr_resp.text
        assert mr_resp.json()["synthesis_strategy"] == "map_reduce"
        mr_id = UUID(mr_resp.json()["id"])

        sched_resp = await admin.post(
            SCHEDULES,
            json={
                "name": "并发定时简报",
                "schedule_type": "daily",
                "schedule_config": {"hour": 8, "minute": 0},
                "max_articles": 3,
                "filter_config": {"date_field": "fetched_at"},
                "extra_instructions": "定时综合近期观测。",
            },
        )
        assert sched_resp.status_code == 201, sched_resp.text
        schedule_id = sched_resp.json()["id"]
        run_resp = await admin.post(f"{SCHEDULES}/{schedule_id}/run-now")
        assert run_resp.status_code == 202, run_resp.text
        run_id = UUID(run_resp.json()["id"])

        # 同一 Worker 并发消化全部任务（runner_max=2），全部平稳排队成功。
        await _drain_cli_worker(app, worker_queue, limit_seconds=60.0)

        progress = (await admin.get(f"{BATCHES}/{batch_id}")).json()
        assert (progress["succeeded"], progress["failed"], progress["remaining"]) == (8, 0, 0)

        direct_detail = (await admin.get(f"{REPORTS}/{direct_id}")).json()
        mr_detail = (await admin.get(f"{REPORTS}/{mr_id}")).json()
        assert direct_detail["status"] == "completed" and "[1]" in direct_detail["content_markdown"]
        assert mr_detail["status"] == "completed" and "[1]" in mr_detail["content_markdown"]

        sched_runs = (await admin.get(f"{SCHEDULES}/{schedule_id}/runs")).json()
        assert len(sched_runs) == 1 and sched_runs[0]["status"] == "succeeded"

        metrics = batch_cli_runner.read()
        assert metrics["active"] == 0
        assert metrics["peak"] <= 2

        async with app.state.sessions() as db:
            translations = (
                await db.scalars(
                    select(ArticleTranslation).where(
                        ArticleTranslation.article_id.in_(translate_ids)
                    )
                )
            ).all()
            assert len(translations) == 3 and all(row.status == "completed" for row in translations)
            assert (await db.scalars(select(LLMQuotaReservation))).all() == []
            logs = (
                await db.scalars(select(LLMUsageLog).where(LLMUsageLog.provider_id == provider_id))
            ).all()
            assert logs and all(row.status == "ok" for row in logs)

        assert await inspect_cli_slots(
            app.state.redis, runner_url=batch_cli_runner.url, provider_id=provider_id
        ) == (0, 0)
        assert await app.state.redis.exists(job_state_key(report_job_id(direct_id, 1))) == 0
        assert await app.state.redis.exists(job_state_key(report_job_id(mr_id, 1))) == 0
        assert await app.state.redis.exists(job_state_key(f"report-run:{run_id}")) == 0


async def test_report_cli_slot_queue_sse_cancel_and_exhaustion(
    app, new_client, worker_queue, batch_cli_runner, monkeypatch
):
    monkeypatch.setattr(cli_slots, "REPORT_CLI_SLOT_DEFER_STEPS", (0.04,))
    monkeypatch.setattr(cli_slots, "REPORT_CLI_SLOT_MAX_DEFERRALS", 2)
    monkeypatch.setattr(report_stream, "POLL_SECONDS", 0.03)
    batch_cli_runner.reset(delay=0.05)

    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        saved = await _configure_cli_provider(
            admin, app, batch_cli_runner.url, name="cli-report-queue", max_concurrency=8
        )
        provider_id = UUID(saved["id"])
        uid = (await admin.get("/api/v1/auth/me")).json()["id"]
        aid = await create_article(app, uid, language="zh-CN")

        # 外部占满全部 2 个 Runner 槽位。
        ok1, lease1 = await acquire_cli_slot(
            app.state.redis,
            runner_url=batch_cli_runner.url,
            provider_id=provider_id,
            global_limit=2,
            provider_limit=2,
        )
        ok2, lease2 = await acquire_cli_slot(
            app.state.redis,
            runner_url=batch_cli_runner.url,
            provider_id=provider_id,
            global_limit=2,
            provider_limit=2,
        )
        assert ok1 and ok2 and lease1 is not None and lease2 is not None
        try:
            # 1) 预认领 pending 期通过 SSE 上报 queue 进度，取消后迅速收敛为 cancelled 且清状态。
            created = await admin.post(
                REPORTS, json={"article_ids": [aid], "extra_instructions": "排队取消验证。"}
            )
            assert created.status_code == 201, created.text
            cancel_id = UUID(created.json()["id"])

            monkeypatch.setattr(cli_slots, "REPORT_CLI_SLOT_DEFER_STEPS", (5.0,))
            monkeypatch.setattr(cli_slots, "REPORT_CLI_SLOT_MAX_DEFERRALS", 10)
            from arq import Retry

            ctx = {
                "settings": app.state.settings,
                "sessions": app.state.sessions,
                "redis": app.state.redis,
                "job_try": 1,
            }
            with pytest.raises(Retry):
                await generate_report_job(ctx, str(cancel_id), 1)
            assert (await admin.get(f"{REPORTS}/{cancel_id}")).json()["status"] == "pending"

            async def cancel_soon():
                await asyncio.sleep(0.08)
                resp = await admin.post(f"{REPORTS}/{cancel_id}/cancel")
                assert resp.status_code == 200 and resp.json()["status"] == "cancelled"

            async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
                sse_task = tasks.create_task(admin.get(f"{REPORTS}/{cancel_id}/stream"))
                tasks.create_task(cancel_soon())
            events = parse_events(sse_task.result())
            assert events[0][0] == "meta" and events[0][1]["status"] == "pending"
            assert any(ev == "progress" and data["stage"] == "queue" for ev, data in events)
            assert events[-1][0] == "error" and events[-1][1]["code"] == "REPORT_CANCELLED"

            # 下次唤醒预检直接退出并清理 job_state。
            await generate_report_job(ctx, str(cancel_id), 1)
            assert await app.state.redis.exists(job_state_key(report_job_id(cancel_id, 1))) == 0

            # 1.5) 排队后槽位释放：SSE 按序推送 queue -> direct -> delta -> done。
            batch_cli_runner.reset(delay=0.25)
            monkeypatch.setattr(report_stream, "POLL_SECONDS", 0.02)
            queued_ok = await admin.post(
                REPORTS, json={"article_ids": [aid], "extra_instructions": "排队转执行验证。"}
            )
            assert queued_ok.status_code == 201
            queued_ok_id = UUID(queued_ok.json()["id"])
            with pytest.raises(Retry):
                await generate_report_job(ctx, str(queued_ok_id), 1)
            assert (await admin.get(f"{REPORTS}/{queued_ok_id}")).json()["status"] == "pending"

            async def release_and_run():
                await asyncio.sleep(0.08)
                await release_cli_slot(app.state.redis, lease1)
                await generate_report_job(ctx, str(queued_ok_id), 1)

            async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
                ok_sse_task = tasks.create_task(admin.get(f"{REPORTS}/{queued_ok_id}/stream"))
                tasks.create_task(release_and_run())
            ok_events = parse_events(ok_sse_task.result())
            ok_stages = [data["stage"] for ev, data in ok_events if ev == "progress"]
            assert ok_stages == ["queue", "direct"]
            assert ok_events[-1][0] == "done"
            batch_cli_runner.reset(delay=0.05)

            # 重新占满全部 2 个槽位，验证预认领等待耗尽收敛。
            ok1_re, lease1 = await acquire_cli_slot(
                app.state.redis,
                runner_url=batch_cli_runner.url,
                provider_id=provider_id,
                global_limit=2,
                provider_limit=2,
            )
            assert ok1_re and lease1 is not None
            async with app.state.sessions() as db:
                # 清理 1.5 产生的用量日志，便于后续耗尽场景断言零用量。
                for log in (await db.scalars(select(LLMUsageLog))).all():
                    await db.delete(log)
                await db.commit()

            # 2) 等待耗尽：手动报告与定时报告均标为 failed(CLI_RUNNER_BUSY) 且记单条 JobRun。
            monkeypatch.setattr(cli_slots, "REPORT_CLI_SLOT_DEFER_STEPS", (0.02,))
            monkeypatch.setattr(cli_slots, "REPORT_CLI_SLOT_MAX_DEFERRALS", 2)

            exhaust_resp = await admin.post(
                REPORTS, json={"article_ids": [aid], "extra_instructions": "耗尽验证。"}
            )
            assert exhaust_resp.status_code == 201
            exhaust_id = UUID(exhaust_resp.json()["id"])

            sched_resp = await admin.post(
                SCHEDULES,
                json={
                    "name": "耗尽定时简报",
                    "schedule_type": "daily",
                    "schedule_config": {"hour": 9, "minute": 0},
                    "filter_config": {"date_field": "fetched_at"},
                    "extra_instructions": "定时耗尽验证。",
                },
            )
            assert sched_resp.status_code == 201
            sched_id = sched_resp.json()["id"]
            run_resp = await admin.post(f"{SCHEDULES}/{sched_id}/run-now")
            assert run_resp.status_code == 202
            run_id = UUID(run_resp.json()["id"])

            await _drain_cli_worker(app, worker_queue, limit_seconds=15.0)
        finally:
            await release_cli_slot(app.state.redis, lease1)
            await release_cli_slot(app.state.redis, lease2)

        failed_report = (await admin.get(f"{REPORTS}/{exhaust_id}")).json()
        assert (failed_report["status"], failed_report["error_code"]) == (
            "failed",
            "CLI_RUNNER_BUSY",
        )
        async with app.state.sessions() as db:
            report_runs = (
                await db.scalars(
                    select(JobRun).where(JobRun.idempotency_key == report_job_id(exhaust_id, 1))
                )
            ).all()
            assert len(report_runs) == 1
            assert (report_runs[0].status, report_runs[0].error_code) == (
                "failed",
                "CLI_RUNNER_BUSY",
            )
            sched_run = await db.get(ReportScheduleRun, run_id)
            assert sched_run is not None
            assert (sched_run.status, sched_run.error_code) == ("failed", "CLI_RUNNER_BUSY")
            assert (await db.scalars(select(LLMUsageLog))).all() == []
            assert (await db.scalars(select(LLMQuotaReservation))).all() == []

        assert await app.state.redis.exists(job_state_key(report_job_id(exhaust_id, 1))) == 0
        assert await app.state.redis.exists(job_state_key(f"report-run:{run_id}")) == 0
        assert await inspect_cli_slots(
            app.state.redis, runner_url=batch_cli_runner.url, provider_id=provider_id
        ) == (0, 0)


async def test_interactive_cli_callers_share_runner_and_respect_slots(
    app, new_client, worker_queue, batch_cli_runner, monkeypatch
):
    monkeypatch.setattr(cli_slots, "PROBE_CLI_SLOT_BACKOFF_STEPS", (0.02, 0.02))
    monkeypatch.setattr(cli_slots, "PROBE_CLI_SLOT_MAX_WAIT_SECONDS", 0.08)
    monkeypatch.setattr(cli_slots, "INTERACTIVE_CLI_SLOT_BACKOFF_STEPS", (0.02, 0.02))
    monkeypatch.setattr(cli_slots, "INTERACTIVE_CLI_SLOT_MAX_WAIT_SECONDS", 0.08)
    batch_cli_runner.reset(delay=0.05)

    upstream = DriftNetwork(monkeypatch)
    assert isinstance(upstream, StudioNetwork)

    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        saved = await _configure_cli_provider(
            admin, app, batch_cli_runner.url, name="cli-interactive", max_concurrency=8
        )
        provider_id = UUID(saved["id"])
        uid = (await admin.get("/api/v1/auth/me")).json()["id"]

        # 1) 槽位满时 probe 快速返回 503 CLI_RUNNER_BUSY，零用量、零预留。
        ok1, lease1 = await acquire_cli_slot(
            app.state.redis,
            runner_url=batch_cli_runner.url,
            provider_id=provider_id,
            global_limit=2,
            provider_limit=2,
        )
        ok2, lease2 = await acquire_cli_slot(
            app.state.redis,
            runner_url=batch_cli_runner.url,
            provider_id=provider_id,
            global_limit=2,
            provider_limit=2,
        )
        assert ok1 and ok2 and lease1 is not None and lease2 is not None
        try:
            busy_probe = await admin.post(f"{PROVIDERS}/{saved['id']}/test")
            assert busy_probe.status_code == 503
            assert busy_probe.json()["error"]["code"] == "CLI_RUNNER_BUSY"

            # scraper_studio 同样在槽位满超时后快速返回 503 CLI_RUNNER_BUSY。
            studio_path, _ = await draft(admin, url=f"{STUDIO_BASE}/news")
            busy_studio = await admin.post(studio_path + "/generate")
            assert busy_studio.status_code == 503
            assert busy_studio.json()["error"]["code"] == "CLI_RUNNER_BUSY"
        finally:
            await release_cli_slot(app.state.redis, lease1)
            await release_cli_slot(app.state.redis, lease2)

        async with app.state.sessions() as db:
            assert (await db.scalars(select(LLMUsageLog))).all() == []
            assert (await db.scalars(select(LLMQuotaReservation))).all() == []

        # 2) 槽位释放后三类交互调用均复用共享 app.state.cli_runner 并成功。
        monkeypatch.setattr(cli_slots, "PROBE_CLI_SLOT_MAX_WAIT_SECONDS", 2.0)
        monkeypatch.setattr(cli_slots, "INTERACTIVE_CLI_SLOT_MAX_WAIT_SECONDS", 2.0)
        ok_probe = await admin.post(f"{PROVIDERS}/{saved['id']}/test")
        assert ok_probe.status_code == 200 and ok_probe.json()["ok"] is True
        assert app.state.cli_runner.url == batch_cli_runner.url
        assert app.state.cli_runner.cached is not None

        generated = await generate(admin, studio_path)
        assert generated["current_spec"]["entry_url"] == f"{STUDIO_BASE}/news"
        created_src = await save(admin, studio_path, visibility="shared")
        assert created_src.status_code == 201, created_src.text
        source_id = created_src.json()["id"]

        # 构造采集漂移告警：槽位短暂占满时 drift_service 等待槽位释放后成功并归还槽位。
        await capture(app, source_id)
        upstream.layout = "partial"
        await capture(app, source_id)
        await capture(app, source_id)
        upstream.layout = "updated"
        upstream.repair = {**HTML_SPEC, "list_selector": "main > section.story"}
        ok_d1, d_lease1 = await acquire_cli_slot(
            app.state.redis,
            runner_url=batch_cli_runner.url,
            provider_id=provider_id,
            global_limit=2,
            provider_limit=2,
        )
        ok_d2, d_lease2 = await acquire_cli_slot(
            app.state.redis,
            runner_url=batch_cli_runner.url,
            provider_id=provider_id,
            global_limit=2,
            provider_limit=2,
        )
        assert ok_d1 and ok_d2 and d_lease1 is not None and d_lease2 is not None

        async def release_drift_slot():
            await asyncio.sleep(0.05)
            await release_cli_slot(app.state.redis, d_lease1)

        try:
            async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
                diag_task = tasks.create_task(admin.post(f"{SOURCES}/{source_id}/drift/diagnose"))
                tasks.create_task(release_drift_slot())
            diagnosed = diag_task.result()
            assert diagnosed.status_code == 200, diagnosed.text
            assert diagnosed.json()["status"] == "proposal_ready"
        finally:
            await release_cli_slot(app.state.redis, d_lease1)
            await release_cli_slot(app.state.redis, d_lease2)
        assert await inspect_cli_slots(
            app.state.redis, runner_url=batch_cli_runner.url, provider_id=provider_id
        ) == (0, 0)

        # 3) probe 持槽期间，后台 enrich 感知 Redis 槽位占用走健康 slot_busy 轨道，runner_busy=0。
        async with app.state.sessions() as db:
            provider = await db.get(LLMProvider, provider_id)
            provider.cli_config_json = {"max_concurrency": 1, "timeout_seconds": 60}
            await db.commit()

        batch_cli_runner.reset(delay=0.05)
        sample = await failed_summary(app, uid)
        sample_aid = UUID(selection(sample)["article_id"])
        retry_id = None
        async with app.state.sessions() as db:
            row = await db.scalar(
                select(ArticleEnrichment).where(ArticleEnrichment.article_id == sample_aid)
            )
            assert row is not None
            row.status = "pending"
            retry_id = row.retry_id
            await db.commit()

        from arq import Retry

        probe_started = asyncio.Event()
        release_probe = asyncio.Event()
        orig_probe_req = app.state.cli_runner.request

        async def tracked_request(path, body=None, *, method=None):
            if path.endswith("/execute"):
                probe_started.set()
                await release_probe.wait()
            return await orig_probe_req(path, body, method=method)

        monkeypatch.setattr(app.state.cli_runner, "request", tracked_request)
        probe_task = asyncio.create_task(admin.post(f"{PROVIDERS}/{saved['id']}/test"))
        try:
            await asyncio.wait_for(probe_started.wait(), timeout=5.0)
            assert await inspect_cli_slots(
                app.state.redis, runner_url=batch_cli_runner.url, provider_id=provider_id
            ) == (1, 1)

            enrich_ctx = {
                "settings": app.state.settings,
                "sessions": app.state.sessions,
                "redis": app.state.redis,
                "job_try": 1,
            }
            with pytest.raises(Retry):
                await enrich_article_job(
                    enrich_ctx, str(sample_aid), "zh-CN", str(retry_id) if retry_id else None
                )
            state = await load_job_state(
                app.state.redis, ai_job_id("enrich", sample_aid, "zh-CN", retry_id)
            )
            assert state.slot_busy_count == 1
            assert state.runner_busy_count == 0
        finally:
            release_probe.set()

        probe_res = await probe_task
        assert probe_res.status_code == 200
        assert await inspect_cli_slots(
            app.state.redis, runner_url=batch_cli_runner.url, provider_id=provider_id
        ) == (0, 0)
