import asyncio
from ipaddress import ip_address
from unittest.mock import AsyncMock

import httpx
import pytest

from app.core import ssrf
from app.core.config import Settings
from app.core.errors import AppError
from app.core.ssrf import SafeHttpClient


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1",
        "10.0.0.1",
        "172.16.0.1",
        "192.168.0.1",
        "100.64.0.1",
        "0.0.0.0",
        "169.254.169.254",
        "168.63.129.16",
        "224.0.0.1",
        "[::1]",
        "[fc00::1]",
        "[fe80::1]",
        "[fd00:ec2::254]",
        "[::ffff:127.0.0.1]",
        "[::ffff:169.254.169.254]",
    ],
)
async def test_blocked_address_never_reaches_transport(monkeypatch, host):
    dial = AsyncMock()
    monkeypatch.setattr(SafeHttpClient, "_dial", dial)
    with pytest.raises(AppError, match="网络目标") as error:
        await SafeHttpClient().get(f"http://{host}/")
    assert error.value.code == "SSRF_BLOCKED"
    dial.assert_not_awaited()


@pytest.mark.parametrize(
    "url",
    [
        "ftp://fixture.example/file",
        "http://fixture.example:8081/",
        "https://user@fixture.example/",
        "https://metadata.google.internal/",
    ],
)
async def test_invalid_authority_blocked_before_dns(monkeypatch, url):
    resolve = AsyncMock()
    monkeypatch.setattr(ssrf, "_resolve", resolve)
    with pytest.raises(AppError) as error:
        await SafeHttpClient().get(url)
    assert error.value.code == "SSRF_BLOCKED"
    resolve.assert_not_awaited()


async def test_mixed_dns_answers_are_validated_before_any_socket(monkeypatch):
    resolve = AsyncMock(return_value=(ip_address("8.8.8.8"), ip_address("fc00::1")))
    dial = AsyncMock()
    monkeypatch.setattr(ssrf, "_resolve", resolve)
    monkeypatch.setattr(SafeHttpClient, "_dial", dial)
    with pytest.raises(AppError) as error:
        await SafeHttpClient().get("https://fixture.example/")
    assert error.value.code == "SSRF_BLOCKED"
    resolve.assert_awaited_once_with("fixture.example", 443)
    dial.assert_not_awaited()


@pytest.fixture
def wire(monkeypatch):
    def install(handler):
        client = httpx.AsyncClient

        def create(**kwargs):
            assert kwargs["trust_env"] is False
            return client(transport=httpx.MockTransport(handler), **kwargs)

        monkeypatch.setattr(ssrf.httpx, "AsyncClient", create)

    return install


def upstream(status=200, headers=None, body=b"fixture"):
    return httpx.Response(status, headers=headers, stream=httpx.ByteStream(body))


async def test_socket_uses_validated_address_but_retains_host_and_certificate_name(
    monkeypatch, wire
):
    resolve = AsyncMock(return_value=(ip_address("2606:4700:4700::1111"),))
    monkeypatch.setattr(ssrf, "_resolve", resolve)

    async def handle(request):
        assert request.url.host == "2606:4700:4700::1111"
        assert request.headers["Host"] == "fixture.example"
        assert request.extensions["sni_hostname"] == "fixture.example"
        return upstream()

    wire(handle)
    result = await SafeHttpClient().get(
        "https://fixture.example/feed", headers={"Host": "other.example"}
    )
    assert result.content == b"fixture"
    assert result.request.url.host == "fixture.example"
    resolve.assert_awaited_once()


async def test_redirect_resolves_again_and_never_connects_to_denied_destination(monkeypatch, wire):
    resolve = AsyncMock(side_effect=[(ip_address("8.8.8.8"),), (ip_address("10.0.0.5"),)])
    monkeypatch.setattr(ssrf, "_resolve", resolve)
    handler = AsyncMock(return_value=upstream(302, {"Location": "https://next.example/"}))
    wire(handler)
    with pytest.raises(AppError) as error:
        await SafeHttpClient().get("https://fixture.example/")
    assert error.value.code == "SSRF_BLOCKED"
    assert resolve.await_count == 2
    handler.assert_awaited_once()


async def test_cross_origin_redirect_removes_custom_headers_and_bounds_hops(monkeypatch, wire):
    resolve = AsyncMock(return_value=(ip_address("8.8.8.8"),))
    monkeypatch.setattr(ssrf, "_resolve", resolve)
    seen = []

    async def handle(request):
        seen.append(request)
        if request.headers["Host"] == "fixture.example":
            return upstream(302, {"Location": "https://next.example/"})
        assert "authorization" not in request.headers
        assert "cookie" not in request.headers
        assert "x-source-credential" not in request.headers
        return upstream(302, {"Location": "/again"})

    wire(handle)
    with pytest.raises(AppError) as error:
        await SafeHttpClient().get(
            "https://fixture.example/",
            headers={
                "Authorization": "Bearer fixture",
                "Cookie": "fixture=1",
                "X-Source-Credential": "demo",
            },
        )
    assert error.value.code == "TOO_MANY_REDIRECTS"
    assert len(seen) == 6 and resolve.await_count == 6
    assert seen[0].headers["X-Source-Credential"] == "demo"


@pytest.mark.parametrize(
    "address", ["169.254.169.254", "::ffff:169.254.169.254", "fd00:ec2::254", "168.63.129.16"]
)
async def test_provider_metadata_never_uses_allowlist(monkeypatch, address):
    settings = provider_settings()
    monkeypatch.setattr(ssrf, "_resolve", AsyncMock(return_value=(ip_address(address),)))
    dial = AsyncMock()
    monkeypatch.setattr(SafeHttpClient, "_dial", dial)
    with pytest.raises(AppError) as error:
        await SafeHttpClient.for_provider(settings).get("http://selfhosted.example/")
    assert error.value.code == "SSRF_BLOCKED"
    dial.assert_not_awaited()


def provider_settings():
    return Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://localhost/fixture",
        coranto_secret_key="fixture-only-key-with-32-bytes-length",
        coranto_provider_host_allowlist="SelfHosted.Example",
    )


async def test_exact_provider_allowlist_is_unavailable_for_content_fetches(monkeypatch, wire):
    monkeypatch.setattr(ssrf, "_resolve", AsyncMock(return_value=(ip_address("10.0.0.11"),)))
    wire(AsyncMock(return_value=upstream()))
    with pytest.raises(AppError):
        await SafeHttpClient().get("http://selfhosted.example/")
    provider = SafeHttpClient.for_provider(provider_settings())
    with pytest.raises(AppError):
        await provider.get("http://other.selfhosted.example/")
    assert (await provider.get("http://selfhosted.example/")).status_code == 200


async def test_stream_size_is_capped_even_without_content_length(monkeypatch, wire):
    monkeypatch.setattr(ssrf, "_resolve", AsyncMock(return_value=(ip_address("8.8.8.8"),)))
    wire(AsyncMock(return_value=upstream(body=b"12345")))
    client = SafeHttpClient()
    client.max_bytes = 4
    with pytest.raises(AppError) as error:
        await client.get("https://fixture.example/")
    assert error.value.code == "RESPONSE_TOO_LARGE"


async def test_total_timeout_covers_dns_resolution(monkeypatch):
    async def slow_dns(*args):
        await asyncio.sleep(1)

    monkeypatch.setattr(ssrf, "_resolve", slow_dns)
    client = SafeHttpClient()
    client.total_timeout = 0.01
    with pytest.raises(AppError) as error:
        await client.get("https://fixture.example/")
    assert error.value.code == "PROVIDER_UNAVAILABLE"
