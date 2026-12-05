import json
import re
from dataclasses import dataclass
from pathlib import Path

BUILD_INFO_PATH = Path("/app/buildinfo.json")
RELEASE_TAG = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
SAFE_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}")
COMMIT_SHA = re.compile(r"[0-9a-fA-F]{7,40}")


@dataclass(frozen=True)
class BuildInfo:
    version: str = "dev"
    commit: str = ""


def normalize_build_info(raw_version: object, raw_commit: object) -> BuildInfo:
    version = "dev"
    if isinstance(raw_version, str) and (
        RELEASE_TAG.fullmatch(raw_version)
        or (
            SAFE_VERSION.fullmatch(raw_version)
            and ".." not in raw_version
            and raw_version.lower() != "unknown"
        )
    ):
        version = raw_version

    commit = ""
    if isinstance(raw_commit, str) and COMMIT_SHA.fullmatch(raw_commit):
        commit = raw_commit[:7].lower()
    return BuildInfo(version, commit)


def get_build_info(path: Path | str = BUILD_INFO_PATH) -> BuildInfo:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return BuildInfo()
    if not isinstance(data, dict):
        return BuildInfo()
    return normalize_build_info(data.get("version"), data.get("commit"))
