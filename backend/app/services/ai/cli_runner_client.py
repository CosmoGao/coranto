import asyncio
import json
from contextlib import aclosing, asynccontextmanager
from time import monotonic

import httpx

from app.core.config import Settings
from app.core.errors import AppError

MAX_BYTES = 8 * 1024 * 1024
ERRORS = {
    "CLI_UPGRADE_CHECK_FAILED": (502, "无法获取官方稳定版，请重新检查更新。"),
    "CLI_UPGRADE_DOWNLOAD_FAILED": (502, "安装包下载或解压失败，请重试。"),
    "CLI_UPGRADE_CHECKSUM_MISMATCH": (502, "安装包完整性校验失败，请重新下载。"),
    "CLI_UPGRADE_VERIFY_FAILED": (502, "新程序未通过运行版本自检。"),
    "CLI_UPGRADE_FAILED": (502, "运行环境升级失败，请检查可用空间并重试。"),
    "CLI_UPGRADE_UNSUPPORTED_ARCH": (502, "当前处理器架构没有受支持的官方安装包。"),
    "CLI_INPUT_REJECTED": (400, "当前登录步骤不接受此输入。"),
    "CLI_CALLBACK_FAILED": (502, "登录程序未能接收回调。"),
    "CALLBACK_PORT_NOT_OWNED": (400, "请粘贴当前登录会话的完整本机回调地址。"),
    "CLI_ALREADY_AUTHENTICATED": (409, "该服务已登录。"),
    "CLI_CLEANUP_FAILED": (502, "Runner 未能确认凭据已清除，请检查后重试。"),
    "CLI_SESSION_NOT_FOUND": (404, "登录会话已结束，请重新连接。"),
    "CLI_RUNNER_DISABLED": (503, "尚未启用 CLI Runner。"),
    "CLI_RUNNER_UNAVAILABLE": (503, "无法连接 CLI Runner，请检查内部服务配置。"),
    "CLI_RUNNER_BUSY": (503, "CLI Runner 正忙，请稍后重试。"),
    "CLI_RUNNER_TIMEOUT": (504, "原生 CLI 调用超时。"),
    "CLI_AUTH_REQUIRED": (401, "请先登录该 CLI 服务。"),
    "CLI_BINARY_MISSING": (503, "Runner 未安装该 CLI。"),
    "CLI_EXECUTION_FAILED": (502, "原生 CLI 未能完成调用。"),
}


def error(code):
    code = code if isinstance(code, str) and code in ERRORS else "CLI_EXECUTION_FAILED"
    status, message = ERRORS[code]
    return AppError(status, code, message)


def parse_max_concurrency(data: object) -> int | None:
    if not isinstance(data, dict):
        return None
    value = data.get("max_concurrency")
    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return value
    return None


class CLIRunnerClient:
    def __init__(self, settings: Settings):
        self.url = settings.coranto_cli_runner_url.rstrip("/")
        self.token = settings.coranto_cli_runner_token
        self.timeout = settings.coranto_cli_runner_timeout_seconds
        self.cached = None
        self.expires = 0.0
        self._cached_at: float | None = None
        self.generation = 0
        self.completed_upgrades = {}
        self._capabilities_lock = asyncio.Lock()

    async def frames(self, path, body=None, *, stream=False, method=None):
        if not self.url:
            raise error("CLI_RUNNER_DISABLED")
        timeout = (body or {}).get("timeout_seconds", self.timeout) + 10
        headers = {"X-CLI-Runner-Token": self.token.get_secret_value()} if self.token else {}
        try:
            async with (
                asyncio.timeout(timeout),
                httpx.AsyncClient(
                    trust_env=False, follow_redirects=False, timeout=timeout, headers=headers
                ) as client,
                client.stream(
                    method or ("GET" if body is None else "POST"), self.url + path, json=body
                ) as response,
            ):
                buffer = bytearray()
                received = 0
                async for chunk in response.aiter_bytes():
                    received += len(chunk)
                    if received > MAX_BYTES:
                        raise error("CLI_EXECUTION_FAILED")
                    buffer.extend(chunk)
                    if stream and response.is_success:
                        lines = buffer.split(b"\n")
                        buffer = lines.pop()
                        for line in lines:
                            if line.strip():
                                yield self.frame(line)
                if not response.is_success:
                    try:
                        code = json.loads(buffer).get("code")
                    except (ValueError, AttributeError):
                        code = None
                    raise error(code or "CLI_RUNNER_UNAVAILABLE")
                if buffer.strip() or not stream:
                    yield self.frame(buffer)
        except (httpx.TimeoutException, TimeoutError):
            raise error("CLI_RUNNER_TIMEOUT") from None
        except httpx.HTTPError:
            raise error("CLI_RUNNER_UNAVAILABLE") from None

    @staticmethod
    def frame(raw):
        try:
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError
            if data.get("type") == "error":
                raise error(data.get("code"))
            return data
        except (ValueError, RecursionError):
            raise error("CLI_EXECUTION_FAILED") from None

    async def request(self, path, body=None, *, method=None):
        async with aclosing(self.frames(path, body, method=method)) as frames:
            return await anext(frames)

    async def adopt_staging(self, provider_id, staging_id, engine, previous_engine, *, handoff_id):
        result = await self.request(
            f"/v1/providers/{provider_id}/adopt-staging",
            {
                "handoff_id": str(handoff_id),
                "staging_id": str(staging_id) if staging_id else None,
                "engine": engine,
                "previous_engine": previous_engine,
            },
        )
        if result.get("prepared") is not True:
            raise error("CLI_CLEANUP_FAILED")

    async def resolve_handoff(self, provider_id, handoff_id, *, committed):
        result = await self.request(
            f"/v1/providers/{provider_id}/handoffs/{handoff_id}/resolve", {"committed": committed}
        )
        if result.get("resolved") is not True:
            raise error("CLI_CLEANUP_FAILED")

    async def logout(self, provider_id, engine, *, staged=False):
        suffix = "&staged=true" if staged else ""
        result = await self.request(
            f"/v1/providers/{provider_id}/logout?engine={engine}{suffix}", {}
        )
        if result.get("authenticated") is not False:
            raise error("CLI_CLEANUP_FAILED")

    @asynccontextmanager
    async def auth_events(self, path, cursor):
        if not self.url or not self.token:
            raise error("CLI_RUNNER_UNAVAILABLE")
        headers = {
            "X-CLI-Runner-Token": self.token.get_secret_value(),
            "Last-Event-ID": str(cursor),
        }
        try:
            async with (
                httpx.AsyncClient(
                    timeout=httpx.Timeout(30, connect=5),
                    trust_env=False,
                    follow_redirects=False,
                    headers=headers,
                ) as client,
                client.stream("GET", self.url + path) as response,
            ):
                if not response.is_success:
                    raise error(self.frame(await response.aread()).get("code"))
                yield response.aiter_bytes()
        except httpx.HTTPError:
            raise error("CLI_RUNNER_UNAVAILABLE") from None

    def invalidate_capabilities(self):
        self.generation += 1
        self.expires = 0.0
        self._cached_at = None

    def _capabilities_fresh(self, ttl: float) -> bool:
        if self.cached is None or self.expires <= 0.0 or ttl <= 0:
            return False
        now = monotonic()
        if self._cached_at is not None:
            return (now - self._cached_at) < ttl
        return now < self.expires

    async def upgrade_report(self, path):
        report = await self.request(path)
        cached = {
            row["engine"]: row.get("version") for row in (self.cached or {}).get("engines", [])
        }
        stale = False
        for row in report["engines"]:
            engine, job = row["engine"], row["upgrade"]
            if code := job.get("error_code"):
                job["error_message"] = ERRORS.get(code, ERRORS["CLI_UPGRADE_FAILED"])[1]
            if job["status"] == "succeeded":
                completion = (job.get("finished_at"), row["current_version"])
                if self.completed_upgrades.get(engine) != completion:
                    self.completed_upgrades[engine] = completion
                    stale = True
            if (self.expires > monotonic() or self._cached_at is not None) and cached.get(
                engine
            ) != row["current_version"]:
                stale = True
        if stale:
            self.invalidate_capabilities()
        return report

    async def capabilities(self, ttl: float = 15):
        if self._capabilities_fresh(ttl):
            return self.cached
        async with self._capabilities_lock:
            if self._capabilities_fresh(ttl):
                return self.cached
            while True:
                generation = self.generation
                result = await self.request("/v1/capabilities")
                if generation != self.generation:
                    continue
                now = monotonic()
                self.cached = result
                self._cached_at = now
                self.expires = now + max(ttl, 0.0)
                return self.cached

    async def runner_max_concurrency(self, *, fallback: int = 2, ttl: float = 60) -> int:
        if not self.url:
            return fallback
        try:
            data = await self.capabilities(ttl=ttl)
        except AppError:
            return fallback
        parsed = parse_max_concurrency(data)
        return parsed if parsed is not None else fallback


def app_cli_runner(state) -> CLIRunnerClient:
    """获取或同步应用级共享 CLIRunnerClient，保留 capabilities 单飞缓存。"""
    settings = state.settings
    expected_url = settings.coranto_cli_runner_url.rstrip("/")
    expected_token = (
        settings.coranto_cli_runner_token.get_secret_value()
        if settings.coranto_cli_runner_token
        else None
    )
    runner = getattr(state, "cli_runner", None)
    if isinstance(runner, CLIRunnerClient):
        current_token = runner.token.get_secret_value() if runner.token else None
        if not expected_url and runner.url:
            return runner
        if runner.url == expected_url and current_token == expected_token:
            return runner
        runner.url = expected_url
        runner.token = settings.coranto_cli_runner_token
        runner.timeout = settings.coranto_cli_runner_timeout_seconds
        runner.invalidate_capabilities()
        return runner
    runner = CLIRunnerClient(settings)
    state.cli_runner = runner
    return runner
