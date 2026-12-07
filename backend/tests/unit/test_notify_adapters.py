import base64
import hashlib
import hmac
import json
import ssl
from datetime import UTC, datetime, timedelta
from email import policy
from email.parser import BytesParser
from ipaddress import ip_address

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from pydantic import ValidationError

from app.core import ssrf
from app.core.config import Settings
from app.schemas.reports import CitationView
from app.schemas.schedules import SmtpConfig
from app.services.notify import send_notification
from app.services.notify.base import NotificationPayload, NotifyFailure
from app.services.notify.smtp import _connect_pinned
from app.services.schedule_service import next_slot
from tests.fixtures.notify_servers import HOOK_HOST, SMTP_HOST, mock_smtp, mock_webhook

SMTP_CONFIG = {
    "host": SMTP_HOST,
    "port": 587,
    "security": "starttls",
    "from_address": "fixture@example.org",
    "to_addresses": ["inbox@example.org"],
}


@pytest.fixture
def settings():
    return Settings(
        _env_file=None, coranto_secret_key="fixture-notify-key-never-used-outside-tests"
    )


@pytest.fixture
def report():
    return NotificationPayload(
        "水文测试简报",
        "观测已发布 [1]\n\n<script>alert(1)</script>",
        citations={
            1: CitationView(
                article_id=None,
                title="监测来源",
                title_translated=None,
                source_name="观测组",
                original_url="https://example.org/station",
                published_at=None,
                one_liner=None,
                key_points=[],
            )
        },
    )


async def test_webhook_signatures_response_and_content(monkeypatch, settings, report):
    url = f"https://{HOOK_HOST}/receive"
    secret = "fixture-signing-value"
    async with mock_webhook(monkeypatch) as (requests, replies):
        for kind, config in [
            ("feishu_webhook", {"msg_type": "interactive"}),
            ("feishu_webhook", {"msg_type": "post"}),
            ("generic_webhook", {}),
        ]:
            credentials = {"webhook_url": url, "signing_secret": secret}
            if kind == "generic_webhook":
                credentials["headers"] = {"X-Fixture": "mock-receiver-value"}
            status = await send_notification(kind, config, credentials, report, settings)
            assert status == 200
            headers, raw = requests[-1]
            message = json.loads(raw)
            assert "监测来源".encode() in raw and b"[1]" in raw
            if kind == "feishu_webhook":
                assert message["msg_type"] == config["msg_type"]
                expected = hmac.new(
                    (message["timestamp"] + "\n" + secret).encode(), b"", hashlib.sha256
                ).digest()
                assert hmac.compare_digest(message["sign"], base64.b64encode(expected).decode())
            else:
                timestamp = headers["X-Coranto-Timestamp"]
                expected = hmac.new(
                    secret.encode(), timestamp.encode() + b"." + raw, hashlib.sha256
                ).hexdigest()
                assert headers["X-Coranto-Signature"] == "sha256=" + expected
                assert headers["X-Fixture"] == "mock-receiver-value"

        replies.append((200, "", b'{"code":19021,"msg":"fixture-secret-echo"}'))
        with pytest.raises(NotifyFailure) as failure:
            await send_notification("feishu_webhook", {}, {"webhook_url": url}, report, settings)
        assert failure.value.code == "FEISHU_REJECTED"
        assert not failure.value.retryable and "fixture-secret-echo" not in str(failure.value)


@pytest.mark.parametrize("kind", ["generic_webhook", "feishu_webhook"])
async def test_webhooks_block_local_targets_and_redirects(kind, monkeypatch, settings, report):
    async with mock_webhook(monkeypatch) as (requests, replies):
        for host in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "[::ffff:127.0.0.1]"):
            with pytest.raises(NotifyFailure) as failure:
                await send_notification(
                    kind, {}, {"webhook_url": f"https://{host}/receive"}, report, settings
                )
            assert failure.value.code == "SSRF_BLOCKED" and not failure.value.retryable
        assert not requests
        replies.append((302, "Location: http://127.0.0.1/private\r\n", b""))
        with pytest.raises(NotifyFailure) as failure:
            await send_notification(
                kind, {}, {"webhook_url": f"https://{HOOK_HOST}/receive"}, report, settings
            )
        assert failure.value.code == "SSRF_BLOCKED" and len(requests) == 1
        if kind == "feishu_webhook":
            with pytest.raises(NotifyFailure) as failure:
                await send_notification(
                    kind, {}, {"webhook_url": f"http://{HOOK_HOST}/receive"}, report, settings
                )
            assert failure.value.code == "SSRF_BLOCKED" and len(requests) == 1


async def test_smtp_blocks_local_targets_by_default_and_metadata_even_with_allowlist(
    settings, report
):
    for host in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "fd00:ec2::254"):
        if host in ("169.254.169.254", "fd00:ec2::254"):
            settings.coranto_smtp_host_allowlist = host
        with pytest.raises(NotifyFailure) as failure:
            await send_notification(
                "email_smtp", {**SMTP_CONFIG, "host": host}, {}, report, settings
            )
        assert failure.value.code == "SSRF_BLOCKED"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("from_address", "fixture@example.org\r\nBcc: unexpected@example.org"),
        ("to_addresses", ["inbox@example.org\r\nCc: unexpected@example.org"]),
        ("subject_prefix", "Daily\r\nBcc: unexpected@example.org"),
        ("port", 443),
    ],
)
def test_smtp_rejects_header_injection_and_unapproved_ports(field, value):
    with pytest.raises(ValidationError):
        SmtpConfig.model_validate({**SMTP_CONFIG, field: value})


def tls_server(tmp_path, monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, SMTP_HOST)])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(SMTP_HOST)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    certfile, keyfile = tmp_path / "test-cert.pem", tmp_path / "test-key.pem"
    certfile.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    keyfile.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    monkeypatch.setenv("SSL_CERT_FILE", str(certfile))
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(certfile, keyfile)
    return server


async def test_smtp_sends_multipart_over_pinned_starttls(tmp_path, monkeypatch, settings, report):
    server = tls_server(tmp_path, monkeypatch)
    sni = []
    server.set_servername_callback(lambda _socket, name, _ctx: sni.append(name))
    settings.coranto_smtp_host_allowlist = SMTP_HOST
    seen = []
    original_resolve = ssrf._resolve

    async def resolve(host, port):
        if host == SMTP_HOST:
            seen.append((host, port))
            return (ip_address("127.0.0.1"),)
        return await original_resolve(host, port)

    async with mock_smtp(tls_context=server) as (port, messages, auth):

        async def connect(addresses, validated_port):
            assert addresses == (ip_address("127.0.0.1"),)
            assert validated_port == SMTP_CONFIG["port"]
            return await _connect_pinned(addresses, port)

        monkeypatch.setattr(ssrf, "_resolve", resolve)
        monkeypatch.setattr("app.services.notify.smtp._connect_pinned", connect)
        await send_notification(
            "email_smtp",
            SMTP_CONFIG,
            {
                "username": "fixture-user",
                "password": "fixture-password",
            },
            report,
            settings,
        )
        assert seen == [(SMTP_HOST, 587)] and sni == [SMTP_HOST]
        assert len(auth) == 1 and len(messages) == 1
        message = BytesParser(policy=policy.default).parsebytes(messages[0])
        assert message.get_content_type() == "multipart/alternative"
        assert "[1]" in message.get_body(("plain",)).get_content()
        html = message.get_body(("html",)).get_content()
        assert "&lt;script&gt;" in html and "<script>" not in html
        assert "监测来源" in html


def test_cron_slots_iterate_local_time_and_enforce_minimum():
    before = datetime(2026, 3, 8, 6, 59, tzinfo=UTC)
    assert next_slot("daily", {"hour": 2, "minute": 30}, "America/New_York", before) == datetime(
        2026, 3, 9, 6, 30, tzinfo=UTC
    )
    rollback = datetime(2026, 11, 1, 5, 30, tzinfo=UTC)
    assert next_slot(
        "cron", {"expression": "30 1 * * *"}, "America/New_York", rollback
    ) == datetime(2026, 11, 2, 6, 30, tzinfo=UTC)
    with pytest.raises(ValueError, match="60"):
        next_slot("cron", {"expression": "0,59 * * * *"}, "UTC", before)
    assert next_slot("cron", {"expression": "0 * * * *"}, "UTC", before) == datetime(
        2026, 3, 8, 7, tzinfo=UTC
    )
