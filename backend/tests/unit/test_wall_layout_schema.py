from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.wall import WallLayoutConfig


def widget(kind="overview", config=None, **fields):
    return {"id": "widget", "type": kind, "span": "full", "config": config or {}, **fields}


@pytest.mark.parametrize(
    "values",
    [
        {"schema_version": True},
        {"presentation": {"show_clock": "false"}},
        {"presentation": {"refresh_interval_seconds": 15.0}},
        {"presentation": {"refresh_interval_seconds": 45}},
        {"presentation": {"density": "wide"}},
        {"widgets": []},
        {"widgets": [widget(), widget()]},
        {"widgets": [widget(id=f"item-{index}") for index in range(13)]},
        {"widgets": [widget(id="坏-id")]},
        {"widgets": [widget(title="x" * 65)]},
        {"widgets": [widget(visible=False)]},
        {"widgets": [widget(span="medium")]},
        {"widgets": [widget(stale_refs_pruned=True)]},
        {"widgets": [widget(config={"limit": 3})]},
        {"widgets": [widget("columns", {"limit_per_col": "6"})]},
        {"widgets": [widget("clusters", {"window": "12h"})]},
        {"widgets": [widget("stream", {"limit": 21})]},
        {"widgets": [widget("trends", {"view": "map"})]},
        {"widgets": [widget("source_health", {"unhealthy_only": 1})]},
        {"widgets": [widget("tag_feed", {"tag_ids": [str(uuid4())] * 11})]},
        {"widgets": [widget("tag_feed", {"tag_ids": [], "source_ids": [str(uuid4())]})]},
        {"widgets": [widget("source_feed", {"source_ids": [str(uuid4())], "tag_mode": "and"})]},
        {
            "widgets": [
                widget("source_feed", {"source_ids": [str(uuid4())], "min_importance": True})
            ]
        },
        {"user_id": str(uuid4())},
    ],
)
def test_layout_rejects_invalid_or_unknown_fields(values):
    with pytest.raises(ValidationError):
        WallLayoutConfig.model_validate({"presentation": {}, "widgets": [widget()]} | values)
