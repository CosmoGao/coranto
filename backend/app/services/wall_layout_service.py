from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.reader import Tag
from app.models.sources import Source
from app.models.wall import UserWallLayout
from app.schemas.wall import SourceFeedWidget, TagFeedWidget, WallLayoutConfig, WallLayoutView
from app.services.source_service import source_rows


def default_layout() -> WallLayoutView:
    layout = WallLayoutConfig.model_validate(
        {
            "presentation": {},
            "widgets": [
                {"id": "w-overview", "type": "overview", "span": "full", "config": {}},
                {"id": "w-clusters", "type": "clusters", "span": "wide", "config": {}},
                {"id": "w-stream", "type": "stream", "span": "narrow", "config": {}},
                {"id": "w-columns", "type": "columns", "span": "wide", "config": {}},
                {"id": "w-trends", "type": "trends", "span": "narrow", "config": {}},
                {"id": "w-health", "type": "source_health", "span": "narrow", "config": {}},
            ],
        }
    )
    return WallLayoutView.model_validate({**layout.model_dump(), "is_default": True})


async def _valid_references(db: AsyncSession, user_id: UUID, layout: WallLayoutConfig):
    tag_ids = {
        tag_id
        for widget in layout.widgets
        if isinstance(widget, TagFeedWidget)
        for tag_id in widget.config.tag_ids
    }
    source_ids = {
        source_id
        for widget in layout.widgets
        if isinstance(widget, SourceFeedWidget)
        for source_id in widget.config.source_ids
    }
    tags = sources = ()
    if tag_ids:
        tags = await db.scalars(select(Tag.id).where(Tag.user_id == user_id, Tag.id.in_(tag_ids)))
    if source_ids:
        sources = await db.scalars(
            source_rows(user_id).with_only_columns(Source.id).where(Source.id.in_(source_ids))
        )
    return {"tag_ids": set(tags), "source_ids": set(sources)}


async def _resolve_references(
    db: AsyncSession, user_id: UUID, layout: WallLayoutConfig, *, saving: bool = False
) -> WallLayoutView:
    visible = await _valid_references(db, user_id, layout)
    data = layout.model_dump()
    errors = {}
    for index, widget in enumerate(data["widgets"]):
        for field, valid_ids in visible.items():
            if field not in widget["config"]:
                continue
            original = widget["config"][field]
            remaining = [ref for ref in original if ref in valid_ids]
            if len(remaining) != len(original):
                errors[f"widgets.{index}.config.{field}"] = (
                    "请选择当前账号下可用的标签或已订阅信息源。"
                )
                widget["config"][field] = remaining
                widget["stale_refs_pruned"] = True
    if saving and errors:
        raise AppError(
            422, "VALIDATION_ERROR", "布局包含不可用的引用。", details={"fields": errors}
        )
    return WallLayoutView.model_validate({**data, "is_default": False})


async def get_layout(db: AsyncSession, user_id: UUID) -> WallLayoutView:
    record = await db.get(UserWallLayout, user_id)
    if record is None:
        return default_layout()
    return await _resolve_references(
        db, user_id, WallLayoutConfig.model_validate(record.config_json)
    )


async def save_layout(db: AsyncSession, user_id: UUID, layout: WallLayoutConfig) -> WallLayoutView:
    view = await _resolve_references(db, user_id, layout, saving=True)
    statement = insert(UserWallLayout).values(
        user_id=user_id,
        schema_version=layout.schema_version,
        config_json=layout.model_dump(mode="json"),
    )
    await db.execute(
        statement.on_conflict_do_update(
            index_elements=[UserWallLayout.user_id],
            set_={
                "schema_version": statement.excluded.schema_version,
                "config_json": statement.excluded.config_json,
                "updated_at": func.now(),
            },
        )
    )
    await db.commit()
    return view


async def reset_layout(db: AsyncSession, user_id: UUID) -> WallLayoutView:
    await db.execute(delete(UserWallLayout).where(UserWallLayout.user_id == user_id))
    await db.commit()
    return default_layout()
