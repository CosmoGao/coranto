import asyncio
import socket
from ipaddress import ip_address
from unittest.mock import AsyncMock
from urllib.parse import urlsplit

import httpx
import pytest

from app import egress


@pytest.mark.parametrize(
    "host,port",
    [
        ("127.0.0.1", 80),
        ("10.0.0.1", 443),
        ("172.16.0.1", 80),
        ("192.168.1.1", 80),
        ("100.64.1.1", 80),
        ("169.254.169.254", 80),
        ("168.63.129.16", 80),
        ("::1", 80),
        ("::ffff:127.0.0.1", 443),
        ("::ffff:93.184.216.34", 443),
        ("fd00:ec2::254", 443),
        ("fe80::1", 80),
        ("metadata.google.internal.", 80),
        ("metadata.azure.internal", 80),
        ("93.184.216.34", 8080),
        ("224.0.0.1", 80),
        ("2002:7f00:1::", 443),
    ],
)
async def test_blocked_targets_never_dial(host, port, monkeypatch):
    dial = AsyncMock()
    monkeypatch.setattr(egress, "_dial", dial)
    with pytest.raises(egress.BlockedTarget):
        await egress.connect_target(host, port)
    dial.assert_not_awaited()


def address(value):
    return (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (value, 80))


async def test_resolve_every_answer_once_and_dial_only_numeric_ip(monkeypatch):
    fixture = [address("93.184.216.34"), address("127.0.0.1")]
    resolver = AsyncMock(side_effect=lambda *args, **kwargs: list(fixture))
    dial = AsyncMock(return_value=("reader", "writer"))
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolver)
    monkeypatch.setattr(egress, "_dial", dial)

    with pytest.raises(egress.BlockedTarget):
        await egress.connect_target("news.example.test", 80)
    assert resolver.await_count == 1
    dial.assert_not_awaited()

    fixture[:] = fixture[:1]
    resolver.reset_mock()
    assert await egress.connect_target("news.example.test", 80) == ("reader", "writer")
    resolver.assert_awaited_once_with(
        "news.example.test.", 80, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP
    )
    dial.assert_awaited_once_with(ip_address("93.184.216.34"), 80)


@pytest.mark.parametrize(
    "target", ["127.0.0.1:443", "93.184.216.34:8443", "metadata.google.internal:443"]
)
async def test_connect_does_not_open_denied_targets(monkeypatch, target):
    dial = AsyncMock()
    monkeypatch.setattr(egress, "_dial", dial)
    async with egress.EgressProxy() as proxy:
        local = urlsplit(proxy.url)
        reader, writer = await asyncio.open_connection(local.hostname, local.port)
        writer.write(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
        await writer.drain()
        assert (await reader.read()).startswith(b"HTTP/1.1 403")
        writer.close()
        await writer.wait_closed()
    dial.assert_not_awaited()


async def test_http_forward_rewrites_host_from_validated_target(monkeypatch):
    requests = []

    async def serve(reader, writer):
        requests.append(await reader.readuntil(b"\r\n\r\n"))
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Length: 7\r\nConnection: close\r\n\r\nfixture"
        )
        await writer.drain()
        writer.close()

    async with await asyncio.start_server(serve, "127.0.0.1", 0) as fixture:

        async def dial(ip, port):
            assert (str(ip), port) == ("93.184.216.34", 80)
            return await asyncio.open_connection(
                "127.0.0.1", fixture.sockets[0].getsockname()[1]
            )

        monkeypatch.setattr(egress, "_dial", dial)
        async with egress.EgressProxy() as proxy, httpx.AsyncClient(proxy=proxy.url) as client:
            response = await client.get(
                "http://93.184.216.34/list?q=fixture",
                headers={"Host": "irrelevant.example", "Proxy-Authorization": "fixture"},
            )
    assert response.text == "fixture"
    assert requests[0].startswith(b"GET /list?q=fixture HTTP/1.1\r\n")
    assert b"host: 93.184.216.34\r\n" in requests[0].lower()
    assert b"proxy-authorization" not in requests[0].lower()


async def test_connect_relays_bytes_only_to_the_pinned_endpoint(monkeypatch):
    async def serve(reader, writer):
        try:
            assert await reader.readexactly(7) == b"request"
            writer.write(b"response")
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    async with await asyncio.start_server(serve, "127.0.0.1", 0) as fixture:

        async def dial(address, port):
            assert (address, port) == (ip_address("93.184.216.34"), 443)
            return await asyncio.open_connection(
                "127.0.0.1", fixture.sockets[0].getsockname()[1]
            )

        monkeypatch.setattr(egress, "_dial", dial)
        async with asyncio.timeout(3), egress.EgressProxy() as proxy:
            local = urlsplit(proxy.url)
            reader, writer = await asyncio.open_connection(local.hostname, local.port)
            try:
                writer.write(
                    b"CONNECT 93.184.216.34:443 HTTP/1.1\r\nHost: 93.184.216.34:443\r\n\r\n"
                )
                await writer.drain()
                assert (await reader.readuntil(b"\r\n\r\n")).startswith(b"HTTP/1.1 200")
                writer.write(b"request")
                await writer.drain()
                assert await reader.readexactly(8) == b"response"
            finally:
                writer.close()
                await writer.wait_closed()
