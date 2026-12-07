import asyncio

from app.core.config import Settings
from app.schemas.schedules import ChannelType, FeishuConfig, SmtpConfig, WebhookConfig
from app.services.notify.base import (
    TIMEOUT_SECONDS,
    NotificationPayload,
    NotifyFailure,
    unavailable_credentials,
)
from app.services.notify.feishu import send_feishu
from app.services.notify.smtp import SafeSmtpSender
from app.services.notify.webhook import send_webhook

CONFIG_MODELS = {
    "feishu_webhook": FeishuConfig,
    "generic_webhook": WebhookConfig,
    "email_smtp": SmtpConfig,
}


async def send_notification(
    channel_type: ChannelType,
    config: dict,
    credentials: dict,
    payload: NotificationPayload,
    settings: Settings,
) -> int | None:
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            if channel_type == "email_smtp":
                await SafeSmtpSender(settings).send(
                    SmtpConfig.model_validate(config), credentials, payload
                )
                return None
            if not credentials.get("webhook_url"):
                raise unavailable_credentials()
            if channel_type == "feishu_webhook":
                return await send_feishu(FeishuConfig.model_validate(config), credentials, payload)
            return await send_webhook(credentials, payload)
    except TimeoutError:
        raise NotifyFailure("NOTIFY_TIMEOUT", "推送服务响应超时。", retryable=True) from None
