from math import hypot
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest

from app.core.errors import AppError
from app.core.ssrf import SafeHttpClient
from app.models.providers import EmbeddingProvider
from app.services.ai.embedding_provider import EmbeddingClient
from app.services.ai.quota import Tokens


@pytest.fixture
def embed_client(monkeypatch):
    network = AsyncMock(spec=SafeHttpClient)
    monkeypatch.setattr(SafeHttpClient, "for_provider", lambda _: network)
    quota = AsyncMock()
    client = EmbeddingClient(
        EmbeddingProvider(
            id=uuid4(), base_url="https://fixture.example/v1/", embedding_model="vectors"
        ),
        None,
        quota,
    )
    return client, network, quota


async def test_dimensions_fallback_audits_both_attempts_and_normalizes(embed_client):
    client, network, quota = embed_client
    network.request.side_effect = [
        httpx.Response(400, json={"error": {"param": "dimensions"}}),
        httpx.Response(
            200,
            json={
                "data": [{"embedding": [3.0, 4.0] + [0.0] * 1534}],
                "usage": {"prompt_tokens": 12, "total_tokens": 12},
            },
        ),
    ]
    user_id, article_id, source_id = uuid4(), uuid4(), uuid4()
    vector = await client.embed("科技简报", user_id, article_id, source_id=source_id)
    assert len(vector) == 1536
    assert vector[:2] == pytest.approx([0.6, 0.8])
    assert hypot(*vector) == pytest.approx(1)
    first, second = network.request.await_args_list
    assert first.args == second.args == ("POST", "https://fixture.example/v1/embeddings")
    assert first.kwargs["json"] == {"model": "vectors", "input": "科技简报", "dimensions": 1536}
    assert second.kwargs["json"] == {"model": "vectors", "input": "科技简报"}
    assert network.max_redirects == 0
    assert quota.reserve.await_count == 2
    assert [call.args[2:4] for call in quota.finish.await_args_list] == [
        ("error", Tokens()),
        ("ok", Tokens(12, 0, 12)),
    ]
    charge = quota.finish.await_args.args[0]
    assert charge.provider_id is None and charge.embedding_provider_id == client.provider.id
    assert (charge.task_type, charge.model_tier) == ("embed", "embedding")
    assert (charge.user_id, charge.article_id, charge.source_id) == (user_id, article_id, source_id)


@pytest.mark.parametrize(
    ("vector", "code"),
    [
        ([1.0], "EMBEDDING_DIMENSION_MISMATCH"),
        ([0.0] * 1536, "INVALID_MODEL_OUTPUT"),
        ([True] * 1536, "INVALID_MODEL_OUTPUT"),
        (["1.0"] * 1536, "INVALID_MODEL_OUTPUT"),
    ],
)
async def test_invalid_vectors_are_audited_but_never_returned(embed_client, vector, code):
    client, network, quota = embed_client
    network.request.return_value = httpx.Response(200, json={"data": [{"embedding": vector}]})
    with pytest.raises(AppError) as failure:
        await client.embed("fixture", None)
    assert failure.value.code == code
    assert quota.finish.await_args.args[2] == "error"
    assert quota.finish.await_args.args[3].total > 0


async def test_quota_block_happens_before_outbound_request(embed_client):
    client, network, quota = embed_client
    quota.reserve.side_effect = AppError(429, "QUOTA_EXCEEDED", "配额不足")
    with pytest.raises(AppError) as failure:
        await client.embed("fixture", None)
    assert failure.value.status == 429
    network.request.assert_not_awaited()
    quota.finish.assert_not_awaited()
