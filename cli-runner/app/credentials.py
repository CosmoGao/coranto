import os
import stat
import tempfile
from pathlib import Path


def credential_dir(engine, home):
    if engine == "codebuddy":
        return home / ".local/share/CodeBuddyExtension/Data/Public/auth"
    return home / (".codex" if engine == "codex" else ".grok")


def account_files(directory):
    files = []
    for path in directory.glob("*.info"):
        try:
            info = path.stat()
        except FileNotFoundError:
            continue
        if (
            stat.S_ISREG(info.st_mode)
            and info.st_size
            and not path.with_suffix(".info.logged-out").exists()
        ):
            files.append(path)
    return sorted(files)


def auth_revision(config: Path, engine="codex") -> str | None:
    files = account_files(config) if engine == "codebuddy" else [config / "auth.json"]
    parts = []
    for path in files:
        try:
            info = path.stat()
        except FileNotFoundError:
            return None
        if not info.st_size:
            return None
        parts.append(f"{info.st_ino}:{info.st_size}:{info.st_mtime_ns}")
    return "|".join(parts) or None


def rejected_auth(config, engine="codex"):
    try:
        marker = (config / ".coranto-rejected-auth").read_text()
    except FileNotFoundError:
        return False
    return marker == auth_revision(config, engine)


def mark_rejected(config, engine, revision):
    if not revision or revision != auth_revision(config, engine):
        return
    target = config / ".coranto-rejected-auth"
    fd, raw_tmp = tempfile.mkstemp(prefix=".coranto-rejected-auth.", dir=config)
    tmp = Path(raw_tmp)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(revision)
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
