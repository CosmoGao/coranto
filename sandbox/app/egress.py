"""Chromium 的仅回环 HTTP/CONNECT 代理，所有上游连接均固定到已校验的 IP。"""

import asyncio
import re
import socket
from contextlib import suppress
from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network
from urllib.parse import urlsplit

import h11

from app.schemas import HOP_HEADERS

HOSTNAME = re.compile(
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+"
)
METADATA_HOSTS = {
    "metadata.google.internal",
    "metadata.goog",
    "metadata.azure.internal",
    "instance-data.ec2.internal",
}
BLOCKS = tuple(
    ip_network(cidr)
    for cidr in (
        "100.64.0.0/10",
        "168.63.129.16/32",
        "192.0.0.0/24",
        "2001::/32",
        "2002::/16",
    )
)
GLOBAL_IPV6 = ip_network("2000::/3")
MAX_HEADER = 64 * 1024
MAX_POST = 512 * 1024
MAX_CONNECTIONS = 64
MAX_WIRE_BYTES = 24 * 1024 * 1024
PORTS = {80, 443}

type Address = IPv4Address | IPv6Address


class BlockedTarget(ValueError):
    pass


class LimitExceeded(Exception):
    pass


def http_url(value: str):
    if (
        len(value) > 2048
        or "\\" in value
        or any(ord(char) <= 32 or ord(char) == 127 for char in value)
    ):
        raise BlockedTarget()
    try:
        url = urlsplit(value)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or "@" in url.netloc
            or (url.port is not None and url.port not in PORTS)
        ):
            raise BlockedTarget()
    except ValueError:
        raise BlockedTarget() from None
    host_key(url.hostname)
    return url


def host_key(host: str) -> str:
    host = host.lower().removesuffix(".")
    if "%" in host or host in METADATA_HOSTS:
        raise BlockedTarget()
    try:
        ip_address(host)
    except ValueError:
        if len(host) > 253 or not HOSTNAME.fullmatch(host):
            raise BlockedTarget() from None
    return host


def public_address(address: Address) -> bool:
    if isinstance(address, IPv6Address) and (
        address.ipv4_mapped is not None or address not in GLOBAL_IPV6
    ):
        return False
    return (
        address.is_global
        and not address.is_multicast
        and not address.is_reserved
        and not any(address in block for block in BLOCKS)
    )


async def resolve_target(host: str, port: int) -> tuple[Address, ...]:
    if port not in PORTS:
        raise BlockedTarget()
    host = host_key(host)
    try:
        addresses = (ip_address(host),)
    except ValueError:
        # 绝对域名避免搜索域把公网主机名扩展到本地服务。
        records = await asyncio.get_running_loop().getaddrinfo(
            host + ".", port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP
        )
        addresses = tuple(dict.fromkeys(ip_address(record[4][0]) for record in records))
    if not addresses or not all(public_address(address) for address in addresses):
        raise BlockedTarget()
    return addresses


async def _dial(address: Address, port: int):
    return await asyncio.open_connection(str(address), port, flags=socket.AI_NUMERICHOST)


async def connect_target(
    host: str, port: int
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    addresses = await resolve_target(host, port)
    for address in addresses:
        try:
            async with asyncio.timeout(3):
                return await _dial(address, port)
        except (OSError, TimeoutError):
            continue
    raise OSError("upstream connection failed")


def request_target(request: h11.Request) -> tuple[str, int, bytes, bytes]:
    raw = request.target.decode("ascii")
    if request.method == b"CONNECT":
        url = http_url("https://" + raw)
        if url.path or url.query or url.fragment or url.port is None or url.netloc != raw:
            raise BlockedTarget()
        return url.hostname, url.port, b"", b""

    url = http_url(raw)
    if url.scheme != "http" or url.fragment:
        raise BlockedTarget()
    path = (url.path or "/") + ("?" + url.query if url.query else "")
    return url.hostname, url.port or 80, path.encode("ascii"), url.netloc.encode("ascii")


async def next_event(conn: h11.Connection, reader: asyncio.StreamReader):
    while (event := conn.next_event()) is h11.NEED_DATA:
        conn.receive_data(await reader.read(16 * 1024))
    return event


def upstream_headers(request: h11.Request, authority: bytes) -> list[tuple[bytes, bytes]]:
    nominated = {
        item.strip().lower()
        for name, value in request.headers
        if name == b"connection"
        for item in value.split(b",")
    }
    if nominated & {b"content-length", b"transfer-encoding"} or any(
        name == b"expect" for name, _ in request.headers
    ):
        raise BlockedTarget()
    hop = {name.encode() for name in HOP_HEADERS}
    return [
        *(
            (name, value)
            for name, value in request.headers
            if name not in hop | nominated | {b"host"}
        ),
        (b"host", authority),
        (b"connection", b"close"),
    ]


class EgressProxy:
    def __init__(self):
        self.server: asyncio.Server
        self.url: str
        self.connections: set[asyncio.Task] = set()
        self.blocked = False
        self.limit_exceeded = asyncio.Event()
        self.downloaded = 0

    async def __aenter__(self):
        self.server = await asyncio.start_server(self._accept, "127.0.0.1", 0)
        self.url = f"http://127.0.0.1:{self.server.sockets[0].getsockname()[1]}"
        return self

    async def __aexit__(self, *_exc):
        self.server.close()
        await self.server.wait_closed()
        for task in self.connections:
            task.cancel()
        await asyncio.gather(*self.connections, return_exceptions=True)

    def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if len(self.connections) >= MAX_CONNECTIONS or self.limit_exceeded.is_set():
            writer.close()
            return
        task = asyncio.create_task(self._handle(reader, writer))
        self.connections.add(task)
        task.add_done_callback(self.connections.discard)

    async def _pipe(self, reader, writer, *, download: bool = False) -> None:
        while chunk := await reader.read(32 * 1024):
            if download:
                self.downloaded += len(chunk)
                if self.downloaded > MAX_WIRE_BYTES:
                    self.limit_exceeded.set()
                    raise LimitExceeded()
            writer.write(chunk)
            await writer.drain()

    async def _tunnel(self, client_reader, client_writer, upstream_reader, upstream_writer):
        client_writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        await client_writer.drain()
        tasks = (
            asyncio.create_task(self._pipe(client_reader, upstream_writer)),
            asyncio.create_task(self._pipe(upstream_reader, client_writer, download=True)),
        )
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _forward(self, request, path, headers, incoming, reader, upstream):
        outgoing = h11.Connection(h11.CLIENT)
        upstream.write(
            outgoing.send(h11.Request(method=request.method, target=path, headers=headers))
        )
        size = 0
        while isinstance(event := await next_event(incoming, reader), h11.Data):
            size += len(event.data)
            if size > MAX_POST:
                self.limit_exceeded.set()
                raise LimitExceeded()
            upstream.write(outgoing.send(event))
            await upstream.drain()
        if not isinstance(event, h11.EndOfMessage):
            raise h11.RemoteProtocolError("incomplete request")
        upstream.write(outgoing.send(h11.EndOfMessage()))
        await upstream.drain()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        upstream = None
        try:
            async with asyncio.timeout(28):
                incoming = h11.Connection(h11.SERVER, max_incomplete_event_size=MAX_HEADER)
                request = await next_event(incoming, reader)
                if not isinstance(request, h11.Request):
                    return
                host, port, path, authority = request_target(request)
                if request.method == b"CONNECT":
                    if any(
                        name in {b"content-length", b"transfer-encoding"}
                        for name, _ in request.headers
                    ):
                        raise BlockedTarget()
                    # 常规 CONNECT 客户端会在收到 200 后才开始 TLS。
                    early_bytes, _ = incoming.trailing_data
                    if early_bytes:
                        raise BlockedTarget()
                    response, upstream = await connect_target(host, port)
                    await self._tunnel(reader, writer, response, upstream)
                else:
                    headers = upstream_headers(request, authority)
                    response, upstream = await connect_target(host, port)
                    await self._forward(request, path, headers, incoming, reader, upstream)
                    await self._pipe(response, writer, download=True)
        except BlockedTarget:
            self.blocked = True
            writer.write(
                b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n"
            )
        except (OSError, TimeoutError, LimitExceeded, h11.ProtocolError, UnicodeError):
            if upstream is None:
                writer.write(
                    b"HTTP/1.1 502 Bad Gateway\r\n"
                    b"Connection: close\r\nContent-Length: 0\r\n\r\n"
                )
        finally:
            if upstream is not None:
                upstream.close()
            writer.close()
            with suppress(OSError, TimeoutError):
                async with asyncio.timeout(0.3):
                    if upstream is not None:
                        await upstream.wait_closed()
                    await writer.wait_closed()
