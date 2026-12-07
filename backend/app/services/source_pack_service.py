from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.errors import AppError
from app.models.accounts import User
from app.models.sharing import SourcePack, SourcePackItem
from app.models.sources import Source, Subscription, SubscriptionGroup
from app.schemas.sharing import (
    PackCreate,
    PackDetail,
    PackPatch,
    PackSourceView,
    PackSubscribe,
    PackSubscribeResult,
    PackView,
)
from app.schemas.sources import Page
from app.services.source_service import (
    commit_conflict,
    live_subscription,
    public_pack_source,
    require_group,
    source_rows,
    subscribe_existing_source,
)


def _can_edit(pack: SourcePack, user: User) -> bool:
    return user.role == "admin" or pack.created_by_user_id == user.id


def _pack_view(pack: SourcePack, user: User, owner_name: str | None, count: int) -> PackView:
    return PackView(
        id=pack.id,
        slug=pack.slug,
        name=pack.name,
        description=pack.description,
        category=pack.category,
        is_official=pack.is_official,
        created_by_user_id=pack.created_by_user_id,
        owner_display_name=owner_name,
        can_edit=_can_edit(pack, user),
        source_count=count,
        created_at=pack.created_at,
        updated_at=pack.updated_at,
    )


def _public_items():
    return (
        select(Source)
        .select_from(SourcePackItem)
        .join(Source, SourcePackItem.source_id == Source.id)
        .where(public_pack_source())
    )


async def list_packs(
    db: AsyncSession, user: User, q: str, category: str, page: int, page_size: int
) -> Page[PackView]:
    filters = []
    if term := q.strip():
        filters.append(
            or_(
                SourcePack.name.icontains(term, autoescape=True),
                SourcePack.description.icontains(term, autoescape=True),
            )
        )
    if category := category.strip():
        filters.append(SourcePack.category == category)
    count = (
        _public_items()
        .with_only_columns(func.count())
        .where(SourcePackItem.pack_id == SourcePack.id)
        .correlate(SourcePack)
        .scalar_subquery()
    )
    total = await db.scalar(select(func.count()).select_from(SourcePack).where(*filters)) or 0
    rows = await db.execute(
        select(SourcePack, User.display_name, count)
        .outerjoin(User, User.id == SourcePack.created_by_user_id)
        .where(*filters)
        .order_by(SourcePack.is_official.desc(), SourcePack.updated_at.desc(), SourcePack.id.desc())
        .limit(page_size)
        .offset((page - 1) * page_size)
    )
    return Page(
        items=[_pack_view(pack, user, owner, size) for pack, owner, size in rows],
        total=total,
        page=page,
        page_size=page_size,
        has_next=page * page_size < total,
    )


async def _get_pack(
    db: AsyncSession, pack_id: UUID, *, lock: bool = False, read: bool = False
) -> SourcePack:
    query = select(SourcePack).where(SourcePack.id == pack_id)
    pack = await db.scalar(query.with_for_update(read=read) if lock else query)
    if pack is None:
        raise AppError(404, "NOT_FOUND", "找不到该共享源包。")
    return pack


async def _detail(db: AsyncSession, user: User, pack: SourcePack) -> PackDetail:
    owner = await db.scalar(select(User.display_name).where(User.id == pack.created_by_user_id))
    rows = await db.execute(
        _public_items()
        .with_only_columns(
            Source.id,
            Source.title,
            Source.source_type,
            Source.site_url,
            Source.feed_url,
            Source.health_status,
            SourcePackItem.note,
            live_subscription(Source.id, user.id).correlate(Source).label("already_subscribed"),
        )
        .where(SourcePackItem.pack_id == pack.id)
        .order_by(SourcePackItem.sort_order, Source.id)
    )
    items = [PackSourceView.model_validate(row) for row in rows.mappings()]
    return PackDetail(**_pack_view(pack, user, owner, len(items)).model_dump(), items=items)


async def get_pack(db: AsyncSession, user: User, pack_id: UUID) -> PackDetail:
    return await _detail(db, user, await _get_pack(db, pack_id))


async def _replace_items(
    db: AsyncSession, user: User, pack: SourcePack, source_ids: list[UUID], notes: dict[UUID, str]
) -> None:
    # 来源和订阅锁保留到事务提交，避免校验后公开范围或订阅状态被并发改变。
    allowed = await db.scalars(
        source_rows(user.id)
        .with_only_columns(Source.id)
        .where(Source.id.in_(source_ids), public_pack_source())
        .order_by(Source.id)
        .with_for_update(read=True, of=(Source, Subscription))
    )
    if set(allowed) != set(source_ids):
        message = "共享源包仅允许包含你已订阅且不含访问凭据的公开信息源。"
        raise AppError(
            422,
            "PRIVATE_SOURCE_FORBIDDEN",
            message,
            details={
                "fields": {"source_ids": message},
            },
        )
    existing = {
        item.source_id: item
        for item in await db.scalars(
            select(SourcePackItem).where(SourcePackItem.pack_id == pack.id)
        )
    }
    for position, source_id in enumerate(dict.fromkeys(source_ids)):
        item = existing.pop(source_id, None)
        if item is None:
            item = SourcePackItem(pack_id=pack.id, source_id=source_id, note="")
            db.add(item)
        item.sort_order = position
        if source_id in notes:
            item.note = notes[source_id]
    for item in existing.values():
        await db.delete(item)


async def save_pack(
    db: AsyncSession, user: User, data: PackCreate | PackPatch, pack_id: UUID | None = None
) -> PackDetail:
    if pack_id is None:
        pack_id = uuid7()
        pack = SourcePack(id=pack_id, slug=f"pack-{pack_id.hex}", created_by_user_id=user.id)
        db.add(pack)
    else:
        pack = await _get_pack(db, pack_id, lock=True)
        if not _can_edit(pack, user):
            raise AppError(403, "FORBIDDEN", "仅作者或管理员可编辑共享源包。")
    changes = data.model_dump(exclude_unset=True, exclude={"source_ids", "notes"})
    if user.role != "admin" and "is_official" in changes:
        if changes["is_official"] != bool(pack.is_official):
            raise AppError(403, "FORBIDDEN", "仅管理员可设置官方推荐。")
        del changes["is_official"]
    for key, value in changes.items():
        setattr(pack, key, value)
    if data.source_ids is not None:
        pack.updated_at = datetime.now(UTC)
        await db.flush()
        await _replace_items(db, user, pack, data.source_ids, data.notes or {})
    await db.flush()
    response = await _detail(db, user, pack)
    await db.commit()
    return response


async def delete_pack(db: AsyncSession, user: User, pack_id: UUID) -> None:
    pack = await _get_pack(db, pack_id, lock=True)
    if not _can_edit(pack, user):
        raise AppError(403, "FORBIDDEN", "仅作者或管理员可删除共享源包。")
    await db.delete(pack)
    await db.commit()


async def _subscription_group(db: AsyncSession, user_id: UUID, data: PackSubscribe) -> UUID | None:
    if data.group_id is not None:
        return (await require_group(db, user_id, data.group_id, lock=True)).id
    if data.create_group_name is None:
        return None
    group_id = await db.scalar(
        insert(SubscriptionGroup)
        .values(id=uuid7(), name=data.create_group_name, user_id=user_id)
        .on_conflict_do_nothing(index_elements=["user_id", "name"])
        .returning(SubscriptionGroup.id)
    )
    if group_id is None:
        group_id = await db.scalar(
            select(SubscriptionGroup.id)
            .where(
                SubscriptionGroup.user_id == user_id,
                SubscriptionGroup.name == data.create_group_name,
            )
            .with_for_update()
        )
        if group_id is None:
            raise AppError(409, "CONFLICT", "订阅分组已变更，请重试。")
    return group_id


async def subscribe_pack(
    db: AsyncSession, user: User, pack_id: UUID, data: PackSubscribe
) -> PackSubscribeResult:
    await _get_pack(db, pack_id, lock=True, read=True)
    items = _public_items().where(SourcePackItem.pack_id == pack_id)
    wanted = set(data.source_ids or ())
    if wanted:
        items = items.where(Source.id.in_(wanted))
        requested = len(wanted)
    else:
        requested = (
            await db.scalar(
                select(func.count())
                .select_from(SourcePackItem)
                .where(SourcePackItem.pack_id == pack_id)
            )
            or 0
        )
    sources = (
        await db.scalars(items.order_by(Source.id).with_for_update(read=True, of=Source))
    ).all()
    group_id = await _subscription_group(db, user.id, data)
    subscribed = 0
    for source in sources:
        _, created = await subscribe_existing_source(db, user.id, source, source.title, group_id)
        subscribed += int(created)
    await commit_conflict(db, "信息源或订阅分组已变更，请重试。")
    return PackSubscribeResult(
        subscribed=subscribed,
        existing=len(sources) - subscribed,
        skipped=requested - len(sources),
        group_id=group_id,
    )
