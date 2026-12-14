import asyncio
import hashlib
import logging
import math
import random
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from uuid import UUID, uuid4

from anyio import CancelScope
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)

CLI_SLOT_LEASE_TTL: float = 120
CLI_SLOT_RENEW_INTERVAL: float = 30
CLI_SLOT_KEY_EXPIRE_BUFFER = 60

CLI_SLOT_BACKOFF_STEPS: tuple[float, ...] = (3, 5, 8, 12, 15, 20)
CLI_SLOT_MAX_DEFERRALS = 400
CLI_SLOT_MAX_WAIT_SECONDS: float = 7200

CLI_RUNNER_BUSY_BACKOFF_STEPS: tuple[float, ...] = (5, 10, 15, 20, 30)
CLI_RUNNER_BUSY_MAX_DEFERRALS = 12
CLI_RUNNER_BUSY_MAX_WAIT_SECONDS: float = 600

JOB_STATE_EXTRA_TTL = 900
JITTER_MIN = 0.85
JITTER_MAX = 1.15

ACQUIRE_SLOT_SCRIPT = """
local global_key = KEYS[1]
local provider_key = KEYS[2]
local now = tonumber(ARGV[1])
local expires_at = tonumber(ARGV[2])
local ttl = tonumber(ARGV[3])
local global_limit = tonumber(ARGV[4])
local provider_limit = tonumber(ARGV[5])
local lease_id = ARGV[6]

redis.call("ZREMRANGEBYSCORE", global_key, "-inf", now)
redis.call("ZREMRANGEBYSCORE", provider_key, "-inf", now)

if redis.call("ZCARD", global_key) < global_limit
   and redis.call("ZCARD", provider_key) < provider_limit then
    redis.call("ZADD", global_key, expires_at, lease_id)
    redis.call("ZADD", provider_key, expires_at, lease_id)
    redis.call("EXPIRE", global_key, ttl)
    redis.call("EXPIRE", provider_key, ttl)
    return 1
end
return 0
"""

RENEW_SLOT_SCRIPT = """
local global_key = KEYS[1]
local provider_key = KEYS[2]
local expires_at = tonumber(ARGV[1])
local ttl = tonumber(ARGV[2])
local lease_id = ARGV[3]

if redis.call("ZSCORE", global_key, lease_id)
   and redis.call("ZSCORE", provider_key, lease_id) then
    redis.call("ZADD", global_key, expires_at, lease_id)
    redis.call("ZADD", provider_key, expires_at, lease_id)
    redis.call("EXPIRE", global_key, ttl)
    redis.call("EXPIRE", provider_key, ttl)
    return 1
end
redis.call("ZREM", global_key, lease_id)
redis.call("ZREM", provider_key, lease_id)
return 0
"""

RELEASE_SLOT_SCRIPT = """
local global_key = KEYS[1]
local provider_key = KEYS[2]
local lease_id = ARGV[1]

local removed_global = redis.call("ZREM", global_key, lease_id)
local removed_provider = redis.call("ZREM", provider_key, lease_id)
return removed_global + removed_provider
"""


@dataclass(frozen=True)
class CLISlotLease:
    global_key: str
    provider_key: str
    lease_id: str
    ttl: float


@dataclass(frozen=True)
class AIJobState:
    slot_busy_count: int = 0
    slot_busy_first_at: float | None = None
    runner_busy_count: int = 0
    runner_busy_first_at: float | None = None
    error_count: int = 0

    @property
    def busy_total(self) -> int:
        return self.slot_busy_count + self.runner_busy_count

    def error_attempt(self, arq_try: int) -> int:
        return max(self.error_count + 1, max(1, arq_try) - self.busy_total)


def _now() -> float:
    return time.time()


def _key_ttl(lease_ttl: float) -> int:
    return max(1, math.ceil(lease_ttl) + CLI_SLOT_KEY_EXPIRE_BUFFER)


def _state_ttl() -> int:
    return max(60, math.ceil(CLI_SLOT_MAX_WAIT_SECONDS) + JOB_STATE_EXTRA_TTL)


def _jittered_delay(steps: tuple[float, ...], count: int) -> float:
    base = steps[min(max(count - 1, 0), len(steps) - 1)] if steps else 1.0
    if base <= 0:
        return 0.0
    return base * random.uniform(JITTER_MIN, JITTER_MAX)


def cli_slot_scope(runner_url: str) -> str:
    return hashlib.sha256(runner_url.rstrip("/").encode()).hexdigest()[:16]


def cli_slot_keys(runner_url: str, provider_id: UUID) -> tuple[str, str]:
    scope = cli_slot_scope(runner_url)
    return (
        f"coranto:cli:slots:global:{scope}",
        f"coranto:cli:slots:provider:{scope}:{provider_id}",
    )


def job_state_key(job_id: str) -> str:
    return f"coranto:ai:job_state:{job_id}"


async def acquire_cli_slot(
    redis,
    *,
    runner_url: str,
    provider_id: UUID,
    global_limit: int,
    provider_limit: int,
    lease_ttl: float | None = None,
) -> tuple[bool, CLISlotLease | None]:
    if redis is None or not runner_url:
        return True, None
    ttl = CLI_SLOT_LEASE_TTL if lease_ttl is None else lease_ttl
    global_key, provider_key = cli_slot_keys(runner_url, provider_id)
    lease_id = str(uuid4())
    now = _now()
    expires_at = now + ttl
    try:
        granted = await redis.eval(
            ACQUIRE_SLOT_SCRIPT,
            2,
            global_key,
            provider_key,
            now,
            expires_at,
            _key_ttl(ttl),
            max(1, global_limit),
            max(1, provider_limit),
            lease_id,
        )
    except RedisError:
        # Redis 短暂异常时安全放行，由 Runner 兜底限流。
        logger.warning("获取 CLI 并发槽位失败，回退由 Runner 兜底限流")
        return True, None
    if bool(int(granted)):
        return True, CLISlotLease(
            global_key=global_key,
            provider_key=provider_key,
            lease_id=lease_id,
            ttl=ttl,
        )
    return False, None


async def renew_cli_slot(redis, lease: CLISlotLease) -> bool:
    if redis is None:
        return False
    expires_at = _now() + lease.ttl
    renewed = await redis.eval(
        RENEW_SLOT_SCRIPT,
        2,
        lease.global_key,
        lease.provider_key,
        expires_at,
        _key_ttl(lease.ttl),
        lease.lease_id,
    )
    return bool(int(renewed))


async def release_cli_slot(redis, lease: CLISlotLease) -> int:
    if redis is None:
        return 0
    removed = await redis.eval(
        RELEASE_SLOT_SCRIPT,
        2,
        lease.global_key,
        lease.provider_key,
        lease.lease_id,
    )
    return int(removed)


async def _safe_release_cli_slot(redis, lease: CLISlotLease) -> None:
    with suppress(RedisError):
        await release_cli_slot(redis, lease)


@asynccontextmanager
async def hold_cli_slot(
    redis,
    lease: CLISlotLease | None,
    *,
    renew_interval: float | None = None,
) -> AsyncIterator[None]:
    if lease is None or redis is None:
        yield
        return
    interval = CLI_SLOT_RENEW_INTERVAL if renew_interval is None else renew_interval
    stop = asyncio.Event()

    async def heartbeat() -> None:
        while not stop.is_set():
            try:
                async with asyncio.timeout(interval):
                    await stop.wait()
                return
            except TimeoutError:
                pass
            if stop.is_set():
                return
            try:
                renewed = await renew_cli_slot(redis, lease)
                if not renewed:
                    return
            except RedisError:
                logger.warning("CLI 并发槽位续约失败，等待下一周期重试")

    renewer = asyncio.create_task(heartbeat())
    try:
        yield
    finally:
        with CancelScope(shield=True):
            stop.set()
            renewer.cancel()
            with suppress(asyncio.CancelledError):
                await renewer
            await asyncio.shield(_safe_release_cli_slot(redis, lease))


def _decode_str(value: bytes | str) -> str:
    return value.decode() if isinstance(value, bytes) else str(value)


def _parse_int(mapping: dict[str, str], field: str) -> int:
    raw = mapping.get(field)
    if raw is None:
        return 0
    try:
        return max(0, int(raw))
    except ValueError:
        return 0


def _parse_float(mapping: dict[str, str], field: str) -> float | None:
    raw = mapping.get(field)
    if raw is None:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def _decode_job_state(raw: object) -> AIJobState:
    if not isinstance(raw, dict):
        return AIJobState()
    mapping = {_decode_str(k): _decode_str(v) for k, v in raw.items()}
    return AIJobState(
        slot_busy_count=_parse_int(mapping, "slot_busy_count"),
        slot_busy_first_at=_parse_float(mapping, "slot_busy_first_at"),
        runner_busy_count=_parse_int(mapping, "runner_busy_count"),
        runner_busy_first_at=_parse_float(mapping, "runner_busy_first_at"),
        error_count=_parse_int(mapping, "error_count"),
    )


async def load_job_state(redis, job_id: str) -> AIJobState:
    if redis is None:
        return AIJobState()
    try:
        raw = await redis.hgetall(job_state_key(job_id))
    except RedisError:
        return AIJobState()
    return _decode_job_state(raw)


async def _write_job_state(redis, job_id: str, fields: dict[str, str]) -> None:
    if redis is None:
        return
    key = job_state_key(job_id)
    await redis.hset(key, mapping=fields)
    await redis.expire(key, _state_ttl())


async def record_slot_busy(
    redis, job_id: str, *, arq_try: int = 1
) -> tuple[float | None, AIJobState]:
    now = _now()
    if redis is None:
        fallback_count = max(1, arq_try)
        updated = AIJobState(slot_busy_count=fallback_count, slot_busy_first_at=now)
        if fallback_count > CLI_SLOT_MAX_DEFERRALS:
            return None, updated
        return _jittered_delay(CLI_SLOT_BACKOFF_STEPS, fallback_count), updated
    try:
        state = _decode_job_state(await redis.hgetall(job_state_key(job_id)))
        next_count = state.slot_busy_count + 1
        first_at = state.slot_busy_first_at if state.slot_busy_first_at is not None else now
        elapsed = max(0.0, now - first_at)
        updated = AIJobState(
            slot_busy_count=next_count,
            slot_busy_first_at=first_at,
            runner_busy_count=state.runner_busy_count,
            runner_busy_first_at=state.runner_busy_first_at,
            error_count=state.error_count,
        )
        if next_count > CLI_SLOT_MAX_DEFERRALS or elapsed >= CLI_SLOT_MAX_WAIT_SECONDS:
            return None, updated
        await _write_job_state(
            redis,
            job_id,
            {
                "slot_busy_count": str(next_count),
                "slot_busy_first_at": f"{first_at:.6f}",
            },
        )
        return _jittered_delay(CLI_SLOT_BACKOFF_STEPS, next_count), updated
    except RedisError:
        fallback_count = max(1, arq_try)
        updated = AIJobState(slot_busy_count=fallback_count, slot_busy_first_at=now)
        if fallback_count > CLI_SLOT_MAX_DEFERRALS:
            return None, updated
        return _jittered_delay(CLI_SLOT_BACKOFF_STEPS, fallback_count), updated


async def record_runner_busy(
    redis, job_id: str, *, arq_try: int = 1
) -> tuple[float | None, AIJobState]:
    now = _now()
    if redis is None:
        fallback_count = max(1, arq_try)
        updated = AIJobState(runner_busy_count=fallback_count, runner_busy_first_at=now)
        if fallback_count > CLI_RUNNER_BUSY_MAX_DEFERRALS:
            return None, updated
        return _jittered_delay(CLI_RUNNER_BUSY_BACKOFF_STEPS, fallback_count), updated
    try:
        state = _decode_job_state(await redis.hgetall(job_state_key(job_id)))
        next_count = state.runner_busy_count + 1
        first_at = state.runner_busy_first_at if state.runner_busy_first_at is not None else now
        elapsed = max(0.0, now - first_at)
        updated = AIJobState(
            slot_busy_count=state.slot_busy_count,
            slot_busy_first_at=state.slot_busy_first_at,
            runner_busy_count=next_count,
            runner_busy_first_at=first_at,
            error_count=state.error_count,
        )
        if (
            next_count > CLI_RUNNER_BUSY_MAX_DEFERRALS
            or elapsed >= CLI_RUNNER_BUSY_MAX_WAIT_SECONDS
        ):
            return None, updated
        await _write_job_state(
            redis,
            job_id,
            {
                "runner_busy_count": str(next_count),
                "runner_busy_first_at": f"{first_at:.6f}",
            },
        )
        return _jittered_delay(CLI_RUNNER_BUSY_BACKOFF_STEPS, next_count), updated
    except RedisError:
        fallback_count = max(1, arq_try)
        updated = AIJobState(runner_busy_count=fallback_count, runner_busy_first_at=now)
        if fallback_count > CLI_RUNNER_BUSY_MAX_DEFERRALS:
            return None, updated
        return _jittered_delay(CLI_RUNNER_BUSY_BACKOFF_STEPS, fallback_count), updated


async def record_error_attempt(redis, job_id: str, error_count: int) -> None:
    if redis is None:
        return
    with suppress(RedisError):
        await _write_job_state(redis, job_id, {"error_count": str(max(0, error_count))})


async def clear_job_state(redis, job_id: str) -> None:
    if redis is None:
        return
    with suppress(RedisError):
        await redis.delete(job_state_key(job_id))
