import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from app.core.errors import AppError
from app.core.logging import redact
from app.core.ssrf import SafeHttpClient
from app.schemas.reports import CitationView

TIMEOUT_SECONDS = 20


@dataclass(frozen=True)
class NotificationPayload:
    title: str
    content_markdown: str
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    report_id: UUID | None = None
    schedule_name: str | None = None
    citations: dict[int, CitationView] = field(default_factory=dict)
    delivery_id: UUID | None = None

    def citation_lines(self) -> list[str]:
        return [
            f"[{index}] {citation.title_translated or citation.title} — "
            f"{citation.source_name} · {citation.original_url}"
            for index, citation in sorted(self.citations.items())
        ]


class NotifyFailure(Exception):
    def __init__(
        self, code: str, message: str, *, retryable: bool = False, http_status: int | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = redact(message)
        self.retryable = retryable
        self.http_status = http_status


def unavailable_credentials() -> NotifyFailure:
    return NotifyFailure("CREDENTIAL_UNAVAILABLE", "推送凭据缺失或无法解密，请重新配置。")


def blocked_target() -> NotifyFailure:
    return NotifyFailure("SSRF_BLOCKED", "此推送目标不在允许访问的范围内。")


def transport_failure() -> NotifyFailure:
    return NotifyFailure("NOTIFY_UNAVAILABLE", "无法连接推送服务或读取响应。", retryable=True)


def from_network_error(error: AppError) -> NotifyFailure:
    if error.code in {"SSRF_BLOCKED", "TOO_MANY_REDIRECTS"}:
        return blocked_target()
    if error.code == "RESPONSE_TOO_LARGE":
        return NotifyFailure("NOTIFY_RESPONSE_INVALID", "推送服务响应超出体积上限。")
    return transport_failure()


def json_bytes(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


async def post_webhook(url: str, body: bytes, headers: dict[str, str], *, https_only: bool):
    client = SafeHttpClient(max_redirects=0)
    client.max_bytes = 64 * 1024
    try:
        response = await client.request(
            "POST",
            url,
            content=body,
            headers={"Content-Type": "application/json", **headers},
            target_allowed=(lambda target: target.scheme == "https") if https_only else None,
        )
    except AppError as error:
        raise from_network_error(error) from None
    status = response.status_code
    if 300 <= status < 400:
        raise blocked_target()
    if not response.is_success:
        raise NotifyFailure(
            "WEBHOOK_REJECTED",
            "Webhook 拒绝了推送请求。",
            http_status=status,
            retryable=status == 429 or status >= 500,
        )
    return response
