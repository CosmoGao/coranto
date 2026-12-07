import io
import json
import os
import stat
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from coranto_cli.config import ConfigStore, Profile
from coranto_cli.main import main

KEY = "crk_a1b2c3d4_example_fixture"
OTHER_KEY = "crk_f00dcafe_second_fixture"
SERVER = "https://coranto.example.test"


@pytest.fixture(autouse=True)
def config_environment(tmp_path, monkeypatch):
    for name in (
        "CORANTO_CONFIG",
        "CORANTO_PROFILE",
        "CORANTO_SERVER",
        "CORANTO_API_KEY",
        "CORANTO_ALLOW_INSECURE_HTTP",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))


def test_profiles_are_atomic_private_and_masked(tmp_path, monkeypatch, capsys):
    path = tmp_path / "coranto" / "config.json"
    monkeypatch.setattr("sys.stdin", io.StringIO(KEY + "\n"))
    assert (
        main(
            [
                "--profile",
                "work",
                "config",
                "set",
                "--server",
                SERVER,
                "--api-key-stdin",
                "-o",
                "json",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["api_key"] == "crk_a1b2c3d4…"
    stored = json.loads(path.read_text())
    assert stored["profiles"]["work"]["api_key"] == KEY
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert not list(path.parent.glob(".coranto-*"))

    monkeypatch.setattr("getpass.getpass", lambda _prompt: OTHER_KEY)
    assert main(["config", "--profile", "personal", "set", "--server", SERVER]) == 0
    capsys.readouterr()
    assert main(["config", "show", "--profile", "work"]) == 0
    shown = capsys.readouterr().out
    assert "crk_a1b2c3d4…" in shown and KEY not in shown and OTHER_KEY not in shown
    monkeypatch.setenv("CORANTO_PROFILE", "work")
    assert main(["config", "clear", "-o", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"profile": "work", "cleared": True}
    assert sorted(json.loads(path.read_text())["profiles"]) == ["personal"]


def test_parallel_updates_keep_distinct_profiles(tmp_path):
    store = ConfigStore(tmp_path / "config.json")
    with ThreadPoolExecutor(max_workers=4) as threads:
        list(threads.map(lambda index: store.set(str(index), Profile(SERVER, KEY)), range(8)))
    assert set(json.loads(store.path.read_text())["profiles"]) == {str(i) for i in range(8)}


def test_precedence_and_explicit_config(tmp_path, monkeypatch, capsys):
    path = tmp_path / "custom.json"
    ConfigStore(path).set("work", Profile(SERVER, KEY))
    monkeypatch.setenv("CORANTO_CONFIG", str(tmp_path / "unused.json"))
    monkeypatch.setenv("CORANTO_PROFILE", "unused")
    monkeypatch.setenv("CORANTO_SERVER", "https://env.example.test")
    monkeypatch.setenv("CORANTO_API_KEY", OTHER_KEY)

    def serve(request):
        assert request.url.host == "flag.example.test"
        assert request.url.path == "/prefix/api/v1/auth/me"
        assert request.headers["Authorization"] == f"Bearer {OTHER_KEY}"
        return httpx.Response(200, json={"role": "member"})

    args = [
        "--config",
        str(path),
        "--server",
        "https://flag.example.test/prefix/",
        "whoami",
        "--output",
        "json",
        "--profile",
        "work",
    ]
    assert main(args, transport=httpx.MockTransport(serve)) == 0
    assert json.loads(capsys.readouterr().out) == {"role": "member"}
    monkeypatch.delenv("CORANTO_API_KEY")
    monkeypatch.setenv("CORANTO_CONFIG", str(path))
    assert main(["config", "show", "--profile", "work", "-o", "json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown == {
        "profile": "work",
        "server": "https://env.example.test",
        "api_key": "crk_a1b2c3d4…",
    }


@pytest.mark.parametrize("loopback", ["localhost", "127.0.0.2", "[::1]"])
def test_cleartext_loopback_without_override(loopback, monkeypatch, capsys):
    monkeypatch.setenv("CORANTO_API_KEY", KEY)
    transport = httpx.MockTransport(lambda _request: httpx.Response(200, json={"role": "member"}))
    assert (
        main(["whoami", "--server", f"http://{loopback}:8080", "-o", "json"], transport=transport)
        == 0
    )
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("override", [None, "flag", "env"])
def test_cleartext_requires_explicit_override(override, monkeypatch, capsys):
    monkeypatch.setenv("CORANTO_API_KEY", KEY)
    args = ["whoami", "--server", "http://coranto.example.test", "--output", "json"]
    if override == "flag":
        args += ["--allow-insecure-http"]
    if override == "env":
        monkeypatch.setenv("CORANTO_ALLOW_INSECURE_HTTP", "1")
    calls = []

    def serve(request):
        calls.append(request.url.scheme)
        return httpx.Response(200, json={"role": "member"})

    status = main(args, transport=httpx.MockTransport(serve))
    output = capsys.readouterr()
    assert KEY not in output.out + output.err
    if override:
        assert status == 0 and calls == ["http"]
        assert json.loads(output.out) == {"role": "member"}
        assert "Warning" in output.err
    else:
        assert status == 2 and not calls and not output.out
        assert "--allow-insecure-http" in output.err


@pytest.mark.parametrize(
    "server",
    [
        "ftp://host.test",
        "https://key@host.test",
        "https://host.test?q=token",
        "https://",
        "http://localhost.evil.test",
    ],
)
def test_invalid_or_non_loopback_server_does_not_send_key(server, monkeypatch, capsys):
    monkeypatch.setenv("CORANTO_API_KEY", KEY)

    def unexpected(_request):
        pytest.fail("The CLI made a request before validating the server address.")

    assert main(["whoami", "--server", server], transport=httpx.MockTransport(unexpected)) == 2
    assert KEY not in capsys.readouterr().err
