"""在独立运行目录中解析、校验和切换原生 CLI。"""

import asyncio
import os
import re
import shutil
import signal
import tempfile
from contextlib import suppress
from pathlib import Path
from uuid import uuid4

from app.adapters import ADAPTER_REGISTRY
from app.output import RunnerError

VERSION = re.compile(r"\b(\d+\.\d+\.\d+(?:-[\w.-]+)?)\b", re.ASCII)
ENGINE_BY_BINARY = {adapter.binary: engine for engine, adapter in ADAPTER_REGISTRY.items()}


def parse_version(value):
    if not value or not VERSION.fullmatch(value):
        return ()
    core, _, suffix = value.partition("-")
    identifiers = tuple(
        (0, int(piece)) if piece.isdigit() else (1, piece) for piece in suffix.split(".")
    )
    return (*map(int, core.split(".")), not suffix, identifiers)


def engine_root(engine):
    from app import executor

    root = executor.HOMES / ".cli-runtime" / engine
    for directory in (root.parent, root, root / "releases"):
        if directory.is_symlink():
            raise RunnerError("CLI_UPGRADE_VERIFY_FAILED")
    return root


def active_release(root):
    current = root / "current"
    if not current.is_symlink():
        return None
    release = current.resolve(strict=True)
    if release.parent != root / "releases" or not release.is_dir():
        return None
    return release


def release_binary(release, binary):
    path = (release / "bin" / binary).resolve(strict=True)
    if not path.is_relative_to(release) or not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError
    return path


async def run_tool(argv, run, *, timeout, output=False, extra_env=None):
    home = run / "home"
    home.mkdir(mode=0o700, exist_ok=True)
    proc = await asyncio.create_subprocess_exec(
        *argv,
        cwd=run,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE if output else asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,
        umask=0o077,
        env={
            "PATH": os.environ["PATH"],
            "HOME": str(home),
            "TMPDIR": str(run),
            "CI": "true",
            "LANG": "C.UTF-8",
            **(extra_env or {}),
        },
    )
    try:
        async with asyncio.timeout(timeout):
            result = bytearray()
            if output:
                while chunk := await proc.stdout.read(4096):
                    result.extend(chunk)
                    if len(result) > 16384:
                        raise ValueError
            return await proc.wait(), result.decode(errors="replace")
    finally:
        with suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        if proc.stdout:
            await proc.stdout.read()
        await proc.wait()


async def binary_version(binary, run=None):
    if not binary:
        return None

    def version(result):
        code, output = result
        match = VERSION.search(output)
        return match[1] if not code and match else None

    try:
        if run:
            return version(await run_tool([binary, "--version"], run, timeout=15, output=True))
        with tempfile.TemporaryDirectory() as directory:
            return version(
                await run_tool([binary, "--version"], Path(directory), timeout=15, output=True)
            )
    except (OSError, ValueError, TimeoutError):
        return None


async def resolve_binary(engine):
    binary = ADAPTER_REGISTRY[engine].binary
    builtin = shutil.which(binary)
    try:
        root = engine_root(engine)
        release = active_release(root)
        if release:
            candidate = release_binary(release, binary)
            versions = await asyncio.gather(binary_version(candidate), binary_version(builtin))
            if parse_version(versions[0]) > parse_version(versions[1]):
                return candidate
    except (OSError, ValueError, RuntimeError, RunnerError):
        pass
    if not builtin:
        raise RunnerError("CLI_BINARY_MISSING")
    return Path(builtin).absolute()


def remove_entry(path):
    if path.is_symlink() or not path.is_dir():
        path.unlink(missing_ok=True)
    else:
        shutil.rmtree(path)


def clean_staging():
    for engine in ADAPTER_REGISTRY:
        try:
            root = engine_root(engine)
        except RunnerError:
            continue
        for path in root.glob(".staging-*"):
            remove_entry(path)


def activate(root, staging, version):
    releases = root / "releases"
    previous = None
    with suppress(OSError, RuntimeError):
        previous = active_release(root)
    destination = releases / version
    if os.path.lexists(destination):
        # 损坏的同版本或上次切换中断的遗留目录，旧进程仍可能持有引用。
        destination = releases / f"{version}-{uuid4().hex}"
    (staging / "install").rename(destination)
    link = staging / "next"
    try:
        link.symlink_to(destination.relative_to(root))
        os.replace(link, root / "current")
    except OSError:
        remove_entry(destination)
        raise
    for path in releases.iterdir():
        if path not in (previous, destination):
            with suppress(OSError):
                remove_entry(path)
