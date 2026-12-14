from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.errors import AppError
from app.schemas.processing_queue import QueueTaskRef
from app.services.processing_queue_service import (
    _evaluate_task_policy,
    _fetch_job_states,
    _runtime_status,
    _sanitize_failure_reason,
)


def _user(role: str):
    return SimpleNamespace(id=uuid4(), role=role, preferred_lang="zh-CN")


def test_queue_task_ref_validation():
    article_id = uuid4()
    ref_enrich = QueueTaskRef(task_type="enrich", article_id=article_id, target_lang=" zh-CN ")
    assert ref_enrich.target_lang == "zh-CN"

    ref_embed = QueueTaskRef(task_type="embed", article_id=article_id)
    assert ref_embed.target_lang is None

    with pytest.raises(ValidationError):
        QueueTaskRef(task_type="enrich", article_id=article_id)

    with pytest.raises(ValidationError):
        QueueTaskRef(task_type="translate", article_id=article_id, target_lang="  ")

    with pytest.raises(ValidationError):
        QueueTaskRef(task_type="embed", article_id=article_id, target_lang="zh-CN")


def test_task_policy_matrix_for_enrich_translate_embed():
    admin = _user("admin")
    member = _user("member")
    other = _user("member")

    # 1. 共享自动摘要失败：管理员可重排（shared），普通成员不可重排且带说明
    res_admin = _evaluate_task_policy(
        task_type="enrich",
        status="failed",
        owner_user_id=None,
        article_accessible=False,
        trigger_mode="auto",
        requested_by_user_id=None,
        user=admin,
        can_write=True,
        llm_configured=True,
        embedding_configured=True,
    )
    assert res_admin == ("system_shared", "system_shared", True, False, None, None)

    res_member = _evaluate_task_policy(
        task_type="enrich",
        status="failed",
        owner_user_id=None,
        article_accessible=True,
        trigger_mode="auto",
        requested_by_user_id=None,
        user=member,
        can_write=True,
        llm_configured=True,
        embedding_configured=True,
    )
    assert res_member[0] == "system_shared"
    assert res_member[2] is False and res_member[3] is False
    assert res_member[4] is not None and res_member[5] == "permission"

    # 2. 共享文章上本人按需 manual 失败摘要：本人可按 user 配额重试、可取消本人 pending
    res_self_manual = _evaluate_task_policy(
        task_type="enrich",
        status="failed",
        owner_user_id=None,
        article_accessible=True,
        trigger_mode="manual",
        requested_by_user_id=member.id,
        user=member,
        can_write=True,
        llm_configured=True,
        embedding_configured=True,
    )
    assert res_self_manual == ("user", "user", True, False, None, None)

    res_self_pending = _evaluate_task_policy(
        task_type="enrich",
        status="pending",
        owner_user_id=None,
        article_accessible=True,
        trigger_mode="manual",
        requested_by_user_id=member.id,
        user=member,
        can_write=True,
        llm_configured=True,
        embedding_configured=True,
    )
    assert res_self_pending == ("user", None, False, True, None, None)

    # 他人发起的 manual pending：成员不可取消
    res_other_pending = _evaluate_task_policy(
        task_type="enrich",
        status="pending",
        owner_user_id=None,
        article_accessible=True,
        trigger_mode="manual",
        requested_by_user_id=other.id,
        user=member,
        can_write=True,
        llm_configured=True,
        embedding_configured=True,
    )
    assert res_other_pending[3] is False and res_other_pending[4] is not None

    # 3. Read-only API key (can_write=False)：一律不可重试/取消
    res_ro = _evaluate_task_policy(
        task_type="enrich",
        status="failed",
        owner_user_id=member.id,
        article_accessible=True,
        trigger_mode="auto",
        requested_by_user_id=None,
        user=member,
        can_write=False,
        llm_configured=True,
        embedding_configured=True,
    )
    assert res_ro == ("user", "user", False, False, None, None)

    # 4. processing 态不可中止
    for kind in ("enrich", "translate", "embed"):
        res_proc = _evaluate_task_policy(
            task_type=kind,
            status="processing",
            owner_user_id=admin.id,
            article_accessible=True,
            trigger_mode="auto",
            requested_by_user_id=admin.id,
            user=admin,
            can_write=True,
            llm_configured=True,
            embedding_configured=True,
        )
        assert res_proc[2] is False and res_proc[3] is False
        assert res_proc[4] == "执行中的任务不可中止。"

    # 5. translate：未订阅共享源不可重试（即使管理员）；本人/管理员可取消 pending
    res_trans_unsub = _evaluate_task_policy(
        task_type="translate",
        status="failed",
        owner_user_id=None,
        article_accessible=False,
        trigger_mode="on_demand",
        requested_by_user_id=member.id,
        user=admin,
        can_write=True,
        llm_configured=True,
        embedding_configured=True,
    )
    assert res_trans_unsub[2] is False and res_trans_unsub[5] == "permission"

    # 6. embed：未配置默认向量服务时不可重试并归类为 unavailable
    res_emb_no_provider = _evaluate_task_policy(
        task_type="embed",
        status="failed",
        owner_user_id=None,
        article_accessible=True,
        trigger_mode=None,
        requested_by_user_id=None,
        user=admin,
        can_write=True,
        llm_configured=True,
        embedding_configured=False,
    )
    assert res_emb_no_provider[2] is False and res_emb_no_provider[5] == "unavailable"


def test_sanitize_failure_reason_hides_non_failed_and_other_user_quota():
    member = _user("member")
    other = _user("member")

    # 非 failed 状态恒返回 None（绝不暴露历史失败原因）
    for st in ("pending", "processing"):
        assert _sanitize_failure_reason(
            task_type="enrich",
            status=st,
            raw_code="AI_TIMEOUT",
            raw_message="历史错误",
            requested_by_user_id=member.id,
            user=member,
        ) == (None, None)

    # 他人个人配额不足脱敏，避免泄露其他用户的配额状态
    assert _sanitize_failure_reason(
        task_type="translate",
        status="failed",
        raw_code="QUOTA_EXCEEDED",
        raw_message="今日个人 Token 配额不足，请明日重试或联系管理员。",
        requested_by_user_id=other.id,
        user=member,
    ) == ("TASK_FAILED", "上次执行未能完成，可按需重试。")

    # 本人配额错误保留明确说明
    assert _sanitize_failure_reason(
        task_type="translate",
        status="failed",
        raw_code="QUOTA_EXCEEDED",
        raw_message="今日个人 Token 配额不足，请明日重试或联系管理员。",
        requested_by_user_id=member.id,
        user=member,
    ) == ("QUOTA_EXCEEDED", "今日个人 Token 配额不足，请明日重试或联系管理员。")


async def test_fetch_job_states_pipeline_and_redis_fallback():
    class FakePipe:
        def __init__(self, rows):
            self.keys = []
            self.rows = rows

        def hmget(self, key, *fields):
            self.keys.append((key, fields))

        async def execute(self):
            return self.rows

    class FakeRedis:
        def __init__(self, rows=None, fail=False):
            self.rows = rows or []
            self.fail = fail

        def pipeline(self, transaction=False):
            if self.fail:
                raise RedisConnectionError("down")
            return FakePipe(self.rows)

    ts = 1765700000.0
    redis = FakeRedis(
        rows=[
            [b"2", str(ts).encode(), b"1", str(ts + 10).encode()],
            [None, None, None, None],
        ]
    )
    states = await _fetch_job_states(redis, ["job-a", "job-b"])
    assert "job-b" not in states
    assert states["job-a"] == (3, datetime.fromtimestamp(ts, tz=UTC))

    assert await _fetch_job_states(FakeRedis(fail=True), ["job-a"]) == {}
    assert await _fetch_job_states(None, ["job-a"]) == {}


async def test_runtime_status_modes_and_degradation():
    class FakeDB:
        def __init__(self, llm_provider, emb_provider):
            self.values = [llm_provider, emb_provider]

        async def scalar(self, _query):
            return self.values.pop(0)

    class FakeRunner:
        def __init__(self, url="http://cli-runner:8095", caps=None, error=None):
            self.url = url
            self._caps = caps
            self._error = error

        async def capabilities(self, ttl=60):
            if self._error is not None:
                raise self._error
            return self._caps

    class FakeRedis:
        def __init__(self, counts=(1, 1), fail=False):
            self.counts = list(counts)
            self.fail = fail

        async def zcount(self, _key, _min, _max):
            if self.fail:
                raise RedisConnectionError("redis down")
            return self.counts.pop(0)

    # 1. 未配置服务
    rt, _, _ = await _runtime_status(FakeDB(None, None), None, None)
    assert rt.provider_mode == "unconfigured"
    assert rt.embedding_configured is False
    assert rt.cli_slots is None

    # 2. HTTP 服务
    http_provider = SimpleNamespace(provider_type="openai_compatible")
    emb_provider = SimpleNamespace(id=uuid4(), embedding_model="text-embedding-3-small")
    rt, _, _ = await _runtime_status(FakeDB(http_provider, emb_provider), None, None)
    assert rt.provider_mode == "openai_compatible"
    assert rt.embedding_configured is True
    assert rt.cli_slots is None

    # 3. 原生 CLI 正常
    cli_provider = SimpleNamespace(
        id=uuid4(), provider_type="cli_native", cli_config_json={"max_concurrency": 3}
    )
    rt, _, _ = await _runtime_status(
        FakeDB(cli_provider, emb_provider),
        FakeRedis(counts=(2, 1)),
        FakeRunner(caps={"max_concurrency": 4}),
    )
    assert rt.provider_mode == "cli_native"
    assert rt.cli_slots is not None and rt.cli_slots.available is True
    assert rt.cli_slots.global_active == 2 and rt.cli_slots.global_limit == 4
    assert rt.cli_slots.provider_active == 1 and rt.cli_slots.provider_limit == 3

    # 4. 原生 CLI 但 Runner 不可达 -> 优雅降级
    rt, _, _ = await _runtime_status(
        FakeDB(cli_provider, None),
        FakeRedis(),
        FakeRunner(error=AppError(503, "CLI_RUNNER_UNAVAILABLE", "不可达")),
    )
    assert rt.provider_mode == "cli_native"
    assert rt.cli_slots is not None and rt.cli_slots.available is False
    assert rt.cli_slots.degraded_reason == "CLI_RUNNER_UNAVAILABLE"

    # 5. 原生 CLI 但 Redis 异常 -> 优雅降级仍保留上限
    rt, _, _ = await _runtime_status(
        FakeDB(cli_provider, None),
        FakeRedis(fail=True),
        FakeRunner(caps={"max_concurrency": 2}),
    )
    assert rt.cli_slots is not None and rt.cli_slots.available is False
    assert rt.cli_slots.global_limit == 2 and rt.cli_slots.provider_limit == 2
    assert rt.cli_slots.degraded_reason == "REDIS_UNAVAILABLE"
