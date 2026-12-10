"""在发送 OAuth 回调前核对登录进程组和内核监听套接字。"""

import asyncio
import os
import re
import struct
from contextlib import suppress
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

from app.output import RunnerError

PROC = Path("/proc")


def socket_inodes(root_pid: int) -> set[str]:
    inodes = set()
    if not (PROC / str(root_pid)).exists():
        return set()
    for proc in PROC.iterdir():
        if not proc.name.isdecimal():
            continue
        with suppress(OSError):
            if os.getpgid(int(proc.name)) != root_pid:
                continue
            for fd in (proc / "fd").iterdir():
                with suppress(OSError):
                    if match := re.fullmatch(r"socket:\[(\d+)]", os.readlink(fd)):
                        inodes.add(match[1])
    return inodes


def decode_address(value):
    addr, port = value.split(":")
    raw = b"".join(struct.pack("=I", int(w, 16)) for w in re.findall(".{8}", addr))
    ip = ip_address(raw)
    return getattr(ip, "ipv4_mapped", None) or ip, int(port, 16)


def owned_sockets(root_pid, state):
    inodes = socket_inodes(root_pid)
    for table in ("tcp", "tcp6"):
        with suppress(FileNotFoundError):
            for row in (PROC / "net" / table).read_text().splitlines()[1:]:
                cols = row.split()
                if cols[3] == state and cols[9] in inodes:
                    yield decode_address(cols[1]), decode_address(cols[2])


def listeners(root_pid: int) -> set[tuple[str, int]]:
    result = set()
    for (address, port), _ in owned_sockets(root_pid, "0A"):
        loopback = "127.0.0.1" if address.version == 4 else "::1"
        if str(address) == loopback or address.is_unspecified:
            result.add((loopback, port))
    return result


def discover_session_loopback_ports(root_pid: int) -> set[int]:
    return {port for _, port in listeners(root_pid)}


async def verify_peer(root_pid, host, port, client_port):
    # 核对已接受连接的对端 fd，覆盖端口复用及监听进程在 connect 期间退出的情况。
    address = ip_address(host)
    pair = ((address, port), (address, client_port))
    for _ in range(10):
        if pair in owned_sockets(root_pid, "01"):
            return
        await asyncio.sleep(0.025)
    raise RunnerError("CALLBACK_PORT_NOT_OWNED")


async def replay(root_pid, url):
    denied = RunnerError("CALLBACK_PORT_NOT_OWNED")
    try:
        if not url.isascii() or re.search(r"[\x00-\x20\x7f\\#]", url):
            raise denied
        parts = urlsplit(url)
        hosts = {
            "localhost": ("127.0.0.1", "::1"),
            "127.0.0.1": ("127.0.0.1",),
            "::1": ("::1",),
        }
        if parts.scheme != "http" or parts.username is not None or parts.hostname not in hosts:
            raise denied
        port = parts.port
        if not re.fullmatch(r"(?:localhost|127\.0\.0\.1|\[::1\]):[0-9]+", parts.netloc, re.I):
            raise denied
        if port is None or not 1024 <= port <= 65535 or port == 8095:
            raise denied
        owned = listeners(root_pid)
        host = next((h for h in hosts[parts.hostname] if (h, port) in owned), None)
        if host is None:
            raise denied
        authority = f"[::1]:{port}" if host == "::1" else f"127.0.0.1:{port}"
        path = (parts.path or "/") + ("?" + parts.query if parts.query else "")
        async with asyncio.timeout(10):
            # 连接后、发送授权码前再次校验，固定 IP，无 DNS、环境代理或重定向。
            reader, writer = await asyncio.open_connection(host, port, limit=8192)
            try:
                await verify_peer(root_pid, host, port, writer.get_extra_info("sockname")[1])
                request = (
                    f"GET {path} HTTP/1.1\r\nHost: {authority}\r\nConnection: close\r\n\r\n"
                )
                writer.write(request.encode())
                await writer.drain()
                match = re.match(rb"HTTP/1\.[01] ([1-5]\d\d)\b", await reader.readline())
                if not match:
                    raise RunnerError("CLI_CALLBACK_FAILED")
                return int(match[1])
            finally:
                writer.close()
                with suppress(OSError):
                    await writer.wait_closed()
    except ValueError:
        raise denied from None
    except (OSError, TimeoutError):
        raise RunnerError("CLI_CALLBACK_FAILED") from None
