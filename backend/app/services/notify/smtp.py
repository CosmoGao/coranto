import asyncio
import socket
import ssl
from contextlib import suppress
from email.message import EmailMessage
from email.utils import formatdate

from aiosmtplib import SMTP
from aiosmtplib.errors import (
    SMTPException,
    SMTPRecipientsRefused,
    SMTPResponseException,
    SMTPServerDisconnected,
    SMTPTimeoutError,
)
from markdown_it import MarkdownIt

from app.core.config import Settings
from app.core.errors import AppError
from app.core.ssrf import local_host_allowlist, resolve_public_addresses
from app.schemas.schedules import SmtpConfig
from app.services.notify.base import (
    TIMEOUT_SECONDS,
    NotificationPayload,
    NotifyFailure,
    from_network_error,
    transport_failure,
    unavailable_credentials,
)

MARKDOWN = MarkdownIt("commonmark", {"html": False}).disable("image")


def _message(config: SmtpConfig, payload: NotificationPayload) -> EmailMessage:
    subject = " ".join(payload.title.split())
    prefix = config.subject_prefix.strip()
    # CR/LF 已在配置入库前拒绝，报告标题来自其他输入路径，折叠为单行。
    message = EmailMessage()
    message["Subject"] = f"{prefix} {subject}" if prefix else subject
    message["From"] = config.from_address
    message["To"] = ", ".join(config.to_addresses)
    message["Date"] = formatdate(localtime=False)
    if payload.delivery_id:
        message["Message-ID"] = f"<{payload.delivery_id}@coranto.local>"
    body = payload.content_markdown
    if lines := payload.citation_lines():
        # 缩进引用行，确保来源文本不会改变 HTML 的结构。
        body += "\n\n" + "\n".join("    " + " ".join(line.split()) for line in lines)
    message.set_content(body)
    message.add_alternative(MARKDOWN.render(body), subtype="html")
    return message


def _smtp_error(error: SMTPException) -> NotifyFailure:
    if isinstance(error, SMTPRecipientsRefused):
        retryable = any(400 <= item.code < 500 for item in error.recipients)
    elif isinstance(error, SMTPResponseException):
        retryable = 400 <= error.code < 500
    else:
        retryable = isinstance(error, (SMTPTimeoutError, SMTPServerDisconnected, OSError))
        if isinstance(error.__cause__, ssl.SSLError):
            retryable = False
    return NotifyFailure("SMTP_REJECTED", "邮件服务未确认接收邮件。", retryable=retryable)


class SafeSmtpSender:
    def __init__(self, settings: Settings) -> None:
        self.local_hosts = local_host_allowlist(settings.coranto_smtp_host_allowlist)

    async def send(
        self, config: SmtpConfig, credentials: dict, payload: NotificationPayload
    ) -> None:
        username, password = credentials.get("username"), credentials.get("password")
        if bool(username) != bool(password) or (username and config.security == "none"):
            raise unavailable_credentials()
        try:
            addresses = await resolve_public_addresses(
                config.host, config.port, local_hosts=self.local_hosts
            )
        except AppError as error:
            raise from_network_error(error) from None

        try:
            sock = await _connect_pinned(addresses, config.port)
        except OSError:
            raise transport_failure() from None
        try:
            smtp = SMTP(
                hostname=config.host,
                sock=sock,
                use_tls=config.security == "ssl",
                start_tls=False,
                validate_certs=True,
                local_hostname="coranto.local",
                timeout=TIMEOUT_SECONDS,
            )
            try:
                await smtp.connect()
                if config.security == "starttls":
                    await smtp.starttls(server_hostname=config.host)
                if username:
                    await smtp.login(username, password)
                failed, _ = await smtp.send_message(
                    _message(config, payload),
                    sender=config.from_address,
                    recipients=list(config.to_addresses),
                )
                if failed:
                    # 部分收件人已收到邮件，自动重发会重复发送给这些收件人。
                    raise NotifyFailure("SMTP_PARTIAL", "邮件服务仅接受了部分收件人。")
                with suppress(SMTPException, TimeoutError, OSError):
                    await smtp.quit(timeout=1)
            except SMTPException as error:
                raise _smtp_error(error) from None
            except (ValueError, ssl.SSLError):
                raise NotifyFailure("SMTP_CONFIG_INVALID", "邮件服务配置无效。") from None
            except OSError:
                raise transport_failure() from None
            finally:
                smtp.close()
        finally:
            sock.close()


async def _connect_pinned(addresses, port: int) -> socket.socket:
    for address in addresses:
        sock = socket.socket(socket.AF_INET6 if address.version == 6 else socket.AF_INET)
        sock.setblocking(False)
        try:
            async with asyncio.timeout(5):
                await asyncio.get_running_loop().sock_connect(sock, (str(address), port))
        except OSError:
            sock.close()
        except BaseException:
            sock.close()
            raise
        else:
            return sock
    raise OSError("无法连接已校验的邮件服务地址")
