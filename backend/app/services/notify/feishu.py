import base64
import hashlib
import hmac
from time import time

from app.schemas.schedules import FeishuConfig
from app.services.notify.base import (
    NotificationPayload,
    NotifyFailure,
    json_bytes,
    post_webhook,
)


def feishu_signature(timestamp: str, secret: str) -> str:
    digest = hmac.digest(f"{timestamp}\n{secret}".encode(), b"", hashlib.sha256)
    return base64.b64encode(digest).decode("ascii")


def _limited(text: str, chars: int) -> str:
    if len(text) > chars:
        return text[: chars - 1] + "…"
    return text


def _message(config: FeishuConfig, payload: NotificationPayload) -> dict:
    title = _limited(" ".join(payload.title.split()), 150)
    summary = _limited(payload.content_markdown, 2700)
    lines = payload.citation_lines()
    citations = "\n".join(_limited(" ".join(line.split()), 180) for line in lines[:12])
    if len(lines) > 12:
        citations += f"\n另有 {len(lines) - 12} 条引用，详见归档报告。"
    blocks = [part for part in (summary, citations) if part]
    if config.msg_type == "post":
        return {
            "msg_type": "post",
            "content": {
                "post": {
                    "zh_cn": {
                        "title": title,
                        "content": [[{"tag": "text", "text": block}] for block in blocks],
                    }
                }
            },
        }
    return {
        "msg_type": "interactive",
        "card": {
            "header": {"title": {"tag": "plain_text", "content": title}},
            "elements": [
                {"tag": "div", "text": {"tag": "plain_text", "content": block}} for block in blocks
            ],
        },
    }


async def send_feishu(config: FeishuConfig, credentials: dict, payload: NotificationPayload) -> int:
    message = _message(config, payload)
    if secret := credentials.get("signing_secret"):
        timestamp = str(int(time()))
        message.update(timestamp=timestamp, sign=feishu_signature(timestamp, secret))
    response = await post_webhook(
        credentials["webhook_url"], json_bytes(message), {}, https_only=True
    )
    try:
        result = response.json()
    except (ValueError, RecursionError):
        result = None
    code = result.get("code", result.get("StatusCode")) if isinstance(result, dict) else None
    if type(code) is not int or code != 0:
        raise NotifyFailure(
            "FEISHU_REJECTED",
            "飞书机器人未确认接收消息，请检查机器人配置。",
            http_status=response.status_code,
            retryable=code == 11232,
        )
    return response.status_code
