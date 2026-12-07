import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, select, text

from app.models.reader import ArticleEnrichment
from app.models.reports import ReportTemplate
from app.models.sources import Source, Subscription, SubscriptionGroup
from app.workers.schedule_jobs import run_scheduled_report_job
from tests.fixtures.wall_data import article, source
from tests.integration.test_accounts import MEMBER, USERS, login
from tests.integration.test_api_keys import make_key
from tests.integration.test_reader import configure
from tests.integration.test_reports import model as model
from tests.integration.test_scheduled_reports import context
from tests.integration.test_sources import accounts

PACKS = "/api/v1/source-packs"
SOURCES = "/api/v1/sources"
TEMPLATES = "/api/v1/report-templates"
REPORTS = "/api/v1/reports"
SCHEDULES = "/api/v1/report-schedules"
TEMPLATE = {
    "name": "共享观察",
    "system_prompt": "用中文撰写简报。",
    "user_prompt_template": "汇总 {{article_count}} 篇材料。",
}


async def _peer(admin, peer):
    data = {**MEMBER, "username": "peer", "email": "peer@example.com", "display_name": "另一位同事"}
    assert (await admin.post(USERS, json=data)).status_code == 201
    assert (await login(peer, data["username"], data["password"])).status_code == 200
    return UUID((await peer.get("/api/v1/auth/me")).json()["id"])


async def _member_id(member):
    return UUID((await member.get("/api/v1/auth/me")).json()["id"])


async def test_source_pack_validates_entire_write_and_filters_members_on_read(app, new_client):
    async with new_client() as admin, new_client() as member, new_client() as peer:
        await accounts(admin, member)
        peer_id = await _peer(admin, peer)
        user_id = await _member_id(member)
        now = datetime.now(UTC)
        async with app.state.sessions() as db:
            # 独立数据库内保留旧数据异常样本，逐条验证服务层过滤不依赖数据库约束。
            await db.execute(text("ALTER TABLE sources DROP CONSTRAINT ck_sources_scope"))
            allowed, later_hidden = source("公开源"), source("稍后失效的源")
            private = source("私有源", owner=user_id)
            credential = source("含凭据源", encrypted_credentials="ciphertext-fixture")
            foreign_owned = source("异常归属源")
            foreign_owned.owner_user_id = peer_id
            single = source("单篇导入源", config_json={"mode": "single_import"})
            single.source_type = "wechat_bridge"
            removed = source("软删除源", deleted_at=now)
            unsubscribed = source("仅同事订阅的源")
            ended = source("已取消订阅的源")
            forbidden = (private, credential, foreign_owned, single, removed, unsubscribed, ended)
            all_sources = (allowed, later_hidden, *forbidden)
            db.add_all(all_sources)
            await db.flush()
            db.add_all(
                Subscription(
                    user_id=peer_id if item is unsubscribed else user_id,
                    source_id=item.id,
                    deleted_at=now if item is ended else None,
                    custom_title="个人订阅名",
                    auto_translate_full=True,
                    is_muted=True,
                )
                for item in all_sources
            )
            await db.commit()
        selected = [str(allowed.id), str(later_hidden.id)]
        bad_ids = [str(row.id) for row in forbidden] + [str(uuid4())]
        for forbidden_id in bad_ids:
            response = await member.post(
                PACKS, json={"name": "混合样本", "source_ids": [*selected, forbidden_id]}
            )
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "PRIVATE_SOURCE_FORBIDDEN"
            assert forbidden_id not in response.text
        eligible = await member.get(SOURCES, params={"pack_eligible": "true"})
        assert {item["id"] for item in eligible.json()["items"]} == set(selected)
        assert (await peer.get(PACKS)).json()["total"] == 0

        created = await member.post(
            PACKS,
            json={
                "name": "公开观察",
                "source_ids": selected,
                "notes": {selected[0]: "每周更新"},
            },
        )
        assert created.status_code == 201, created.text
        assert created.headers["Cache-Control"] == "no-store"
        path = f"{PACKS}/{created.json()['id']}"
        rejected = await member.patch(path, json={"name": "禁止整包修改", "source_ids": bad_ids})
        assert rejected.json()["error"]["code"] == "PRIVATE_SOURCE_FORBIDDEN"

        async with app.state.sessions() as db:
            # 模拟源发布后变更及已有包里残留的不同类型引用。
            await db.execute(
                text("UPDATE sources SET deleted_at=now() WHERE id=:id"), {"id": later_hidden.id}
            )
            for item in (private, credential, foreign_owned, single):
                await db.execute(
                    text(
                        "INSERT INTO source_pack_items (pack_id,source_id,note) "
                        "VALUES (:pack,:source,'禁止显示说明')"
                    ),
                    {"pack": UUID(created.json()["id"]), "source": item.id},
                )
            await db.commit()
        detail = await peer.get(path)
        assert detail.status_code == 200, detail.text
        assert detail.headers["Cache-Control"] == "no-store"
        assert detail.json()["name"] == "公开观察"
        assert detail.json()["source_count"] == 1
        item = detail.json()["items"][0]
        assert item["id"] == selected[0] and item["note"] == "每周更新"
        assert not item["already_subscribed"]
        assert set(item) == {
            "id",
            "title",
            "source_type",
            "site_url",
            "feed_url",
            "health_status",
            "note",
            "already_subscribed",
        }
        for value in ("个人订阅名", "禁止显示说明", "ciphertext-fixture", *bad_ids):
            assert value not in detail.text
        listed = (await peer.get(PACKS)).json()["items"]
        assert listed[0]["source_count"] == 1 and "items" not in listed[0]
        imported = await peer.post(path + "/subscribe", json={})
        assert imported.json() == {"subscribed": 1, "existing": 0, "skipped": 5, "group_id": None}
        assert {item["id"] for item in (await peer.get(SOURCES)).json()["items"]} == {
            selected[0],
            str(unsubscribed.id),
        }


async def test_source_pack_reuses_subscriptions_articles_and_group_under_retries(app, new_client):
    async with new_client() as admin, new_client() as member, new_client() as peer:
        await accounts(admin, member)
        peer_id = await _peer(admin, peer)
        member_id = await _member_id(member)
        async with app.state.sessions() as db:
            first, second = source("原有订阅"), source("共享的阅读材料")
            db.add_all([first, second])
            await db.flush()
            db.add_all(
                [
                    Subscription(user_id=member_id, source_id=first.id),
                    Subscription(user_id=member_id, source_id=second.id),
                    Subscription(user_id=peer_id, source_id=first.id, custom_title="我的名称"),
                ]
            )
            row = article(second, "保留已生成摘要", datetime.now(UTC))
            db.add(row)
            await db.flush()
            db.add(
                ArticleEnrichment(
                    article_id=row.id, target_lang="zh-CN", status="completed", one_liner="已有摘要"
                )
            )
            await db.commit()
        ids = [str(first.id), str(second.id)]
        assert (
            await member.post(PACKS, json={"name": "普通", "source_ids": ids, "is_official": True})
        ).status_code == 403
        owned = await member.post(
            PACKS, json={"name": "公开简报素材", "category": "服务", "source_ids": ids}
        )
        assert owned.status_code == 201, owned.text
        path = f"{PACKS}/{owned.json()['id']}"
        another = await member.post(
            PACKS, json={"name": "近期包", "category": "其他", "source_ids": ids}
        )
        assert another.status_code == 201
        another_path = f"{PACKS}/{another.json()['id']}"
        assert (await member.patch(another_path, json={"name": "更新名称"})).status_code == 200
        assert (await member.delete(another_path)).status_code == 204
        assert (
            await member.post(PACKS, json={"name": "晚发布的包", "source_ids": ids})
        ).status_code == 201
        assert (await peer.patch(path, json={"description": "不可修改"})).status_code == 403
        assert (await peer.delete(path)).status_code == 403
        assert (await member.patch(path, json={"is_official": True})).status_code == 403
        official = await admin.patch(path, json={"is_official": True})
        assert official.json()["is_official"] and official.json()["created_by_user_id"] == str(
            member_id
        )
        assert (await peer.get(PACKS)).json()["items"][0]["id"] == owned.json()["id"]
        assert (await peer.get(PACKS, params={"category": "服务", "q": "素材"})).json()[
            "total"
        ] == 1

        foreign = (
            await member.post("/api/v1/subscription-groups", json={"name": "发件人分组"})
        ).json()
        assert (
            await peer.post(path + "/subscribe", json={"group_id": foreign["id"]})
        ).status_code == 404
        assert (
            await peer.post(
                path + "/subscribe",
                json={
                    "group_id": foreign["id"],
                    "create_group_name": "互斥",
                },
            )
        ).status_code == 422
        writes = await asyncio.gather(
            *(
                peer.post(path + "/subscribe", json={"create_group_name": "团队阅读"})
                for _ in range(2)
            )
        )
        assert [response.status_code for response in writes] == [200, 200]
        results = [response.json() for response in writes]
        group_id = results[0]["group_id"]
        assert group_id == results[1]["group_id"]
        assert sorted(item["subscribed"] for item in results) == [0, 1]
        assert sorted(item["existing"] for item in results) == [1, 2]
        assert (
            await peer.post(
                path + "/subscribe",
                json={
                    "group_id": group_id,
                    "source_ids": [ids[1], str(uuid4()), ids[1]],
                },
            )
        ).json() == {"subscribed": 0, "existing": 1, "skipped": 1, "group_id": group_id}
        private_view = (await peer.get(SOURCES)).json()
        by_id = {item["id"]: item["subscription"] for item in private_view["items"]}
        assert by_id[ids[0]]["custom_title"] == "我的名称" and by_id[ids[0]]["group_id"] is None
        assert by_id[ids[1]]["group_id"] == group_id
        articles = (await peer.get("/api/v1/articles", params={"source_id": ids[1]})).json()[
            "items"
        ]
        assert [(entry["id"], entry["one_liner"]) for entry in articles] == [
            (str(row.id), "已有摘要")
        ]
        async with app.state.sessions() as db:
            assert await db.scalar(select(func.count()).select_from(Source)) == 2
            assert await db.scalar(select(func.count()).select_from(ArticleEnrichment)) == 1
            assert (
                await db.scalar(
                    select(func.count())
                    .select_from(SubscriptionGroup)
                    .where(SubscriptionGroup.user_id == peer_id)
                )
                == 1
            )

        _, read = await make_key(peer, "read:sources")
        _, write = await make_key(peer, "write:sources")
        assert (
            await peer.get(path, headers={"Authorization": f"Bearer {read}"})
        ).status_code == 200
        assert (
            await peer.post(
                path + "/subscribe", headers={"Authorization": f"Bearer {read}"}, json={}
            )
        ).json()["error"]["code"] == "INSUFFICIENT_SCOPE"
        assert (
            await peer.post(
                path + "/subscribe", headers={"Authorization": f"Bearer {write}"}, json={}
            )
        ).status_code == 200
        assert (await admin.delete(path)).status_code == 204
        assert (await peer.get(path)).status_code == 404
        assert (await peer.get(SOURCES)).json()["total"] == 2


async def test_template_visibility_fork_permissions_and_scheduled_run(app, new_client, model):
    async with new_client() as admin, new_client() as owner, new_client() as peer:
        await accounts(admin, owner)
        peer_id = await _peer(admin, peer)
        owner_id = await _member_id(owner)
        await configure(admin, model)
        private = (await owner.post(TEMPLATES, json={**TEMPLATE, "name": "仅自己查看"})).json()
        published = await owner.post(TEMPLATES, json={**TEMPLATE, "visibility": "shared"})
        assert published.status_code == 201, published.text
        shared = published.json()
        path, private_path = (f"{TEMPLATES}/{item['id']}" for item in (shared, private))
        assert shared["owner_user_id"] == str(owner_id)
        assert shared["owner_display_name"] == MEMBER["display_name"] and shared["can_edit"]
        system = next(item for item in (await peer.get(TEMPLATES)).json() if item["is_system"])
        assert system["visibility"] == "system" and not system["can_edit"]
        system_path = f"{TEMPLATES}/{system['id']}"
        assert (await admin.patch(system_path, json={"name": "只读"})).status_code == 403
        assert (await admin.delete(system_path)).status_code == 403
        system_fork = await peer.post(system_path + "/fork")
        assert system_fork.status_code == 201
        assert system_fork.json()["forked_from_id"] == system["id"]
        assert (await owner.post(private_path + "/fork")).status_code == 403
        for other in (peer, admin):
            for response in (
                await other.get(private_path),
                await other.patch(private_path, json={"name": "禁止修改"}),
                await other.delete(private_path),
                await other.post(private_path + "/fork"),
            ):
                assert response.status_code == 404
        assert (await peer.patch(path, json={"name": "不可编辑"})).status_code == 403
        assert (await peer.delete(path)).status_code == 403
        assert (await admin.get(path)).json()["can_edit"]
        assert not (await peer.get(path)).json()["can_edit"]

        copy = await peer.post(path + "/fork")
        assert copy.status_code == 201, copy.text
        copy = copy.json()
        copy_path = f"{TEMPLATES}/{copy['id']}"
        assert copy["visibility"] == "private" and copy["forked_from_id"] == shared["id"]
        assert copy["owner_user_id"] == str(peer_id) and copy["can_edit"]
        assert {key: copy[key] for key in ("system_prompt", "user_prompt_template")} == {
            key: shared[key] for key in ("system_prompt", "user_prompt_template")
        }
        assert (await owner.get(copy_path)).status_code == 404
        assert (
            await peer.patch(copy_path, json={"name": "副本改名", "visibility": "shared"})
        ).status_code == 200

        async with app.state.sessions() as db:
            feed = source("观测站")
            db.add(feed)
            await db.flush()
            when = datetime.now(UTC) - timedelta(minutes=1)
            row = article(feed, "素材", when, published_at=when)
            db.add_all([row, Subscription(user_id=peer_id, source_id=feed.id)])
            await db.commit()
        created = await peer.post(
            REPORTS, json={"template_id": shared["id"], "article_ids": [str(row.id)]}
        )
        assert created.status_code == 201, created.text
        archive_path = f"{REPORTS}/{created.json()['id']}"
        schedule_data = {
            "name": "团队日报",
            "schedule_type": "daily",
            "schedule_config": {"hour": 8},
            "template_id": shared["id"],
        }
        schedule = await peer.post(SCHEDULES, json=schedule_data)
        assert schedule.status_code == 201, schedule.text
        schedule_path = f"{SCHEDULES}/{schedule.json()['id']}"
        queued = await peer.post(schedule_path + "/run-now")
        assert queued.status_code == 202
        await run_scheduled_report_job(context(app), queued.json()["id"])
        runs = (await peer.get(schedule_path + "/runs")).json()
        assert runs[0]["status"] == "succeeded" and runs[0]["matched_articles"] == 1
        scheduled = (await peer.get(f"{REPORTS}/{runs[0]['report_id']}")).json()
        assert scheduled["template_snapshot"]["name"] == TEMPLATE["name"]

        changed = await admin.patch(path, json={"visibility": "private", "name": "已撤回"})
        assert changed.status_code == 200 and changed.json()["owner_user_id"] == str(owner_id)
        assert not changed.json()["can_edit"]
        assert (await owner.get(path)).json()["visibility"] == "private"
        assert (await peer.get(path)).status_code == (await admin.get(path)).status_code == 404
        assert (await peer.get(copy_path)).json()["forked_from_id"] is None
        async with app.state.sessions() as db:
            assert (await db.get(ReportTemplate, UUID(copy["id"]))).forked_from_id == UUID(
                shared["id"]
            )
        assert (await peer.get(archive_path)).json()["template_snapshot"]["name"] == TEMPLATE[
            "name"
        ]
        assert (await peer.post(SCHEDULES, json=schedule_data)).status_code == 422
        queued_after_withdrawal = await peer.post(schedule_path + "/run-now")
        await run_scheduled_report_job(context(app), queued_after_withdrawal.json()["id"])
        failed = next(
            run
            for run in (await peer.get(schedule_path + "/runs")).json()
            if run["id"] == queued_after_withdrawal.json()["id"]
        )
        assert failed["status"] == "failed" and failed["error_code"] == "NOT_FOUND"
        assert (await owner.patch(path, json={"visibility": "shared"})).status_code == 200
        assert (await admin.delete(path)).status_code == 204
        assert (await peer.get(copy_path)).json()["forked_from_id"] is None
