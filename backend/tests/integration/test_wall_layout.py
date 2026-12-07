from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.models.reader import ArticleEnrichment, ArticleTag, Tag
from app.models.sources import Subscription
from tests.fixtures.wall_data import article, source
from tests.integration.test_accounts import AUTH
from tests.integration.test_sources import accounts
from tests.integration.test_wall import WALL, get

LAYOUT = WALL + "layout"


def widget(kind, config, *, widget_id=None, visible=True):
    return {
        "id": widget_id or kind,
        "type": kind,
        "config": config,
        "span": "narrow",
        "title": None,
        "visible": visible,
    }


def layout(*widgets):
    return {
        "schema_version": 1,
        "presentation": {"refresh_interval_seconds": 15, "show_clock": False, "density": "compact"},
        "widgets": list(widgets),
    }


async def current_user(client):
    return UUID((await client.get(f"{AUTH}/me")).json()["id"])


async def test_defaults_save_and_reset_are_isolated(new_client):
    async with new_client() as alice, new_client() as bob:
        assert (await alice.get(LAYOUT)).status_code == 401
        assert (await alice.put(LAYOUT, json=layout(widget("overview", {})))).status_code == 401
        assert (await alice.delete(LAYOUT)).status_code == 401
        assert (await alice.get(WALL + "feed")).status_code == 401
        await accounts(alice, bob)
        default = await get(alice, "layout")
        assert default["is_default"] is True
        assert default["presentation"] == {
            "refresh_interval_seconds": 30,
            "show_clock": True,
            "density": "comfortable",
        }
        assert [item["type"] for item in default["widgets"]] == [
            "overview",
            "clusters",
            "stream",
            "columns",
            "trends",
            "source_health",
        ]
        assert default == await get(bob, "layout")

        chosen = layout(widget("stream", {"limit": 12}), widget("overview", {}, visible=False))
        saved = await alice.put(LAYOUT, json=chosen)
        assert saved.status_code == 200, saved.text
        assert saved.headers["cache-control"] == "no-store"
        assert await get(alice, "layout") == saved.json() == {**chosen, "is_default": False}
        assert await get(bob, "layout") == default
        bob_layout = layout(widget("trends", {"window": "7d", "view": "table"}))
        assert (await bob.put(LAYOUT, json=bob_layout)).status_code == 200
        assert await get(alice, "layout") == saved.json()

        for _ in range(2):
            reset = await alice.delete(LAYOUT)
            assert reset.status_code == 200
            assert reset.json() == default
        assert await get(alice, "layout") == default
        assert await get(bob, "layout") == {**bob_layout, "is_default": False}


async def test_reference_validation_and_pruning(app, new_client):
    async with new_client() as alice, new_client() as bob:
        await accounts(alice, bob)
        uid_a, uid_b = await current_user(alice), await current_user(bob)
        async with app.state.sessions() as db:
            keep, removed, foreign = [
                Tag(user_id=uid, name=name, slug=name)
                for uid, name in [(uid_a, "keep"), (uid_a, "removed"), (uid_b, "foreign")]
            ]
            own, shared, private = (
                source("甲私有源", owner=uid_a),
                source("共享源"),
                source("乙私有源", owner=uid_b),
            )
            db.add_all([keep, removed, foreign, own, shared, private])
            await db.flush()
            active = Subscription(user_id=uid_a, source_id=own.id)
            # 错误的存量订阅行也不能让另一账号引用私有源。
            forged = Subscription(user_id=uid_a, source_id=private.id)
            db.add_all([active, forged, Subscription(user_id=uid_b, source_id=shared.id)])
            await db.commit()
            keep_id, removed_id, foreign_id = map(str, (keep.id, removed.id, foreign.id))
            source_id, shared_id, private_id, subscription_id = map(
                str, (own.id, shared.id, private.id, active.id)
            )

        default = await get(alice, "layout")
        bad = layout(
            widget("tag_feed", {"tag_ids": [foreign_id]}),
            widget("source_feed", {"source_ids": [shared_id]}),
        )
        rejected = await alice.put(LAYOUT, json=bad)
        assert rejected.status_code == 422, rejected.text
        assert set(rejected.json()["error"]["details"]["fields"]) == {
            "widgets.0.config.tag_ids",
            "widgets.1.config.source_ids",
        }
        assert (
            await alice.put(
                LAYOUT, json=layout(widget("source_feed", {"source_ids": [private_id]}))
            )
        ).status_code == 422
        assert await get(alice, "layout") == default

        chosen = layout(
            widget("tag_feed", {"tag_ids": [removed_id, keep_id], "tag_mode": "and"}),
            widget("source_feed", {"source_ids": [source_id]}),
        )
        saved = await alice.put(LAYOUT, json=chosen)
        assert saved.status_code == 200, saved.text
        assert await get(alice, "layout") == saved.json()
        assert await get(bob, "layout") == default
        assert (await alice.delete("/api/v1/tags/" + removed_id)).status_code == 204
        assert (await alice.delete("/api/v1/subscriptions/" + subscription_id)).status_code == 204
        pruned = await get(alice, "layout")
        tags, sources = pruned["widgets"]
        assert pruned["is_default"] is False
        assert tags["stale_refs_pruned"] and tags["config"]["tag_ids"] == [keep_id]
        assert tags["config"]["tag_mode"] == "and"
        assert sources["stale_refs_pruned"] and sources["config"]["source_ids"] == []
        assert pruned == await get(alice, "layout")
        assert (
            await alice.put(LAYOUT, json=layout(widget("source_feed", {"source_ids": []})))
        ).status_code == 422


async def test_feed_uses_current_article_and_tag_scope(app, new_client):
    async with new_client() as alice, new_client() as bob:
        await accounts(alice, bob)
        uid_a, uid_b = await current_user(alice), await current_user(bob)
        now = datetime.now(UTC)
        async with app.state.sessions() as db:
            shared, private_a, private_b = (
                source("公共源"),
                source("甲源", owner=uid_a),
                source("乙源", owner=uid_b),
            )
            tag_a = Tag(user_id=uid_a, name="甲标签", slug="a")
            second_a = Tag(user_id=uid_a, name="甲标签二", slug="a2")
            tag_b = Tag(user_id=uid_b, name="乙标签", slug="b")
            db.add_all([shared, private_a, private_b, tag_a, second_a, tag_b])
            await db.flush()
            b_subscription = Subscription(user_id=uid_b, source_id=shared.id)
            db.add_all(
                [
                    Subscription(user_id=uid_a, source_id=shared.id),
                    b_subscription,
                    Subscription(user_id=uid_a, source_id=private_a.id),
                    Subscription(user_id=uid_b, source_id=private_b.id),
                    Subscription(user_id=uid_b, source_id=private_a.id),
                ]
            )
            first, second = (
                article(shared, "公共甲", now),
                article(shared, "公共乙", now - timedelta(minutes=1)),
            )
            own, other = article(private_a, "甲独有", now), article(private_b, "乙独有", now)
            hidden = article(
                shared, "公共源中的甲私有文章", now, visibility="private", owner_user_id=uid_a
            )
            db.add_all([first, second, own, other, hidden])
            await db.flush()
            for item, score in [(first, 4), (second, 2), (own, 5), (other, 4), (hidden, 5)]:
                db.add(
                    ArticleEnrichment(
                        article_id=item.id,
                        target_lang="zh-CN",
                        status="completed",
                        importance_score=score,
                    )
                )
            for uid, item, tag in [
                (uid_a, first, tag_a),
                (uid_a, second, tag_a),
                (uid_a, second, second_a),
                (uid_a, own, second_a),
                (uid_b, first, tag_b),
                (uid_b, first, tag_a),
            ]:
                db.add(ArticleTag(user_id=uid, article_id=item.id, tag_id=tag.id, origin="manual"))
            await db.commit()
            shared_id, private_id = str(shared.id), str(private_a.id)
            tag_ids_a, tag_id_b = [str(tag_a.id), str(second_a.id)], str(tag_b.id)
            subscription = str(b_subscription.id)

        async def feed(client, **params):
            return [item["title"] for item in (await get(client, "feed", **params))["items"]]

        assert set(await feed(alice)) == {"公共甲", "公共乙", "甲独有", "公共源中的甲私有文章"}
        assert set(await feed(bob)) == {"公共甲", "公共乙", "乙独有"}
        assert await feed(bob, source_ids=[private_id]) == []
        assert await feed(bob, tag_ids=tag_ids_a) == []
        assert await feed(alice, tag_ids=[tag_id_b]) == []
        assert await feed(bob, tag_ids=[tag_id_b], source_ids=[shared_id]) == ["公共甲"]
        assert await feed(alice, tag_ids=tag_ids_a, tag_mode="and") == ["公共乙"]
        assert await feed(alice, tag_ids=tag_ids_a, tag_mode="and", min_importance=3) == []
        assert await feed(alice, tag_ids=tag_ids_a, tag_mode="or", source_ids=[shared_id]) == [
            "公共甲",
            "公共乙",
        ]
        assert set(await feed(alice, limit=3)) == {"公共甲", "甲独有", "公共源中的甲私有文章"}
        assert (await alice.get(WALL + "feed", params={"limit": 13})).status_code == 422
        assert (await bob.delete("/api/v1/subscriptions/" + subscription)).status_code == 204
        assert await feed(bob, source_ids=[shared_id]) == []
        assert await feed(bob) == ["乙独有"]
