import asyncio
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from pydantic import BaseModel, SecretStr
from sqlalchemy import select

from app.core.errors import AppError
from app.models.providers import LLMUsageLog
from app.services.ai.cli_runner_client import CLIRunnerClient, error
from app.services.ai.embedding_provider import EmbeddingClient, default_embedding_provider
from app.services.ai.provider import LLMClient, default_provider
from app.services.ai.quota import Quota
from tests.integration.test_reader import PROVIDERS, configure_embedding
from tests.integration.test_reader import model_server as model_server
from tests.integration.test_sources import accounts


class Answer(BaseModel):
    title: str


async def test_cli_routes_quota_and_independent_vectors(
    app, new_client, monkeypatch, model_server, cli_runner_url
):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        capabilities = "/api/v1/admin/cli-runner/capabilities"
        assert (await member.get(capabilities)).status_code == 403
        assert (await admin.get(capabilities)).json() == {
            "enabled": False,
            "healthy": False,
            "max_concurrency": None,
            "engines": [],
        }
        common = {"light_model": "fixture-light", "reasoning_model": "fixture-reasoning"}
        http = await configure_embedding(
            admin, model_server, name="vectors", embedding_model="fixture-vector"
        )
        native = {
            **common,
            "name": "native",
            "provider_type": "cli_native",
            "cli_engine": "grok_build",
            "reasoning_model": "stream",
            "reasoning_thinking_mode": "on",
            "reasoning_reasoning_effort": "high",
            "is_default": True,
            "light_thinking_mode": "on",
            "light_reasoning_effort": "high",
            "cli_config": {"daily_call_limit": 4},
        }
        response = await admin.post(PROVIDERS, json=native)
        assert response.status_code == 201, response.text
        saved = response.json()
        assert saved["base_url"] == "" and "embedding_provider_name" not in saved
        async with app.state.sessions() as db:
            provider = await default_provider(db)
            assert provider.id == UUID(saved["id"])
            binding = await default_embedding_provider(db)
            assert binding.id == UUID(http["id"])
        client = LLMClient(
            provider, app.state.settings, Quota(app.state.sessions, app.state.settings)
        )
        vector = await EmbeddingClient(binding, app.state.settings, client.quota).embed(
            "向量输入", None
        )
        assert (
            len(vector) == 1536 and model_server.embedding_requests[-1]["model"] == "fixture-vector"
        )
        charge = client.charge("enrich", None)
        with pytest.raises(AppError, match="尚未启用") as unavailable:
            await client.probe(None)
        assert unavailable.value.code == "CLI_RUNNER_DISABLED"
        run = AsyncMock(
            side_effect=[
                {"content": "{}"},
                {
                    "structured_output": {"title": "标题"},
                    "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
                },
            ]
        )
        monkeypatch.setattr(CLIRunnerClient, "request", run)
        result = await client.structured(
            charge, [{"role": "user", "content": "摘要"}], Answer, max_tokens=50
        )
        assert result.title == "标题" and run.await_count == 2
        assert run.await_args.args[1]["effort"] == "high"

        settings = app.state.settings.model_copy(
            update={
                "coranto_cli_runner_url": cli_runner_url,
                "coranto_cli_runner_token": SecretStr("fixture"),
            }
        )
        client = LLMClient(provider, settings, Quota(app.state.sessions, settings))

        async def report():
            return "".join(
                [
                    part
                    async for part in client.stream_text(
                        client.charge("report_direct", None, tier="reasoning"),
                        [{"role": "user", "content": "fixture prompt"}],
                        prompt_estimate=80,
                        max_tokens=80,
                    )
                ]
            )

        results = await asyncio.gather(report(), report(), return_exceptions=True)
        assert "one [已隐藏] two" in results
        assert any(
            isinstance(r, AppError) and r.code == "PROVIDER_CALL_LIMIT_EXCEEDED" for r in results
        )
        async with app.state.sessions() as db:
            logs = (
                await db.scalars(select(LLMUsageLog).where(LLMUsageLog.provider_id == provider.id))
            ).all()
            assert sorted(row.status for row in logs) == [
                "error",
                "error",
                "ok",
                "ok",
                "quota_blocked",
            ]
            assert any(row.total_tokens == 7 and row.latency_ms is not None for row in logs)
            report_log = next(
                row for row in logs if row.task_type == "report_direct" and row.status == "ok"
            )
            assert (
                report_log.prompt_tokens,
                report_log.completion_tokens,
                report_log.total_tokens,
            ) == (8, 3, 11)
        probe = await admin.patch(
            PROVIDERS + "/" + saved["id"], json={"embedding_provider_id": saved["id"]}
        )
        assert probe.status_code == 422
        await admin.delete("/api/v1/admin/embedding-providers/" + http["id"])
        async with app.state.sessions() as db:
            assert await default_embedding_provider(db) is None
            assert (await default_provider(db)).id == provider.id


async def test_admin_cli_runner_capabilities_max_concurrency(
    app, new_client, monkeypatch, cli_runner_url
):
    endpoint = "/api/v1/admin/cli-runner/capabilities"
    runner = app.state.cli_runner
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        assert (await member.get(endpoint)).status_code == 403
        assert (await admin.get(endpoint)).json() == {
            "enabled": False,
            "healthy": False,
            "max_concurrency": None,
            "engines": [],
        }

        runner.url = cli_runner_url
        runner.token = SecretStr("fixture")
        runner.invalidate_capabilities()
        live = (await admin.get(endpoint)).json()
        assert live["enabled"] is True and live["healthy"] is True
        assert live["max_concurrency"] == 2
        assert {row["engine"] for row in live["engines"]} == {
            "codex",
            "agy",
            "codebuddy",
            "grok_build",
        }

        mock_request = AsyncMock()
        monkeypatch.setattr(runner, "request", mock_request)

        runner.invalidate_capabilities()
        mock_request.return_value = {"max_concurrency": 5, "engines": []}
        assert (await admin.get(endpoint)).json() == {
            "enabled": True,
            "healthy": True,
            "max_concurrency": 5,
            "engines": [],
        }

        # 旧版 Runner 缺少 max_concurrency 或返回非法值时兼容降级为 null。
        for payload in (
            {"engines": []},
            {"max_concurrency": 0, "engines": []},
            {"max_concurrency": -1, "engines": []},
            {"max_concurrency": True, "engines": []},
            {"max_concurrency": "4", "engines": []},
        ):
            runner.invalidate_capabilities()
            mock_request.return_value = payload
            body = (await admin.get(endpoint)).json()
            assert body == {
                "enabled": True,
                "healthy": True,
                "max_concurrency": None,
                "engines": [],
            }

        runner.invalidate_capabilities()
        mock_request.side_effect = error("CLI_RUNNER_UNAVAILABLE")
        assert (await admin.get(endpoint)).json() == {
            "enabled": True,
            "healthy": False,
            "max_concurrency": None,
            "engines": [],
            "code": "CLI_RUNNER_UNAVAILABLE",
        }
