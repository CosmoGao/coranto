import json
from pathlib import Path

import pytest

from app.core.buildinfo import BUILD_INFO_PATH, BuildInfo, get_build_info, normalize_build_info


@pytest.mark.parametrize(
    "version", ["v0.1.0", "v12345678901234567890123456789012.1.0", "main", "dev", "build_1.2-test"]
)
def test_valid_versions_and_short_commit(version):
    assert normalize_build_info(version, "1A2B3C4" + "D" * 33) == BuildInfo(version, "1a2b3c4")


@pytest.mark.parametrize(
    "version",
    [
        None,
        1,
        "",
        "Unknown",
        "../../build/path",
        "main..old",
        "build\\path",
        "main ",
        "main\n",
        "main\x00",
        "a" * 33,
    ],
)
def test_invalid_versions_fall_back_to_dev(version):
    assert normalize_build_info(version, "abcdef0") == BuildInfo("dev", "abcdef0")


@pytest.mark.parametrize(
    "commit", [None, 1234567, "", "unknown", "abcdef", "g123456", "abcdef0\n", "0" * 41, "/app/git"]
)
def test_invalid_commits_are_dropped(commit):
    assert normalize_build_info("main", commit) == BuildInfo("main", "")


def test_reads_build_info_file(tmp_path):
    assert BUILD_INFO_PATH == Path("/app/buildinfo.json")
    path = tmp_path / BUILD_INFO_PATH.name
    path.write_text(
        json.dumps({"version": "v0.1.0", "commit": "ABCD1234", "build_path": "/home/builder"}),
        encoding="utf-8",
    )
    assert get_build_info(path) == BuildInfo("v0.1.0", "abcd123")


@pytest.mark.parametrize("data", [b"not json", b"\xff", b"[]", b"null", b'{"commit": 123}'])
def test_invalid_build_info_files_fall_back_to_dev(tmp_path, data):
    path = tmp_path / BUILD_INFO_PATH.name
    path.write_bytes(data)
    assert get_build_info(path) == BuildInfo()


def test_missing_or_unreadable_build_info_falls_back_to_dev(tmp_path):
    assert get_build_info(tmp_path / BUILD_INFO_PATH.name) == BuildInfo()
    assert get_build_info(tmp_path) == BuildInfo()
