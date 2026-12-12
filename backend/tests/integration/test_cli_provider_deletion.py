import asyncio

import pytest
from pydantic import SecretStr

from app.core.errors import AppError
from tests.integration.test_accounts import setup
from tests.integration.test_reader import PROVIDERS, USAGE


@pytest.fixture
async def runner(app, cli_runner_url):
    client = app.state.cli_runner
    client.url = cli_runner_url
    client.token = SecretStr("fixture")
    return client


async def start_login(admin, name, engine):
    response = await admin.post(
        PROVIDERS,
        json={
            "name": name,
            "provider_type": "cli_native",
            "cli_engine": engine,
            "light_model": "fixture",
            "reasoning_model": "fixture",
        },
    )
    assert response.status_code == 201
    provider_id = response.json()["id"]
    session = await admin.post(f"{PROVIDERS}/{provider_id}/cli-auth/sessions", json={})
    assert session.status_code == 201
    return provider_id, session.json()["session_id"]


@pytest.mark.parametrize("cli_runner_url", ["auth_stub.py"], indirect=True)
async def test_delete_authenticated_cli_retry_and_isolation(
    new_client, runner, cli_runner_url, tmp_path, unused_tcp_port, monkeypatch
):
    async with new_client() as admin:
        assert (await setup(admin)).status_code == 201
        target, session = await start_login(admin, "待删除", "codex")
        other, other_session = await start_login(admin, "保留", "codex")
        homes = tmp_path / "homes"
        for provider_id, session_id in [(target, session), (other, other_session)]:
            (homes / provider_id / "approve").touch()
            async with asyncio.timeout(8):
                events = await admin.get(
                    f"{PROVIDERS}/{provider_id}/cli-auth/sessions/{session_id}/events"
                )
            assert '"authenticated"' in events.text

        path = f"{PROVIDERS}/{target}"
        runner.url = f"http://127.0.0.1:{unused_tcp_port}"
        # 通过管理探针生成一条历史用量，再从管理接口核对删除结果。
        assert (await admin.post(path + "/test")).status_code == 503
        usage = (await admin.get(USAGE)).json()["items"]
        assert len(usage) == 1 and usage[0]["provider_id"] == target
        failed = await admin.delete(path)
        assert failed.status_code == 503
        assert failed.json()["error"]["code"] == "CLI_RUNNER_UNAVAILABLE"
        assert (await admin.get(path)).status_code == 200
        assert (homes / target / ".codex/auth.json").is_file()

        runner.url = cli_runner_url
        # 已执行注销，但应答缺少清理确认。再次删除同一个已清空的 HOME 应可成功。
        request = runner.request

        async def incomplete_reply(*args):
            await request(*args)
            return {}

        with monkeypatch.context() as patch:
            patch.setattr(runner, "request", incomplete_reply)
            failed = await admin.delete(path)
        assert failed.status_code == 502
        assert failed.json()["error"]["code"] == "CLI_CLEANUP_FAILED"
        assert (await admin.get(path)).status_code == 200
        assert not (homes / target).exists()
        assert (await admin.delete(path)).status_code == 204
        assert (await admin.get(path)).status_code == 404
        assert not (homes / target).exists()
        assert (await admin.get(f"{PROVIDERS}/{other}/cli-auth/status")).json()["authenticated"]
        assert (await admin.get(USAGE)).json()["items"] == [{**usage[0], "provider_id": None}]


@pytest.mark.parametrize("cli_runner_url", ["auth_stub.py"], indirect=True)
async def test_delete_closes_active_login_and_serializes_new_login(
    new_client, runner, tmp_path, monkeypatch
):
    async with new_client() as admin:
        assert (await setup(admin)).status_code == 201
        target, session = await start_login(admin, "登录中", "codebuddy")
        path = f"{PROVIDERS}/{target}"
        home = tmp_path / "homes" / target
        binding = f"provider_id={target}&engine=codebuddy"
        async with (
            asyncio.timeout(5),
            runner.auth_events(f"/v1/auth/sessions/{session}/events?{binding}", 0) as chunks,
        ):
            output = bytearray()
            async for chunk in chunks:
                output.extend(chunk)
                if b"event: auth_prompt" in output:
                    break
        port = int((home / "port").read_text())

        logout = runner.logout
        cleaned, commit = asyncio.Event(), asyncio.Event()

        async def hold_after_cleanup(provider_id, engine):
            await logout(provider_id, engine)
            cleaned.set()
            await commit.wait()

        monkeypatch.setattr(runner, "logout", hold_after_cleanup)
        async with asyncio.timeout(8), asyncio.TaskGroup() as group:
            deletion = group.create_task(admin.delete(path))
            await cleaned.wait()
            assert not home.exists()
            # 另一个管理员在 Runner 已清理、数据库尚未提交时尝试登录。
            login = group.create_task(admin.post(path + "/cli-auth/sessions", json={}))
            done, _ = await asyncio.wait({login}, timeout=0.2)
            assert not done
            commit.set()
        assert deletion.result().status_code == 204
        assert login.result().status_code == 404
        assert not home.exists()
        with pytest.raises(ConnectionRefusedError):
            await asyncio.open_connection("127.0.0.1", port)
        with pytest.raises(AppError) as ended:
            await runner.request(f"/v1/auth/sessions/{session}?{binding}", method="DELETE")
        assert ended.value.code == "CLI_SESSION_NOT_FOUND"


@pytest.mark.parametrize("cli_runner_url", ["auth_stub.py"], indirect=True)
@pytest.mark.parametrize("authenticated", [False, True], ids=["signing-in", "signed-in"])
async def test_switch_to_http_retries_with_original_cli(
    new_client, runner, cli_runner_url, tmp_path, unused_tcp_port, authenticated, monkeypatch
):
    async with new_client() as admin:
        assert (await setup(admin)).status_code == 201
        target, session = await start_login(admin, "切换服务", "codex")
        path = f"{PROVIDERS}/{target}"
        home = tmp_path / "homes" / target
        if authenticated:
            (home / "approve").touch()
            async with asyncio.timeout(8):
                events = await admin.get(f"{path}/cli-auth/sessions/{session}/events")
            assert '"authenticated"' in events.text

        original = (await admin.get(path)).json()
        http = {"provider_type": "openai_compatible", "base_url": "https://fixture.example/v1"}
        runner.url = f"http://127.0.0.1:{unused_tcp_port}"
        failed = await admin.patch(path, json=http)
        assert failed.status_code == 503
        assert failed.json()["error"]["code"] == "CLI_RUNNER_UNAVAILABLE"
        assert (await admin.get(path)).json() == original
        assert home.is_dir()

        runner.url = cli_runner_url
        assert (await admin.get(path + "/cli-auth/status")).json()["authenticated"] == authenticated

        async def interrupted(*args, **kwargs):
            assert kwargs["committed"]
            raise AppError(502, "CLI_CLEANUP_FAILED", "清理中断")

        with monkeypatch.context() as patch:
            patch.setattr(runner, "resolve_handoff", interrupted)
            failed = await admin.patch(path, json=http)
        assert failed.status_code == 502 and failed.json()["error"]["code"] == "CLI_HANDOFF_PENDING"
        assert (await admin.get(path)).json()["provider_type"] == "openai_compatible"
        (backup,) = (home.parent / ".handoffs").glob("*.old")
        assert (backup / ".codex/auth.json").is_file() == authenticated
        converted = await admin.patch(path, json=http)
        assert not backup.exists()
        assert converted.status_code == 200
        assert converted.json()["provider_type"] == "openai_compatible"
        assert converted.json()["cli_engine"] is None
        assert not home.exists()
        with pytest.raises(AppError) as ended:
            await runner.request(
                f"/v1/auth/sessions/{session}?provider_id={target}&engine=codex", method="DELETE"
            )
        assert ended.value.code == "CLI_SESSION_NOT_FOUND"
        runner.url = ""
        assert (await admin.delete(path)).status_code == 204
