import re
from collections.abc import Iterable
from hashlib import sha256
from html import escape
from urllib.parse import parse_qsl, quote, quote_plus, urlencode, urlsplit, urlunsplit

import httpx

from app.core.errors import AppError
from app.core.ssrf import validate_http_url

SENSITIVE_QUERY = re.compile(r"token|key|secret|auth|sig|pass|cookie|session|credential", re.I)
TRACKING = {"fbclid", "gclid", "spm", "ref", "from", "igshid", "mc_cid", "mc_eid", "msclkid"}


def sensitive_params(url: str | httpx.URL) -> list[str]:
    try:
        query = urlsplit(str(url)).query
    except ValueError:
        return []
    return [
        value
        for key, value in parse_qsl(query, keep_blank_values=True)
        if SENSITIVE_QUERY.search(key)
    ]


def public_target(url: httpx.URL) -> bool:
    return not sensitive_params(url)


def content_url(url: str, base: str | None = None) -> str:
    try:
        if len(url) <= 2048 and base is not None and not httpx.URL(url).is_absolute_url:
            # 在合并 URL 前拒绝浏览器和 HTTP 客户端可能不同解释的分隔符。
            if "\\" in url or not url.strip():
                raise AppError(400, "SSRF_BLOCKED", "此网络目标不在允许访问的范围内。")
            url = str(httpx.URL(base).join(url))
        if len(url) <= 2048:
            parsed = str(validate_http_url(url.strip()))
            if len(parsed) <= 2048:
                return parsed
    except (ValueError, httpx.InvalidURL):
        pass
    raise AppError(400, "SSRF_BLOCKED", "此网络目标不在允许访问的范围内。")


def normalized_url(url: str, *, omit_sensitive: bool = False) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").rstrip(".")
    authority = f"[{host}]" if ":" in host else host
    default_port = 443 if parts.scheme == "https" else 80
    if parts.port is not None and parts.port != default_port:
        authority += f":{parts.port}"
    params = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith("utm_")
        and key.lower() not in TRACKING
        and not (omit_sensitive and SENSITIVE_QUERY.search(key))
    ]
    return urlunsplit(
        (
            parts.scheme.lower(),
            authority,
            parts.path.rstrip("/") or "/",
            urlencode(sorted(params, key=lambda pair: pair[0])),
            "",
        )
    )


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


class SecretRedactor:
    def __init__(self, secrets: Iterable[str] = ()):
        variants = {
            variant
            for value in secrets
            if value
            for variant in (
                value,
                escape(value),
                quote(value, safe=""),
                quote_plus(value, safe=""),
                re.sub(r"([^\w\s])", r"\\\1", value),
            )
        }
        self.pattern = (
            re.compile(
                "|".join(re.escape(value) for value in sorted(variants, key=len, reverse=True))
            )
            if variants
            else None
        )

    def __call__(self, value: str) -> str:
        value = value.replace("\0", "")
        return self.pattern.sub("[已隐藏]", value) if self.pattern else value


def credential_values(data: dict) -> list[str]:
    headers = data.get("headers", {})
    values = [
        *headers.values(),
        *data.get("cookies", {}).values(),
        *sensitive_params(data.get("feed_url", "")),
        *sensitive_params(data.get("site_url", "")),
    ]
    for name, value in headers.items():
        if name.lower() == "authorization" and " " in value:
            values.append(value.split(" ", 1)[1])
        if name.lower() == "cookie":
            for part in value.split(";"):
                if "=" in part:
                    values.append(part.split("=", 1)[1].strip())
    return values
