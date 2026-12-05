import unicodedata
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.core.errors import AppError
from app.models.accounts import User
from app.models.reader import ArticleTag, Tag
from app.models.sources import Article, UserArticleState
from app.schemas.reader import ArticleTagPatch, ArticleTagView, TagCreate, TagPatch, TagView
from app.services.source_service import article_scope

MAX_AUTO_TAGS = 50
MAX_DEPTH = 3


def slug_for(name: str) -> str:
    reduced = unicodedata.normalize("NFKC", name).casefold()
    return "".join(char for char in reduced if char.isprintable() and not char.isspace())[:96]


def _valid_name(name: str) -> str:
    slug = slug_for(name)
    if not slug or not name.isprintable():
        message = "请填写有效的标签名称。"
        raise AppError(422, "VALIDATION_ERROR", message, details={"fields": {"name": message}})
    return slug


def _not_found() -> AppError:
    return AppError(404, "NOT_FOUND", "找不到指定的个人标签。")


async def _lock_tree(db: AsyncSession, user_id: UUID) -> None:
    # 树结构校验、手动标记和 AI 自动建标签使用同一用户级锁。
    await db.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"tags:{user_id}", 0)))
    )


async def _tags(db: AsyncSession, user_id: UUID) -> dict[UUID, Tag]:
    tags = await db.scalars(
        select(Tag).where(Tag.user_id == user_id).order_by(Tag.sort_order, Tag.name, Tag.id)
    )
    return {tag.id: tag for tag in tags}


def _find(tags: dict[UUID, Tag], tag_id: UUID) -> Tag:
    if tag_id not in tags:
        raise _not_found()
    return tags[tag_id]


def _subtree_depth(tags: dict[UUID, Tag], tag_id: UUID) -> int:
    return 1 + max(
        (_subtree_depth(tags, tag.id) for tag in tags.values() if tag.parent_id == tag_id),
        default=0,
    )


def _check_parent(tags: dict[UUID, Tag], parent_id: UUID | None, tag_id: UUID | None) -> None:
    depth = _subtree_depth(tags, tag_id) if tag_id is not None else 1
    node = parent_id
    while node is not None:
        if node == tag_id:
            raise AppError(422, "VALIDATION_ERROR", "不能将标签移到自身或其子标签下。")
        node = _find(tags, node).parent_id
        depth += 1
    if depth > MAX_DEPTH:
        raise AppError(422, "VALIDATION_ERROR", "标签树最多支持三层。")


async def _flush(db: AsyncSession) -> None:
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise AppError(409, "CONFLICT", "同一层级已有同名标签，请先调整名称或父标签。") from None


async def list_tags(db: AsyncSession, user_id: UUID, tag_id: UUID | None = None) -> list[TagView]:
    tags = select(Tag).where(Tag.user_id == user_id)
    counts = (
        select(ArticleTag.tag_id, func.count().label("article_count"))
        .join(Article, Article.id == ArticleTag.article_id)
        .where(ArticleTag.user_id == user_id, article_scope(user_id))
        .group_by(ArticleTag.tag_id)
        .subquery()
    )
    if tag_id is not None:
        tags = tags.where(Tag.id == tag_id)
    rows = await db.execute(
        tags.add_columns(counts.c.article_count)
        .outerjoin(counts, counts.c.tag_id == Tag.id)
        .order_by(Tag.sort_order, Tag.name, Tag.id)
    )
    return [
        TagView.model_validate(tag).model_copy(update={"article_count": count or 0})
        for tag, count in rows
    ]


async def save_tag(
    db: AsyncSession,
    user_id: UUID,
    data: TagCreate | TagPatch,
    tag_id: UUID | None = None,
) -> TagView:
    await _lock_tree(db, user_id)
    tags = await _tags(db, user_id)
    tag = Tag(user_id=user_id) if tag_id is None else _find(tags, tag_id)
    values = data.model_dump(exclude_unset=True)
    _check_parent(tags, values.get("parent_id", tag.parent_id), tag_id)
    for field, value in values.items():
        if value is not None or field in {"parent_id", "color_token"}:
            setattr(tag, field, value)
    tag.slug = _valid_name(tag.name)
    db.add(tag)
    await _flush(db)
    result = (await list_tags(db, user_id, tag.id))[0]
    await db.commit()
    return result


async def remove_tag(
    db: AsyncSession,
    user_id: UUID,
    tag_id: UUID,
    target_id: UUID | None = None,
) -> None:
    if tag_id == target_id:
        raise AppError(422, "VALIDATION_ERROR", "请选择另一枚标签作为合并目标。")
    await _lock_tree(db, user_id)
    tags = await _tags(db, user_id)
    source = _find(tags, tag_id)
    if target_id is not None:
        _find(tags, target_id)
        table = ArticleTag.__table__
        copy = insert(ArticleTag).from_select(
            ["user_id", "article_id", "tag_id", "origin", "confidence", "created_at"],
            select(
                ArticleTag.user_id,
                ArticleTag.article_id,
                Tag.id,
                ArticleTag.origin,
                ArticleTag.confidence,
                ArticleTag.created_at,
            )
            .join(Tag, Tag.id == target_id)
            .where(ArticleTag.tag_id == tag_id, ArticleTag.user_id == user_id),
        )
        # 已经手动打过的标签应继续标记为手动。
        await db.execute(
            copy.on_conflict_do_update(
                index_elements=list(table.primary_key.columns),
                set_={"origin": "manual", "confidence": None},
                where=copy.excluded.origin == "manual",
            )
        )
    children = [tag for tag in tags.values() if tag.parent_id == tag_id]
    if children:
        # 先腾出源标签的同层唯一键，再移动子项，避免外键删除时先把子项移到根层。
        source.slug = f"removed-{uuid7().hex}"
        await db.flush()
        for tag in children:
            tag.parent_id = source.parent_id
    await db.delete(source)
    await _flush(db)
    await db.commit()


async def article_tags(
    db: AsyncSession, user_id: UUID, article_ids: list[UUID]
) -> dict[UUID, list[ArticleTagView]]:
    if not article_ids:
        return {}
    rows = await db.execute(
        select(ArticleTag.article_id, Tag.id, Tag.name, ArticleTag.origin)
        .join(Tag, Tag.id == ArticleTag.tag_id)
        .join(Article, Article.id == ArticleTag.article_id)
        .where(
            ArticleTag.user_id == user_id,
            Tag.user_id == user_id,
            ArticleTag.article_id.in_(article_ids),
            article_scope(user_id),
        )
        .order_by(Tag.sort_order, Tag.name, Tag.id)
    )
    result: dict[UUID, list[ArticleTagView]] = {}
    for article_id, tag_id, name, origin in rows:
        result.setdefault(article_id, []).append(
            ArticleTagView(id=tag_id, name=name, origin=origin)
        )
    return result


def _by_slug(tags: dict[UUID, Tag]) -> dict[str, Tag]:
    by_slug = {}
    for tag in tags.values():
        if tag.slug not in by_slug or tag.parent_id is None:
            by_slug[tag.slug] = tag
    return by_slug


async def apply_suggestions(
    db: AsyncSession,
    article_id: UUID,
    user: User,
    suggestions: list[str],
) -> None:
    if not suggestions:
        return
    await _lock_tree(db, user.id)
    edited = await db.scalar(
        select(UserArticleState.tags_edited_at).where(
            UserArticleState.article_id == article_id, UserArticleState.user_id == user.id
        )
    )
    if edited is not None:
        return
    tags = await _tags(db, user.id)
    by_slug = _by_slug(tags)
    auto_count = sum(tag.auto_created for tag in tags.values())
    ids = set()
    for name in suggestions:
        slug = slug_for(name)
        if not slug or not name.isprintable():
            continue
        tag = by_slug.get(slug)
        if tag is None and user.tag_auto_create_mode == "auto_flat" and auto_count < MAX_AUTO_TAGS:
            tag = Tag(user_id=user.id, name=name, slug=slug, auto_created=True)
            db.add(tag)
            await db.flush()
            by_slug[slug] = tag
            auto_count += 1
        if tag is not None:
            ids.add(tag.id)
    if ids:
        await db.execute(
            insert(ArticleTag)
            .values(
                [
                    {"user_id": user.id, "article_id": article_id, "tag_id": tag_id, "origin": "ai"}
                    for tag_id in ids
                ]
            )
            .on_conflict_do_nothing()
        )


async def replace_article_tags(
    db: AsyncSession,
    user_id: UUID,
    article_id: UUID,
    data: ArticleTagPatch,
    suggestions: list[str],
) -> list[ArticleTagView]:
    await _lock_tree(db, user_id)
    tags = await _tags(db, user_id)
    selected = set(data.tag_ids)
    for tag_id in selected:
        _find(tags, tag_id)
    available = {slug_for(name): name for name in suggestions}
    by_slug = _by_slug(tags)
    for name in data.adopt_suggestions:
        slug = _valid_name(name)
        if slug not in available:
            raise AppError(422, "VALIDATION_ERROR", "建议标签已更新，请刷新文章后重试。")
        if slug not in by_slug:
            tag = Tag(user_id=user_id, name=available[slug], slug=slug)
            db.add(tag)
            await db.flush()
            by_slug[slug] = tag
        selected.add(by_slug[slug].id)
    await db.execute(
        delete(ArticleTag).where(
            ArticleTag.user_id == user_id,
            ArticleTag.article_id == article_id,
            ArticleTag.tag_id.not_in(selected),
        )
    )
    if selected:
        await db.execute(
            insert(ArticleTag)
            .values(
                [
                    {
                        "user_id": user_id,
                        "article_id": article_id,
                        "tag_id": tag_id,
                        "origin": "manual",
                    }
                    for tag_id in selected
                ]
            )
            .on_conflict_do_update(
                index_elements=["user_id", "article_id", "tag_id"],
                set_={"origin": "manual", "confidence": None},
            )
        )
    await db.execute(
        insert(UserArticleState)
        .values(user_id=user_id, article_id=article_id, tags_edited_at=func.now())
        .on_conflict_do_update(
            index_elements=["user_id", "article_id"], set_={"tags_edited_at": func.now()}
        )
    )
    await _flush(db)
    await db.commit()
    return (await article_tags(db, user_id, [article_id])).get(article_id, [])
