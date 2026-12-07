"""通知测试只把已验证的合成目标连接到本机模拟服务。"""

import asyncio
from collections import deque
from contextlib import asynccontextmanager
from ipaddress import ip_address

import httpx

from app.core import ssrf

HOOK_HOST = "notify-fixture.example.org"
SMTP_HOST = "smtp-fixture.example.org"


@asynccontextmanager
async def mock_webhook(monkeypatch):
    requests = []
    replies = deque()
    original_resolve = ssrf._resolve
    original_dial = ssrf.SafeHttpClient._dial
    public_fixture_ip = ip_address("93.184.216.34")

    async def handle(reader, writer):
        try:
            lines = (await reader.readuntil(b"\r\n\r\n")).decode("ascii").split("\r\n")
            headers = httpx.Headers([tuple(line.split(": ", 1)) for line in lines[1:] if line])
            body = await reader.readexactly(int(headers["content-length"]))
            requests.append((headers, body))
            status, extra, content = replies.popleft() if replies else (200, "", b'{"code":0}')
            writer.write(
                f"HTTP/1.1 {status} Mock\r\nContent-Length: {len(content)}\r\n"
                f"Connection: close\r\n{extra}\r\n".encode()
                + content
            )
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]

    async def resolve(host, port):
        if host == HOOK_HOST:
            return (public_fixture_ip,)
        return await original_resolve(host, port)

    async def dial(client, request, addresses):
        if request.url.host != HOOK_HOST:
            assert request.url.host == "127.0.0.1", "仅允许本地验收模型"
            return await original_dial(client, request, addresses)
        assert addresses == (public_fixture_ip,)
        async with httpx.AsyncClient(trust_env=False) as local:
            received = await local.post(
                f"http://127.0.0.1:{port}{request.url.raw_path.decode()}",
                headers=request.headers,
                content=request.content,
            )
        return httpx.Response(
            received.status_code,
            headers=received.headers,
            content=received.content,
            request=request,
        )

    with monkeypatch.context() as patched:
        patched.setattr(ssrf, "_resolve", resolve)
        patched.setattr(ssrf.SafeHttpClient, "_dial", dial)
        async with server:
            yield requests, replies


@asynccontextmanager
async def mock_smtp(*, port=0, tls_context=None):
    messages = []
    auth = []

    async def handle(reader, writer):
        try:
            writer.write(b"220 fixture SMTP\r\n")
            await writer.drain()
            while line := await reader.readline():
                verb = line.split(b" ", 1)[0].strip().upper()
                if verb == b"EHLO":
                    extensions = (
                        b"250-STARTTLS\r\n"
                        if tls_context and not writer.get_extra_info("ssl_object")
                        else b""
                    )
                    writer.write(b"250-fixture SMTP\r\n" + extensions + b"250 AUTH PLAIN\r\n")
                elif verb == b"STARTTLS":
                    writer.write(b"220 Ready for TLS\r\n")
                    await writer.drain()
                    await writer.start_tls(tls_context)
                elif verb == b"AUTH":
                    auth.append(line.strip())
                    writer.write(b"235 Authenticated\r\n")
                elif verb == b"DATA":
                    writer.write(b"354 End with a dot\r\n")
                    await writer.drain()
                    data = []
                    while (part := await reader.readline()) not in (b".\r\n", b""):
                        data.append(part)
                    messages.append(b"".join(data))
                    writer.write(b"250 Message accepted\r\n")
                elif verb == b"QUIT":
                    writer.write(b"221 Closing\r\n")
                    await writer.drain()
                    return
                else:
                    writer.write(b"250 OK\r\n")
                await writer.drain()
        except (ConnectionError, TimeoutError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass

    server = await asyncio.start_server(handle, "127.0.0.1", port)
    async with server:
        yield server.sockets[0].getsockname()[1], messages, auth
