import hashlib
import io
import json
import os
import tarfile
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from uuid import uuid4

import httpx
import pytest

from app import executor, upgrade_api
from app import runtime_upgrade as runtime
from app import upgrade_sources as sources
from app.adapters import ADAPTER_REGISTRY
from app.main import app


def archive(name, content=b"", kind=tarfile.REGTYPE):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as handle:
        entry = tarfile.TarInfo(name)
        entry.type = kind
        entry.size = len(content)
        handle.addfile(entry, io.BytesIO(content))
    return stream.getvalue()


@pytest.fixture
def registry(monkeypatch):
    routes = {}
    counts = Counter()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            counts[self.path] += 1
            reply = routes.get(self.path)
            if reply is None:
                self.send_error(404)
                return
            body = reply if isinstance(reply, bytes) else json.dumps(reply).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        monkeypatch.setattr(sources, "AGY_DOWNLOAD_PREFIX", base + "/assets/")
        monkeypatch.setattr(sources, "AGY_MANIFEST_BASE", base)
        monkeypatch.setattr(sources, "NPM_REGISTRY_URL", base)
        monkeypatch.setattr(sources, "arch", lambda: "amd64")
        try:
            yield routes, counts, base
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture
async def client(tmp_path, monkeypatch):
    homes = tmp_path / "homes"
    homes.mkdir()
    monkeypatch.setattr(executor, "HOMES", homes)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("CORANTO_CLI_RUNNER_TOKEN", "fixture")
    monkeypatch.setattr(upgrade_api, "upgrades", upgrade_api.Upgrades())
    for adapter in ADAPTER_REGISTRY.values():
        binary = tmp_path / adapter.binary
        binary.write_bytes(Path(__file__).with_name("stub_cli.py").read_bytes())
        binary.chmod(0o755)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://runner",
        headers={"X-CLI-Runner-Token": "fixture"},
    ) as http:
        yield http
    await upgrade_api.upgrades.close()


def release(registry, version="2.0.0", content=None):
    routes, _, base = registry
    if content is None:
        content = (
            Path(__file__)
            .with_name("stub_cli.py")
            .read_bytes()
            .replace(b"fixture 1.2.3", ("fixture " + version).encode())
            .replace(b'print("fixture-model")', b'print("model-after-upgrade")')
        )
    tar = archive("antigravity", content)
    path = f"/assets/{version}-123/linux-x64/cli_linux_x64.tar.gz"
    routes[path] = tar
    manifest = {
        "version": version,
        "url": base + path,
        "sha512": hashlib.sha512(tar).hexdigest(),
    }
    routes["/linux_amd64.json"] = manifest
    return manifest, path


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        ("download", "CLI_UPGRADE_DOWNLOAD_FAILED"),
        ("checksum", "CLI_UPGRADE_CHECKSUM_MISMATCH"),
        ("version", "CLI_UPGRADE_VERIFY_FAILED"),
    ],
)
async def test_atomic_upgrade_retry(client, registry, failure, code):
    routes, counts, _ = registry
    manifest, path = release(registry)
    provider = uuid4()
    home = executor.HOMES / str(provider)
    home.mkdir(mode=0o700)
    credential = home / "account"
    credential.write_bytes(os.urandom(10))
    before = credential.read_bytes(), credential.stat().st_mtime_ns
    status = f"/v1/providers/{provider}/status?engine=agy"
    assert (await client.get(status)).json()["authenticated"]
    if failure == "download":
        del routes[path]
    elif failure == "checksum":
        manifest["sha512"] = "0" * 128
    else:
        release(registry, content=b"#!/usr/bin/env python3\nprint('1.0.0')")
    start = "/v1/engines/agy/upgrade"
    job = await client.post(start)
    assert job.status_code == 202
    duplicate = await client.post(start)
    assert duplicate.json()["started_at"] == job.json()["started_at"]
    await upgrade_api.upgrades.tasks["agy"]
    assert upgrade_api.upgrades.states["agy"]["error_code"] == code
    root = runtime.engine_root("agy")
    assert not (root / "current").exists() and not list(root.glob(".staging-*"))
    assert (await client.get(status)).json()["version"] == "1.2.3"
    release(registry)
    assert (await client.post(start)).status_code == 202
    await upgrade_api.upgrades.tasks["agy"]
    assert upgrade_api.upgrades.states["agy"]["status"] == "succeeded"
    caps = (await client.get("/v1/capabilities")).json()["engines"]
    assert next(row["version"] for row in caps if row["engine"] == "agy") == "2.0.0"
    data = (await client.get(status)).json()
    assert data["version"] == "2.0.0" and data["authenticated"]
    assert (await client.get(status.replace("/status", "/models"))).json() == {
        "models": ["model-after-upgrade"]
    }
    assert (credential.read_bytes(), credential.stat().st_mtime_ns) == before
    await client.post(start)
    await upgrade_api.upgrades.tasks["agy"]
    assert upgrade_api.upgrades.states["agy"]["status"] == "up_to_date"
    assert counts[path] == 2
    requests = counts.copy()
    assert len((await client.get("/v1/engines/upgrades")).json()["engines"]) == 4
    assert requests == counts
    # 新镜像版本优先，同版本也回到内置程序。
    builtin = Path(os.environ["PATH"].split(os.pathsep)[0]) / "agy"
    for ver in ("2.0.0", "3.0.0"):
        builtin.write_bytes(version_script(ver))
        assert await runtime.resolve_binary("agy") == builtin


def version_script(version):
    return f"#!/usr/bin/env python3\nprint('{version}')".encode()


async def test_registry_isolation_cache(client, registry):
    routes, counts, _ = registry
    release(registry)
    for package in sources.PACKAGES.values():
        routes[f"/{package}/latest"] = {"version": "1.2.3"}
    routes["/@openai/codex/latest"] = {"version": "2.0.0-beta.1"}
    for refresh in (False, False, True):
        rows = (await client.get("/v1/engines/updates", params={"refresh": refresh})).json()[
            "engines"
        ]
        assert len(rows) == 4 and rows[0]["check_error"] == "CLI_UPGRADE_CHECK_FAILED"
        assert rows[1]["update_available"] and not rows[2]["update_available"]
    assert counts["/linux_amd64.json"] == 2
    assert (await client.post("/v1/engines/unknown/upgrade")).status_code == 422
    assert (
        await client.post("/v1/engines/agy/upgrade", json={"url": "invalid"})
    ).status_code == 422
    manifest, _ = release(registry)
    manifest["url"] = "https://example.invalid/file"
    rows = (await client.get("/v1/engines/updates?refresh=true")).json()["engines"]
    assert rows[1]["check_error"] == "CLI_UPGRADE_CHECK_FAILED"


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("../unexpected", tarfile.REGTYPE),
        ("/outside", tarfile.REGTYPE),
        ("antigravity", tarfile.SYMTYPE),
    ],
)
def test_archive_accepts_only_expected_regular_file(tmp_path, name, kind):
    from app.extract_cli import extract_file

    path = tmp_path / "download"
    path.write_bytes(archive(name, kind=kind))
    with pytest.raises(ValueError):
        extract_file(path, "antigravity", tmp_path / "binary")
    assert not (tmp_path / "binary").exists()


async def test_cleanup_and_corrupt_override(client, tmp_path):
    root = runtime.engine_root("agy")
    release_dir = root / "releases/2.0.0"
    (release_dir / "bin").mkdir(parents=True)
    (release_dir / "bin/agy").symlink_to(tmp_path / "agy")
    (root / "current").symlink_to("releases/2.0.0")
    (root / ".staging-abandoned").mkdir()
    runtime.clean_staging()
    assert not list(root.glob(".staging-*"))
    assert await runtime.resolve_binary("agy") == tmp_path / "agy"
    (root / "current").unlink()
    (root / "current").symlink_to(tmp_path)
    assert await runtime.resolve_binary("agy") == tmp_path / "agy"
    assert (
        runtime.parse_version("1.2.3")
        > runtime.parse_version("1.2.3-rc.10")
        > runtime.parse_version("1.2.3-rc.2")
    )


async def test_retention_restart_and_atomic_switch_failure(client, registry, monkeypatch):
    root = runtime.engine_root("agy")
    manager = upgrade_api.upgrades
    for version in ("2.0.0", "2.1.0", "2.2.0"):
        release(registry, version)
        manager = upgrade_api.Upgrades()
        job = manager.start("agy")
        await manager.tasks["agy"]
        assert job["status"] == "succeeded"
    assert {p.name for p in (root / "releases").iterdir()} == {"2.1.0", "2.2.0"}
    release(registry, "3.0.0")
    replace = os.replace

    def unavailable(src, dest):
        if dest == root / "current":
            raise OSError
        return replace(src, dest)

    monkeypatch.setattr(os, "replace", unavailable)
    job = manager.start("agy")
    await manager.tasks["agy"]
    assert job["status"] == "failed" and job["error_code"] == "CLI_UPGRADE_FAILED"
    assert (root / "current").readlink() == Path("releases/2.2.0")
    assert not (root / "releases/3.0.0").exists()
    assert not list(root.glob(".staging-*"))
