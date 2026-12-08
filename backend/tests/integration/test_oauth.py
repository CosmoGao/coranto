import asyncio
import hashlib
from socket import AF_INET, SOCK_STREAM, socket
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from uvicorn import Config, Server

from app.core.crypto import CredentialCipher, credential_aad
from app.core.errors import AppError
from app.models.accounts import OAuthProvider, User
from app.services import oauth_service as oauth
from app.services.oauth_service import Transaction
from tests.fixtures.oauth_idp import FEISHU_CLIENT, MOCK_SECRET, OIDC_CLIENT, MockOAuthIdP

AUTH = "/api/v1/auth"
OAUTH = AUTH + "/oauth"
ADMIN = "/api/v1/admin/oauth-providers"
IDENTITIES = OAUTH + "/identities"
PASSWORD = "fixture-password-42"
OWNER = {
    "username": "oauth-owner",
    "email": "owner@example.com",
    "display_name": "测试管理账号",
    "password": PASSWORD,
}


@pytest.fixture
async def idp(app):
    mock = MockOAuthIdP()
    ready = asyncio.Event()

    class FixtureServer(Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            ready.set()

    server = FixtureServer(Config(mock.app, log_level="error", access_log=False))
    with socket(AF_INET, SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        mock.origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
        app.state.settings.coranto_oauth_host_allowlist = "127.0.0.1"
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(5):
                await ready.wait()
            yield mock
        finally:
            server.should_exit = True
            await task


@pytest.fixture
def admission_errors(monkeypatch):
    # 回调把准入错误重定向至登录页，同时核验重定向前的服务层状态码。
    errors: list[AppError] = []
    finish_flow = oauth.finish_flow

    async def record_error(*args):
        try:
            return await finish_flow(*args)
        except AppError as error:
            errors.append(error)
            raise

    monkeypatch.setattr(oauth, "finish_flow", record_error)
    return errors


async def setup(client):
    response = await client.post(AUTH + "/setup", json=OWNER)
    assert response.status_code == 201
    assert response.json()["has_local_password"] is True
    return response.json()


def config(idp, kind="oidc", **overrides):
    fields = {
        "slug": f"mock-{kind}",
        "provider_type": kind,
        "display_name": f"模拟 {kind}",
        "is_enabled": True,
        "client_secret": MOCK_SECRET,
    }
    if kind == "oidc":
        fields.update(client_id=OIDC_CLIENT, issuer_url=idp.issuer)
    else:
        fields.update(
            client_id=FEISHU_CLIENT,
            authorize_url=idp.origin + "/feishu/authorize",
            token_url=idp.origin + "/feishu/token",
            userinfo_url=idp.origin + "/feishu/userinfo",
        )
    return {**fields, **overrides}


async def create(client, idp, kind="oidc", **overrides):
    response = await client.post(ADMIN, json=config(idp, kind, **overrides))
    assert response.status_code == 201, response.text
    assert MOCK_SECRET not in response.text and "client_secret" not in response.json()
    return response.json()


def assert_error(response, code, status=403):
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code


async def pending(client, kind="oidc", slug=None, **params):
    slug = slug or f"mock-{kind}"
    start = await client.get(f"{OAUTH}/{slug}/start", params=params)
    assert start.status_code == 302, start.text
    assert start.headers["cache-control"] == "no-store"
    assert start.headers["referrer-policy"] == "no-referrer"
    assert "HttpOnly" in start.headers["set-cookie"]
    assert "Path=/api/v1/auth/oauth" in start.headers["set-cookie"]
    authorize = start.headers["location"]
    state = parse_qs(urlsplit(authorize).query)["state"][0]
    async with AsyncClient(trust_env=False) as browser:
        assert (await browser.get(authorize)).status_code == 200
        approval = await browser.post(authorize)
    assert approval.status_code == 302
    return approval.headers["location"], state


async def roundtrip(client, kind="oidc", slug=None, **params):
    callback, _ = await pending(client, kind, slug, **params)
    response = await client.get(callback)
    assert response.status_code == 302
    return response


async def test_default_setup_origin_and_local_password(app, new_client, idp):
    async with new_client() as client:
        assert (await client.get(OAUTH + "/providers")).json() == []
        # 初始化门槛先于会话、提供商及参数校验。
        for suffix in ("/start", "/start?intent=link", "/callback"):
            assert_error(await client.get(OAUTH + "/mock-oidc" + suffix), "SETUP_REQUIRED")
        await setup(client)
        assert (await client.get(OAUTH + "/providers")).json() == []
        assert_error(await client.get(OAUTH + "/mock-oidc/start"), "OAUTH_PROVIDER_NOT_FOUND", 404)
        await create(client, idp)
        for headers in ({"Host": "other.example.com"}, {"X-Forwarded-Proto": "https,http"}):
            assert_error(
                await client.get(OAUTH + "/mock-oidc/start", headers=headers),
                "OAUTH_ORIGIN_NOT_ALLOWED",
                400,
            )
        app.state.settings.coranto_public_base_url = "https://coranto.example.com:5443"
        start = await client.get(OAUTH + "/mock-oidc/start", headers={"Host": "other.example.com"})
        assert start.status_code == 302
        assert "Secure" in start.headers["set-cookie"]
        assert parse_qs(urlsplit(start.headers["location"]).query)["redirect_uri"] == [
            "https://coranto.example.com:5443" + OAUTH + "/mock-oidc/callback",
        ]
        assert (await client.post(AUTH + "/logout")).status_code == 204
        login = await client.post(
            AUTH + "/login", json={"identifier": OWNER["username"], "password": PASSWORD}
        )
        assert login.status_code == 200 and login.json()["has_local_password"] is True


async def test_admin_crud_env_and_session_isolation(app, new_client, idp):
    settings = app.state.settings
    settings.coranto_oidc_client_id = OIDC_CLIENT
    settings.coranto_oidc_client_secret = type(settings.coranto_oidc_client_secret)(MOCK_SECRET)
    settings.coranto_oidc_issuer_url = idp.issuer
    settings.coranto_feishu_client_id = FEISHU_CLIENT  # 不完整的配置保持关闭。
    async with new_client() as client, new_client() as member:
        await setup(client)
        for path in (OAUTH + "/providers", OAUTH + "/oidc/start", OAUTH + "/oidc/callback"):
            for header in ("", "Basic placeholder"):
                assert_error(
                    await client.get(path, headers={"Authorization": header}), "SESSION_REQUIRED"
                )
        assert_error(await member.get(OAUTH + "/oidc/start?intent=link"), "UNAUTHORIZED", 401)
        created = await client.post(
            "/api/v1/admin/users",
            json={
                **OWNER,
                "email": "member@example.com",
                "username": "fixture-member",
            },
        )
        assert created.status_code == 201
        assert (
            await member.post(
                AUTH + "/login", json={"identifier": "fixture-member", "password": PASSWORD}
            )
        ).is_success
        assert_error(await member.get(ADMIN), "FORBIDDEN")
        key = await client.post(
            "/api/v1/api-keys", json={"name": "fixture", "scopes": ["read:articles"]}
        )
        headers = {"Authorization": "Bearer " + key.json()["secret_key"]}
        for path in (OAUTH + "/oidc/start?intent=link", IDENTITIES, ADMIN):
            assert_error(await client.get(path, headers=headers), "SESSION_REQUIRED")
        assert_error(
            await client.delete(IDENTITIES + "/" + created.json()["id"], headers=headers),
            "SESSION_REQUIRED",
        )
        assert_error(
            await client.post(ADMIN, json=config(idp), headers=headers), "SESSION_REQUIRED"
        )

        response = await client.get(ADMIN)
        (managed,) = response.json()
        assert managed["source"] == "environment" and managed["id"] == "env:oidc"
        assert managed["credential_configured"] and MOCK_SECRET not in response.text
        env_path = ADMIN + "/env:oidc"
        assert_error(
            await client.patch(env_path, json={"display_name": "New"}),
            "OAUTH_PROVIDER_READ_ONLY",
            409,
        )
        assert_error(await client.delete(env_path), "OAUTH_PROVIDER_READ_ONLY", 409)
        assert_error(
            await client.post(ADMIN, json=config(idp, slug="oidc")), "OAUTH_SLUG_CONFLICT", 409
        )
        assert (await client.post(env_path + "/test")).json()["ok"] is True

        row = await create(client, idp, is_enabled=False)
        path = ADMIN + "/" + row["id"]
        assert row["credential_configured"] and row["is_enabled"] is False
        assert {item["slug"] for item in (await client.get(OAUTH + "/providers")).json()} == {
            "oidc"
        }
        async with app.state.sessions() as db:
            stored = await db.get(OAuthProvider, UUID(row["id"]))
            encrypted = stored.encrypted_client_secret
            assert MOCK_SECRET not in encrypted
            aad = credential_aad("oauth_providers", stored.id, "encrypted_client_secret")
            assert (
                CredentialCipher.from_settings(settings).decrypt(encrypted, aad=aad).decode()
                == MOCK_SECRET
            )
        changed = await client.patch(path, json={"client_secret": "", "is_enabled": True})
        assert changed.status_code == 200 and changed.json()["is_enabled"]
        assert (
            "client_secret" not in changed.json()
            and MOCK_SECRET not in (await client.get(path)).text
        )
        async with app.state.sessions() as db:
            assert (
                await db.get(OAuthProvider, UUID(row["id"]))
            ).encrypted_client_secret == encrypted
        assert (await client.post(path + "/test")).json()["ok"]
        assert (await client.delete(path)).status_code == 204
        assert_error(await client.get(path), "OAUTH_PROVIDER_NOT_FOUND", 404)


async def test_oidc_login_pkce_rotation_first_password_and_unlink(app, new_client, idp):
    async with new_client() as admin, new_client() as browser:
        await setup(admin)
        await create(admin, idp, auto_register=True, allowed_email_domains=["Example.COM"])
        callback, state = await pending(browser, next="/settings?tab=profile#password-heading")
        key = "coranto:oauth:tx:" + hashlib.sha256(state.encode()).hexdigest()
        raw = await app.state.redis.get(key)
        assert 0 < await app.state.redis.ttl(key) <= 600
        tx = Transaction.model_validate_json(raw)
        assert tx.code_verifier and tx.code_verifier not in callback
        binding = browser.cookies.get("coranto_oauth_state")
        assert binding not in raw.decode()
        assert tx.binding_hash == hashlib.sha256(binding.encode()).hexdigest()
        # 两个并行回调只允许一个消耗状态并交换授权码。
        responses = await asyncio.gather(
            *[
                browser.get(callback, headers={"Cookie": f"coranto_oauth_state={binding}"})
                for _ in range(2)
            ]
        )
        assert {r.headers["location"] for r in responses} == {
            "/settings?tab=profile#password-heading",
            "/login?oauth_error=invalid_state",
        }
        assert await app.state.redis.get(key) is None
        assert idp.exchange_requests == idp.jwks_requests == idp.userinfo_requests == 1
        me = (await browser.get(AUTH + "/me")).json()
        assert me["email"] == idp.profile["email"] and me["role"] == "member"
        assert me["has_local_password"] is False
        async with app.state.sessions() as db:
            user = await db.scalar(select(User).where(User.email == me["email"]))
            assert user.password_hash.startswith("!oauth:")
        (link,) = (await browser.get(IDENTITIES)).json()
        path = IDENTITIES + "/" + link["id"]
        assert link["external_subject"] == idp.profile["sub"] and link["last_login_at"]
        assert_error(await admin.delete(path), "NOT_FOUND", 404)
        assert_error(await browser.delete(path), "CANNOT_UNLINK_LAST_AUTH", 409)
        assert_error(
            await browser.post(
                AUTH + "/login", json={"identifier": me["username"], "password": PASSWORD}
            ),
            "INVALID_LOGIN",
            401,
        )
        idp.rotate()
        assert (await roundtrip(browser, next="//foreign.example.com")).headers[
            "location"
        ] == "/reader"
        assert idp.jwks_requests == 2
        save = await browser.patch(AUTH + "/me/preferences", json={"new_password": PASSWORD})
        assert save.status_code == 200 and save.json()["has_local_password"] is True
        denied = await browser.patch(AUTH + "/me/preferences", json={"new_password": PASSWORD})
        assert_error(denied, "VALIDATION_ERROR", 422)
        assert (await browser.delete(path)).status_code == 204
        assert (await browser.post(AUTH + "/logout")).status_code == 204
        assert (
            await browser.post(
                AUTH + "/login",
                json={"identifier": me["username"], "password": PASSWORD},
            )
        ).is_success


async def test_binding_requires_originating_browser_session(new_client, idp):
    async with new_client() as owner, new_client() as other:
        user = await setup(owner)
        await create(owner, idp)
        await other.post(
            AUTH + "/login", json={"identifier": OWNER["username"], "password": PASSWORD}
        )
        callback, _ = await pending(owner, intent="link")
        binding = owner.cookies.get("coranto_oauth_state")
        session = other.cookies.get("coranto_session")
        assert (
            await other.get(
                callback,
                headers={"Cookie": f"coranto_oauth_state={binding}; coranto_session={session}"},
            )
        ).headers["location"] == "/login?oauth_error=session_changed"
        assert idp.exchange_requests == 0
        assert (await owner.get(IDENTITIES)).json() == []
        response = await roundtrip(owner, intent="link")
        assert response.headers["location"] == "/settings?tab=connections&oauth_result=linked"
        (link,) = (await owner.get(IDENTITIES)).json()
        assert link["last_login_at"] is None
        await other.post(AUTH + "/logout")
        assert (await roundtrip(other)).headers["location"] == "/reader"
        assert (await other.get(AUTH + "/me")).json()["id"] == user["id"]
        assert (await owner.delete(IDENTITIES + "/" + link["id"])).status_code == 204


async def test_missing_forged_and_replayed_state(new_client, idp):
    async with new_client() as owner, new_client() as browser, new_client() as stranger:
        await setup(owner)
        await create(owner, idp, auto_register=True)
        callback, _ = await pending(browser)
        for client in (stranger, browser):
            assert (await client.get(callback)).headers[
                "location"
            ] == "/login?oauth_error=invalid_state"
        callback, _ = await pending(browser)
        assert (
            await browser.get(
                callback,
                headers={"Cookie": "coranto_oauth_state=" + "x" * 43},
            )
        ).headers["location"] == "/login?oauth_error=invalid_state"
        assert (await browser.get(callback)).headers[
            "location"
        ] == "/login?oauth_error=invalid_state"
        assert idp.exchange_requests == 0


async def test_oidc_rejects_untrusted_assertions(new_client, idp):
    async with new_client() as owner, new_client() as browser:
        await setup(owner)
        await create(owner, idp, auto_register=True)
        scenarios = [
            {"algorithm": "none"},
            {"algorithm": "HS256"},
            {"wrong_signature": True},
            {"token_changes": {"aud": "wrong-client"}},
            {"token_changes": {"aud": [OIDC_CLIENT, "unexpected-client"], "azp": OIDC_CLIENT}},
            {"token_changes": {"nonce": "wrong"}},
            {"token_changes": {"iss": "https://other.example.com"}},
            {"token_changes": {"sub": ""}},
            {"token_changes": {"nbf": 4_000_000_000}},
            {"token_changes": {"iat": 4_000_000_000}},
            {"token_changes": {"exp": 1}},
            {"userinfo_sub": "wrong-subject"},
        ]
        for overrides in scenarios:
            for key, value in overrides.items():
                original = getattr(idp, key)
                setattr(idp, key, value)
            assert (await roundtrip(browser)).headers[
                "location"
            ] == "/login?oauth_error=invalid_identity"
            assert (await browser.get(AUTH + "/me")).status_code == 401
            setattr(idp, key, original)


async def test_provider_requests_fail_closed(app, new_client, idp):
    async with new_client() as owner, new_client() as browser:
        await setup(owner)
        row = await create(owner, idp)
        probe = ADMIN + "/" + row["id"] + "/test"
        app.state.settings.coranto_oauth_host_allowlist = ""
        assert_error(await owner.post(probe), "SSRF_BLOCKED", 400)
        assert_error(await browser.get(OAUTH + "/mock-oidc/start"), "SSRF_BLOCKED", 400)
        app.state.settings.coranto_oauth_host_allowlist = (
            "127.0.0.1,169.254.169.254,metadata.google.internal"
        )
        idp.discovery_overrides = {"jwks_uri": "http://169.254.169.254/key"}
        assert_error(await owner.post(probe), "SSRF_BLOCKED", 400)
        idp.discovery_overrides = {"jwks_uri": "http://metadata.google.internal/key"}
        assert_error(await owner.post(probe), "SSRF_BLOCKED", 400)
        idp.discovery_overrides = {"issuer": "https://other.example.com"}
        assert_error(await owner.post(probe), "OAUTH_PROVIDER_UNAVAILABLE", 502)
        idp.discovery_overrides = {}
        idp.token_redirect = True
        assert (await roundtrip(browser)).headers[
            "location"
        ] == "/login?oauth_error=provider_unavailable"


async def test_admission_controls_prevent_implicit_email_takeover(new_client, idp):
    async with new_client() as owner, new_client() as browser:
        user = await setup(owner)
        row = await create(owner, idp)
        provider_path = ADMIN + "/" + row["id"]

        async def rejected(key):
            assert (await roundtrip(browser)).headers["location"] == "/login?oauth_error=" + key
            assert (await browser.get(AUTH + "/me")).status_code == 401

        await rejected("registration_disabled")
        assert (
            await owner.patch(
                provider_path,
                json={
                    "auto_register": True,
                    "allowed_email_domains": ["example.com"],
                    "default_role": "admin",
                },
            )
        ).is_success
        idp.profile["email_verified"] = "true"
        await rejected("email_domain_not_allowed")
        idp.profile.update(email="user@elsewhere.com", email_verified=True)
        await rejected("email_domain_not_allowed")
        idp.profile["email"] = OWNER["email"]
        await rejected("email_exists_bind_required")
        assert (
            await owner.patch(provider_path, json={"auto_link_by_verified_email": True})
        ).is_success
        idp.profile["email_verified"] = False
        await rejected("email_exists_bind_required")
        idp.profile.update(email="new-user@example.com", email_verified=True)
        assert (await roundtrip(browser)).headers["location"] == "/reader"
        assert (await browser.get(AUTH + "/me")).json()["role"] == "admin"
        idp.profile.update(email=OWNER["email"], sub="owner-external")
        assert (await roundtrip(browser)).headers["location"] == "/reader"
        assert (await browser.get(AUTH + "/me")).json()["id"] == user["id"]


@pytest.mark.parametrize(
    ("union", "claims", "external_email", "account_email"),
    [
        (True, {}, "feishu@example.com", "feishu@example.com"),
        (False, {"enterprise_email": "TEAM@EXAMPLE.COM"}, "team@example.com", "team@example.com"),
        (True, {"enterprise_email": "invalid"}, "feishu@example.com", "feishu@example.com"),
        (True, {"email_verified": False}, "feishu@example.com", None),
    ],
    ids=["email", "enterprise-first", "invalid-enterprise", "explicitly-unverified"],
)
async def test_feishu_v2_exchange_v1_userinfo(
    new_client, idp, union, claims, external_email, account_email
):
    async with new_client() as owner, new_client() as browser:
        await setup(owner)
        await create(owner, idp, "feishu", auto_register=True)
        idp.feishu.update(claims)
        if not union:
            del idp.feishu["union_id"]
        response = await roundtrip(browser, "feishu", next="https://foreign.example.com")
        assert response.headers["location"] == "/reader"
        me = (await browser.get(AUTH + "/me")).json()
        assert me["display_name"] == "飞书模拟用户" and not me["has_local_password"]
        if account_email is None:
            assert me["email"].endswith("@oauth.invalid")
        else:
            assert me["email"] == account_email
        (link,) = (await browser.get(IDENTITIES)).json()
        assert link["external_subject"] == ("union:fixture-union" if union else "open:fixture-open")
        assert link["external_email"] == external_email
        assert idp.exchange_requests == idp.userinfo_requests == 1


@pytest.mark.parametrize(
    "claims",
    [
        {"email": "OWNER@EXAMPLE.COM"},
        {"enterprise_email": "OWNER@EXAMPLE.COM"},
        {"email": "OWNER@EXAMPLE.COM", "enterprise_email": "team@elsewhere.com"},
        {"email": "personal@elsewhere.com", "enterprise_email": "OWNER@EXAMPLE.COM"},
        {"email": OWNER["email"], "enterprise_email": "OWNER@EXAMPLE.COM"},
    ],
    ids=["email", "enterprise-email", "personal-match", "enterprise-match", "same-address"],
)
async def test_feishu_auto_links_matching_email(new_client, idp, claims):
    idp.feishu.pop("email")
    idp.feishu.update(claims)
    async with new_client() as owner, new_client() as browser:
        user = await setup(owner)
        await create(
            owner,
            idp,
            "feishu",
            auto_link_by_verified_email=True,
            allowed_email_domains=["example.com"],
        )
        for _ in range(2):
            assert (await roundtrip(browser, "feishu")).headers["location"] == "/reader"
            assert (await browser.get(AUTH + "/me")).json()["id"] == user["id"]
            (link,) = (await browser.get(IDENTITIES)).json()
            assert link["external_email"] == OWNER["email"]


@pytest.mark.parametrize(
    ("claims", "auto_link", "allowed_domains", "code", "status"),
    [
        ({"email": OWNER["email"]}, False, [], "email_exists_bind_required", 409),
        (
            {"enterprise_email": OWNER["email"], "email_verified": False},
            True,
            [],
            "email_exists_bind_required",
            409,
        ),
        (
            {"email": OWNER["email"], "enterprise_email": "other@company.example.com"},
            True,
            ["company.example.com"],
            "email_domain_not_allowed",
            403,
        ),
        (
            {"email": "new@example.com", "enterprise_email": "other@company.example.com"},
            True,
            ["example.com"],
            "email_domain_not_allowed",
            403,
        ),
    ],
    ids=["link-disabled", "explicitly-unverified", "link-domain", "registration-domain"],
)
async def test_feishu_rejects_ineligible_email(
    new_client, idp, admission_errors, claims, auto_link, allowed_domains, code, status
):
    idp.feishu.update(claims)
    async with new_client() as owner, new_client() as browser:
        await setup(owner)
        await create(
            owner,
            idp,
            "feishu",
            auto_register=True,
            auto_link_by_verified_email=auto_link,
            allowed_email_domains=allowed_domains,
        )
        response = await roundtrip(browser, "feishu")
        assert response.headers["location"] == f"/login?oauth_error={code}"
        (error,) = admission_errors
        assert (error.status, error.code) == (status, f"OAUTH_{code.upper()}")
        assert (await browser.get(AUTH + "/me")).status_code == 401
        assert (await owner.get(IDENTITIES)).json() == []


async def test_feishu_email_conflict_requires_manual_binding(new_client, idp, admission_errors):
    enterprise = "member@company.example.com"
    idp.feishu.update(email=OWNER["email"], enterprise_email=enterprise)
    async with new_client() as owner, new_client() as browser:
        await setup(owner)
        created = await owner.post(
            "/api/v1/admin/users",
            json={**OWNER, "email": enterprise, "username": "fixture-member"},
        )
        assert created.status_code == 201
        await create(
            owner,
            idp,
            "feishu",
            auto_link_by_verified_email=True,
            allowed_email_domains=["example.com"],
        )
        response = await roundtrip(browser, "feishu")
        assert response.headers["location"] == "/login?oauth_error=email_conflict_bind_required"
        (error,) = admission_errors
        assert (error.status, error.code) == (409, "OAUTH_EMAIL_CONFLICT_BIND_REQUIRED")
        assert (await browser.get(AUTH + "/me")).status_code == 401
        assert (await owner.get(IDENTITIES)).json() == []

        response = await roundtrip(owner, "feishu", intent="link")
        assert response.headers["location"] == "/settings?tab=connections&oauth_result=linked"
        (link,) = (await owner.get(IDENTITIES)).json()
        assert link["external_email"] == enterprise


@pytest.mark.parametrize("verified", [None, False, "true"], ids=["missing", "false", "string"])
async def test_oidc_auto_link_requires_boolean_true(new_client, idp, admission_errors, verified):
    idp.profile["email"] = OWNER["email"]
    if verified is None:
        del idp.profile["email_verified"]
    else:
        idp.profile["email_verified"] = verified
    idp.include_profile_in_token = True
    async with new_client() as owner, new_client() as browser:
        await setup(owner)
        await create(owner, idp, auto_link_by_verified_email=True)
        response = await roundtrip(browser)
        assert response.headers["location"] == "/login?oauth_error=email_exists_bind_required"
        (error,) = admission_errors
        assert (error.status, error.code) == (409, "OAUTH_EMAIL_EXISTS_BIND_REQUIRED")
        assert (await browser.get(AUTH + "/me")).status_code == 401
        assert (await owner.get(IDENTITIES)).json() == []
