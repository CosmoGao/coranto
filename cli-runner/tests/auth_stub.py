#!/usr/bin/env python3
import json
import os
import socket
import sys
import termios
import time
import tty
from pathlib import Path

engine = Path(sys.argv[0]).name
home = Path(os.environ["HOME"])
args = sys.argv[1:]
credential = (
    home
    / {
        "codex": ".codex/auth.json",
        "grok": ".grok/auth.json",
        "agy": ".gemini/auth.json",
        "codebuddy": ".local/share/CodeBuddyExtension/Data/Public/auth/test.info",
    }[engine]
)
if engine == "grok":
    assert "GROK_SANDBOX" not in os.environ
if args == ["--version"]:
    print("1.2.3")
    sys.exit()
if args in (["models"], ["login", "status"]):
    if not credential.exists():
        print("Please sign in", file=sys.stderr)
        sys.exit(1)
    print("fixture-model")
    sys.exit()
if engine == "codebuddy" and args[:1] == ["--acp"]:
    for line in sys.stdin:
        req = json.loads(line)
        result = {"models": {"availableModels": [{"modelId": "fixture-model"}]}}
        print(json.dumps({"id": req["id"], "result": result}), flush=True)
    sys.exit()
if engine == "grok" and args[:2] == ["models", "--debug"]:
    (home / ".grok/models_cache.json").write_text(
        '{"models":{"fixture-model":{"hidden":false}}}'
    )
    print("  * fixture-model (default)")
    sys.exit()
if engine == "codex" and args == ["app-server"]:
    for line in sys.stdin:
        request = json.loads(line)
        if request["method"] == "model/list" and (home / "revoked").exists():
            print(
                'event.name="codex.api_request" duration_ms=2 http.response.status_code=401 '
                'success=false endpoint="/models" auth.header_attached=true auth.mode="test"',
                file=sys.stderr,
                flush=True,
            )
        print(json.dumps({"id": request["id"], "result": {}}), flush=True)
    sys.exit()
if engine == "codex" and args == ["debug", "models"]:
    assert credential.exists() and Path(os.environ["CODEX_HOME"]) == credential.parent
    cache = credential.parent / "models_cache.json"
    upstream = credential.parent / "fixture-models.json"
    if not cache.exists() and upstream.exists() and not (home / "revoked").exists():
        cache.write_bytes(upstream.read_bytes())
    print(
        cache.read_text()
        if cache.exists()
        else '{"models":[{"slug":"bundled","visibility":"list"}]}'
    )
    sys.exit()
if engine == "codex" and args[:1] == ["exec"]:
    assert credential.exists() and "Reply with OK" in sys.stdin.read()
    (home / "probe-model").write_text(args[args.index("--model") + 1])
    Path(args[args.index("-o") + 1]).write_text("OK")
    print('{"type":"turn.completed","usage":{"input_tokens":5,"output_tokens":1}}')
    sys.exit()
if args == ["logout"]:
    credential.unlink(missing_ok=True)
    sys.exit()
assert os.isatty(0) and termios.tcgetwinsize(0) == (32, 500)
assert not os.environ.get("CORANTO_CLI_RUNNER_TOKEN")
print(
    "Bearer private-fixture access_token=private-fixture id_token=private-fixture", flush=True
)
if engine in {"codex", "grok"} and args == ["login", "--device-auth"]:
    print(
        "https://auth.openai.com/codex/device"
        if engine == "codex"
        else "https://accounts.x.ai/oauth2/device?user_code=ABCD-EFGH",
        flush=True,
    )
    print("ABCD-EFGH", flush=True)
    while not (home / "approve").exists():
        time.sleep(0.01)
elif engine == "agy":
    assert os.environ["SSH_CONNECTION"] and os.environ["SSH_TTY"]

    def choose(title, options):
        # 首屏绘制文字，方向键只在原来的行首重绘标记，与固定版本 agy 一致。
        print(f"\x1b[H\x1b[2J{title}\n > {options[0]}\n   {options[1]}", flush=True)
        index = 0
        while True:
            char = os.read(0, 1)
            if char in {b"\n", b"\r"}:
                return index
            assert char == b"\x1b" and os.read(0, 1) == b"[" and os.read(0, 1) in {b"A", b"B"}
            print(f"\x1b[{2 + index};2H ", end="", flush=True)
            index = 1 - index
            print(f"\x1b[{2 + index};2H>", end="", flush=True)

    attrs = termios.tcgetattr(0)
    tty.setcbreak(0)
    login = "test"
    if choose("Select login method:", ("1. Google OAuth", "2. Use a Google Cloud project")):
        advanced = choose(
            "Google Cloud sign-in method:",
            ("1. Continue with Google Cloud", "2. Use advanced SSO config"),
        )
        login = "advanced" if advanced else "cloud"
    termios.tcsetattr(0, termios.TCSANOW, attrs)
    print(
        f"\033]8;;https://accounts.google.com/o/oauth2/auth?client_id={login}\007Google\033]8;;\007",
        flush=True,
    )
    assert input() == "private-fixture"
else:
    ipv6 = engine == "grok"
    with socket.socket(socket.AF_INET6 if ipv6 else socket.AF_INET) as server:
        server.bind(("::1" if ipv6 else "127.0.0.1", 0))
        server.listen()
        port = str(server.getsockname()[1])
        (home / "port").write_text(port)
        url = "https://auth.x.ai/oauth2/authorize" if ipv6 else "https://www.codebuddy.cn/login"
        print(url + "?port=" + port, flush=True)
        conn, _ = server.accept()
        with conn, conn.makefile("rb") as request:
            assert request.readline().startswith(b"GET /complete?code=private-fixture ")
            while request.readline().strip():
                pass
            conn.sendall(b"HTTP/1.1 302 Found\r\nLocation: /again\r\nContent-Length: 0\r\n\r\n")
credential.parent.mkdir(parents=True, exist_ok=True)
credential.write_text("{}")
print("code=private-fixture", flush=True)
