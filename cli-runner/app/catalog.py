import asyncio
import json
import os
import re
import signal
from contextlib import suppress

from app.adapters import Command, model_names, valid_names
from app.credentials import auth_revision, credential_dir, mark_rejected, rejected_auth
from app.executor import MAX_BYTES, capture, codex_model_names
from app.output import AUTH_ERROR, RunnerError
from app.runtime_upgrade import resolve_binary


def read_limited(path):
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise RunnerError("CLI_EXECUTION_FAILED")
    return data


async def grok_models(run, config, env):
    cache = config / "models_cache.json"
    previous = cache.with_suffix(".previous")
    log = run / "grok-models.log"
    log.unlink(missing_ok=True)
    if cache.exists():
        cache.replace(previous)
    try:
        stderr = bytearray()
        rc, output = await capture(
            Command(["grok", "models", "--debug", "--debug-file", str(log)]),
            run,
            env,
            timeout=30,
            stderr=stderr,
        )
        if AUTH_ERROR.search(output.encode()) or AUTH_ERROR.search(stderr):
            raise RunnerError("CLI_AUTH_REQUIRED")
        if not cache.exists():
            diagnostic = read_limited(log) if log.exists() else b""
            if re.search(
                rb"Failed to fetch models:\s*401\b|status:\s*401\b|error=Auth\(", diagnostic
            ):
                raise RunnerError("CLI_AUTH_REQUIRED")
            raise RunnerError("CLI_EXECUTION_FAILED")
        if rc:
            raise RunnerError("CLI_EXECUTION_FAILED")
        entries = json.loads(read_limited(cache))["models"]
        if not isinstance(entries, dict):
            raise ValueError
        visible = valid_names(
            name
            for name, info in entries.items()
            if isinstance(info, dict) and not info.get("info", info).get("hidden")
        )
        names = valid_names(
            [*(name for name in model_names(output) if name in visible), *visible]
        )
    except BaseException:
        if previous.exists():
            previous.replace(cache)
        else:
            cache.unlink(missing_ok=True)
        raise
    previous.unlink(missing_ok=True)
    return names


async def codebuddy_models(run, env):
    proc = await asyncio.create_subprocess_exec(
        await resolve_binary("codebuddy"),
        "--acp",
        "--permission-mode",
        "dontAsk",
        "--tools",
        "",
        "--strict-mcp-config",
        "--no-session-persistence",
        cwd=run,
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,
        umask=0o077,
        limit=MAX_BYTES,
    )
    size = 0
    try:
        async with asyncio.timeout(30):
            for request_id, method, params in (
                (1, "initialize", {"protocolVersion": 1, "clientCapabilities": {}}),
                (2, "session/new", {"cwd": str(run), "mcpServers": []}),
            ):
                message = dict(jsonrpc="2.0", id=request_id, method=method, params=params)
                proc.stdin.write(json.dumps(message).encode() + b"\n")
                await proc.stdin.drain()
                async for line in proc.stdout:
                    size += len(line)
                    if size > MAX_BYTES:
                        raise ValueError
                    reply = json.loads(line)
                    if not isinstance(reply, dict) or reply.get("id") != request_id:
                        continue
                    if "error" in reply:
                        error = reply["error"]
                        if (
                            error.get("code") == -32000
                            or (error.get("data") or {}).get("category") == "auth"
                            or AUTH_ERROR.search(str(error.get("message")).encode())
                        ):
                            raise RunnerError("CLI_AUTH_REQUIRED")
                        raise RunnerError("CLI_EXECUTION_FAILED")
                    result = reply["result"]
                    break
                else:
                    raise ValueError
            entries = result["models"]["availableModels"]
            if not isinstance(entries, list):
                raise ValueError
            return valid_names(
                item.get("modelId") for item in entries if isinstance(item, dict)
            )
    except TimeoutError:
        raise RunnerError("CLI_RUNNER_TIMEOUT") from None
    finally:
        with suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.stdin.close()
        await asyncio.gather(proc.stdout.read(), proc.wait())


async def provider_model_names(engine, run, home, env):
    if engine == "codex":
        return await codex_model_names(run, home, env)
    if engine == "agy":
        stderr = bytearray()
        rc, output = await capture(
            Command(["agy", "models"]), run, env, timeout=30, stderr=stderr
        )
        diagnostic = output.encode() + b"\n" + stderr
        if AUTH_ERROR.search(diagnostic):
            raise RunnerError("CLI_AUTH_REQUIRED")
        if rc:
            raise RunnerError(
                "CLI_RUNNER_TIMEOUT"
                if b"timed out" in diagnostic.lower()
                else "CLI_EXECUTION_FAILED"
            )
        return model_names(output)
    config = credential_dir(engine, home)
    revision = auth_revision(config, engine)
    if not revision or rejected_auth(config, engine):
        raise RunnerError("CLI_AUTH_REQUIRED")
    try:
        if engine == "grok_build":
            return await grok_models(run, config, env)
        return await codebuddy_models(run, env)
    except RunnerError as error:
        if error.code == "CLI_AUTH_REQUIRED":
            mark_rejected(config, engine, revision)
        raise
    except (AttributeError, OSError, ValueError, KeyError, TypeError, RecursionError):
        raise RunnerError("CLI_EXECUTION_FAILED") from None
