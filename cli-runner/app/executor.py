import asyncio
import json
import os
import re
import shutil
import signal
import tempfile
import time
from collections import defaultdict
from contextlib import aclosing, asynccontextmanager, contextmanager, suppress
from pathlib import Path

from uuid6 import uuid7

from app.adapters import ADAPTER_REGISTRY, Command
from app.codex_catalog import retry_catalog
from app.credentials import auth_revision, credential_dir, mark_rejected, rejected_auth
from app.output import AUTH_ERROR, Output, RunnerError, SecretRedactor, clean
from app.runtime_upgrade import ENGINE_BY_BINARY, resolve_binary

MAX_BYTES = 8 * 1024 * 1024
DEFAULT_MAX_CONCURRENCY = 2
STATUS_PROBE_MAX_CONCURRENCY = 4
STATUS_PROBE_WAIT_TIMEOUT = 4.0
HOMES = Path("/data/cli-homes")
STATUSES = {
    "CALLBACK_PORT_NOT_OWNED": 400,
    "CLI_CALLBACK_FAILED": 502,
    "CLI_CLEANUP_FAILED": 502,
    "CLI_UPGRADE_CHECK_FAILED": 502,
    "CLI_UPGRADE_DOWNLOAD_FAILED": 502,
    "CLI_UPGRADE_CHECKSUM_MISMATCH": 502,
    "CLI_UPGRADE_VERIFY_FAILED": 502,
    "CLI_UPGRADE_FAILED": 502,
    "CLI_UPGRADE_UNSUPPORTED_ARCH": 502,
    "CLI_INPUT_REJECTED": 400,
    "CLI_ALREADY_AUTHENTICATED": 409,
    "CLI_SESSION_NOT_FOUND": 404,
    "CLI_RUNNER_UNAVAILABLE": 503,
    "CLI_AUTH_REQUIRED": 401,
    "CLI_BINARY_MISSING": 503,
    "CLI_RUNNER_BUSY": 503,
    "CLI_RUNNER_TIMEOUT": 504,
    "CLI_EXECUTION_FAILED": 502,
}


def max_concurrency() -> int:
    raw = os.getenv("CORANTO_CLI_RUNNER_MAX_CONCURRENCY")
    if raw is None:
        return DEFAULT_MAX_CONCURRENCY
    try:
        value = int(raw.strip())
    except ValueError:
        return DEFAULT_MAX_CONCURRENCY
    return value if value >= 1 else DEFAULT_MAX_CONCURRENCY


async def _unlock_and_notify(condition: asyncio.Condition, release) -> None:
    cancelled = False
    while True:
        try:
            async with condition:
                release()
                condition.notify_all()
            break
        except asyncio.CancelledError:
            cancelled = True
    if cancelled:
        raise asyncio.CancelledError


class _StatusProbe:
    def __init__(self):
        self.task: asyncio.Task | None = None
        self.waiters = 0


class Capacity:
    def __init__(
        self,
        probe_concurrency: int | None = None,
        probe_wait_timeout: float | None = None,
    ):
        self.active = defaultdict(list)
        self.total = 0
        self.exclusive = defaultdict(int)
        self.exclusive_waiters = defaultdict(int)
        self.probes = defaultdict(int)
        self.condition = asyncio.Condition()
        self.probe_condition = asyncio.Condition()
        self.probe_running = 0
        self.status_probes: dict[tuple[bool, object, str], _StatusProbe] = {}
        self._probe_tasks: set[asyncio.Task] = set()
        self._probe_concurrency = probe_concurrency
        self._probe_wait_timeout = probe_wait_timeout

    @asynccontextmanager
    async def slot(self, provider, limit, *, staged=False, staging_id=None, exclusive=False):
        keys = [(staged, provider)]
        if staging_id is not None:
            keys.append((True, staging_id))
        keys = list(dict.fromkeys(keys))
        effective_limit = 1 if exclusive else limit
        maximum = max_concurrency()

        def ready():
            if self.total >= maximum:
                return False
            if exclusive:
                return all(
                    self.exclusive.get(key, 0) == 0
                    and not self.active.get(key)
                    and self.probes.get(key, 0) == 0
                    for key in keys
                )
            return all(
                self.exclusive.get(key, 0) == 0
                and len(self.active.get(key, ()))
                < min([effective_limit, *self.active.get(key, ())])
                for key in keys
            )

        async with self.condition:
            if exclusive:
                for key in keys:
                    self.exclusive_waiters[key] += 1
            try:
                try:
                    async with asyncio.timeout(2):
                        await self.condition.wait_for(ready)
                except TimeoutError:
                    raise RunnerError("CLI_RUNNER_BUSY") from None
                for key in keys:
                    self.active[key].append(effective_limit)
                    if exclusive:
                        self.exclusive[key] += 1
                self.total += 1
            finally:
                if exclusive:
                    for key in keys:
                        self.exclusive_waiters[key] -= 1
                        if self.exclusive_waiters[key] <= 0:
                            del self.exclusive_waiters[key]
                    self.condition.notify_all()
        try:
            yield
        finally:

            def release():
                self.total -= 1
                for key in keys:
                    self.active[key].remove(effective_limit)
                    if not self.active[key]:
                        del self.active[key]
                    if exclusive:
                        self.exclusive[key] -= 1
                        if self.exclusive[key] <= 0:
                            del self.exclusive[key]

            await _unlock_and_notify(self.condition, release)

    @asynccontextmanager
    async def probe(self, provider, *, staged=False):
        key = (staged, provider)
        async with self.condition:
            try:
                async with asyncio.timeout(2):
                    await self.condition.wait_for(
                        lambda: (
                            self.exclusive.get(key, 0) == 0
                            and self.exclusive_waiters.get(key, 0) == 0
                        )
                    )
            except TimeoutError:
                raise RunnerError("CLI_RUNNER_BUSY") from None
            self.probes[key] += 1
        try:
            yield
        finally:

            def release():
                self.probes[key] -= 1
                if self.probes[key] <= 0:
                    del self.probes[key]

            await _unlock_and_notify(self.condition, release)

    async def run_status_probe(self, provider, engine, *, staged=False, runner):
        key = (staged, provider, engine)
        entry = self.status_probes.get(key)
        if entry is None or entry.task is None or entry.task.done():
            entry = _StatusProbe()

            async def execute():
                acquired = False
                limit = (
                    STATUS_PROBE_MAX_CONCURRENCY
                    if self._probe_concurrency is None
                    else self._probe_concurrency
                )
                wait_timeout = (
                    STATUS_PROBE_WAIT_TIMEOUT
                    if self._probe_wait_timeout is None
                    else self._probe_wait_timeout
                )
                try:
                    async with self.probe_condition:
                        try:
                            async with asyncio.timeout(wait_timeout):
                                await self.probe_condition.wait_for(
                                    lambda: self.probe_running < limit
                                )
                        except TimeoutError:
                            raise RunnerError("CLI_RUNNER_BUSY") from None
                        self.probe_running += 1
                        acquired = True
                    return await runner()
                finally:
                    if self.status_probes.get(key) is entry:
                        del self.status_probes[key]
                    if acquired:

                        def release_probe():
                            self.probe_running -= 1

                        await _unlock_and_notify(self.probe_condition, release_probe)

            task = asyncio.create_task(execute())
            entry.task = task
            self.status_probes[key] = entry
            self._probe_tasks.add(task)

            def cleanup(done: asyncio.Task, *, k=key, e=entry):
                self._probe_tasks.discard(done)
                if self.status_probes.get(k) is e:
                    del self.status_probes[k]
                if not done.cancelled():
                    done.exception()

            task.add_done_callback(cleanup)

        entry.waiters += 1
        try:
            return await asyncio.shield(entry.task)
        finally:
            entry.waiters -= 1
            if entry.waiters == 0 and not entry.task.done():
                if self.status_probes.get(key) is entry:
                    del self.status_probes[key]
                entry.task.cancel()
                await asyncio.gather(entry.task, return_exceptions=True)

    async def close(self):
        tasks = list(self._probe_tasks)
        self.status_probes.clear()
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)


capacity = Capacity()


def reserved_staging():
    reserved = set()
    for path in (HOMES / ".handoffs").glob("*.json"):
        try:
            data = json.loads(path.read_bytes())
        except FileNotFoundError:
            continue
        staging_id = data.get("staging_id")
        if staging_id is not None:
            reserved.add(staging_id)
    return reserved


def sweep_stale_staging(active):
    root = HOMES / ".staging"
    if not root.is_dir():
        return
    cutoff = time.time() - 7200
    busy = (
        {str(key) for (staged, key), limits in capacity.active.items() if staged and limits}
        | {str(key) for (staged, key), count in capacity.probes.items() if staged and count > 0}
        | active
        | reserved_staging()
    )
    for directory in root.iterdir():
        if (
            directory.name not in busy
            and directory.is_dir()
            and directory.stat().st_mtime < cutoff
        ):
            shutil.rmtree(directory)


@contextmanager
def workspace(provider, adapter, staged=False, *, backup=None):
    if provider is not None and backup is None:
        record = HOMES / ".handoffs" / f"{provider}.json"
        pending = str(provider) in reserved_staging() if staged else record.exists()
        if pending:
            raise RunnerError("CLI_RUNNER_BUSY")
    run = Path(tempfile.gettempdir()) / f"coranto-run-{uuid7()}"
    run.mkdir(mode=0o700)
    try:
        root = HOMES
        if staged:
            root = HOMES / ".staging"
            root.mkdir(mode=0o700, exist_ok=True)
        home = backup or (root / str(provider) if provider else run / "home")
        home.mkdir(mode=0o700, exist_ok=True)
        if staged:
            os.utime(home)
        env = {
            "PATH": os.environ["PATH"],
            "HOME": str(home),
            "TMPDIR": str(run),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_DATA_HOME": str(home / ".local/share"),
            "XDG_CACHE_HOME": str(home / ".cache"),
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "TERM": "dumb",
            "NO_COLOR": "1",
            "CI": "true",
            "TZ": os.getenv("TZ", "UTC"),
            **adapter.prepare_home(home),
        }
        yield run, home, env
    finally:
        shutil.rmtree(run)


async def process(command, run, env, timeout, *, check=True, stderr=None):
    try:
        binary, *args = command.argv
        if engine := ENGINE_BY_BINARY.get(binary):
            binary = await resolve_binary(engine)
        proc = await asyncio.create_subprocess_exec(
            binary,
            *args,
            cwd=run,
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
            umask=0o077,
        )
    except FileNotFoundError:
        raise RunnerError("CLI_BINARY_MISSING") from None
    queue = asyncio.Queue(maxsize=8)

    async def pump(pipe, channel):
        while data := await pipe.read(65536):
            await queue.put((channel, data))
        await queue.put((channel, b""))

    async def send():
        try:
            proc.stdin.write(command.stdin.encode())
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            proc.stdin.close()

    tasks = [
        asyncio.create_task(coro)
        for coro in (pump(proc.stdout, "stdout"), pump(proc.stderr, "stderr"), send())
    ]
    size = ended = 0
    tail = b""
    deadline = asyncio.get_running_loop().time() + timeout
    try:
        while ended < 2:
            async with asyncio.timeout_at(deadline):
                channel, data = await queue.get()
            if not data:
                ended += 1
                continue
            size += len(data)
            if size > MAX_BYTES:
                raise RunnerError("CLI_EXECUTION_FAILED")
            if channel == "stderr":
                if stderr is not None:
                    stderr.extend(data)
                tail += data
                if check and AUTH_ERROR.search(tail):
                    raise RunnerError("CLI_AUTH_REQUIRED")
                tail = tail[-128:]
            else:
                yield data
        async with asyncio.timeout_at(deadline):
            rc = await proc.wait()
        if rc and check:
            raise RunnerError("CLI_EXECUTION_FAILED")
        yield rc
    except TimeoutError:
        raise RunnerError("CLI_RUNNER_TIMEOUT") from None
    finally:
        with suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.gather(proc.stdout.read(), proc.stderr.read(), proc.wait())


async def capture(command, run, env, timeout=8, *, check=False, stderr=None):
    chunks = bytearray()
    async with aclosing(
        process(command, run, env, timeout, check=check, stderr=stderr)
    ) as results:
        async for item in results:
            if isinstance(item, int):
                return item, chunks.decode(errors="replace")
            chunks.extend(item)


async def codex_model_names(run, home, env):
    if not await is_authenticated("codex", run, home, env):
        raise RunnerError("CLI_AUTH_REQUIRED")
    # 0.175 的 debug models 会复用五分钟缓存，远端失败时还会成功输出内置目录。
    # 在当前服务独占槽位内强制刷新，只接受 CLI 本次从账号取得并落盘的目录。
    cache = Path(env["CODEX_HOME"]) / "models_cache.json"
    previous = cache.with_suffix(".previous")
    try:
        if cache.exists():
            cache.replace(previous)
        try:
            await capture(
                Command(["codex", "debug", "models"]), run, env, timeout=30, check=True
            )
            if not cache.exists():
                await retry_catalog(run, env, MAX_BYTES)
            with cache.open("rb") as stream:
                raw = stream.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ValueError
            items = json.loads(raw)["models"]
            if not isinstance(items, list):
                raise ValueError
        except BaseException:
            if previous.exists():
                previous.replace(cache)
            raise
        previous.unlink(missing_ok=True)
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        raise RunnerError("CLI_EXECUTION_FAILED") from None
    names = [
        item["slug"]
        for item in items
        if isinstance(item, dict)
        and item.get("visibility") == "list"
        and isinstance(item.get("slug"), str)
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,127}", item["slug"])
        and clean(item["slug"]) == item["slug"]
    ]
    return list(dict.fromkeys(names))


async def execute(provider, request, stream):
    adapter = ADAPTER_REGISTRY[request.engine]
    timeout = request.timeout_seconds or int(
        os.getenv("CORANTO_CLI_RUNNER_DEFAULT_TIMEOUT_SECONDS", "180")
    )
    async with capacity.slot(provider, request.max_concurrency):
        with workspace(provider, adapter) as (run, home, env):
            loop = asyncio.get_running_loop()
            deadline = loop.time() + timeout
            if request.engine == "codex":
                if rejected_auth(Path(env["CODEX_HOME"])):
                    raise RunnerError("CLI_AUTH_REQUIRED")
                # 未登录的 exec 也会重试网络连接，先用同一凭据目录检查本地登录态。
                await capture(
                    Command([adapter.binary, *adapter.status_args]), run, env, check=True
                )
            if request.engine == "grok_build":
                # 仅推理读取此标志。登录等子命令会把它误作自定义配置名称。
                env["GROK_SANDBOX"] = "disabled"
            config = credential_dir(request.engine, home)
            revision = None
            if request.engine in {"grok_build", "codebuddy"}:
                if rejected_auth(config, request.engine):
                    raise RunnerError("CLI_AUTH_REQUIRED")
                revision = auth_revision(config, request.engine)
                if request.engine == "codebuddy" and not revision:
                    raise RunnerError("CLI_AUTH_REQUIRED")
            command = adapter.command(request, run, stream, timeout)
            output = Output(request.engine)
            redact = SecretRedactor()
            buffer = bytearray()
            deltas = []
            json_lines = stream or request.engine in {"codex", "agy", "codebuddy"}
            try:
                async with aclosing(
                    process(command, run, env, deadline - loop.time())
                ) as results:
                    async for chunk in results:
                        if isinstance(chunk, int):
                            buffer.extend(b"\n")
                        else:
                            buffer.extend(chunk)
                        if not json_lines and not isinstance(chunk, int):
                            continue
                        if json_lines:
                            lines = buffer.split(b"\n")
                            buffer = lines.pop()
                        else:
                            lines = [buffer]
                        for line in lines:
                            if not line.strip():
                                continue
                            try:
                                parsed = json.loads(line)
                            except ValueError:
                                if AUTH_ERROR.search(line[:256]):
                                    raise RunnerError("CLI_AUTH_REQUIRED") from None
                                raise
                            frames = parsed if isinstance(parsed, list) else [parsed]
                            for frame in frames:
                                if not isinstance(frame, dict):
                                    raise ValueError("unexpected frame")
                                fragment = output.parse(frame)
                                if fragment:
                                    if stream:
                                        if safe := redact.feed(fragment):
                                            yield {"type": "delta", "text": safe}
                                    else:
                                        deltas.append(fragment)
                if command.final_file and command.final_file.is_file():
                    if command.final_file.stat().st_size > MAX_BYTES:
                        raise RunnerError("CLI_EXECUTION_FAILED")
                    output.content = command.final_file.read_text()
                if request.engine == "codebuddy" and not output.saw_result:
                    raise RunnerError("CLI_EXECUTION_FAILED")
                if not (output.content or output.has_delta or output.structured is not None):
                    raise RunnerError("CLI_EXECUTION_FAILED")
                if stream:
                    final = redact.feed("" if output.has_delta else output.content, final=True)
                    if final:
                        yield {"type": "delta", "text": final}
                    yield {"type": "done", "usage": output.usage}
                else:
                    yield {
                        "content": clean(output.content or "".join(deltas)),
                        "structured_output": output.structured,
                        "usage": output.usage,
                        "raw_model": clean(request.model),
                    }
            except RunnerError as error:
                if error.code == "CLI_AUTH_REQUIRED" and revision:
                    mark_rejected(config, request.engine, revision)
                raise
            except (ValueError, AttributeError, TypeError, OSError, RecursionError):
                raise RunnerError("CLI_EXECUTION_FAILED") from None


async def inspect_binary(adapter):
    with workspace(None, adapter) as (run, _, env):
        try:
            rc, output = await capture(Command([adapter.binary, "--version"]), run, env)
        except RunnerError:
            return None
        match = re.search(r"\b\d+\.\d+\.\d+(?:[.-][\w.-]+)?", output)
        return match[0] if rc == 0 and match else None


async def is_authenticated(engine, run, home, env):
    adapter = ADAPTER_REGISTRY[engine]
    config = credential_dir(engine, home)
    if engine != "agy" and rejected_auth(config, engine):
        return False
    if engine in {"codebuddy", "grok_build"} and not auth_revision(config, engine):
        return False
    if engine == "codebuddy":
        return True
    stderr = bytearray()
    rc, output = await capture(
        Command([adapter.binary, *adapter.status_args]), run, env, stderr=stderr
    )
    if AUTH_ERROR.search(output.encode()) or AUTH_ERROR.search(stderr):
        return False
    if rc and engine in {"agy", "grok_build"}:
        raise RunnerError(
            "CLI_RUNNER_TIMEOUT" if b"timed out" in stderr.lower() else "CLI_EXECUTION_FAILED"
        )
    return rc == 0
