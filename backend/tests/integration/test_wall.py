from datetime import UTC, datetime, timedelta, timezone
from uuid import UUID

from app.models.reader import ArticleEnrichment, ArticleTag, BasketItem, Tag
from app.models.sources import JobRun, Subscription, UserArticleState
from tests.fixtures.wall_data import article, source
from tests.integration.test_accounts import AUTH, setup
from tests.integration.test_sources import accounts

WALL = "/api/v1/wall/"
ENDPOINTS = ("overview", "columns", "stream", "trending-tags", "source-health")


async def get(client, path, **params):
    response = await client.get(WALL + path, params=params or None)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def counts(overview):
    return tuple(
        overview[key]
        for key in (
            "ingested_24h",
            "high_importance_24h",
            "unread_total",
            "unhealthy_sources_count",
        )
    )


def titles(items):
    return [item["title"] for item in items]


async def test_wall_auth_empty_states_and_parameters(new_client):
    async with new_client() as client:
        for endpoint in ENDPOINTS:
            assert (await client.get(WALL + endpoint)).status_code == 401
        assert (await setup(client)).status_code == 201
        overview = await get(client, "overview")
        assert counts(overview) == (0, 0, 0, 0)
        assert len(overview["definitions"]) == 4
        window = overview["window_24h"]
        assert datetime.fromisoformat(window["end"]) - datetime.fromisoformat(
            window["start"]
        ) == timedelta(hours=24)
        assert (await get(client, "columns"))["columns"] == []
        assert await get(client, "stream") == {"items": [], "next_since": None, "next_before": None}
        assert (await get(client, "trending-tags"))["items"] == []
        assert await get(client, "source-health") == []
        for endpoint, params in (
            ("stream", {"since": "2026-12-05T01:00:00"}),
            ("stream", {"since": "1764896400"}),
            ("stream", {"since_id": str(UUID(int=1))}),
            ("stream", {"before": "2026-12-05T01:00:00Z"}),
            ("stream", {"limit": 101}),
            ("columns", {"group_by": "all"}),
            ("columns", {"limit_per_col": 0}),
            ("trending-tags", {"window": "96h"}),
        ):
            assert (await client.get(WALL + endpoint, params=params)).status_code == 422


async def test_wall_aggregates_subscriptions_tags_and_states_in_user_scope(app, new_client):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        uid_a = UUID((await admin.get(f"{AUTH}/me")).json()["id"])
        uid_b = UUID((await member.get(f"{AUTH}/me")).json()["id"])
        now = datetime.now(UTC)
        async with app.state.sessions() as db:
            shared = source(
                "共享源",
                health_status="degraded",
                consecutive_failures=1,
                last_success_at=now,
                last_error_summary="fixture raw error A",
            )
            private_a = source(
                "甲私有源",
                owner=uid_a,
                health_status="failing",
                consecutive_failures=3,
                last_error_summary="fixture raw error B",
            )
            private_b = source("乙私有源", owner=uid_b)
            muted = source("甲静默源", owner=uid_a)
            paused = source("甲暂停源", owner=uid_a, health_status="paused")
            unsubscribed = source("已退订", health_status="failing")
            deleted = source("已删除", deleted_at=now, health_status="failing")
            db.add_all([shared, private_a, private_b, muted, paused, unsubscribed, deleted])
            await db.flush()
            db.add_all(
                [
                    Subscription(user_id=uid_a, source_id=shared.id, custom_title="甲的共享源别名"),
                    Subscription(user_id=uid_b, source_id=shared.id),
                    Subscription(user_id=uid_a, source_id=private_a.id),
                    Subscription(user_id=uid_b, source_id=private_b.id),
                    Subscription(user_id=uid_a, source_id=muted.id, is_muted=True),
                    Subscription(user_id=uid_a, source_id=paused.id),
                    Subscription(user_id=uid_a, source_id=unsubscribed.id, deleted_at=now),
                    Subscription(user_id=uid_a, source_id=deleted.id),
                    # 即使存量订阅行错误关联私有源，读取仍受源所有权约束。
                    Subscription(user_id=uid_b, source_id=private_a.id),
                ]
            )
            high = article(shared, "High signal", now - timedelta(hours=2))
            low = article(shared, "Low signal", now - timedelta(hours=1))
            old = article(shared, "旧报道", now - timedelta(days=9))
            own = article(private_a, "甲私有文章", now - timedelta(hours=3))
            their_own = article(private_b, "乙私有文章", now - timedelta(hours=3))
            muted_item = article(muted, "静默文章", now - timedelta(minutes=2))
            private_in_shared = article(
                shared,
                "甲的私有文章记录",
                now - timedelta(days=3),
                visibility="private",
                owner_user_id=uid_a,
            )
            tag_a = Tag(name="甲标签", slug="a", user_id=uid_a)
            tag_b = Tag(name="乙标签", slug="b", user_id=uid_b)
            db.add_all(
                [
                    high,
                    low,
                    old,
                    own,
                    their_own,
                    muted_item,
                    private_in_shared,
                    tag_a,
                    tag_b,
                    article(unsubscribed, "已退订文章", now),
                    article(deleted, "已删除文章", now),
                ]
            )
            await db.flush()
            db.add_all(
                [
                    ArticleEnrichment(
                        article_id=high.id,
                        target_lang="zh-CN",
                        status="completed",
                        title_translated="高重要度文章",
                        one_liner="一句话摘要",
                        importance_score=4,
                    ),
                    ArticleEnrichment(
                        article_id=high.id,
                        target_lang="en",
                        status="completed",
                        importance_score=2,
                    ),
                    ArticleEnrichment(
                        article_id=low.id,
                        target_lang="zh-CN",
                        status="completed",
                        importance_score=3,
                    ),
                    ArticleEnrichment(
                        article_id=own.id,
                        target_lang="zh-CN",
                        status="completed",
                        importance_score=5,
                    ),
                    UserArticleState(
                        user_id=uid_a,
                        article_id=high.id,
                        is_read=True,
                        is_starred=True,
                        note="私有笔记",
                    ),
                    BasketItem(user_id=uid_a, article_id=high.id),
                    ArticleTag(user_id=uid_a, article_id=high.id, tag_id=tag_a.id, origin="manual"),
                    ArticleTag(user_id=uid_a, article_id=own.id, tag_id=tag_a.id, origin="ai"),
                    ArticleTag(
                        user_id=uid_a,
                        article_id=low.id,
                        tag_id=tag_a.id,
                        origin="manual",
                        created_at=now - timedelta(hours=30),
                    ),
                    ArticleTag(
                        user_id=uid_a,
                        article_id=old.id,
                        tag_id=tag_a.id,
                        origin="manual",
                        created_at=now - timedelta(days=8),
                    ),
                    ArticleTag(user_id=uid_b, article_id=high.id, tag_id=tag_b.id, origin="manual"),
                    ArticleTag(user_id=uid_b, article_id=high.id, tag_id=tag_a.id, origin="manual"),
                    ArticleTag(user_id=uid_b, article_id=own.id, tag_id=tag_b.id, origin="manual"),
                    JobRun(
                        source_id=shared.id,
                        job_type="fetch_rss",
                        status="failed",
                        error_code="FETCH_TIMEOUT",
                        error_summary="fixture raw error A",
                    ),
                ]
            )
            await db.commit()

        assert counts(await get(admin, "overview")) == (4, 2, 5, 2)
        assert counts(await get(member, "overview")) == (3, 1, 4, 1)

        groups = (await get(admin, "columns", group_by="source", limit_per_col=1))["columns"]
        by_title = {group["title"]: group["items"] for group in groups}
        assert {key: titles(value) for key, value in by_title.items()} == {
            "甲的共享源别名": ["High signal"],
            "甲私有源": ["甲私有文章"],
            "甲静默源": ["静默文章"],
        }
        card = by_title["甲的共享源别名"][0]
        assert card["title_translated"] == "高重要度文章"
        assert card["one_liner"] == "一句话摘要"
        assert card["importance_score"] == 4
        assert card["state"] == {"is_read": True, "is_starred": True}
        assert card["in_basket"]
        assert [tag["name"] for tag in card["tags"]] == ["甲标签"]
        by_tag = (await get(admin, "columns"))["columns"]
        assert len(by_tag) == 1 and by_tag[0]["title"] == "甲标签"
        assert titles(by_tag[0]["items"]) == ["High signal", "甲私有文章", "Low signal", "旧报道"]
        member_tags = (await get(member, "columns"))["columns"]
        assert len(member_tags) == 1 and member_tags[0]["title"] == "乙标签"
        other_card = member_tags[0]["items"][0]
        assert other_card["state"] == {"is_read": False, "is_starred": False}
        assert not other_card["in_basket"]
        assert [tag["name"] for tag in other_card["tags"]] == ["乙标签"]
        member_sources = (await get(member, "columns", group_by="source"))["columns"]
        assert {item["title"] for item in member_sources} == {"共享源", "乙私有源"}
        assert {title for group in member_sources for title in titles(group["items"])} == {
            "High signal",
            "Low signal",
            "旧报道",
            "乙私有文章",
        }

        admin_stream = titles((await get(admin, "stream"))["items"])
        assert admin_stream == [
            "Low signal",
            "High signal",
            "甲私有文章",
            "甲的私有文章记录",
            "旧报道",
        ]
        assert set(titles((await get(member, "stream"))["items"])) == {
            "High signal",
            "Low signal",
            "乙私有文章",
            "旧报道",
        }
        for window, current, previous in (("24h", 2, 1), ("7d", 3, 1)):
            trends = await get(admin, "trending-tags", window=window)
            assert trends["window"] == window
            assert [
                (t["name"], t["article_count"], t["previous_count"], t["change"])
                for t in trends["items"]
            ] == [
                ("甲标签", current, previous, current - previous),
            ]
        assert [
            (t["name"], t["article_count"]) for t in (await get(member, "trending-tags"))["items"]
        ] == [
            ("乙标签", 1),
        ]

        health = await get(admin, "source-health")
        assert [(h["title"], h["health_status"]) for h in health] == [
            ("甲私有源", "failing"),
            ("甲的共享源别名", "degraded"),
            ("甲暂停源", "paused"),
            ("甲静默源", "healthy"),
        ]
        assert health[0]["last_error_summary"] == "采集失败，请检查信息源配置。"
        assert health[0]["consecutive_failures"] == 3 and health[0]["last_success_at"] is None
        assert health[1]["last_error_summary"] == "采集超时，可稍后重试。"
        assert datetime.fromisoformat(health[1]["last_success_at"]) == now
        assert {h["title"] for h in await get(member, "source-health")} == {"共享源", "乙私有源"}


async def test_stream_cursor_keeps_precision_equal_times_and_pagination(app, new_client):
    async with new_client() as client:
        assert (await setup(client)).status_code == 201
        user_id = UUID((await client.get(f"{AUTH}/me")).json()["id"])
        moment = (datetime.now(UTC) - timedelta(minutes=2)).replace(microsecond=987654)
        async with app.state.sessions() as db:
            feed = source("测试源")
            db.add(feed)
            await db.flush()
            db.add_all(
                [
                    Subscription(source_id=feed.id, user_id=user_id),
                    article(feed, "旧文章", moment - timedelta(minutes=5), id=UUID(int=1)),
                    article(feed, "同批第一篇", moment, id=UUID(int=2)),
                    article(feed, "同批第二篇", moment, id=UUID(int=3)),
                ]
            )
            await db.commit()

        first = await get(client, "stream", limit=1)
        assert titles(first["items"]) == ["同批第二篇"]
        assert first["next_since"]["fetched_at"].endswith(".987654Z")
        more = first["next_before"]
        second = await get(client, "stream", before=more["fetched_at"], before_id=more["id"])
        assert titles(second["items"]) == ["同批第一篇", "旧文章"]
        assert second["next_before"] is None

        async with app.state.sessions() as db:
            db.add_all(
                [
                    article(feed, "迟到的同批文章", moment, id=UUID(int=4)),
                    article(feed, "更新文章", moment + timedelta(microseconds=1), id=UUID(int=5)),
                ]
            )
            await db.commit()

        timestamp = moment.astimezone(timezone(timedelta(hours=8))).isoformat()
        strict = await get(client, "stream", since=timestamp)
        assert titles(strict["items"]) == ["更新文章"]
        since = {"since": first["next_since"]["fetched_at"], "since_id": first["next_since"]["id"]}
        delta = await get(client, "stream", **since, limit=1)
        assert titles(delta["items"]) == ["更新文章"]
        more = delta["next_before"]
        pending = await get(
            client, "stream", **since, before=more["fetched_at"], before_id=more["id"]
        )
        assert titles(pending["items"]) == ["迟到的同批文章"]
        head = delta["next_since"]
        assert (await get(client, "stream", since=head["fetched_at"], since_id=head["id"]))[
            "items"
        ] == []
