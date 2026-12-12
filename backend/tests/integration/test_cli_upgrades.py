from unittest.mock import AsyncMock

from app.services.ai.cli_runner_client import error
from tests.integration.test_sources import accounts


async def test_admin_upgrade_contract(app, new_client, monkeypatch):
    base = "/api/v1/admin/cli-runner"
    start = base + "/engines/codex/upgrade"
    runner = app.state.cli_runner
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        for suffix in ("/updates", "/upgrades"):
            assert (await member.get(base + suffix)).status_code == 403
            disabled = (await admin.get(base + suffix)).json()
            assert not disabled["enabled"] and not disabled["healthy"] and not disabled["engines"]
        assert (await member.post(start)).status_code == 403
        assert (
            await admin.post(start, headers={"Authorization": "Bearer fixture"})
        ).status_code == 403
        assert (await admin.post(start)).status_code == 503
        assert (await admin.post(start, json={"version": "2.0.0"})).status_code == 422
        assert (await admin.post(start.replace("codex", "unknown"))).status_code == 422
        runner.url = "http://runner"
        request = AsyncMock(side_effect=error("CLI_RUNNER_UNAVAILABLE"))
        monkeypatch.setattr(runner, "request", request)
        offline = (await admin.get(base + "/updates")).json()
        assert (
            offline["enabled"]
            and not offline["healthy"]
            and offline["code"] == "CLI_RUNNER_UNAVAILABLE"
        )
        request.side_effect = None
        request.return_value = {"status": "running"}
        runner.expires = float("inf")
        assert (await admin.post(start)).status_code == 202
        request.assert_awaited_with("/v1/engines/codex/upgrade", method="POST")
        assert runner.expires == 0
        row = {"engine": "codex", "current_version": "1.2.3", "upgrade": {"status": "succeeded"}}
        request.return_value = {"engines": [row]}
        runner.cached = {"engines": [{"engine": "codex", "version": "1.0.0"}]}
        runner.expires = float("inf")
        result = await admin.get(base + "/upgrades")
        assert result.json()["engines"][0]["current_version"] == "1.2.3"
        request.assert_awaited_with("/v1/engines/upgrades")
        assert runner.expires == 0
        assert (await admin.get(base + "/updates?refresh=true")).json()["healthy"]
        request.assert_awaited_with("/v1/engines/updates?refresh=true")
