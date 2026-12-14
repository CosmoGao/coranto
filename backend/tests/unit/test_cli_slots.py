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
from app.services import report_service, report_stream
from app.services.ai import cli_slots, reporter
from app.services.ai.cli_runner_client import CLIRunnerClient, app_cli_runner
from app.services.ai.cli_runner_client import error as cli_error
from app.services.ai.cli_slots import (
    ACQUIRE_SLOT_SCRIPT,
    RELEASE_SLOT_SCRIPT,
    RENEW_SLOT_SCRIPT,
    REPORT_CLI_SLOT_DEFER_STEPS,
    REPORT_CLI_SLOT_MAX_DEFERRALS,
    REPORT_CLI_SLOT_MAX_WAIT_SECONDS,
    AIJobState,
    acquire_cli_slot,
    acquire_cli_slot_waiting,
    clear_job_state,
    cli_slot_keys,
    cli_slot_scope,
    hold_cli_slot,
    inspect_cli_slots,
    job_state_key,
    load_job_state,
    record_error_attempt,
    record_report_slot_busy,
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
        self.values: dict[str, str] = {}
        self.ttls: dict[str, int] = {}
        self.fail_next_eval = False
        self.fail_next_zcount = False
        self.eval_calls = 0

    async def eval(self, script: str, numkeys: int, *keys_and_args):
        self.eval_calls += 1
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

    async def zcount(self, key: str, min_score: float | str, max_score: float | str) -> int:
        if self.fail_next_zcount:
            self.fail_next_zcount = False
            raise RedisConnectionError("fixture redis zcount error")
        store = self.zsets.get(key, {})
        low_text = str(min_score)
        high_text = str(max_score)
        low_exclusive = low_text.startswith("(")
        high_exclusive = high_text.startswith("(")
        low = float("-inf") if low_text == "-inf" else float(low_text.lstrip("("))
        high = float("inf") if high_text == "+inf" else float(high_text.lstrip("("))
        count = 0
        for score in store.values():
            low_ok = score > low if low_exclusive else score >= low
            high_ok = score < high if high_exclusive else score <= high
            if low_ok and high_ok:
                count += 1
        return count

    async def get(self, key: str) -> str | None:
        return self.values.get(key)

    async def set(self, key: str, value: str, *, ex: int | None = None) -> bool:
        self.values[key] = value
        if ex is not None:
            self.ttls[key] = ex
        return True

    async def delete(self, key: str) -> int:
        existed = key in self.hashes or key in self.zsets or key in self.values
        self.hashes.pop(key, None)
        self.zsets.pop(key, None)
        self.values.pop(key, None)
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


async def test_inspect_cli_slots_readonly_filtering_and_error_fallback(monkeypatch):
    clock = 3000.0
    monkeypatch.setattr(cli_slots, "_now", lambda: clock)
    redis = FakeSlotRedis()
    provider_a = uuid4()
    provider_b = uuid4()
    url = "http://127.0.0.1:18097"

    assert await inspect_cli_slots(None, runner_url=url, provider_id=provider_a) is None
    assert await inspect_cli_slots(redis, runner_url="", provider_id=provider_a) is None
    assert await inspect_cli_slots(redis, runner_url=url, provider_id=provider_a) == (0, 0)

    ok1, lease1 = await acquire_cli_slot(
        redis,
        runner_url=url,
        provider_id=provider_a,
        global_limit=4,
        provider_limit=4,
        lease_ttl=10,
    )
    ok2, lease2 = await acquire_cli_slot(
        redis,
        runner_url=url,
        provider_id=provider_a,
        global_limit=4,
        provider_limit=4,
        lease_ttl=20,
    )
    ok3, lease3 = await acquire_cli_slot(
        redis,
        runner_url=url,
        provider_id=provider_b,
        global_limit=4,
        provider_limit=4,
        lease_ttl=15,
    )
    assert (ok1, ok2, ok3) == (True, True, True)
    assert lease1 is not None and lease2 is not None and lease3 is not None

    assert await inspect_cli_slots(redis, runner_url=url, provider_id=provider_a) == (3, 2)
    assert await inspect_cli_slots(redis, runner_url=url, provider_id=provider_b) == (3, 1)

    # 到达边界 t=3010.0（score <= now 判定过期），纯只读过滤掉 lease1 且不修改底层 ZSET。
    clock = 3010.0
    global_key, provider_a_key = cli_slot_keys(url, provider_a)
    assert await inspect_cli_slots(redis, runner_url=url, provider_id=provider_a) == (2, 1)
    assert lease1.lease_id in redis.zsets[global_key]
    assert lease1.lease_id in redis.zsets[provider_a_key]

    # Redis 异常时优雅返回 None。
    redis.fail_next_zcount = True
    assert await inspect_cli_slots(redis, runner_url=url, provider_id=provider_a) is None

    # 全部过期后返回 (0, 0)。
    clock = 3025.0
    assert await inspect_cli_slots(redis, runner_url=url, provider_id=provider_a) == (0, 0)


async def test_record_report_slot_busy_bounds_and_ttl(monkeypatch):
    assert REPORT_CLI_SLOT_DEFER_STEPS == (2.0, 3.0, 5.0, 5.0, 8.0)
    assert REPORT_CLI_SLOT_MAX_DEFERRALS == 120
    assert REPORT_CLI_SLOT_MAX_WAIT_SECONDS == 900.0

    clock = 6000.0
    monkeypatch.setattr(cli_slots, "_now", lambda: clock)
    monkeypatch.setattr(cli_slots, "REPORT_CLI_SLOT_DEFER_STEPS", (2.0, 3.0))
    monkeypatch.setattr(cli_slots, "REPORT_CLI_SLOT_MAX_DEFERRALS", 2)
    monkeypatch.setattr(cli_slots, "REPORT_CLI_SLOT_MAX_WAIT_SECONDS", 60.0)
    redis = FakeSlotRedis()
    job_id = "generate_report:fixture"

    d1, s1 = await record_report_slot_busy(redis, job_id, arq_try=1)
    assert d1 is not None and 2.0 * 0.85 <= d1 <= 2.0 * 1.15
    assert s1.slot_busy_count == 1
    assert redis.ttls[job_state_key(job_id)] == 60 + cli_slots.JOB_STATE_EXTRA_TTL

    d2, s2 = await record_report_slot_busy(redis, job_id, arq_try=2)
    assert d2 is not None and 3.0 * 0.85 <= d2 <= 3.0 * 1.15
    assert s2.slot_busy_count == 2

    # 达最大退避次数后返回 None。
    d3, s3 = await record_report_slot_busy(redis, job_id, arq_try=3)
    assert d3 is None and s3.slot_busy_count == 3

    # 时间窗上限同样触发有界收敛。
    await clear_job_state(redis, job_id)
    monkeypatch.setattr(cli_slots, "REPORT_CLI_SLOT_MAX_DEFERRALS", 10)
    d4, _ = await record_report_slot_busy(redis, job_id, arq_try=1)
    assert d4 is not None
    clock = 6060.0
    d5, _ = await record_report_slot_busy(redis, job_id, arq_try=2)
    assert d5 is None


async def test_acquire_cli_slot_waiting_bypass_initial_lease_wait_cancel_and_timeout(monkeypatch):
    redis = FakeSlotRedis()
    provider_id = uuid4()
    url = "http://127.0.0.1:18098"

    # 非 cli_native、无 runner_url 或 redis=None 时零开销放行，不访问 Redis。
    async with acquire_cli_slot_waiting(
        redis,
        provider_type="openai_compatible",
        runner_url=url,
        provider_id=provider_id,
        global_limit=1,
        provider_limit=1,
    ) as lease:
        assert lease is None
    async with acquire_cli_slot_waiting(
        redis,
        provider_type="cli_native",
        runner_url="",
        provider_id=provider_id,
        global_limit=1,
        provider_limit=1,
    ) as lease:
        assert lease is None
    async with acquire_cli_slot_waiting(
        None,
        provider_type="cli_native",
        runner_url=url,
        provider_id=provider_id,
        global_limit=1,
        provider_limit=1,
    ) as lease:
        assert lease is None
    assert redis.eval_calls == 0

    # 复用 initial_lease：不重复申请，退出时自动释放。
    ok, pre_lease = await acquire_cli_slot(
        redis,
        runner_url=url,
        provider_id=provider_id,
        global_limit=1,
        provider_limit=1,
        lease_ttl=30,
    )
    assert ok and pre_lease is not None
    calls_before = redis.eval_calls
    async with acquire_cli_slot_waiting(
        redis,
        provider_type="cli_native",
        runner_url=url,
        provider_id=provider_id,
        global_limit=1,
        provider_limit=1,
        initial_lease=pre_lease,
    ) as held:
        assert held == pre_lease
        assert redis.eval_calls == calls_before
        assert await inspect_cli_slots(redis, runner_url=url, provider_id=provider_id) == (1, 1)
    assert await inspect_cli_slots(redis, runner_url=url, provider_id=provider_id) == (0, 0)

    # 槽位满时按 backoff_steps 等待、仅首次触发 on_wait，槽位释放后抢占并在退出后释放。
    ok, blocker = await acquire_cli_slot(
        redis,
        runner_url=url,
        provider_id=provider_id,
        global_limit=1,
        provider_limit=1,
        lease_ttl=30,
    )
    assert ok and blocker is not None
    wait_calls: list[tuple[int, float]] = []

    async def on_wait(attempt: int, elapsed: float) -> None:
        wait_calls.append((attempt, elapsed))

    async def release_soon() -> None:
        await asyncio.sleep(0.05)
        await release_cli_slot(redis, blocker)

    releaser = asyncio.create_task(release_soon())
    try:
        async with acquire_cli_slot_waiting(
            redis,
            provider_type="cli_native",
            runner_url=url,
            provider_id=provider_id,
            global_limit=1,
            provider_limit=1,
            backoff_steps=(0.015, 0.015),
            max_wait_seconds=2.0,
            on_wait=on_wait,
        ) as acquired_lease:
            assert acquired_lease is not None
            assert await inspect_cli_slots(redis, runner_url=url, provider_id=provider_id) == (1, 1)
    finally:
        await releaser
    assert len(wait_calls) == 1 and wait_calls[0][0] == 1
    assert await inspect_cli_slots(redis, runner_url=url, provider_id=provider_id) == (0, 0)

    # 等待期间响应 CancelledError 立即退出且不持有槽位；超出 max_wait_seconds 抛 CLI_RUNNER_BUSY。
    ok, blocker2 = await acquire_cli_slot(
        redis,
        runner_url=url,
        provider_id=provider_id,
        global_limit=1,
        provider_limit=1,
        lease_ttl=30,
    )
    assert ok and blocker2 is not None
    try:
        waiting_started = asyncio.Event()

        async def notify_wait(_attempt: int, _elapsed: float) -> None:
            waiting_started.set()

        async def waiter():
            async with acquire_cli_slot_waiting(
                redis,
                provider_type="cli_native",
                runner_url=url,
                provider_id=provider_id,
                global_limit=1,
                provider_limit=1,
                backoff_steps=(10.0,),
                max_wait_seconds=30.0,
                on_wait=notify_wait,
            ):
                pass

        waiter_task = asyncio.create_task(waiter())
        await waiting_started.wait()
        await asyncio.sleep(0.01)
        waiter_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter_task
        assert await inspect_cli_slots(redis, runner_url=url, provider_id=provider_id) == (1, 1)

        with pytest.raises(AppError) as timeout_err:
            async with acquire_cli_slot_waiting(
                redis,
                provider_type="cli_native",
                runner_url=url,
                provider_id=provider_id,
                global_limit=1,
                provider_limit=1,
                backoff_steps=(0.01,),
                max_wait_seconds=0.04,
            ):
                pass
        assert (timeout_err.value.status, timeout_err.value.code) == (503, "CLI_RUNNER_BUSY")
    finally:
        await release_cli_slot(redis, blocker2)
    assert await inspect_cli_slots(redis, runner_url=url, provider_id=provider_id) == (0, 0)


async def test_reporter_layer2_slots_progress_order_cancel_and_busy_release(monkeypatch):
    monkeypatch.setattr(reporter, "REPORT_SLOT_WAIT_BACKOFF_STEPS", (0.01, 0.01))
    monkeypatch.setattr(reporter, "REPORT_SLOT_WAIT_MAX_SECONDS", 2.0)
    monkeypatch.setattr(reporter, "REPORT_CLI_BUSY_BACKOFF_STEPS", (0.02, 0.02))

    redis = FakeSlotRedis()
    settings = _settings("http://127.0.0.1:18099")
    runner = CLIRunnerClient(settings)
    runner.runner_max_concurrency = AsyncMock(return_value=1)
    quota = AsyncMock()
    provider = _cli_provider(max_concurrency=4)
    client = LLMClient(provider, settings, quota, runner=runner)

    # 1) Direct 等待槽位 -> 依次上报 queue -> direct；遇 CLI_RUNNER_BUSY 先释放槽位再退避重抢。
    ok, blocker = await acquire_cli_slot(
        redis,
        runner_url=runner.url,
        provider_id=provider.id,
        global_limit=1,
        provider_limit=1,
        lease_ttl=30,
    )
    assert ok and blocker is not None

    events: list[tuple[str, dict]] = []

    async def emit(event: str, payload: dict) -> None:
        events.append((event, payload))

    slot_during_backoff: list[tuple[int, int] | None] = []
    real_sleep = asyncio.sleep

    async def spy_sleep(delay: float):
        if abs(delay - 0.02) < 1e-6:
            slot_during_backoff.append(
                await inspect_cli_slots(redis, runner_url=runner.url, provider_id=provider.id)
            )
        await real_sleep(delay)

    monkeypatch.setattr(reporter.asyncio, "sleep", spy_sleep)

    stream_attempts = 0

    async def busy_once_then_ok(*args, **kwargs):
        nonlocal stream_attempts
        stream_attempts += 1
        assert await inspect_cli_slots(redis, runner_url=runner.url, provider_id=provider.id) == (
            1,
            1,
        )
        if stream_attempts == 1:
            if False:
                yield ""
            raise cli_error("CLI_RUNNER_BUSY")
        yield "## 报告\n\n要点 [1]。"

    monkeypatch.setattr(client, "stream_text", busy_once_then_ok)
    materials = [Material(1, "Title 1", "Source", "2026-12-14", "One", [], "Lead", "Body")]
    direct_plan = ReportPlan(
        strategy="direct",
        context_window=64000,
        material_budget=16000,
        output_tokens=200,
        instructions=[{"role": "user", "content": "hi"}],
        direct=[{"role": "user", "content": "hi"}],
        batches=[],
    )

    async def release_blocker():
        await real_sleep(0.04)
        await release_cli_slot(redis, blocker)

    releaser = asyncio.create_task(release_blocker())
    try:
        text, invalid = await synthesize(
            client,
            uuid4(),
            uuid4(),
            direct_plan,
            materials,
            emit,
            report_attempt=1,
            redis=redis,
        )
    finally:
        await releaser

    assert "[1]" in text and invalid == 0
    assert stream_attempts == 2
    assert slot_during_backoff == [(0, 0)]
    progress_stages = [payload["stage"] for event, payload in events if event == "progress"]
    assert progress_stages[:2] == ["queue", "direct"]
    assert await inspect_cli_slots(redis, runner_url=runner.url, provider_id=provider.id) == (0, 0)

    # 2) Map-Reduce：首批复用 initial_lease，第二批与 Reduce 在槽位满时上报等待/恢复且无槽位泄漏。
    ok, pre_lease = await acquire_cli_slot(
        redis,
        runner_url=runner.url,
        provider_id=provider.id,
        global_limit=1,
        provider_limit=1,
        lease_ttl=30,
    )
    assert ok and pre_lease is not None
    mr_events: list[tuple[str, dict]] = []
    map_wait_seen = asyncio.Event()
    reduce_wait_seen = asyncio.Event()

    async def mr_emit(event: str, payload: dict) -> None:
        mr_events.append((event, payload))
        if event == "progress" and "正在等待分层提炼槽位" in payload.get("message", ""):
            map_wait_seen.set()
        if event == "progress" and "正在等待综合生成槽位" in payload.get("message", ""):
            reduce_wait_seen.set()

    map_calls = 0
    ext_leases: list = []

    async def map_structured(charge, messages, schema, *, max_tokens, validate=None, **kwargs):
        nonlocal map_calls
        map_calls += 1
        assert await inspect_cli_slots(redis, runner_url=runner.url, provider_id=provider.id) == (
            1,
            1,
        )
        import json

        items = json.loads(messages[-1]["content"])["articles"]
        result = schema(
            notes=[
                {"source": item["source"], "finding": "要点", "revisit": False} for item in items
            ]
        )
        return validate(result) if validate else result

    # 在第 1 批释放槽位后立即抢占外部租约，迫使第 2 批与 Reduce 分别经历一次槽位等待与恢复。
    orig_release = cli_slots.release_cli_slot
    intercept_count = 0

    async def intercept_release(r, lease):
        nonlocal intercept_count
        removed = await orig_release(r, lease)
        if lease not in ext_leases and intercept_count < 2:
            intercept_count += 1
            acquired_ext, ext = await acquire_cli_slot(
                r,
                runner_url=runner.url,
                provider_id=provider.id,
                global_limit=1,
                provider_limit=1,
                lease_ttl=30,
            )
            if acquired_ext and ext is not None:
                ext_leases.append(ext)
                wait_event = map_wait_seen if intercept_count == 1 else reduce_wait_seen

                async def release_after_wait(_ext=ext, _ev=wait_event):
                    await asyncio.wait_for(_ev.wait(), timeout=2.0)
                    await real_sleep(0.01)
                    await orig_release(r, _ext)

                asyncio.create_task(release_after_wait())
        return removed

    async def reduce_stream(*args, **kwargs):
        assert await inspect_cli_slots(redis, runner_url=runner.url, provider_id=provider.id) == (
            1,
            1,
        )
        yield "## 综合\n\n核验 [1][2]。"

    monkeypatch.setattr(client, "structured", map_structured)
    monkeypatch.setattr(client, "stream_text", reduce_stream)
    monkeypatch.setattr(cli_slots, "release_cli_slot", intercept_release)

    mr_materials = [
        Material(idx, f"Title {idx}", "Source", "2026-12-14", "One", [], "Lead", "Body")
        for idx in (1, 2)
    ]
    mr_batches = [
        MapBatch(
            materials=[mat],
            messages=[
                {"role": "user", "content": f'{{"articles":[{{"source":"[{mat.number}]"}}]}}'}
            ],
            output_tokens=100,
        )
        for mat in mr_materials
    ]
    mr_plan = ReportPlan(
        strategy="map_reduce",
        context_window=64000,
        material_budget=16000,
        output_tokens=200,
        instructions=[{"role": "user", "content": "hi"}],
        direct=None,
        batches=mr_batches,
    )
    text, invalid = await synthesize(
        client,
        uuid4(),
        uuid4(),
        mr_plan,
        mr_materials,
        mr_emit,
        report_attempt=1,
        redis=redis,
        initial_lease=pre_lease,
    )
    monkeypatch.setattr(cli_slots, "release_cli_slot", orig_release)
    assert map_calls == 2 and "[1]" in text and invalid == 0
    assert map_wait_seen.is_set() and reduce_wait_seen.is_set()
    mr_progress = [payload for event, payload in mr_events if event == "progress"]
    map_msgs = [p["message"] for p in mr_progress if p["stage"] == "map"]
    reduce_msgs = [p["message"] for p in mr_progress if p["stage"] == "reduce"]
    assert any("正在等待分层提炼槽位" in m for m in map_msgs)
    assert "正在分层提炼，已完成 2/2 批。" in map_msgs[-1]
    assert any("正在等待综合生成槽位" in m for m in reduce_msgs)
    assert reduce_msgs[-1] == "正在综合全部批次并生成报告。"
    assert await inspect_cli_slots(redis, runner_url=runner.url, provider_id=provider.id) == (0, 0)

    # 3) 等待槽位期间取消任务立即退出且不持有槽位。
    ok, hold = await acquire_cli_slot(
        redis,
        runner_url=runner.url,
        provider_id=provider.id,
        global_limit=1,
        provider_limit=1,
        lease_ttl=30,
    )
    assert ok and hold is not None
    queued_ev = asyncio.Event()

    async def cancel_emit(event: str, payload: dict) -> None:
        if event == "progress" and payload["stage"] == "queue":
            queued_ev.set()

    try:
        monkeypatch.setattr(reporter, "REPORT_SLOT_WAIT_BACKOFF_STEPS", (10.0,))
        task = asyncio.create_task(
            synthesize(
                client,
                uuid4(),
                uuid4(),
                direct_plan,
                materials,
                cancel_emit,
                report_attempt=1,
                redis=redis,
            )
        )
        await queued_ev.wait()
        await real_sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert await inspect_cli_slots(redis, runner_url=runner.url, provider_id=provider.id) == (
            1,
            1,
        )
    finally:
        await release_cli_slot(redis, hold)
    assert await inspect_cli_slots(redis, runner_url=runner.url, provider_id=provider.id) == (0, 0)


async def test_report_timeouts_progress_ordering_and_app_cli_runner(monkeypatch):
    from datetime import timedelta

    from app.workers import jobs, schedule_jobs

    settings = _settings("http://127.0.0.1:18095")
    quota = AsyncMock()
    http_client = LLMClient(_http_provider(), settings, quota)
    assert report_service.report_generation_timeout(http_client) == 360

    for cli_timeout, expected in ((60, 360), (180, 360), (300, 480), (600, 600)):
        provider = _cli_provider(max_concurrency=2)
        provider.cli_config_json = {"max_concurrency": 2, "timeout_seconds": cli_timeout}
        cli_client = LLMClient(provider, settings, quota, runner=CLIRunnerClient(settings))
        assert report_service.report_generation_timeout(cli_client) == expected

    assert report_service.GENERATION_TIMEOUT == 360
    assert report_service.CLI_REPORT_GENERATION_TIMEOUT == 600
    assert jobs.REPORT_JOB_TIMEOUT == 640
    assert schedule_jobs.SCHEDULE_JOB_TIMEOUT == 640
    assert schedule_jobs.RUN_LEASE == timedelta(seconds=660)
    assert report_stream.PREVIEW_TTL_SECONDS == 660

    # SSE 重连回放顺序始终保持 queue -> direct -> map -> reduce。
    ordered = report_stream._ordered_progress(
        {
            "reduce": {"stage": "reduce", "message": "r"},
            "direct": {"stage": "direct", "message": "d"},
            "map": {"stage": "map", "message": "m"},
            "queue": {"stage": "queue", "message": "q"},
        }
    )
    assert list(ordered.keys()) == ["queue", "direct", "map", "reduce"]

    # app_cli_runner 复用共享实例并在 settings 变更时同步 URL/token 与失效缓存。
    shared = CLIRunnerClient(_settings(""))
    state = SimpleNamespace(settings=_settings(""), cli_runner=shared)
    assert app_cli_runner(state) is shared
    state.settings.coranto_cli_runner_url = "http://127.0.0.1:19000/"
    state.settings.coranto_cli_runner_token = SecretStr("new-token")
    synced = app_cli_runner(state)
    assert synced is shared
    assert synced.url == "http://127.0.0.1:19000"
    assert synced.token.get_secret_value() == "new-token"


async def test_worker_settings_wiring_and_startup_mounts_cli_runner(monkeypatch):
    from app.workers import jobs, schedule_jobs
    from app.workers import main as worker_main

    by_name = {
        getattr(fn, "name", getattr(fn, "__name__", "")): fn
        for fn in worker_main.WorkerSettings.functions
    }
    assert by_name["enrich_article_job"].max_tries == ENRICH_MAX_TRIES
    assert by_name["translate_article_job"].max_tries == TRANSLATE_MAX_TRIES
    assert by_name["generate_report_job"].max_tries == REPORT_CLI_SLOT_MAX_DEFERRALS + 2
    assert by_name["generate_report_job"].timeout_s == jobs.REPORT_JOB_TIMEOUT
    assert by_name["run_scheduled_report_job"].max_tries == REPORT_CLI_SLOT_MAX_DEFERRALS + 2
    assert by_name["run_scheduled_report_job"].timeout_s == schedule_jobs.SCHEDULE_JOB_TIMEOUT

    settings = _settings("http://127.0.0.1:18095")
    monkeypatch.setattr(worker_main, "configure_logging", lambda: None)
    monkeypatch.setattr(worker_main, "get_settings", lambda: settings)
    monkeypatch.setattr(worker_main, "make_engine", lambda _: object())
    ctx: dict = {}
    await worker_main.startup(ctx)
    assert isinstance(ctx["cli_runner"], CLIRunnerClient)
    assert ctx["cli_runner"].url == "http://127.0.0.1:18095"
