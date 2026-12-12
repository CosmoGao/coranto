"""登录子进程的生命周期、按步骤限制的 PTY 输入和可续传的 SSE。"""

import asyncio
import codecs
import json
import os
import pty
import re
import signal
import subprocess
import termios
from collections import deque
from contextlib import ExitStack, suppress
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qsl, unquote, urlsplit
from uuid import uuid4

import pyte

from app.adapters import ADAPTER_REGISTRY
from app.executor import is_authenticated, sweep_stale_staging, workspace
from app.output import RunnerError, clean
from app.proc_ports import replay
from app.runtime_upgrade import resolve_binary

TTL = 900
KEYS = {"up": b"\x1b[A", "down": b"\x1b[B", "tab": b"\t", "enter": b"\r", "escape": b"\x1b"}
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
LINK = re.compile(r"""https://[^\s\x00-\x20\x7f"'<>│]+(?=[\s\x00-\x20\x7f"'<>│])""")
DEVICE = re.compile(r"(?<![A-Za-z0-9-])([A-Z0-9]{4,5}-[A-Z0-9]{4,5})(?![A-Za-z0-9-])")
DOMAIN = re.compile(r"(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,63}")
AGY_LOGIN = ("1. Google OAuth", "2. Use a Google Cloud project")
AGY_MENUS = {
    AGY_LOGIN: "1. Google OAuth　2. Google Cloud 项目",
    (
        "1. Continue with Google Cloud",
        "2. Use advanced SSO config",
    ): "1. Continue with Google Cloud　2. 高级 SSO 配置",
}
PROMPTS = (
    ("Do you trust the files in this folder", "trust", "确认本次临时工作目录，按 Enter 继续。"),
    ("Enter your custom endpoint address", "domain", "请输入企业服务的 HTTPS 域名。"),
    ("Select login method", "menu", "请选择登录方式。"),
    ("Log in via Chinese Site", "menu", "中国站 / 国际站 / 企业域，使用方向键选择并按 Enter。"),
    ("Enter your enterprise domain", "domain", "请输入企业域名。"),
)


class Session:
    def __init__(
        self, provider_id, engine, mode, stack, run, home, env, proc, master, staged=False
    ):
        self.id = uuid4()
        self.provider_id = provider_id
        self.staged = staged
        self.engine = engine
        self.mode = mode
        self.stack = stack
        self.run, self.home, self.env = run, home, env
        self.proc, self.master = proc, master
        self.agy_terminal = pyte.Stream(pyte.Screen(500, 32)) if engine == "agy" else None
        self.menu_changed = asyncio.Event()
        self.selection = None
        self.submitting = False
        self.stage = "starting"
        self.state = "active"
        self.expires = datetime.now(UTC) + timedelta(seconds=TTL)
        self.buffer = deque()
        self.size = self.seq = 0
        self.changed = asyncio.Event()
        self.prompt = {}
        self.seen = set()
        self.page = ""
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.enterprise = ""
        self.eof = False
        self.check = asyncio.Event()
        self.emit("status", {"status": "active"})

    def view(self):
        return dict(
            session_id=self.id,
            provider_id=self.provider_id,
            engine=self.engine,
            staged=self.staged,
            mode=self.mode,
            status=self.state,
            expires_at=self.expires,
        )

    def emit(self, name, data):
        self.seq += 1
        payload = json.dumps(data, ensure_ascii=False)
        frame = f"id: {self.seq}\nevent: {name}\ndata: {payload}\n\n".encode()
        self.buffer.append((self.seq, frame))
        self.size += len(frame)
        while self.size > 65536 or len(self.buffer) > 500:
            self.size -= len(self.buffer.popleft()[1])
        self.changed.set()

    def report(self, text):
        if text not in self.seen:
            self.seen.add(text)
            self.emit("output", {"text": text})

    def read_agy_menu(self, chunk):
        # agy 用光标定位增量重绘选中标记，选项文字通常只在首次绘制时出现。
        self.agy_terminal.feed(chunk)
        lines = self.agy_terminal.listener.display
        selected = [row.strip()[1:].strip() for row in lines if row.lstrip().startswith(">")]
        if len(selected) != 1 or selected[0] == self.selection:
            return
        for menu in AGY_MENUS:
            if selected[0] in menu:
                self.selection = selected[0]
                self.stage = "menu"
                self.report(AGY_MENUS[menu])
                self.emit("output", {"text": "› " + self.selection})
                self.menu_changed.set()
                break

    def read(self):
        try:
            chunk = os.read(self.master, 16384)
        except BlockingIOError:
            return
        except OSError:
            chunk = b""
        if not chunk:
            asyncio.get_running_loop().remove_reader(self.master)
            self.eof = True
            self.check.set()
            return
        chunk = self.decoder.decode(chunk)
        self.page = (self.page + chunk)[-32768:]
        screen = ANSI.sub("", self.page)
        # 仅投影可识别的菜单、链接和设备码。TUI 的任意原始文本及回显均不进入历史。
        if "Failed to login" in screen or "Login failed:" in screen:
            self.report("厂商登录失败，请检查网络并重新连接。")
            self.finish("failed")
            return
        if self.agy_terminal is not None:
            self.read_agy_menu(chunk)
        elif self.stage not in {"waiting", "authorize"}:
            for marker, stage, message in PROMPTS:
                if marker.casefold() in screen.casefold():
                    self.stage = stage
                    self.report(message)
            for selection in re.findall(r"[❯>]\s*(Log in via [\w ]+)", screen):
                if (
                    selection.strip()
                    in {
                        "Log in via Chinese Site",
                        "Log in via International Site",
                        "Log in via Enterprise Domain",
                        "Log in via iOA",
                    }
                    and selection != self.selection
                ):
                    self.selection = selection
                    self.emit("output", {"text": "› " + selection.strip()})
        if self.stage == "waiting":
            return
        prompt = self.prompt.copy()
        for match in LINK.finditer(screen):
            url = match[0]
            if self.allowed_link(url):
                prompt["url"] = url
                self.stage = "authorize"
                self.agy_terminal = None
        device_line = re.search(r"(?m)^\s*([A-Z0-9]{4,5}-[A-Z0-9]{4,5})[ \t]*\r?$", screen)
        if self.mode == "device" and prompt.get("url"):
            values = dict(parse_qsl(urlsplit(prompt["url"]).query))
            match = DEVICE.fullmatch(values.get("user_code", "")) or device_line
            if match and match[1] != os.getenv("CORANTO_CLI_RUNNER_TOKEN"):
                prompt["device_code"] = match[1]
        if prompt != self.prompt:
            self.prompt = prompt
            self.emit("auth_prompt", prompt)
            self.report("请在浏览器中打开授权链接。")

    def allowed_link(self, url):
        try:
            p = urlsplit(url)
            if (
                p.username is not None
                or p.port not in (443, None)
                or p.fragment
                or len(url) > 4096
            ):
                return False
            if "\\" in url or not p.hostname:
                return False
            decoded = unquote(url)
            if clean(decoded) != decoded or re.search(
                r"(?:id_token|access_token|refresh_token|[?&]code)=", decoded, re.I
            ):
                return False
            token = os.getenv("CORANTO_CLI_RUNNER_TOKEN")
            if token and token in decoded:
                return False
            host = p.hostname or ""
            if self.engine == "codex":
                return host == "auth.openai.com" and p.path == "/codex/device"
            if self.engine == "agy":
                return host == "accounts.google.com" and "oauth" in p.path
            if self.engine == "grok_build":
                if self.mode == "oauth":
                    return host == "auth.x.ai" and p.path == "/oauth2/authorize"
                return host == "accounts.x.ai" and p.path == "/oauth2/device"
            return (
                host == self.enterprise
                or any(
                    host == d or host.endswith("." + d)
                    for d in ("codebuddy.ai", "codebuddy.cn", "tencent.com", "qq.com")
                )
            ) and ("auth" in url.lower() or "login" in url.lower() or bool(parse_qsl(p.query)))
        except ValueError:
            return False

    async def navigate_agy(self, key, number):
        menu = next((options for options in AGY_MENUS if self.selection in options), None)
        if menu is None:
            raise RunnerError("CLI_INPUT_REJECTED")
        target = menu[int(number) - 1] if number else menu[1 - menu.index(self.selection)]
        if self.selection != target:
            self.menu_changed.clear()
            os.write(self.master, KEYS[key or ("up" if number == "1" else "down")])
            # 等原生终端确认移动后再返回或提交，避免连续按键使用上次的选中项。
            try:
                await asyncio.wait_for(self.menu_changed.wait(), timeout=3)
            except TimeoutError:
                self.finish("failed")
                raise RunnerError("CLI_INPUT_REJECTED") from None
        if self.state != "active" or self.eof or self.selection != target:
            raise RunnerError("CLI_INPUT_REJECTED")
        if number:
            self.stage = "starting"
            self.page = ""
            os.write(self.master, KEYS["enter"])

    async def input(self, key, text):
        denied = RunnerError("CLI_INPUT_REJECTED")
        if (
            self.submitting
            or self.state != "active"
            or self.eof
            or self.proc.poll() is not None
        ):
            raise denied
        if key == "ctrl_c":
            self.finish("closed")
            return
        self.submitting = True
        try:
            if (
                self.agy_terminal
                and self.stage == "menu"
                and (key in {"up", "down"} or text in {"1", "2"})
            ):
                await self.navigate_agy(key, text)
            else:
                await self.send_input(key, text)
        except OSError:
            raise denied from None
        finally:
            self.submitting = False

    async def send_input(self, key, text):
        denied = RunnerError("CLI_INPUT_REJECTED")
        if key and self.stage in {"menu", "trust"} and key in KEYS:
            if self.stage == "trust" and key != "enter":
                raise denied
            if key == "escape" and self.selection in AGY_LOGIN:
                # 根菜单没有上一级，避免 ESC 和下一次方向键合成一个转义序列。
                return
            data = KEYS[key]
            if key in {"enter", "escape"}:
                self.stage = "starting"
        elif (
            text
            and self.stage == "authorize"
            and self.engine == "agy"
            and re.fullmatch(r"[A-Za-z0-9_.~/%+=:-]{1,2048}", text)
        ):
            data = text.encode()
            self.stage = "waiting"
            self.check.set()
        elif text and self.stage == "domain" and len(text) <= 253 and DOMAIN.fullmatch(text):
            self.enterprise = text.lower()
            data = ("https://" + text).encode()
            self.stage = "starting"
        else:
            raise denied
        self.page = ""
        if data and os.write(self.master, data) != len(data):
            raise denied
        if text:
            # TUI 会把同一批次的文本与回车作为一次粘贴，提交键需独立到达。
            await asyncio.sleep(0.08)
            if self.state != "active" or self.eof or self.proc.poll() is not None:
                raise denied
            self.page = ""
            os.write(self.master, KEYS["enter"])

    async def callback(self, url):
        if (
            self.state != "active"
            or self.mode not in {"callback", "oauth"}
            or self.proc.poll() is not None
        ):
            raise RunnerError("CALLBACK_PORT_NOT_OWNED")
        status = await replay(self.proc.pid, url)
        self.check.set()
        return {"ok": True, "status_code": status}

    def finish(self, state):
        if self.state != "active":
            return
        self.state = state
        self.stack.close()
        self.agy_terminal = None
        self.menu_changed.set()
        self.page = ""
        self.emit("status", {"status": state})
        self.check.set()

    async def monitor(self):
        try:
            async with asyncio.timeout(TTL):
                while self.state == "active":
                    with suppress(TimeoutError):
                        await asyncio.wait_for(self.check.wait(), timeout=3)
                    self.check.clear()
                    if self.state != "active":
                        break
                    exited = self.eof or self.proc.poll() is not None
                    if exited or self.prompt or self.stage == "waiting":
                        if await is_authenticated(self.engine, self.run, self.home, self.env):
                            self.finish("authenticated")
                        elif exited:
                            self.finish("failed")
        except TimeoutError:
            self.finish("expired")
        except (OSError, RunnerError):
            self.finish("failed")
        finally:
            self.finish("closed")

    async def events(self, cursor):
        while True:
            self.changed.clear()
            for seq, frame in list(self.buffer):
                if seq > cursor:
                    cursor = seq
                    yield frame
            if self.state != "active":
                return
            try:
                await asyncio.wait_for(self.changed.wait(), 15)
            except TimeoutError:
                yield b"event: heartbeat\ndata: {}\n\n"


def reap(proc):
    with suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()


class AuthSessions:
    def __init__(self):
        self.sessions = {}
        self.lock = asyncio.Lock()

    def sweep(self):
        sweep_stale_staging(
            {
                str(s.provider_id)
                for s in self.sessions.values()
                if s.staged and s.state == "active"
            }
        )

    async def close_provider(self, provider, staged=False):
        for session in list(self.sessions.values()):
            if session.provider_id == provider and session.staged == staged:
                self.remove(session)
                # 等待监控任务回收正在读取凭据的状态探针子进程。
                await asyncio.gather(session.task, return_exceptions=True)

    def remove(self, session):
        self.sessions.pop(session.id, None)
        session.finish("closed")
        session.task.cancel()

    async def start(self, provider, engine, mode, staged=False):
        adapter = ADAPTER_REGISTRY[engine]
        mode = mode or adapter.auth_modes[0]
        try:
            argv = adapter.build_login_command(mode)
        except ValueError:
            raise RunnerError("CLI_INPUT_REJECTED") from None
        async with self.lock:
            if staged:
                self.sweep()
            await self.close_provider(provider, staged)
            if sum(s.state == "active" for s in self.sessions.values()) >= 4:
                raise RunnerError("CLI_RUNNER_BUSY")
            with ExitStack() as stack:
                run, home, env = stack.enter_context(
                    workspace(provider, adapter, staged=staged)
                )
                if await is_authenticated(engine, run, home, env):
                    raise RunnerError("CLI_ALREADY_AUTHENTICATED")
                master, slave = pty.openpty()
                stack.callback(os.close, master)
                try:
                    termios.tcsetwinsize(slave, (32, 500))
                    attrs = termios.tcgetattr(slave)
                    attrs[3] &= ~termios.ECHO
                    termios.tcsetattr(slave, termios.TCSANOW, attrs)
                    login_env = dict(env, TERM="xterm-256color", CI="false")
                    if engine == "agy":
                        login_env.update(
                            SSH_CONNECTION="127.0.0.1 12345 127.0.0.1 22",
                            SSH_TTY=os.ttyname(slave),
                        )
                    proc = subprocess.Popen(
                        [await resolve_binary(engine), *argv[1:]],
                        cwd=run,
                        env=login_env,
                        stdin=slave,
                        stdout=slave,
                        stderr=slave,
                        start_new_session=True,
                        shell=False,
                        umask=0o077,
                    )
                except FileNotFoundError:
                    raise RunnerError("CLI_BINARY_MISSING") from None
                finally:
                    os.close(slave)
                stack.callback(reap, proc)
                os.set_blocking(master, False)
                session = Session(
                    provider, engine, mode, stack, run, home, env, proc, master, staged
                )
                loop = asyncio.get_running_loop()
                loop.add_reader(master, session.read)
                stack.callback(loop.remove_reader, master)
                session.stack = stack.pop_all()
                self.sessions[session.id] = session
                session.task = asyncio.create_task(session.monitor())
                # 给断线浏览器一分钟取回最后一帧，限制已完成会话占用。
                session.task.add_done_callback(
                    lambda _: loop.call_later(60, self.sessions.pop, session.id, None)
                )
                for old in list(self.sessions.values()):
                    if len(self.sessions) <= 12:
                        break
                    if old.state != "active":
                        self.remove(old)
                return session

    def get(self, session_id, provider_id, engine, staged=False):
        session = self.sessions.get(session_id)
        if (
            not session
            or session.provider_id != provider_id
            or session.engine != engine
            or session.staged != staged
        ):
            raise RunnerError("CLI_SESSION_NOT_FOUND")
        return session
