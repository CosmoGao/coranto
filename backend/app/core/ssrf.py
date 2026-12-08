import asyncio
import re
import socket
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network

import httpx

from app.core.config import Settings
from app.core.errors import AppError

Address = IPv4Address | IPv6Address
Headers = Mapping[str, str] | Sequence[tuple[str, str]] | httpx.Headers
TargetPolicy = Callable[[httpx.URL], bool]
HOSTNAME = re.compile(
    r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*"
)
REDIRECTS = {301, 302, 303, 307, 308}
TRANSPORT_HEADERS = (
    "host",
    "content-length",
    "transfer-encoding",
    "connection",
    "proxy-connection",
    "proxy-authorization",
    "keep-alive",
    "upgrade",
    "te",
    "trailer",
    "expect",
)
METADATA_HOSTS = frozenset(
    {
        "metadata",
        "metadata.google.internal",
        "metadata.azure.internal",
        "instance-data",
        "instance-data.ec2.internal",
    }
)
NEVER_ALLOWED = tuple(
    ip_network(block)
    for block in (
        "0.0.0.0/8",
        "100.64.0.0/10",
        "168.63.129.16/32",
        "169.254.0.0/16",
        "192.0.0.0/24",
        "224.0.0.0/4",
        "240.0.0.0/4",
        "::/128",
        "64:ff9b::/96",
        "64:ff9b:1::/48",
        "2001::/32",
        "2002::/16",
        "fd00:ec2::254/128",
        "fe80::/10",
        "ff00::/8",
    )
)
LOCAL_PROVIDER_NETWORKS = tuple(
    ip_network(block)
    for block in (
        "10.0.0.0/8",
        "127.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "::1/128",
        "fc00::/7",
    )
)


def _blocked() -> AppError:
    return AppError(400, "SSRF_BLOCKED", "此网络目标不在允许访问的范围内。")


def _upstream_error() -> AppError:
    return AppError(502, "PROVIDER_UNAVAILABLE", "无法读取上游服务的响应。")


def _host_key(host: str) -> str:
    return host.lower().removesuffix(".")


def validate_http_url(raw: str, provider_hosts: frozenset[str] = frozenset()) -> httpx.URL:
    try:
        url = httpx.URL(raw)
    except (httpx.InvalidURL, ValueError):
        raise _blocked() from None
    host = _host_key(url.raw_host.decode())
    authority = raw.partition("://")[2].split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    if (
        url.scheme not in ("http", "https")
        or not host
        or "@" in authority
        or "\\" in raw
        or "%" in host
        or host in METADATA_HOSTS
        or (url.port is not None and url.port not in (80, 443) and host not in provider_hosts)
    ):
        raise _blocked()
    try:
        ip_address(host)
    except ValueError:
        if not HOSTNAME.fullmatch(host) or len(host) > 253:
            raise _blocked() from None
    return url.copy_with(fragment=None)


async def _resolve(host: str, port: int) -> tuple[Address, ...]:
    try:
        return (ip_address(host),)
    except ValueError:
        pass
    try:
        records = await asyncio.get_running_loop().getaddrinfo(
            host, port, family=socket.AF_UNSPEC, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP
        )
    except OSError:
        raise _upstream_error() from None
    return tuple(dict.fromkeys(ip_address(address[0]) for _, _, _, _, address in records))


def _normalized_address(address: Address) -> Address:
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def _allowed(address: Address, allow_local: bool) -> bool:
    if address.is_multicast or address.is_reserved or any(address in net for net in NEVER_ALLOWED):
        # IPv6 环回由 ipaddress 标为保留地址，仍可作为 Provider 的显式本地配置。
        return allow_local and address == IPv6Address("::1")
    if address.is_global and not getattr(address, "is_site_local", False):
        return True
    return allow_local and any(address in net for net in LOCAL_PROVIDER_NETWORKS)


def local_host_allowlist(value: str) -> frozenset[str]:
    return frozenset(_host_key(host.strip()) for host in value.split(",") if host.strip())


async def resolve_public_addresses(
    host: str, port: int, *, local_hosts: frozenset[str] = frozenset()
) -> tuple[Address, ...]:
    key = _host_key(host)
    if key in METADATA_HOSTS:
        raise _blocked()
    addresses = tuple(_normalized_address(ip) for ip in await _resolve(host, port))
    if not addresses or any(not _allowed(address, key in local_hosts) for address in addresses):
        raise _blocked()
    return addresses


class SafeHttpClient:
    """仅为已验证的 IP 建立连接，保留目标站的 Host 和 TLS 主机名。"""

    max_redirects = 5
    max_bytes = 5 * 1024 * 1024
    total_timeout = 30
    timeout = httpx.Timeout(20, connect=10)

    def __init__(self, *, max_redirects: int | None = None, require_tls: bool = False) -> None:
        if max_redirects is not None:
            self.max_redirects = max_redirects
        self._local_hosts: frozenset[str] = frozenset()
        self._require_tls = require_tls

    @classmethod
    def for_provider(cls, settings: Settings) -> "SafeHttpClient":
        """仅在已鉴权的管理员 Provider 配置或 Worker 调用中使用。"""
        return cls._with_local_hosts(settings.coranto_provider_host_allowlist)

    @classmethod
    def for_bridge(cls, settings: Settings) -> "SafeHttpClient":
        """仅用于管理员托管的公众号桥接 Feed 和连通测试。"""
        return cls._with_local_hosts(settings.coranto_bridge_host_allowlist)

    @classmethod
    def for_oauth(cls, settings: Settings) -> "SafeHttpClient":
        client = cls(max_redirects=0, require_tls=True)
        client._local_hosts = local_host_allowlist(settings.coranto_oauth_host_allowlist)
        return client

    @classmethod
    def _with_local_hosts(cls, allowlist: str) -> "SafeHttpClient":
        client = cls()
        client._local_hosts = local_host_allowlist(allowlist)
        return client

    def validate_url(self, url: str) -> httpx.URL:
        target = validate_http_url(url, self._local_hosts)
        if self._require_tls and target.scheme == "http":
            if _host_key(target.raw_host.decode()) not in self._local_hosts:
                raise _blocked()
        return target

    async def validate_target(self, url: httpx.URL) -> tuple[Address, ...]:
        port = url.port if url.port is not None else (443 if url.scheme == "https" else 80)
        addresses = await resolve_public_addresses(
            url.raw_host.decode(), port, local_hosts=self._local_hosts
        )
        if self._require_tls and url.scheme == "http":
            if any(
                not any(ip in network for network in LOCAL_PROVIDER_NETWORKS) for ip in addresses
            ):
                raise _blocked()
        return addresses

    async def get(
        self,
        url: str,
        *,
        headers: Headers | None = None,
        target_allowed: TargetPolicy | None = None,
    ) -> httpx.Response:
        return await self.request("GET", url, headers=headers, target_allowed=target_allowed)

    async def request(
        self,
        method: str,
        url: str,
        *,
        headers: Headers | None = None,
        content: bytes | None = None,
        json=None,
        target_allowed: TargetPolicy | None = None,
    ) -> httpx.Response:
        try:
            async with asyncio.timeout(self.total_timeout):
                return await self._follow(
                    method.upper(), url, httpx.Headers(headers), content, json, target_allowed
                )
        except (TimeoutError, httpx.TimeoutException):
            raise AppError(502, "PROVIDER_UNAVAILABLE", "请求上游服务超时，请稍后重试。") from None
        except (httpx.RequestError, httpx.InvalidURL):
            # 上游 URL、响应正文和传输异常均可能包含私有凭据。
            raise _upstream_error() from None

    @asynccontextmanager
    async def stream(
        self,
        method: str,
        url: str,
        *,
        headers: Headers | None = None,
        json=None,
        total_seconds: int,
    ) -> AsyncIterator[httpx.Response]:
        # 流式模型调用禁止重定向，连接仍使用与采集相同的目标校验和 IP 钉扎。
        try:
            async with asyncio.timeout(total_seconds), AsyncExitStack() as stack:
                target = self.validate_url(url)
                addresses = await self.validate_target(target)
                request = httpx.Request(method, target, headers=headers, json=json)
                stream_timeout = httpx.Timeout(min(90, total_seconds), connect=10)
                for index, address in enumerate(addresses):
                    try:
                        response = await stack.enter_async_context(
                            self._pinned_response(request, address, stream_timeout=stream_timeout)
                        )
                    except (httpx.ConnectError, httpx.ConnectTimeout):
                        if index == len(addresses) - 1:
                            raise
                    else:
                        break
                if response.headers.get("content-encoding", "identity").lower() != "identity":
                    raise _upstream_error()
                yield response
        except (TimeoutError, httpx.RequestError, httpx.InvalidURL):
            raise _upstream_error() from None

    async def _follow(
        self, method, raw_url, headers, content, json, target_allowed
    ) -> httpx.Response:
        for hop in range(self.max_redirects + 1):
            url = self.validate_url(str(raw_url))
            if target_allowed is not None and not target_allowed(url):
                raise _blocked()
            addresses = await self.validate_target(url)
            request = httpx.Request(method, url, headers=headers, content=content, json=json)
            response = await self._dial(request, addresses)
            if response.status_code not in REDIRECTS or "location" not in response.headers:
                return response
            if hop == self.max_redirects:
                raise AppError(502, "TOO_MANY_REDIRECTS", "上游服务的跳转次数过多。")

            location = response.headers["location"]
            # 相对 URL 继承当前站点。绝对 URL 在解析、合并前也要校验。
            if location.startswith("//"):
                location = f"{url.scheme}:{location}"
            if httpx.URL(location).is_absolute_url:
                target = self.validate_url(location)
            else:
                if "\\" in location:
                    raise _blocked()
                target = self.validate_url(str(url.join(location)))

            if (
                response.status_code == 303
                and method != "HEAD"
                or (response.status_code in (301, 302) and method == "POST")
            ):
                method, content, json = "GET", None, None
                for key in ("content-length", "content-type", "transfer-encoding"):
                    headers.pop(key, None)
            if (target.scheme, target.netloc) != (url.scheme, url.netloc):
                if method not in ("GET", "HEAD") or content is not None or json is not None:
                    raise _blocked()
                # 自定义头也可能携带凭据，仅在同源跳转中转发。
                headers = httpx.Headers()
            raw_url = str(target)

        raise RuntimeError("跳转处理超出上限")

    async def _dial(self, request: httpx.Request, addresses: tuple[Address, ...]) -> httpx.Response:
        for index, ip in enumerate(addresses):
            try:
                return await self._read(request, ip)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if index == len(addresses) - 1:
                    raise
        raise RuntimeError("没有已验证的目标地址")

    @asynccontextmanager
    async def _pinned_response(
        self,
        request: httpx.Request,
        address: Address,
        *,
        stream_timeout: httpx.Timeout | None = None,
    ):
        headers = request.headers.copy()
        headers["Host"] = request.url.netloc.decode()
        headers["Accept-Encoding"] = "identity"
        # 每跳独立连接，防止跨主机复用已建立的 TLS 会话。
        async with httpx.AsyncClient(
            trust_env=False, timeout=stream_timeout or self.timeout
        ) as client:
            pinned = client.build_request(
                request.method,
                request.url.copy_with(host=str(address)),
                headers=headers,
                content=request.content,
                extensions={"sni_hostname": request.url.raw_host.decode()},
            )
            response = await client.send(pinned, stream=True, follow_redirects=False)
            try:
                yield response
            finally:
                await response.aclose()

    async def _read(self, request: httpx.Request, address: Address) -> httpx.Response:
        async with self._pinned_response(request, address) as response:
            body = bytearray()
            skip_body = (
                request.method == "HEAD"
                or response.status_code in {204, 304}
                or (response.status_code in REDIRECTS and "location" in response.headers)
            )
            if not skip_body:
                if response.headers.get("content-encoding", "identity").lower() != "identity":
                    raise _upstream_error()
                declared = response.headers.get("content-length", "")
                if declared.isdecimal() and int(declared) > self.max_bytes:
                    raise AppError(502, "RESPONSE_TOO_LARGE", "上游响应超出体积上限。")
                async for chunk in response.aiter_raw():
                    if len(body) + len(chunk) > self.max_bytes:
                        raise AppError(502, "RESPONSE_TOO_LARGE", "上游响应超出体积上限。")
                    body.extend(chunk)
            headers = response.headers
            if not body:
                headers = headers.copy()
                headers.pop("content-encoding", None)
            return httpx.Response(
                response.status_code, headers=headers, content=bytes(body), request=request
            )
