import hmac
import re
from time import time

from app.core.ssrf import TRANSPORT_HEADERS
from app.services.notify.base import NotificationPayload, json_bytes, post_webhook

HEADER_NAME = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
RESERVED_HEADERS = {*TRANSPORT_HEADERS, "content-type", "accept-encoding"}


def validate_headers(headers: dict[str, str]) -> None:
    seen = set()
    for name, value in headers.items():
        key = name.lower()
        if (
            not HEADER_NAME.fullmatch(name)
            or key in RESERVED_HEADERS
            or key.startswith("x-coranto-")
            or key in seen
            or any(not 32 <= ord(char) <= 126 for char in value)
            or value != value.strip()
        ):
            raise ValueError("自定义请求头格式无效")
        seen.add(key)


async def send_webhook(credentials: dict, payload: NotificationPayload) -> int:
    timestamp = int(time())
    body = json_bytes(
        {
            "event": "report.completed" if payload.report_id else "notification.test",
            "timestamp": timestamp,
            "report": {
                "id": str(payload.report_id) if payload.report_id else None,
                "title": payload.title,
                "schedule_name": payload.schedule_name,
                "created_at": payload.created_at.isoformat(),
                "article_count": len(payload.citations),
                "content_markdown": payload.content_markdown,
                "citations": {
                    str(index): citation.model_dump(mode="json")
                    for index, citation in payload.citations.items()
                },
            },
        }
    )
    headers = dict(credentials.get("headers", {}))
    if payload.delivery_id:
        headers["X-Coranto-Delivery-Id"] = str(payload.delivery_id)
    if secret := credentials.get("signing_secret"):
        signature = hmac.digest(secret.encode(), f"{timestamp}.".encode() + body, "sha256")
        headers.update(
            {
                "X-Coranto-Timestamp": str(timestamp),
                "X-Coranto-Signature": f"sha256={signature.hex()}",
            }
        )
    response = await post_webhook(credentials["webhook_url"], body, headers, https_only=False)
    return response.status_code
