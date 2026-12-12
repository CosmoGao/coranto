"""只从各引擎的官方稳定渠道获取版本与安装包。"""

import asyncio
import base64
import hashlib
import hmac
import json
import platform
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

import httpx

from app.output import RunnerError
from app.runtime_upgrade import run_tool

NPM_REGISTRY_URL = "https://registry.npmjs.org"
AGY_MANIFEST_BASE = (
    "https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests"
)
AGY_DOWNLOAD_PREFIX = "https://storage.googleapis.com/antigravity-public/antigravity-cli/"
PACKAGES = {
    "codex": "@openai/codex",
    "codebuddy": "@tencent-ai/codebuddy-code",
    "grok_build": "@xai-official/grok",
}
NODE = "/opt/cli/bin/node"
NPM = "/opt/cli/npm/bin/npm-cli.js"
MIB = 1024 * 1024
STABLE = r"[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}"


@dataclass(frozen=True)
class Target:
    version: str
    url: str = ""
    digest: bytes = b""


def arch():
    machine = platform.machine()
    if machine in {"amd64", "x86_64"}:
        return "amd64"
    if machine in {"arm64", "aarch64"}:
        return "arm64"
    raise RunnerError("CLI_UPGRADE_UNSUPPORTED_ARCH")


async def chunks(client, url, maximum):
    async with client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response:
        response.raise_for_status()
        if response.headers.get("content-encoding", "identity") != "identity":
            raise ValueError
        size = 0
        async for chunk in response.aiter_raw(65536):
            size += len(chunk)
            if size > maximum:
                raise ValueError
            yield chunk


async def metadata(client, url):
    return json.loads(b"".join([part async for part in chunks(client, url, 256 * 1024)]))


async def latest(engine):
    try:
        async with (
            asyncio.timeout(12),
            httpx.AsyncClient(trust_env=False, follow_redirects=False) as client,
        ):
            if engine != "agy":
                data = await metadata(client, f"{NPM_REGISTRY_URL}/{PACKAGES[engine]}/latest")
                if not re.fullmatch(STABLE, data["version"]):
                    raise ValueError
                return Target(data["version"])
            architecture = arch()
            data = await metadata(client, f"{AGY_MANIFEST_BASE}/linux_{architecture}.json")
            build = re.fullmatch(rf"({STABLE})(?:-[0-9]+)?", data["version"])
            asset = (
                "linux-x64/cli_linux_x64.tar.gz"
                if architecture == "amd64"
                else "linux-arm/cli_linux_arm64.tar.gz"
            )
            if not (
                build
                and re.fullmatch(
                    re.escape(AGY_DOWNLOAD_PREFIX)
                    + re.escape(build[0])
                    + r"(?:-[0-9]+)?/"
                    + re.escape(asset),
                    data["url"],
                )
                and re.fullmatch(r"[a-fA-F0-9]{128}", data["sha512"])
            ):
                raise ValueError
            return Target(build[1], data["url"], bytes.fromhex(data["sha512"]))
    except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError, RecursionError):
        raise RunnerError("CLI_UPGRADE_CHECK_FAILED") from None


async def grok_asset(client, version):
    suffix = "x64" if arch() == "amd64" else "arm64"
    package = f"@xai-official/grok-linux-{suffix}"
    data = await metadata(client, f"{NPM_REGISTRY_URL}/{package}/{version}")
    dist = data["dist"]
    url = f"{NPM_REGISTRY_URL}/{package}/-/grok-linux-{suffix}-{version}.tgz"
    match = re.fullmatch(r"sha512-([A-Za-z0-9+/]{86}==)", dist["integrity"])
    if not match or data["version"] != version or dist["tarball"] != url:
        raise ValueError
    return Target(version, url, base64.b64decode(match[1], validate=True))


async def install(engine, target, staging):
    prefix = staging / "install"
    dest = prefix / "bin"
    dest.mkdir(parents=True)
    try:
        async with asyncio.timeout(300):
            if engine in {"codebuddy", "codex"}:
                cache = staging / "npm-cache"
                args = [
                    NODE,
                    "--require",
                    str(Path(__file__).with_name("npm-registry.cjs")),
                    NPM,
                    "install",
                    "--global",
                    "--json",
                    "--prefix",
                    prefix,
                    "--cache",
                    cache,
                    "--registry",
                    NPM_REGISTRY_URL,
                    "--ignore-scripts",
                    "--no-audit",
                    "--no-fund",
                    "--omit=dev",
                    "--git=/bin/false",
                    "--fetch-retries=0",
                    f"{PACKAGES[engine]}@{target.version}",
                ]
                code, output = await run_tool(
                    args,
                    staging,
                    output=True,
                    timeout=300,
                    extra_env={
                        "npm_config_registry": NPM_REGISTRY_URL,
                        "npm_config_update_notifier": "false",
                    },
                )
                if code:
                    if json.loads(output).get("error", {}).get("code") == "EINTEGRITY":
                        raise RunnerError("CLI_UPGRADE_CHECKSUM_MISMATCH")
                    raise ValueError
                shutil.rmtree(cache)
                return
            archive = staging / "archive.tgz"
            async with httpx.AsyncClient(
                trust_env=False, follow_redirects=False, timeout=30
            ) as client:
                asset = (
                    await grok_asset(client, target.version)
                    if engine == "grok_build"
                    else target
                )
                digest = hashlib.sha512()
                with archive.open("xb") as out:
                    async for chunk in chunks(client, asset.url, 512 * MIB):
                        digest.update(chunk)
                        out.write(chunk)
                if not hmac.compare_digest(digest.digest(), asset.digest):
                    raise RunnerError("CLI_UPGRADE_CHECKSUM_MISMATCH")
            member = "antigravity" if engine == "agy" else "package/bin/grok.br"
            binary = dest / ("agy" if engine == "agy" else "grok")
            compressed = staging / "grok.br"
            # 用可取消的受限子进程解压，避免阻塞状态轮询或关闭时与清理竞争。
            rc, _ = await run_tool(
                [
                    sys.executable,
                    Path(__file__).with_name("extract_cli.py"),
                    archive,
                    member,
                    binary if engine == "agy" else compressed,
                ],
                staging,
                timeout=90,
            )
            if rc:
                raise ValueError
            if engine == "grok_build":
                script = (
                    "const fs=require('fs'),z=require('zlib');fs.writeFileSync(process.argv[2],"
                    "z.brotliDecompressSync(fs.readFileSync(process.argv[1]),"
                    "{maxOutputLength:536870912}));"
                )
                rc, _ = await run_tool(
                    [NODE, "-e", script, compressed, binary], staging, timeout=90
                )
                if rc:
                    raise ValueError
            binary.chmod(0o755)
    except (
        httpx.HTTPError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        TimeoutError,
        RecursionError,
    ):
        raise RunnerError("CLI_UPGRADE_DOWNLOAD_FAILED") from None
