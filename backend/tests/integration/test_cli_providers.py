import asyncio
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from pydantic import BaseModel
from sqlalchemy import select

from app.core.errors import AppError
from app.models.providers import LLMUsageLog
from app.services.ai.cli_runner_client import CLIRunnerClient
from app.services.ai.provider import LLMClient, default_provider, resolve_embedding_provider
from app.services.ai.quota import Quota
from tests.integration.test_reader import PROVIDERS, configure
from tests.integration.test_reader import model_server as model_server
from tests.integration.test_sources import accounts


class Answer(BaseModel):
    title: str


async def test_cli_routes_quota_and_binding(app, new_client, monkeypatch, model_server):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        capabilities = "/api/v1/admin/cli-runner/capabilities"
        assert (await member.get(capabilities)).status_code == 403
        assert (await admin.get(capabilities)).json()["enabled"] is False
        common = {"light_model": "fixture-light", "reasoning_model": "fixture-reasoning"}
        http = await configure(
            admin, model_server, name="vectors", embedding_model="fixture-vector"
        )
        native = {
            **common,
            "name": "native",
            "provider_type": "cli_native",
            "cli_engine": "codex",
            "is_default": True,
            "light_thinking_mode": "on",
            "light_reasoning_effort": "high",
            "embedding_provider_id": http["id"],
            "cli_config": {"daily_call_limit": 4},
        }
        response = await admin.post(PROVIDERS, json=native)
        assert response.status_code == 201, response.text
        saved = response.json()
        assert saved["base_url"] == "" and saved["embedding_provider_name"] == "vectors"
        async with app.state.sessions() as db:
            provider = await default_provider(db)
            assert provider.id == UUID(saved["id"])
            binding = await resolve_embedding_provider(db, provider)
            assert binding.id == UUID(http["id"])
        client = LLMClient(
            provider, app.state.settings, Quota(app.state.sessions, app.state.settings)
        )
        vector = await client.embed("向量输入", None)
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

        async def frames(self, path, payload, stream):
            assert path.endswith("/stream") and stream
            yield {"type": "delta", "text": "报告"}
            yield {"type": "done"}

        monkeypatch.setattr(CLIRunnerClient, "frames", frames)

        async def report():
            return "".join(
                [
                    part
                    async for part in client.stream_text(
                        client.charge("report_direct", None, tier="reasoning"),
                        [],
                        prompt_estimate=8,
                        max_tokens=80,
                    )
                ]
            )

        results = await asyncio.gather(report(), report(), return_exceptions=True)
        assert "报告" in results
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
        probe = await admin.patch(
            PROVIDERS + "/" + saved["id"], json={"embedding_provider_id": saved["id"]}
        )
        assert probe.status_code == 422
        await admin.delete(PROVIDERS + "/" + http["id"])
        async with app.state.sessions() as db:
            assert await resolve_embedding_provider(db, await default_provider(db)) is None
        with pytest.raises(AppError) as missing:
            await client.embed("测试", None)
        assert missing.value.code == "EMBEDDING_NOT_CONFIGURED"
