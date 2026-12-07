import asyncio
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, update

from app.core.security import API_KEY_FORMAT
from app.models.accounts import UserApiKey
from tests.integration.test_accounts import AUTH, MEMBER, USERS, setup
from tests.integration.test_sources import accounts

KEYS = "/api/v1/api-keys"
ME = AUTH + "/me"
WRITE_TAG = "/api/v1/tags"


def verify_secret(condition: bool, message: str) -> None:
    if not condition:
        pytest.fail(message, pytrace=False)


def auth_header(raw: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {raw}"}


async def make_key(client, *scopes, name="脚本"):
    created = await client.post(KEYS, json={"name": name, "scopes": scopes})
    assert created.status_code == 201
    assert created.headers["cache-control"] == "no-store"
    row = created.json()
    return UUID(row["id"]), row["secret_key"]


def error(response, status, code):
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert response.headers["x-request-id"] == response.json()["error"]["request_id"]


async def test_key_creation_hash_isolation_and_revocation(app, new_client):
    async with new_client() as admin, new_client() as member, new_client() as tool:
        await accounts(admin, member)
        user = (await member.get(ME)).json()["id"]
        key_id, raw = await make_key(member, "read:articles", name="本地工作台")
        verify_secret(bool(API_KEY_FORMAT.fullmatch(raw)), "API Key 格式不符")

        async with app.state.sessions() as db:
            row = await db.get(UserApiKey, key_id)
            verify_secret(
                row.key_hash == sha256(raw.encode("ascii")).hexdigest(), "数据库未保存预期哈希"
            )
            verify_secret(row.key_prefix == raw[:12], "数据库前缀长度或内容错误")
            assert row.last_used_at is None
            assert str(row.user_id) == user

        assert (await admin.get(KEYS)).json() == []
        error(await admin.delete(f"{KEYS}/{key_id}"), 404, "NOT_FOUND")
        found = await tool.get(ME, headers=auth_header(raw))
        assert found.status_code == 200
        assert found.json()["id"] == user
        listed = await member.get(KEYS)
        assert listed.headers["cache-control"] == "no-store"
        verify_secret(raw not in listed.text, "列表泄露密钥原文")
        assert "secret_key" not in listed.text and "key_hash" not in listed.text
        data = listed.json()[0]
        assert data["status"] == "active"
        assert data["name"] == "本地工作台"
        assert data["last_used_at"] and data["last_used_ip"]

        assert (await member.delete(f"{KEYS}/{key_id}")).status_code == 204
        assert (await member.delete(f"{KEYS}/{key_id}")).status_code == 204
        denied = await tool.get(ME, headers=auth_header(raw))
        error(denied, 401, "UNAUTHORIZED")
        verify_secret(raw not in denied.text, "鉴权错误泄露密钥原文")
        assert (await member.get(KEYS)).json()[0]["status"] == "revoked"


async def test_expiry_owner_deactivation_and_active_key_cap(app, new_client):
    async with new_client() as admin, new_client() as member, new_client() as tool:
        await accounts(admin, member)
        now = datetime.now(UTC)
        for expires in (now - timedelta(days=1), now + timedelta(days=3651)):
            response = await member.post(
                KEYS,
                json={
                    "name": "期限",
                    "scopes": ["read:reports"],
                    "expires_at": expires.isoformat(),
                },
            )
            error(response, 422, "VALIDATION_ERROR")
            assert "expires_at" in response.json()["error"]["details"]["fields"]
        for payload in ({"name": "空权限", "scopes": []}, {"name": "坏权限", "scopes": ["admin"]}):
            error(await member.post(KEYS, json=payload), 422, "VALIDATION_ERROR")

        responses = await asyncio.gather(
            *(
                member.post(KEYS, json={"name": str(i), "scopes": ["read:articles"]})
                for i in range(21)
            )
        )
        assert [r.status_code for r in responses].count(201) == 20
        error(next(r for r in responses if r.status_code == 409), 409, "API_KEY_LIMIT")

        original = next(r.json() for r in responses if r.status_code == 201)
        async with app.state.sessions() as db:
            await db.execute(
                update(UserApiKey)
                .where(UserApiKey.id == UUID(original["id"]))
                .values(expires_at=now - timedelta(seconds=1))
            )
            await db.commit()
        expired = await tool.get(ME, headers=auth_header(original["secret_key"]))
        error(expired, 401, "UNAUTHORIZED")
        assert any(key["status"] == "expired" for key in (await member.get(KEYS)).json())

        _, raw = await make_key(member, "read:articles")
        user = (await member.get(ME)).json()["id"]
        assert (await tool.get(ME, headers=auth_header(raw))).status_code == 200
        disabled = await admin.patch(f"{USERS}/{user}", json={"is_active": False})
        assert disabled.status_code == 200
        error(await tool.get(ME, headers=auth_header(raw)), 401, "UNAUTHORIZED")


async def test_bearer_scope_csrf_boundary_and_cors(new_client):
    async with new_client() as admin, new_client() as member:
        await accounts(admin, member)
        _, read = await make_key(admin, "read:articles")
        bearer = auth_header(read)
        for method, path in (
            ("get", KEYS),
            ("post", KEYS),
            ("delete", f"{KEYS}/{uuid4()}"),
            ("get", USERS),
            ("patch", f"{USERS}/{uuid4()}"),
            ("post", AUTH + "/logout"),
            ("patch", AUTH + "/me/preferences"),
        ):
            error(
                await admin.request(method, path, headers=bearer, json={}), 403, "SESSION_REQUIRED"
            )

        for method, path in (
            ("post", WRITE_TAG),
            ("put", "/api/v1/wall/layout"),
            ("post", "/api/v1/basket/items"),
            ("get", "/api/v1/sources"),
            ("get", "/api/v1/drift-alerts"),
            ("get", "/api/v1/sources/opml/export"),
            ("get", "/api/v1/sources/studio/capabilities"),
            ("post", "/api/v1/wechat/import-article"),
            ("get", "/api/v1/reports"),
            ("post", "/api/v1/reports"),
            ("get", f"/api/v1/reports/{uuid4()}/stream"),
            ("get", "/api/v1/report-templates"),
            ("get", "/api/v1/report-schedules"),
            ("get", "/api/v1/notification-channels"),
            ("get", "/api/v1/report-deliveries"),
        ):
            error(
                await admin.request(method, path, headers=bearer, json={}),
                403,
                "INSUFFICIENT_SCOPE",
            )

        for header in ("Bearer invalid", "Basic a", ""):
            error(await admin.get(ME, headers={"Authorization": header}), 401, "UNAUTHORIZED")
        error(
            await admin.get(ME, headers=[("Authorization", "Bearer invalid"), *bearer.items()]),
            401,
            "UNAUTHORIZED",
        )

        admin.headers.pop("origin")
        error(await admin.post(WRITE_TAG, json={"name": "拒绝"}), 403, "CSRF_REJECTED")
        error(
            await admin.post(WRITE_TAG, headers=auth_header("invalid"), json={"name": "拒绝"}),
            401,
            "UNAUTHORIZED",
        )
        _, write = await make_key(member, "write:articles")
        created = await admin.post(WRITE_TAG, headers=auth_header(write), json={"name": "成员标签"})
        assert created.status_code == 201
        assert (await member.get(WRITE_TAG)).json()[0]["name"] == "成员标签"
        assert (await admin.get(WRITE_TAG)).json() == []
        error(await admin.get(WRITE_TAG, headers=auth_header(write)), 403, "INSUFFICIENT_SCOPE")

        error(
            await admin.post(
                AUTH + "/login",
                headers=bearer,
                json={"identifier": MEMBER["username"], "password": MEMBER["password"]},
            ),
            401,
            "UNAUTHORIZED",
        )
        for origin, status in (("http://localhost:8080", 200), ("https://offsite.example", 400)):
            preflight = await admin.options(
                WRITE_TAG,
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "authorization,content-type,mcp-session-id",
                },
            )
            assert preflight.status_code == status
            if status == 200:
                assert preflight.headers["access-control-allow-origin"] == origin
            else:
                assert "access-control-allow-origin" not in preflight.headers


async def test_key_rate_limit_is_independent_and_usage_updates_are_throttled(app, new_client):
    app.state.settings.coranto_api_key_rate_limit_per_minute = 2
    async with new_client() as admin, new_client() as first, new_client() as second:
        assert (await setup(admin)).status_code == 201
        key_id, raw = await make_key(admin, "read:sources")
        _, other = await make_key(admin, "read:sources")
        assert (await first.get(ME, headers=auth_header(raw))).status_code == 200
        initial = next(r for r in (await admin.get(KEYS)).json() if r["id"] == str(key_id))
        assert (await second.get(ME, headers=auth_header(raw))).status_code == 200
        recent = next(r for r in (await admin.get(KEYS)).json() if r["id"] == str(key_id))
        assert recent == initial
        limited = await second.get(ME, headers=auth_header(raw))
        error(limited, 429, "RATE_LIMITED")
        assert 1 <= int(limited.headers["retry-after"]) <= 60
        assert (await second.get(ME, headers=auth_header(other))).status_code == 200
        app.state.settings.coranto_api_key_rate_limit_per_minute = 0

        async with app.state.sessions() as db:
            await db.execute(
                update(UserApiKey)
                .where(UserApiKey.id == key_id)
                .values(last_used_at=datetime.now(UTC) - timedelta(minutes=6))
            )
            await db.commit()
        assert (await second.get(ME, headers=auth_header(raw))).status_code == 200
        async with app.state.sessions() as db:
            key = (await db.scalars(select(UserApiKey).where(UserApiKey.id == key_id))).one()
            assert key.last_used_ip != initial["last_used_ip"]
            assert datetime.now(UTC) - key.last_used_at < timedelta(seconds=10)
