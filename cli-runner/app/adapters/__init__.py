import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.output import clean

Engine = Literal["codex", "agy", "codebuddy", "grok_build"]


class Execute(BaseModel):
    model_config = ConfigDict(extra="forbid")
    engine: Engine
    model: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,127}$")
    prompt: str = Field(max_length=2000000)
    system: str = Field(default="", max_length=200000)
    output_schema: dict | None = None
    effort: Literal["none", "low", "medium", "high"] | None = None
    max_concurrency: int = Field(default=1, ge=1, le=8)
    timeout_seconds: int | None = Field(default=None, ge=30, le=600)


@dataclass(frozen=True)
class Command:
    argv: list[str]
    stdin: str = ""
    final_file: Path | None = None


def agy_settings():
    deny = [
        "command",
        "read_file",
        "write_file",
        "read_url",
        "execute_url",
        "download_url",
        "mcp",
        "unsandboxed",
    ]
    return {"permissions": {"deny": [f"{tool}(*)" for tool in deny]}}


@dataclass(frozen=True)
class CLIAdapter:
    binary: str
    display_name: str
    config_dir: str
    models: tuple[str, ...]
    auth_modes: tuple[str, ...]
    status_args: tuple[str, ...] = ()
    logout_args: tuple[str, ...] = ()

    def build_login_command(self, mode: str) -> list[str]:
        if mode not in self.auth_modes:
            raise ValueError("不支持该登录方式")
        if self.binary == "agy":
            return [
                "agy",
                "--sandbox",
                "--disable-slash-commands",
                "--settings",
                json.dumps(agy_settings()),
            ]
        if self.binary == "codebuddy":
            return [
                "codebuddy",
                "--permission-mode",
                "dontAsk",
                "--tools",
                "",
                "--strict-mcp-config",
            ]
        return [self.binary, "login", "--oauth" if mode == "oauth" else "--device-auth"]

    def prepare_home(self, home: Path) -> dict[str, str]:
        (home / self.config_dir).mkdir(mode=0o700, parents=True, exist_ok=True)
        return {}

    def command(self, request: Execute, run: Path, stream: bool, timeout: int) -> Command:
        raise NotImplementedError


def file(run: Path, name: str, value: str) -> str:
    target = run / name
    target.write_text(value)
    return str(target)


def combined(request: Execute) -> str:
    return "\n\n".join(filter(None, (request.system, request.prompt)))


CODEX_CONFIG_TEXT = 'cli_auth_credentials_store = "file"\n'


class Codex(CLIAdapter):
    def prepare_home(self, home):
        super().prepare_home(home)
        config = home / self.config_dir
        target = config / "config.toml"
        try:
            if target.read_text(encoding="utf-8") == CODEX_CONFIG_TEXT:
                return {"CODEX_HOME": str(config)}
        except (FileNotFoundError, UnicodeDecodeError):
            pass
        fd, raw_tmp = tempfile.mkstemp(prefix=".config.toml.", dir=config)
        tmp = Path(raw_tmp)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(CODEX_CONFIG_TEXT)
            os.chmod(tmp, 0o600)
            os.replace(tmp, target)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        return {"CODEX_HOME": str(config)}

    def command(self, request, run, stream, timeout):
        args = [
            self.binary,
            "exec",
            "--model",
            request.model,
            "--sandbox",
            "read-only",
            "--skip-git-repo-check",
            "--ephemeral",
            "--color",
            "never",
            "--json",
            "--ignore-user-config",
            "--ignore-rules",
            "-C",
            str(run),
            "-c",
            'cli_auth_credentials_store="file"',
            "-c",
            'approval_policy="never"',
            "-c",
            'web_search="disabled"',
            "-c",
            "agents.enabled=false",
        ]
        for feature in ("shell_tool", "unified_exec", "view_image"):
            args.extend(["--disable", feature])
        if request.output_schema:
            args.extend(
                ["--output-schema", file(run, "schema.json", json.dumps(request.output_schema))]
            )
        if request.effort:
            args.extend(["-c", f'model_reasoning_effort="{request.effort}"'])
        final = None if stream else run / "last-message"
        if final:
            args.extend(["-o", str(final)])
        return Command([*args, "-"], combined(request), final)


class Agy(CLIAdapter):
    def command(self, request, run, stream, timeout):
        args = [
            self.binary,
            "--input-format",
            "stream-json",
            "--model",
            request.model,
            "--output-format",
            "stream-json",
            "--disable-slash-commands",
            "--sandbox",
            "--print-timeout",
            f"{timeout}s",
            "--settings",
            file(run, "settings.json", json.dumps(agy_settings())),
        ]
        if request.output_schema:
            args.extend(
                ["--json-schema", file(run, "schema.json", json.dumps(request.output_schema))]
            )
        if request.effort:
            args.extend(["--effort", request.effort])
        message = {"event": "user", "message": {"content": combined(request)}}
        return Command(args, json.dumps(message, ensure_ascii=False) + "\n")


class CodeBuddy(CLIAdapter):
    def prepare_home(self, home):
        super().prepare_home(home)
        return {"CODEBUDDY_IS_SANDBOX": "1"}

    def command(self, request, run, stream, timeout):
        args = [
            self.binary,
            "-p",
            "--output-format",
            "stream-json",
            "--model",
            request.model,
            "--max-turns",
            "1",
            "--permission-mode",
            "dontAsk",
            "--tools",
            "",
            "--strict-mcp-config",
            "--no-session-persistence",
        ]
        if stream:
            args.append("--include-partial-messages")
        system_parts = []
        if request.system:
            system_parts.append(request.system)
        if request.output_schema:
            schema_json = json.dumps(
                request.output_schema, ensure_ascii=False, separators=(",", ":")
            )
            system_parts.append(
                "仅返回严格满足以下 JSON Schema 的单个 JSON 对象，"
                f"不要输出额外解释或 Markdown 代码块：{schema_json}"
            )
        if system_parts:
            args.extend(
                ["--system-prompt-file", file(run, "system.txt", "\n\n".join(system_parts))]
            )
        if request.effort:
            args.extend(["--effort", "minimal" if request.effort == "none" else request.effort])
        return Command(args, request.prompt)


class Grok(CLIAdapter):
    def command(self, request, run, stream, timeout):
        args = [
            self.binary,
            "--prompt-file",
            file(run, "prompt.txt", request.prompt),
            "--output-format",
            "stream-json" if stream else "json",
            "--model",
            request.model,
            "--max-turns",
            "1",
            "--tools",
            "",
            # 1.0.106 忽略空名单。先限定一个工具，再连同默认工具发现入口一起排除。
            "--tools",
            "todo_write",
            "--disallowed-tools",
            "todo_write,search_tool,use_tool",
            "--disable-web-search",
            "--no-memory",
            "--no-subagents",
            "--no-plan",
            "--permission-mode",
            "dontAsk",
            "--sandbox",
            "disabled",
            "--cwd",
            str(run),
            "--leader-socket",
            str(run / "leader.sock"),
        ]
        if stream:
            args.append("--include-partial-messages")
        if request.system:
            args.extend(["--system-prompt-file", file(run, "system.txt", request.system)])
        if request.output_schema:
            args.extend(["--json-schema", json.dumps(request.output_schema)])
        if request.effort:
            args.extend(["--reasoning-effort", request.effort])
        return Command(args)


ADAPTER_REGISTRY: dict[Engine, CLIAdapter] = {
    "codex": Codex(
        "codex",
        "OpenAI Codex",
        ".codex",
        (),
        ("device",),
        ("login", "status"),
        ("logout",),
    ),
    "agy": Agy(
        "agy",
        "Google Antigravity",
        ".gemini/antigravity-cli",
        (),
        ("authorization_code",),
        ("models",),
    ),
    "codebuddy": CodeBuddy("codebuddy", "腾讯 CodeBuddy", ".codebuddy", (), ("callback",)),
    "grok_build": Grok(
        "grok",
        "xAI Grok Build",
        ".grok",
        (),
        ("device", "oauth"),
        ("models",),
        ("logout",),
    ),
}


def valid_names(values) -> list[str]:
    return list(
        dict.fromkeys(
            name
            for name in values
            if isinstance(name, str)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,127}", name)
            and clean(name) == name
        )
    )[:200]


def model_names(output: str) -> list[str]:
    names = []
    for line in output.splitlines():
        entry = re.fullmatch(r"(?:[*•-]\s+)?([^\s]+)(?:\s+\([^)]*\))?", line.strip())
        if entry and not entry[1].endswith(":"):
            names.append(entry[1])
    return valid_names(names)
