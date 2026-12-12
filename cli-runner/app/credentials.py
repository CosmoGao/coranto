from pathlib import Path


def credential_dir(engine, home):
    if engine == "codebuddy":
        return home / ".local/share/CodeBuddyExtension/Data/Public/auth"
    return home / (".codex" if engine == "codex" else ".grok")


def account_files(directory):
    return sorted(
        path
        for path in directory.glob("*.info")
        if path.is_file()
        and path.stat().st_size
        and not path.with_suffix(".info.logged-out").exists()
    )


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
    if revision and revision == auth_revision(config, engine):
        (config / ".coranto-rejected-auth").write_text(revision)
