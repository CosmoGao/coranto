import asyncio
from hashlib import sha256
from uuid import UUID

import pytest
from pydantic import ValidationError
from sqlalchemy import select, text

from app.api.v1 import health
from app.core.buildinfo import get_build_info
from app.core.config import Settings
from app.core.security import COOKIE_NAME
from app.models.accounts import User, UserSession

ADMIN = {
    "email": "Admin@Example.com",
    "username": "Founder",
    "display_name": "编辑管理员",
    "password": "fake-admin-fixture",
}
MEMBER = {
    "email": "member@example.com",
    "username": "member",
    "display_name": "值班编辑",
    "password": "员" * 10,
    "role": "member",
    "daily_token_quota": 150_000,
}
AUTH = "/api/v1/auth"
USERS = "/api/v1/admin/users"


async def setup(client):
    return await client.post(f"{AUTH}/setup", json=ADMIN)


async def login(client, identifier, password):
    return await client.post(f"{AUTH}/login", json={"identifier": identifier, "password": password})


async def test_setup_password_minimum(new_client):
    async with new_client() as client:
        rejected = await client.post(f"{AUTH}/setup", json={**ADMIN, "password": "字" * 9})
        assert rejected.status_code == 422
        assert "password" in rejected.json()["error"]["details"]["fields"]
        accepted = await client.post(f"{AUTH}/setup", json={**ADMIN, "password": "字" * 10})
        assert accepted.status_code == 201


async def test_one_admin_under_concurrent_setup_and_session_hash(app, new_client):
    async with new_client() as first, new_client() as second:
        assert (await first.get(f"{AUTH}/setup-status")).json() == {"initialized": False}
        results = await asyncio.gather(setup(first), setup(second))
        assert sorted(r.status_code for r in results) == [201, 403]
        created = next(response for response in results if response.status_code == 201)
        assert created.json()["username"] == "founder"
        assert created.json()["email"] == "admin@example.com"
        assert created.json()["role"] == "admin"
        assert "password_hash" not in created.json()
        cookie = created.headers["set-cookie"]
        assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Path=/" in cookie
        token = created.cookies[COOKIE_NAME]
        async with app.state.sessions() as db:
            users = (await db.scalars(select(User))).all()
            assert len(users) == 1
            assert users[0].password_hash.startswith("$argon2id$")
            assert (await db.scalar(select(UserSession.token_hash))) == sha256(
                token.encode()
            ).hexdigest()
        assert (await first.get(f"{AUTH}/setup-status")).json() == {"initialized": True}
        assert (await setup(first)).json()["error"]["code"] == "SETUP_COMPLETE"


async def test_permissions_logout_disable_and_reenable(app, new_client):
    async with new_client() as admin, new_client() as member, new_client() as second:
        assert (await setup(admin)).status_code == 201
        row = await admin.post(USERS, json=MEMBER)
        assert row.status_code == 201
        user_id = row.json()["id"]
        assert row.json()["daily_token_quota"] == 150_000
        assert (await login(member, "MEMBER", MEMBER["password"])).status_code == 200
        assert (await login(second, MEMBER["email"], MEMBER["password"])).status_code == 200
        assert (await member.get(USERS)).status_code == 403
        assert (await member.get(f"{USERS}/{user_id}")).status_code == 403
        assert (await member.post(USERS, json=MEMBER)).status_code == 403
        assert (await member.patch(f"{USERS}/{user_id}", json={"role": "admin"})).status_code == 403

        token = member.cookies[COOKIE_NAME]
        logout = await member.post(f"{AUTH}/logout")
        assert logout.status_code == 204
        assert "Max-Age=0" in logout.headers["set-cookie"]
        member.cookies.set(COOKIE_NAME, token)
        assert (await member.get(f"{AUTH}/me")).status_code == 401
        assert (await second.get(f"{AUTH}/me")).status_code == 200
        member.cookies.clear()
        assert (await login(member, MEMBER["email"], MEMBER["password"])).status_code == 200

        disabled = await admin.patch(
            f"{USERS}/{user_id}", json={"is_active": False, "daily_token_quota": 0}
        )
        assert disabled.status_code == 200
        assert disabled.json()["daily_token_quota"] == 0
        async with app.state.sessions() as db:
            sessions = (
                await db.scalars(select(UserSession).where(UserSession.user_id == UUID(user_id)))
            ).all()
            assert len(sessions) == 3 and all(s.revoked_at is not None for s in sessions)
        for client in (member, second):
            assert (await client.get(f"{AUTH}/me")).status_code == 401
        assert (await login(second, "member", MEMBER["password"])).status_code == 401
        assert (
            await admin.patch(f"{USERS}/{user_id}", json={"is_active": True})
        ).status_code == 200
        assert (await member.get(f"{AUTH}/me")).status_code == 401
        assert (await login(second, "member", MEMBER["password"])).status_code == 200


async def test_csrf_secure_cookie_preferences_and_last_admin(new_client):
    async with new_client(origin="https://coranto.example.com") as admin, new_client() as second:
        denied = await admin.post(
            f"{AUTH}/setup", json=ADMIN, headers={"Origin": "https://elsewhere.example"}
        )
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "CSRF_REJECTED"
        created = await setup(admin)
        assert created.status_code == 201
        assert "Secure" in created.headers["set-cookie"]
        assert created.headers["cache-control"] == "no-store"
        denied = await admin.patch(
            f"{USERS}/{created.json()['id']}", json={"is_active": False, "role": "member"}
        )
        assert denied.status_code == 409 and denied.json()["error"]["code"] == "LAST_ADMIN"
        assert (await login(second, ADMIN["email"], ADMIN["password"])).status_code == 200
        second.headers.pop("origin")
        assert (
            await second.patch(f"{AUTH}/me/preferences", json={"theme_preference": "dark"})
        ).status_code == 403
        preferences = await second.patch(
            f"{AUTH}/me/preferences",
            headers={"Referer": "http://localhost:8080/reader"},
            json={
                "theme_preference": "dark",
                "preferred_lang": "en",
                "tag_auto_create_mode": "match_only",
            },
        )
        assert preferences.status_code == 200
        assert preferences.json()["theme_preference"] == "dark"
        changed = await admin.patch(
            f"{AUTH}/me/preferences",
            json={"current_password": ADMIN["password"], "new_password": "新" * 10},
        )
        assert changed.status_code == 200
        assert (await admin.get(f"{AUTH}/me")).status_code == 200
        assert (await second.get(f"{AUTH}/me")).status_code == 401
        reset = await admin.patch(f"{USERS}/{created.json()['id']}", json={"password": "重" * 10})
        assert reset.status_code == 200
        assert (await admin.get(f"{AUTH}/me")).status_code == 401


@pytest.mark.parametrize("port", ["", ":5443"])
async def test_https_proxy_origin_cors_and_secure_cookie(new_client, port):
    origin = f"https://coranto.example.com{port}"
    denied_origin = "https://coranto.example.com:8443"
    async with new_client(origin=origin) as client:
        for request_origin, status in [(origin, 200), (denied_origin, 400)]:
            preflight = await client.options(
                f"{AUTH}/setup",
                headers={
                    "Origin": request_origin,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "Content-Type",
                },
            )
            assert preflight.status_code == status
            if status == 200:
                assert preflight.headers["access-control-allow-origin"] == origin
                assert preflight.headers["access-control-allow-credentials"] == "true"
            else:
                assert "access-control-allow-origin" not in preflight.headers

        rejected = await client.post(f"{AUTH}/setup", json=ADMIN, headers={"Origin": denied_origin})
        assert rejected.status_code == 403
        assert rejected.json()["error"]["code"] == "CSRF_REJECTED"
        response = await setup(client)
        assert response.status_code == 201
        assert "Secure" in response.headers["set-cookie"]
        assert response.headers["access-control-allow-origin"] == origin
        assert (await client.get(f"{AUTH}/me")).status_code == 200


@pytest.mark.parametrize("raw", ["", "  \t  "])
def test_optional_previous_key_accepts_blank_env(monkeypatch, raw):
    monkeypatch.setenv("CORANTO_SECRET_KEY_PREVIOUS", raw)
    settings = Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://localhost/coranto",
        coranto_secret_key="fixture-key-" + "a" * 32,
    )
    assert settings.coranto_secret_key_previous is None


@pytest.mark.parametrize("key", ["", "a" * 31, "change-me-" + "a" * 32])
def test_current_key_remains_required_and_strong(key):
    with pytest.raises(ValidationError, match="coranto_secret_key"):
        Settings(
            _env_file=None,
            database_url="postgresql+asyncpg://localhost/coranto",
            coranto_secret_key=key,
        )


async def test_user_search_conflict_and_utc_usage(app, new_client):
    async with new_client() as admin:
        assert (await setup(admin)).status_code == 201
        member = await admin.post(USERS, json=MEMBER)
        assert member.status_code == 201
        member_id = UUID(member.json()["id"])
        duplicate = await admin.post(USERS, json={**MEMBER, "username": "other"})
        assert duplicate.status_code == 409
        assert "email" in duplicate.json()["error"]["details"]["fields"]
        async with app.state.engine.begin() as connection:
            await connection.execute(
                text("""
                    INSERT INTO llm_usage_logs
                    (id, user_id, billed_scope, task_type, model_tier, model_name, total_tokens,
                     status, created_at)
                    VALUES
                    (gen_random_uuid(), :id, 'user', 'enrich', 'light', 'fixture', 321, 'ok',
                     now()),
                    (gen_random_uuid(), :id, 'user', 'enrich', 'light', 'fixture', 999, 'ok',
                     now() - interval '1 day'),
                    (gen_random_uuid(), :id, 'system_shared', 'enrich', 'light', 'fixture', 999,
                     'ok', now())
                """),
                {"id": member_id},
            )
        query = await admin.get(USERS, params={"q": "值班", "role": "member", "sort": "name_asc"})
        assert query.status_code == 200
        assert query.json()["total"] == 1
        assert query.json()["items"][0]["used_today"] == 321
        assert (await admin.get(f"{USERS}/{member_id}")).json()["used_today"] == 321
        bad = await admin.post(USERS, json={**MEMBER, "password": "short"})
        assert bad.status_code == 422
        assert bad.json()["error"]["details"]["fields"]["password"] == "输入太短。"
        assert "short" not in bad.text


async def test_health_and_atomic_login_rate_limit(new_client, monkeypatch):
    monkeypatch.setattr("app.core.security.LOGIN_ATTEMPTS", 1)
    async with new_client() as client:
        for path in ("/api/v1/healthz", "/api/v1/readyz"):
            response = await client.get(path)
            assert response.status_code == 200
            assert response.json() == {"status": "ok"}
        assert (await login(client, "sample", "fake-password")).status_code == 401
        assert (await login(client, "sample", "fake-password")).status_code == 429


async def test_version_is_public_and_uncacheable(new_client, monkeypatch, tmp_path):
    path = tmp_path / "buildinfo.json"
    path.write_text('{"version":"main","commit":"ABCDEF0123","path":"/builder"}', encoding="utf-8")
    monkeypatch.setattr(health, "get_build_info", lambda: get_build_info(path))
    async with new_client() as client:
        response = await client.get("/api/v1/version")
        assert response.status_code == 200
        assert response.json() == {"version": "main", "commit": "abcdef0"}
        assert response.headers["cache-control"] == "no-store"
