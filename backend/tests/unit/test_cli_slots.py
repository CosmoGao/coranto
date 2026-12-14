import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from pydantic import BaseModel, SecretStr
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.config import Settings
from app.core.errors import AppError
from app.models.providers import LLMProvider
from app.models.reader import ArticleTranslation
from app.models.sources import Article
from app.services.ai import cli_slots, reporter
from app.services.ai.cli_runner_client import CLIRunnerClient
from app.services.ai.cli_runner_client import error as cli_error
from app.services.ai.cli_slots import (
    ACQUIRE_SLOT_SCRIPT,
    RELEASE_SLOT_SCRIPT,
    RENEW_SLOT_SCRIPT,
    AIJobState,
    acquire_cli_slot,
    clear_job_state,
    cli_slot_keys,
    cli_slot_scope,
    hold_cli_slot,
    job_state_key,
    load_job_state,
    record_error_attempt,
    record_runner_busy,
    record_slot_busy,
    release_cli_slot,
    renew_cli_slot,
)
from app.services.ai.provider import LLMClient
from app.services.ai.queue import (
    ENRICH_MAX_TRIES,
    ENRICH_RETRIES,
    TRANSLATE_MAX_TRIES,
    TRANSLATE_RETRIES,
)
from app.services.ai.reporter import MapBatch, Material, ReportPlan, _map_batches, synthesize
from app.services.ai.translator import translate


class FakeSlotRedis:
    """在内存中按与 Redis Lua 一致的语义模拟 ZSET 槽位脚本与 HASH 任务状态。"""

    def __init__(self) -> None:
        self.zsets: dict[str, dict[str, float]] = {}
        self.hashes: dict[str, dict[bytes, bytes]] = {}
        self.ttls: dict[str, int] = {}
        self.fail_next_eval = False

    async def eval(self, script: str, numkeys: int, *keys_and_args):
        if self.fail_next_eval:
            self.fail_next_eval = False
            raise RedisConnectionError("fixture redis error")
        keys = keys_and_args[:numkeys]
        args = keys_and_args[numkeys:]
        if script == ACQUIRE_SLOT_SCRIPT:
            global_key, provider_key = keys
            now, expires_at, ttl, global_limit, provider_limit, lease_id = (
                float(args[0]),
                float(args[1]),
                int(args[2]),
                int(args[3]),
                int(args[4]),
                str(args[5]),
            )
            g = self.zsets.setdefault(global_key, {})
            p = self.zsets.setdefault(provider_key, {})
            for store in (g, p):
                expired = [member for member, score in store.items() if score <= now]
                for member in expired:
                    del store[member]
            if len(g) < global_limit and len(p) < provider_limit:
                g[lease_id] = expires_at
                p[lease_id] = expires_at
                self.ttls[global_key] = ttl
                self.ttls[provider_key] = ttl
                return 1
            return 0
        if script == RENEW_SLOT_SCRIPT:
            global_key, provider_key = keys
            expires_at, ttl, lease_id = float(args[0]), int(args[1]), str(args[2])
            g = self.zsets.get(global_key, {})
            p = self.zsets.get(provider_key, {})
            if lease_id in g and lease_id in p:
                g[lease_id] = expires_at
                p[lease_id] = expires_at
                self.ttls[global_key] = ttl
                self.ttls[provider_key] = ttl
                return 1
            g.pop(lease_id, None)
            p.pop(lease_id, None)
            return 0
        if script == RELEASE_SLOT_SCRIPT:
            global_key, provider_key = keys
            lease_id = str(args[0])
            removed = 0
            if lease_id in self.zsets.get(global_key, {}):
                del self.zsets[global_key][lease_id]
                removed += 1
            if lease_id in self.zsets.get(provider_key, {}):
                del self.zsets[provider_key][lease_id]
                removed += 1
            return removed
        raise AssertionError("unexpected script")

    async def hgetall(self, key: str) -> dict[bytes, bytes]:
        return dict(self.hashes.get(key, {}))

    async def hset(self, key: str, *, mapping: dict[str, str]) -> int:
        bucket = self.hashes.setdefault(key, {})
        for field, value in mapping.items():
            bucket[field.encode()] = value.encode()
        return len(mapping)

    async def expire(self, key: str, ttl: int) -> bool:
        self.ttls[key] = ttl
        return True

    async def delete(self, key: str) -> int:
        existed = key in self.hashes or key in self.zsets
        self.hashes.pop(key, None)
        self.zsets.pop(key, None)
        self.ttls.pop(key, None)
        return int(existed)


def _cli_provider(max_concurrency: int = 8) -> LLMProvider:
    return LLMProvider(
        id=uuid4(),
        name="cli-unit",
        base_url="",
        provider_type="cli_native",
        cli_engine="agy",
        cli_config_json={"max_concurrency": max_concurrency, "timeout_seconds": 60},
        light_model="fixture-light",
        reasoning_model="fixture-reasoning",
        max_context_tokens=64000,
    )


def _http_provider() -> LLMProvider:
    return LLMProvider(
        id=uuid4(),
        name="http-unit",
        base_url="https://example.invalid/v1",
        provider_type="openai_compatible",
        cli_engine=None,
        cli_config_json={},
        light_model="fixture-light",
        reasoning_model="fixture-reasoning",
        max_context_tokens=64000,
    )


def _settings(runner_url: str = "http://cli-runner:8095") -> Settings:
    settings = Settings.model_construct(coranto_cli_runner_url=runner_url)
    settings.coranto_cli_runner_token = SecretStr("fixture")
    settings.coranto_cli_runner_timeout_seconds = 180
    return settings


def test_slot_scope_and_max_tries_constants():
    assert cli_slot_scope("http://cli-runner:8095") == cli_slot_scope("http://cli-runner:8095/")
    assert cli_slot_scope("http://127.0.0.1:10001") != cli_slot_scope("http://127.0.0.1:10002")
    assert len(cli_slot_scope("http://cli-runner:8095")) == 16
    assert (
        ENRICH_MAX_TRIES
        == cli_slots.CLI_SLOT_MAX_DEFERRALS
        + cli_slots.CLI_RUNNER_BUSY_MAX_DEFERRALS
        + len(ENRICH_RETRIES)
        + 2
    )
    assert (
        TRANSLATE_MAX_TRIES
        == cli_slots.CLI_SLOT_MAX_DEFERRALS
        + cli_slots.CLI_RUNNER_BUSY_MAX_DEFERRALS
        + len(TRANSLATE_RETRIES)
        + 2
    )


async def test_cli_slot_limits_expiry_reclamation_and_no_resurrection(monkeypatch):
    clock = 1000.0
    monkeypatch.setattr(cli_slots, "_now", lambda: clock)
    redis = FakeSlotRedis()
    provider_a = uuid4()
    provider_b = uuid4()
    url = "http://127.0.0.1:18095"

    # 全局上限 2、单服务上限 2 时最多并发持有 2 个租约。
    ok1, lease1 = await acquire_cli_slot(
        redis,
        runner_url=url,
        provider_id=provider_a,
        global_limit=2,
        provider_limit=2,
        lease_ttl=10,
    )
    ok2, lease2 = await acquire_cli_slot(
        redis,
        runner_url=url,
        provider_id=provider_a,
        global_limit=2,
        provider_limit=2,
        lease_ttl=10,
    )
    ok3, lease3 = await acquire_cli_slot(
        redis,
        runner_url=url,
        provider_id=provider_a,
        global_limit=2,
        provider_limit=2,
        lease_ttl=10,
    )
    assert (ok1, ok2, ok3) == (True, True, False)
    assert lease1 is not None and lease2 is not None and lease3 is None

    # 仅续约 lease1；到 t=1010.0 时 lease2 过期被回收，lease1 仍有效。
    clock = 1005.0
    assert await renew_cli_slot(redis, lease1) is True
    clock = 1010.0
    ok4, lease4 = await acquire_cli_slot(
        redis,
        runner_url=url,
        provider_id=provider_b,
        global_limit=2,
        provider_limit=1,
        lease_ttl=10,
    )
    assert ok4 is True and lease4 is not None

    # 已被过期回收的 lease2 收到延迟续约时不得复活。
    assert await renew_cli_slot(redis, lease2) is False
    global_key, provider_a_key = cli_slot_keys(url, provider_a)
    assert lease2.lease_id not in redis.zsets[global_key]
    assert lease2.lease_id not in redis.zsets[provider_a_key]

    # 显式释放 lease1 后，延迟续约同样不得复活。
    assert await release_cli_slot(redis, lease1) == 2
    assert await renew_cli_slot(redis, lease1) is False
    assert lease1.lease_id not in redis.zsets[global_key]
    assert lease1.lease_id not in redis.zsets[provider_a_key]

    # RedisError 时安全放行，不抛出异常。
    redis.fail_next_eval = True
    bypassed, bypass_lease = await acquire_cli_slot(
        redis, runner_url=url, provider_id=provider_a, global_limit=2, provider_limit=2
    )
    assert bypassed is True and bypass_lease is None


async def test_hold_cli_slot_renews_and_releases_on_cancel_and_error(monkeypatch):
    clock = 2000.0
    monkeypatch.setattr(cli_slots, "_now", lambda: clock)
    redis = FakeSlotRedis()
    provider_id = uuid4()
    url = "http://127.0.0.1:18096"
    global_key, provider_key = cli_slot_keys(url, provider_id)

    # 正常执行期间后台续约生效，退出时立即释放。
    ok, lease = await acquire_cli_slot(
        redis,
        runner_url=url,
        provider_id=provider_id,
        global_limit=1,
        provider_limit=1,
        lease_ttl=10,
    )
    assert ok and lease is not None
    initial_expiry = redis.zsets[global_key][lease.lease_id]
    async with hold_cli_slot(redis, lease, renew_interval=0.02):
        clock = 2003.0
        await asyncio.sleep(0.05)
        assert redis.zsets[global_key][lease.lease_id] > initial_expiry
    assert redis.zsets[global_key] == {} and redis.zsets[provider_key] == {}

    # 任务被取消时，finally 屏蔽取消并立即释放槽位。
    ok, lease = await acquire_cli_slot(
        redis,
        runner_url=url,
        provider_id=provider_id,
        global_limit=1,
        provider_limit=1,
        lease_ttl=10,
    )
    assert ok and lease is not None
    entered = asyncio.Event()

    async def cancelled_job():
        async with hold_cli_slot(redis, lease, renew_interval=10):
            entered.set()
            await asyncio.sleep(30)

    task = asyncio.create_task(cancelled_job())
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert redis.zsets[global_key] == {} and redis.zsets[provider_key] == {}

    # 业务异常退出时立即释放槽位。
    ok, lease = await acquire_cli_slot(
        redis,
        runner_url=url,
        provider_id=provider_id,
        global_limit=1,
        provider_limit=1,
        lease_ttl=10,
    )
    assert ok and lease is not None
    with pytest.raises(RuntimeError, match="boom"):
        async with hold_cli_slot(redis, lease, renew_interval=10):
            raise RuntimeError("boom")
    assert redis.zsets[global_key] == {} and redis.zsets[provider_key] == {}


async def test_job_state_dual_track_bounds_and_error_attempt(monkeypatch):
    clock = 5000.0
    monkeypatch.setattr(cli_slots, "_now", lambda: clock)
    monkeypatch.setattr(cli_slots, "CLI_SLOT_BACKOFF_STEPS", (3, 5))
    monkeypatch.setattr(cli_slots, "CLI_SLOT_MAX_DEFERRALS", 2)
    monkeypatch.setattr(cli_slots, "CLI_SLOT_MAX_WAIT_SECONDS", 100)
    monkeypatch.setattr(cli_slots, "CLI_RUNNER_BUSY_BACKOFF_STEPS", (5, 10))
    monkeypatch.setattr(cli_slots, "CLI_RUNNER_BUSY_MAX_DEFERRALS", 2)
    monkeypatch.setattr(cli_slots, "CLI_RUNNER_BUSY_MAX_WAIT_SECONDS", 30)

    redis = FakeSlotRedis()
    job_id = "enrich:test-job"

    delay1, state1 = await record_slot_busy(redis, job_id, arq_try=1)
    assert delay1 is not None and 3 * 0.85 <= delay1 <= 3 * 1.15
    assert state1.slot_busy_count == 1 and state1.slot_busy_first_at == 5000.0
    assert redis.ttls[job_state_key(job_id)] == 100 + cli_slots.JOB_STATE_EXTRA_TTL

    delay2, state2 = await record_slot_busy(redis, job_id, arq_try=2)
    assert delay2 is not None and 5 * 0.85 <= delay2 <= 5 * 1.15
    assert state2.slot_busy_count == 2

    # 超过 slot_busy 次数上限返回 None。
    exhausted, state3 = await record_slot_busy(redis, job_id, arq_try=3)
    assert exhausted is None and state3.slot_busy_count == 3

    # runner_busy 独立计数且受时间窗约束。
    r1, rstate1 = await record_runner_busy(redis, job_id, arq_try=4)
    assert r1 is not None and 5 * 0.85 <= r1 <= 5 * 1.15
    assert rstate1.runner_busy_count == 1
    clock = 5030.0
    r_timeout, _ = await record_runner_busy(redis, job_id, arq_try=5)
    assert r_timeout is None

    # 真实错误尝试次数不消耗于繁忙退避，也不因 max_tries 放宽而超发。
    loaded = await load_job_state(redis, job_id)
    assert loaded.slot_busy_count == 2 and loaded.runner_busy_count == 1
    assert loaded.error_attempt(4) == 1
    await record_error_attempt(redis, job_id, 1)
    loaded = await load_job_state(redis, job_id)
    assert loaded.error_attempt(5) == 2
    assert loaded.error_attempt(1) == 2

    # 清理后状态归零。
    await clear_job_state(redis, job_id)
    assert await load_job_state(redis, job_id) == AIJobState()


async def test_llm_client_busy_releases_quota_and_effective_concurrency():
    class Sample(BaseModel):
        answer: str

    settings = _settings()
    runner = CLIRunnerClient(settings)
    runner.runner_max_concurrency = AsyncMock(return_value=2)
    quota = AsyncMock()
    quota.reserve = AsyncMock(return_value=uuid4())

    cli_client = LLMClient(_cli_provider(max_concurrency=8), settings, quota, runner=runner)
    assert cli_client.runner is runner
    assert await cli_client.effective_concurrency(4) == 2

    low_cli = LLMClient(_cli_provider(max_concurrency=1), settings, quota, runner=runner)
    assert await low_cli.effective_concurrency(4) == 1

    http_client = LLMClient(_http_provider(), settings, quota, runner=runner)
    assert http_client.runner is None
    assert await http_client.effective_concurrency(4) == 4

    # 非流式 CLI_RUNNER_BUSY 走 quota.release，不写 finish。
    runner.request = AsyncMock(side_effect=cli_error("CLI_RUNNER_BUSY"))
    with pytest.raises(AppError) as busy:
        await cli_client.structured(
            cli_client.charge("enrich", None),
            [{"role": "user", "content": "hi"}],
            Sample,
            max_tokens=64,
        )
    assert busy.value.code == "CLI_RUNNER_BUSY"
    assert quota.release.await_count == 1
    assert quota.finish.await_count == 0

    # 其他真实错误保持原有 quota.finish 语义。
    for code in (
        "CLI_EXECUTION_FAILED",
        "CLI_AUTH_REQUIRED",
        "CLI_RUNNER_DISABLED",
        "CLI_RUNNER_UNAVAILABLE",
        "CLI_RUNNER_TIMEOUT",
    ):
        quota.release.reset_mock()
        quota.finish.reset_mock()
        runner.request = AsyncMock(side_effect=cli_error(code))
        with pytest.raises(AppError) as failure:
            await cli_client.probe(uuid4())
        assert failure.value.code == code
        assert quota.release.await_count == 0
        assert quota.finish.await_count == 1

    # 流式调用在 output_bytes == 0 遇 CLI_RUNNER_BUSY 时走 quota.release。
    quota.release.reset_mock()
    quota.finish.reset_mock()

    async def busy_before_output(*args, **kwargs):
        if False:
            yield {}
        raise cli_error("CLI_RUNNER_BUSY")

    runner.frames = busy_before_output
    with pytest.raises(AppError) as busy_stream:
        async for _ in cli_client.stream_text(
            cli_client.charge("report_direct", None, tier="reasoning"),
            [{"role": "user", "content": "hi"}],
            prompt_estimate=10,
            max_tokens=64,
        ):
            pass
    assert busy_stream.value.code == "CLI_RUNNER_BUSY"
    assert quota.release.await_count == 1
    assert quota.finish.await_count == 0

    # 流式调用已产出分片后遇 CLI_RUNNER_BUSY 仍走 quota.finish。
    quota.release.reset_mock()
    quota.finish.reset_mock()

    async def busy_after_output(*args, **kwargs):
        yield {"type": "delta", "text": "hello"}
        raise cli_error("CLI_RUNNER_BUSY")

    runner.frames = busy_after_output
    seen = []
    with pytest.raises(AppError) as mid_busy:
        async for part in cli_client.stream_text(
            cli_client.charge("report_direct", None, tier="reasoning"),
            [{"role": "user", "content": "hi"}],
            prompt_estimate=10,
            max_tokens=64,
        ):
            seen.append(part)
    assert mid_busy.value.code == "CLI_RUNNER_BUSY"
    assert seen == ["hello"]
    assert quota.release.await_count == 0
    assert quota.finish.await_count == 1


async def test_cli_translator_uses_single_batch_concurrency(monkeypatch):
    settings = _settings()
    runner = CLIRunnerClient(settings)
    quota = SimpleNamespace()
    stored_row = ArticleTranslation(
        id=uuid4(),
        article_id=uuid4(),
        target_lang="zh-CN",
        status="processing",
        trigger_mode="on_demand",
        requested_by_user_id=uuid4(),
        segments_json=[],
    )

    class DummyDB:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, model, row_id):
            return stored_row if model is ArticleTranslation else None

        async def commit(self):
            return None

    quota.sessions = lambda: DummyDB()
    client = LLMClient(_cli_provider(max_concurrency=8), settings, quota, runner=runner)

    active = 0
    peak = 0

    async def fake_structured(charge, messages, schema, *, max_tokens, validate=None, **kwargs):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.02)
        active -= 1
        import json

        payload = json.loads(messages[-1]["content"])
        result = schema(
            segments=[
                {"index": item["index"], "translated_md": f"译文-{item['index']}"}
                for item in payload["segments"]
            ]
        )
        return validate(result) if validate else result

    monkeypatch.setattr(client, "structured", fake_structured)
    # 制造超过 3 个批次的英文长文，验证 CLI 模式下单篇并发恒为 1。
    paragraphs = [f"Paragraph {i} " + ("word " * 450) for i in range(4)]
    article = Article(
        id=stored_row.article_id,
        source_id=uuid4(),
        visibility="private",
        title="Long article",
        original_url="https://example.test/long",
        canonical_url="https://example.test/long",
        canonical_url_hash="a" * 64,
        content_hash="b" * 64,
        language="en",
        content_markdown="\n\n".join(paragraphs),
        content_text="\n\n".join(paragraphs),
        fetched_at=datetime.now(UTC),
    )
    await translate(quota, article, stored_row, client)
    assert stored_row.status == "completed"
    assert peak == 1


async def test_reporter_map_effective_concurrency_and_cli_busy_backoff(monkeypatch):
    monkeypatch.setattr(reporter, "REPORT_CLI_BUSY_BACKOFF_STEPS", (0.01, 0.01, 0.01))
    settings = _settings()
    runner = CLIRunnerClient(settings)
    runner.runner_max_concurrency = AsyncMock(return_value=2)
    quota = AsyncMock()
    client = LLMClient(_cli_provider(max_concurrency=8), settings, quota, runner=runner)

    active = 0
    peak = 0
    busy_left = 2

    async def fake_structured(charge, messages, schema, *, max_tokens, validate=None, **kwargs):
        nonlocal active, peak, busy_left
        active += 1
        peak = max(peak, active)
        try:
            await asyncio.sleep(0.02)
            if busy_left > 0:
                busy_left -= 1
                raise cli_error("CLI_RUNNER_BUSY")
            import json

            articles = json.loads(messages[-1]["content"])["articles"]
            result = schema(
                notes=[
                    {"source": item["source"], "finding": "核心发现", "revisit": False}
                    for item in articles
                ]
            )
            return validate(result) if validate else result
        finally:
            active -= 1

    monkeypatch.setattr(client, "structured", fake_structured)
    batches = []
    for idx in range(1, 5):
        material = Material(idx, f"Title {idx}", "Source", "2026-12-14", "One", [], "Lead", "Body")
        batches.append(
            MapBatch(
                materials=[material],
                messages=[{"role": "user", "content": f'{{"articles":[{{"source":"[{idx}]"}}]}}'}],
                output_tokens=100,
            )
        )
    events = []

    async def emit(event: str, payload: dict) -> None:
        events.append((event, payload))

    summaries = await _map_batches(client, uuid4(), uuid4(), 1, batches, emit)
    assert len(summaries) == 4
    assert peak <= 2
    assert busy_left == 0

    # 流式综合在首片前遇到短时 CLI_RUNNER_BUSY 平滑退避并成功。
    stream_attempts = 0

    async def flaky_stream(*args, **kwargs):
        nonlocal stream_attempts
        stream_attempts += 1
        if stream_attempts <= 2:
            if False:
                yield ""
            raise cli_error("CLI_RUNNER_BUSY")
        yield "## 综合\n\n要点 [1]。"

    monkeypatch.setattr(client, "stream_text", flaky_stream)
    materials = [Material(1, "Title 1", "Source", "2026-12-14", "One", [], "Lead", "Body")]
    plan = ReportPlan(
        strategy="direct",
        context_window=64000,
        material_budget=16000,
        output_tokens=200,
        instructions=[{"role": "user", "content": "hi"}],
        direct=[{"role": "user", "content": "hi"}],
        batches=[],
    )
    text, invalid = await synthesize(
        client, uuid4(), uuid4(), plan, materials, emit, report_attempt=1
    )
    assert stream_attempts == 3
    assert "[1]" in text and invalid == 0

    # 已产出文本片段后再遇 CLI_RUNNER_BUSY 不得重发，直接失败。
    mid_attempts = 0

    async def partial_then_busy(*args, **kwargs):
        nonlocal mid_attempts
        mid_attempts += 1
        yield "## 综合\n\n半段"
        raise cli_error("CLI_RUNNER_BUSY")

    monkeypatch.setattr(client, "stream_text", partial_then_busy)
    with pytest.raises(AppError) as mid_error:
        await synthesize(client, uuid4(), uuid4(), plan, materials, emit, report_attempt=1)
    assert mid_error.value.code == "CLI_RUNNER_BUSY"
    assert mid_attempts == 1

    # 持续 CLI_RUNNER_BUSY 在有界退避耗尽后干净报错；退避期间可被取消信号立即打断。
    persistent_attempts = 0

    async def always_busy_stream(*args, **kwargs):
        nonlocal persistent_attempts
        persistent_attempts += 1
        if False:
            yield ""
        raise cli_error("CLI_RUNNER_BUSY")

    monkeypatch.setattr(client, "stream_text", always_busy_stream)
    with pytest.raises(AppError) as exhausted_error:
        await synthesize(client, uuid4(), uuid4(), plan, materials, emit, report_attempt=1)
    assert exhausted_error.value.code == "CLI_RUNNER_BUSY"
    assert persistent_attempts == len(reporter.REPORT_CLI_BUSY_BACKOFF_STEPS) + 1

    monkeypatch.setattr(reporter, "REPORT_CLI_BUSY_BACKOFF_STEPS", (30.0,))
    waiting = asyncio.Event()

    async def busy_once_stream(*args, **kwargs):
        waiting.set()
        if False:
            yield ""
        raise cli_error("CLI_RUNNER_BUSY")

    monkeypatch.setattr(client, "stream_text", busy_once_stream)
    synth_task = asyncio.create_task(
        synthesize(client, uuid4(), uuid4(), plan, materials, emit, report_attempt=1)
    )
    await waiting.wait()
    await asyncio.sleep(0.02)
    synth_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await synth_task


async def test_worker_settings_wiring_and_startup_mounts_cli_runner(monkeypatch):
    from app.workers import main as worker_main

    by_name = {
        getattr(fn, "name", getattr(fn, "__name__", "")): fn
        for fn in worker_main.WorkerSettings.functions
    }
    assert by_name["enrich_article_job"].max_tries == ENRICH_MAX_TRIES
    assert by_name["translate_article_job"].max_tries == TRANSLATE_MAX_TRIES

    settings = _settings("http://127.0.0.1:18095")
    monkeypatch.setattr(worker_main, "configure_logging", lambda: None)
    monkeypatch.setattr(worker_main, "get_settings", lambda: settings)
    monkeypatch.setattr(worker_main, "make_engine", lambda _: object())
    ctx: dict = {}
    await worker_main.startup(ctx)
    assert isinstance(ctx["cli_runner"], CLIRunnerClient)
    assert ctx["cli_runner"].url == "http://127.0.0.1:18095"
