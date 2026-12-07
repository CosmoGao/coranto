import json
import os
import re
import stat
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass, field
from ipaddress import ip_address
from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx

API_KEY = re.compile(r"crk_[a-zA-Z0-9_-]{1,256}")
KEY_PREFIX = re.compile(r"crk_[0-9a-f]{8}_(?=.)")
NO_FOLLOW = getattr(os, "O_NOFOLLOW", 0)


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Profile:
    server: str | None = None
    api_key: str | None = field(default=None, repr=False)


def profile_name(args) -> str:
    name = getattr(args, "profile", None) or os.getenv("CORANTO_PROFILE") or "default"
    if not name.strip() or not name.isprintable():
        raise ConfigError("Use a nonempty profile name with printable characters.")
    return name


def config_path(args) -> Path:
    path = getattr(args, "config", None) or os.getenv("CORANTO_CONFIG")
    if path:
        return Path(path).expanduser()
    root = os.getenv("XDG_CONFIG_HOME") or "~/.config"
    return Path(root).expanduser() / "coranto" / "config.json"


def mask_key(key: str | None) -> str | None:
    if key is None:
        return None
    prefix = KEY_PREFIX.match(key)
    return prefix[0][:12] + "…" if prefix else "crk_…"


def validate_key(key: str | None) -> str:
    if not key:
        raise ConfigError("Set CORANTO_API_KEY or run 'coranto config set'.")
    if not API_KEY.fullmatch(key):
        raise ConfigError("Invalid API key format. Use a Coranto user API key.")
    return key


def server_url(value: str | None) -> httpx.URL:
    if not value:
        raise ConfigError("Set --server, CORANTO_SERVER or a profile server.")
    try:
        if any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError
        url = httpx.URL(value)
        authority = value.partition("://")[2].split("/", 1)[0]
        if (
            url.scheme not in {"http", "https"}
            or not url.host
            or "@" in authority
            or "?" in value
            or "#" in value
        ):
            raise ValueError
        return url
    except (ValueError, httpx.InvalidURL):
        raise ConfigError(
            "Use an http:// or https:// server URL without credentials, query or fragment."
        ) from None


def insecure_http(url: httpx.URL) -> bool:
    if url.scheme == "https" or url.host == "localhost":
        return False
    try:
        return not ip_address(url.host).is_loopback
    except ValueError:
        return True


def check_http(url: httpx.URL, args) -> bool:
    if not insecure_http(url):
        return False
    if (
        getattr(args, "allow_insecure_http", False)
        or os.getenv("CORANTO_ALLOW_INSECURE_HTTP") == "1"
    ):
        return True
    raise ConfigError(
        "Use HTTPS outside loopback, or explicitly enable HTTP with --allow-insecure-http "
        "or CORANTO_ALLOW_INSECURE_HTTP=1."
    )


class ConfigStore:
    def __init__(self, path: Path):
        self.path = path

    def _read(self) -> dict[str, Profile]:
        try:
            fd = os.open(self.path, os.O_RDONLY | NO_FOLLOW | getattr(os, "O_NONBLOCK", 0))
        except FileNotFoundError:
            return {}
        with os.fdopen(fd, encoding="utf-8") as file:
            mode = os.fstat(file.fileno()).st_mode
            if not stat.S_ISREG(mode):
                raise ConfigError("The config path must be a regular file.")
            if os.name == "posix" and stat.S_IMODE(mode) & 0o077:
                raise ConfigError("Set the config file permissions to 0600.")
            try:
                raw = json.load(file)["profiles"]
                if not isinstance(raw, dict):
                    raise ValueError
                profiles = {name: Profile(**value) for name, value in raw.items()}
                for profile in profiles.values():
                    if any(
                        value is not None and not isinstance(value, str)
                        for value in (profile.server, profile.api_key)
                    ):
                        raise ValueError
            except (KeyError, TypeError, ValueError):
                raise ConfigError("The config file is invalid.") from None
        return profiles

    def get(self, name: str) -> Profile:
        return self._read().get(name, Profile())

    @contextmanager
    def _lock(self):
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        fd = os.open(
            self.path.with_name(self.path.name + ".lock"), os.O_CREAT | os.O_RDWR | NO_FOLLOW, 0o600
        )
        try:
            if os.name == "nt":
                from msvcrt import LK_LOCK, locking

                locking(fd, LK_LOCK, 1)
            else:
                from fcntl import LOCK_EX, flock

                flock(fd, LOCK_EX)
            yield
        finally:
            os.close(fd)

    def _write(self, profiles: dict[str, Profile]) -> None:
        tmp = None
        try:
            with NamedTemporaryFile(
                dir=self.path.parent, prefix=".coranto-", delete=False, mode="w", encoding="utf-8"
            ) as file:
                tmp = Path(file.name)
                tmp.chmod(0o600)
                json.dump(
                    {"profiles": {name: asdict(value) for name, value in profiles.items()}},
                    file,
                    ensure_ascii=False,
                    indent=2,
                )
                file.write("\n")
                file.flush()
                os.fsync(file.fileno())
            os.replace(tmp, self.path)
        finally:
            if tmp is not None:
                with suppress(FileNotFoundError):
                    tmp.unlink()

    def set(self, name: str, profile: Profile) -> None:
        with self._lock():
            profiles = self._read()
            profiles[name] = profile
            self._write(profiles)

    def clear(self, name: str) -> bool:
        with self._lock():
            profiles = self._read()
            if profiles.pop(name, None) is None:
                return False
            self._write(profiles)
            return True


def effective_profile(args, store: ConfigStore, name: str) -> Profile:
    configured = Profile(
        getattr(args, "server", None) or os.getenv("CORANTO_SERVER") or None,
        os.getenv("CORANTO_API_KEY") or None,
    )
    if configured.server and configured.api_key:
        return configured
    profile = store.get(name)
    return Profile(configured.server or profile.server, configured.api_key or profile.api_key)
