#!/usr/bin/env python3
import json
import os
import sys
import time
from pathlib import Path

engine = Path(sys.argv[0]).name
args = sys.argv[1:]
home = Path(os.environ["HOME"])
run = Path.cwd()
assert run == Path(os.environ["TMPDIR"])
assert not {"CORANTO_CLI_RUNNER_TOKEN", "DISPLAY", "DATABASE_URL"}.intersection(os.environ)
assert home.stat().st_mode & 0o777 == 0o700

if args == ["--version"]:
    print("fixture 1.2.3")
    sys.exit()
if args == ["debug", "models"]:
    catalog = json.dumps({"models": [{"slug": "fixture-light", "visibility": "list"}]})
    (Path(os.environ["CODEX_HOME"]) / "models_cache.json").write_text(catalog)
    print(catalog)
    sys.exit()
if args[:2] == ["models", "--debug"]:
    assert engine == "grok" and "GROK_SANDBOX" not in os.environ
    cache = home / ".grok/models_cache.json"
    assert not cache.exists()
    if (home / "diagnostic").exists():
        Path(args[-1]).write_bytes((home / "diagnostic").read_bytes())
        print("  * bundled (default)")
    else:
        cache.write_text(
            json.dumps(
                {
                    "models": {
                        "fixture-deep": {},
                        "fixture-fast": {},
                        "hidden": {"info": {"hidden": True}},
                    }
                }
            )
        )
        print("Available models:\n  * fixture-fast (default)\n  - fixture-deep")
    sys.exit()
if args[:1] == ["--acp"]:
    assert args == [
        "--acp",
        "--permission-mode",
        "dontAsk",
        "--tools",
        "",
        "--strict-mcp-config",
        "--no-session-persistence",
    ]
    for line in sys.stdin:
        request = json.loads(line)
        reply = {"result": {"protocolVersion": 1}}
        if request["method"] == "session/new":
            assert request["params"] == {"cwd": str(run), "mcpServers": []}
            if (home / "diagnostic").exists():
                reply = {"error": {"code": -32603, "message": "temporarily unavailable"}}
            elif (home / "revoked").exists():
                reply = {"error": {"code": -32000, "message": "Authentication required"}}
            else:
                entries = [
                    {"modelId": name}
                    for name in ("account-model", "account-model", "sk-fixture")
                ]
                reply = {"result": {"models": {"availableModels": entries}}}
        print(json.dumps({"id": request["id"], **reply}), flush=True)
    sys.exit()
if args == ["models"]:
    if (home / "diagnostic").exists():
        print((home / "diagnostic").read_text(), file=sys.stderr)
        sys.exit(1)
    print("fixture-model")
    sys.exit()
if args == ["login", "status"] or args == ["logout"]:
    sys.exit()

(home / "last-run").write_text(str(run))
model = args[args.index("--model") + 1]
if model == "unauth":
    diagnostic = "Error: Not signed in." if engine == "grok" else "Authentication required."
    sys.stderr.write(f"{diagnostic} sk-fixture-never-returned")
    sys.stderr.flush()
    time.sleep(60)

assert run.stat().st_mode & 0o777 == 0o700
if engine == "codex":
    assert args[0] == "exec" and args[-1] == "-"
    assert args[args.index("--sandbox") + 1] == "read-only"
    assert "shell_tool" in args and 'model_reasoning_effort="high"' in args
    assert Path(os.environ["CODEX_HOME"], "config.toml").is_file()
elif engine == "agy":
    assert args[args.index("--input-format") + 1] == "stream-json"
    assert args[args.index("--output-format") + 1] == "stream-json"
    assert "--sandbox" in args and "--disable-slash-commands" in args
    settings = json.loads(Path(args[args.index("--settings") + 1]).read_text())
    assert "command(*)" in settings["permissions"]["deny"]
    assert args[args.index("--effort") + 1] == "high"
else:
    assert args[args.index("--max-turns") + 1] == "1"
    assert args[args.index("--tools") + 1] == ""
    assert args[args.index("--permission-mode") + 1] == "dontAsk"
    if engine == "grok":
        assert "-p" not in args
        assert [args[i + 1] for i, arg in enumerate(args) if arg == "--tools"] == [
            "",
            "todo_write",
        ]
        assert args[args.index("--disallowed-tools") + 1] == "todo_write,search_tool,use_tool"
        assert {"--disable-web-search", "--no-memory", "--no-subagents", "--no-plan"} <= set(
            args
        )
        assert os.environ["GROK_SANDBOX"] == args[args.index("--sandbox") + 1] == "disabled"
        assert Path(args[args.index("--cwd") + 1]) == run
        assert Path(args[args.index("--leader-socket") + 1]) == run / "leader.sock"
        assert args[args.index("--reasoning-effort") + 1] == "high"
    else:
        assert os.environ["CODEBUDDY_IS_SANDBOX"] == "1"
        assert "-p" in args
        assert args[args.index("--output-format") + 1] == "stream-json"
        assert "--no-session-persistence" in args
        assert "--strict-mcp-config" in args
        assert "--json-schema" not in args
        assert "--system-prompt" not in args
        if model == "stream":
            assert "--include-partial-messages" in args
        elif model in {"test", "probe", "repair", "array"}:
            assert "--include-partial-messages" not in args
        if model in {"test", "repair"}:
            assert "--system-prompt-file" in args
            system_text = Path(args[args.index("--system-prompt-file") + 1]).read_text()
            assert "JSON Schema" in system_text and '"type":"object"' in system_text
        if model == "probe":
            assert "--system-prompt-file" not in args
prompt = (
    Path(args[args.index("--prompt-file") + 1]).read_text()
    if engine == "grok"
    else sys.stdin.read()
)
if engine == "agy":
    message = json.loads(prompt)
    assert message["event"] == "user"
    prompt = message["message"]["content"]
assert "fixture prompt" in prompt or (model == "probe" and "Reply with OK" in prompt)
usage = {"input_tokens": 8, "output_tokens": 2}
cb_usage = {
    "input_tokens": 8,
    "cache_read_input_tokens": 3,
    "cache_creation_input_tokens": 0,
    "output_tokens": 2,
}
cb_model_usage = {
    model: {
        "inputTokens": 5,
        "cacheReadInputTokens": 3,
        "cacheCreationInputTokens": 0,
        "outputTokens": 2,
    }
}
answer = {"answer": "ok"}
if model == "repair" and "请重新生成" not in prompt:
    answer = {}
if engine == "codebuddy" and model in {"err401", "err400", "err403", "err500", "truncated"}:
    print(json.dumps({"type": "system", "subtype": "init"}), flush=True)
    if model == "truncated":
        if "--include-partial-messages" in args:
            print(
                json.dumps({"type": "stream_event", "event": {"delta": {"text": "partial "}}}),
                flush=True,
            )
        print(
            json.dumps(
                {
                    "type": "assistant",
                    "message": {"content": [{"type": "text", "text": "partial "}]},
                }
            )
        )
    else:
        cases = {
            "err401": (401, "custom_model_auth", "401 Token expired"),
            "err400": (400, "api_error", "400 Unauthorized parameter"),
            "err403": (403, "custom_model_auth", "403 Forbidden: model denied"),
            "err500": (500, "server_error", "500 Internal server error"),
        }
        status, category, message = cases[model]
        print(
            json.dumps(
                {
                    "type": "result",
                    "subtype": "error_during_execution",
                    "is_error": True,
                    "errors": [message],
                    "errors_info": [
                        {"status": status, "category": category, "message": message}
                    ],
                }
            )
        )
    sys.exit()
if model == "stream":
    if engine == "codebuddy":
        print(json.dumps({"type": "system", "subtype": "init"}), flush=True)
    for part in ["one ", "sk-fixt", "ure two"]:
        if engine == "agy":
            frame = {
                "event": "step_update",
                "step_update": {"step_type": "agent_response", "text_delta": part},
            }
        elif engine == "codex":
            frame = {"type": "item.delta", "delta": part}
        elif engine == "grok":
            frame = {
                "type": "assistant",
                "timestamp_ms": 123,
                "message": {"content": [{"type": "text", "text": part}]},
            }
        else:
            frame = {"type": "stream_event", "event": {"delta": {"text": part}}}
        print(json.dumps(frame), flush=True)
    if engine == "grok":
        text = "one sk-fixture two"
        print(
            json.dumps(
                {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}
            )
        )
        usage = {
            "inputTokens": 4,
            "cacheReadTokens": 4,
            "cacheWriteTokens": 0,
            "outputTokens": 3,
        }
    if engine == "codebuddy":
        text = "one sk-fixture two"
        print(
            json.dumps(
                {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}
            ),
            flush=True,
        )
        print(
            json.dumps(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": False,
                    "result": text,
                    "usage": cb_usage,
                    "modelUsage": cb_model_usage,
                }
            )
        )
    else:
        print(
            json.dumps(
                {"event": "result", "result": {"usage": usage}}
                if engine == "agy"
                else {"type": "result", "usage": usage}
            )
        )
elif engine == "codex":
    Path(args[args.index("-o") + 1]).write_text(json.dumps(answer))
    print(json.dumps({"type": "turn.completed", "usage": usage}))
elif engine == "agy":
    print(json.dumps({"event": "init"}))
    print(
        json.dumps({"event": "result", "result": {"structured_output": answer, "usage": usage}})
    )
elif engine == "grok":
    print(json.dumps({"text": json.dumps(answer), "stopReason": "end_turn", "usage": usage}))
else:
    payload = "OK" if model == "probe" else json.dumps(answer)
    frames = [
        {"type": "system", "subtype": "init"},
        {"type": "assistant", "message": {"content": [{"type": "text", "text": payload}]}},
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": payload,
            "usage": cb_usage,
            "modelUsage": cb_model_usage,
        },
    ]
    if model == "array":
        print(json.dumps(frames))
    else:
        for frame in frames:
            print(json.dumps(frame))
