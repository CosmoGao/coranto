import asyncio
from time import monotonic
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.config import Settings
from app.core.errors import AppError
from app.schemas.scraper import SandboxRenderConfig, StudioCapabilities

SANDBOX_ERRORS = {
    "SANDBOX_DISABLED": "未配置 Tier 2 沙箱，请联系管理员或继续使用 Tier 1。",
    "SANDBOX_UNAVAILABLE": "Tier 2 沙箱暂不可用，请联系管理员或稍后重试。",
    "SANDBOX_BUSY": "Tier 2 沙箱正在处理其他请求，请稍后重试。",
    "SANDBOX_TIMEOUT": "Tier 2 沙箱渲染超时，请缩短等待或减少渲染动作。",
    "SANDBOX_RENDER_FAILED": "Tier 2 沙箱无法渲染页面，请检查站点、凭据或渲染动作。",
}
SERVICE_ERRORS = {
    "SANDBOX_BUSY": (503, SANDBOX_ERRORS["SANDBOX_BUSY"]),
    "SANDBOX_TIMEOUT": (504, SANDBOX_ERRORS["SANDBOX_TIMEOUT"]),
    "SANDBOX_RENDER_FAILED": (502, SANDBOX_ERRORS["SANDBOX_RENDER_FAILED"]),
    "SSRF_BLOCKED": (400, "此网络目标不在允许访问的范围内。"),
    "RESPONSE_TOO_LARGE": (502, "渲染页面体积或请求数量超出沙箱上限。"),
    "SPEC_INVALID": (422, "沙箱拒绝了当前渲染配置，请检查动作与选择器。"),
}
MAX_BYTES = 5 * 1024 * 1024
MAX_WIRE_BYTES = MAX_BYTES * 6 + 64 * 1024
HEALTH_TTL = 15


def sandbox_error(
    code: Literal[
        "SANDBOX_DISABLED", "SANDBOX_UNAVAILABLE", "SANDBOX_TIMEOUT", "SANDBOX_RENDER_FAILED"
    ],
) -> AppError:
    return AppError(SERVICE_ERRORS.get(code, (503, ""))[0], code, SANDBOX_ERRORS[code])


class CapturedXHR(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    url: str = Field(min_length=1, max_length=2048)
    body: str


class RenderedPage(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    final_url: str = Field(min_length=1, max_length=2048)
    sensitive_url: bool = False
    status_code: int = Field(ge=100, le=599)
    html: str
    xhr: list[CapturedXHR] = Field(default_factory=list, max_length=8)


class SandboxClient:
    def __init__(self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None):
        self.url = settings.coranto_sandbox_url.strip().rstrip("/")
        self.token = settings.coranto_sandbox_token
        self.timeout = settings.coranto_sandbox_timeout_seconds
        self.transport = transport
        self._healthy = False
        self._health_until = 0.0
        self._health_lock = asyncio.Lock()

    def _client(self, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=min(3, timeout)),
            trust_env=False,
            follow_redirects=False,
            transport=self.transport,
        )

    async def capabilities(self) -> StudioCapabilities:
        if not self.url:
            return StudioCapabilities(sandbox_enabled=False, sandbox_healthy=False)
        async with self._health_lock:
            if monotonic() >= self._health_until:
                try:
                    async with asyncio.timeout(2), self._client(2) as client:
                        async with client.stream("GET", f"{self.url}/healthz") as response:
                            self._healthy = response.status_code == 200
                except (TimeoutError, httpx.HTTPError, httpx.InvalidURL, ValueError):
                    self._healthy = False
                self._health_until = monotonic() + HEALTH_TTL
        return StudioCapabilities(sandbox_enabled=True, sandbox_healthy=self._healthy)

    async def render(
        self,
        url: str,
        config: SandboxRenderConfig,
        credentials: dict,
        *,
        accept_language: str | None = None,
        capture_xhr: bool = False,
    ) -> RenderedPage:
        if not self.url:
            raise sandbox_error("SANDBOX_DISABLED")
        data = {
            **config.model_dump(mode="json", exclude={"detail_render"}),
            "url": url,
            "accept_language": accept_language,
            "credentials": {
                key: credentials[key] for key in ("headers", "cookies") if key in credentials
            },
            "capture_xhr": capture_xhr,
        }
        headers = {"Accept-Encoding": "identity"}
        if self.token and (token := self.token.get_secret_value()):
            headers["X-Sandbox-Token"] = token
        try:
            async with asyncio.timeout(self.timeout), self._client(self.timeout) as client:
                async with client.stream(
                    "POST", f"{self.url}/v1/render", json=data, headers=headers
                ) as response:
                    body = bytearray()
                    if response.headers.get("content-encoding", "identity") != "identity":
                        raise sandbox_error("SANDBOX_UNAVAILABLE")
                    maximum = MAX_WIRE_BYTES if response.is_success else 4096
                    async for part in response.aiter_bytes():
                        if len(body) + len(part) > maximum:
                            raise sandbox_error("SANDBOX_UNAVAILABLE")
                        body.extend(part)
                    if response.is_success:
                        result = RenderedPage.model_validate_json(body)
                        size = len(result.html.encode()) + sum(
                            len(item.body.encode()) for item in result.xhr
                        )
                        if size > MAX_BYTES:
                            raise sandbox_error("SANDBOX_UNAVAILABLE")
                        return result

                    code = response_code(body)
                    if code in SERVICE_ERRORS:
                        status, message = SERVICE_ERRORS[code]
                        raise AppError(status, code, message)
                    raise sandbox_error("SANDBOX_UNAVAILABLE")
        except httpx.ConnectTimeout:
            raise sandbox_error("SANDBOX_UNAVAILABLE") from None
        except (TimeoutError, httpx.TimeoutException):
            raise sandbox_error("SANDBOX_TIMEOUT") from None
        except (httpx.HTTPError, httpx.InvalidURL, ValueError):
            raise sandbox_error("SANDBOX_UNAVAILABLE") from None


class ErrorCode(BaseModel):
    code: str


def response_code(body: bytearray) -> str:
    try:
        return ErrorCode.model_validate_json(body).code
    except ValidationError:
        return ""
