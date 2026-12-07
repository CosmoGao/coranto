"""仅供测试的本地 IdP，运行时生成签名密钥。"""

import argparse
import base64
import secrets
from datetime import UTC, datetime
from hashlib import sha256
from hmac import compare_digest
from urllib.parse import parse_qs, urlencode, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from uvicorn import run

OIDC_CLIENT = "mock-oidc-client"
FEISHU_CLIENT = "mock-feishu-client"
MOCK_SECRET = "mock-oauth-fixture-only"
PROFILE = {
    "sub": "coranto-fixture-subject",
    "email": "reader@example.com",
    "email_verified": True,
    "name": "模拟登录用户",
}


class MockOAuthIdP:
    def __init__(self, callback_origin: str | None = None) -> None:
        self.app = FastAPI()
        self.callback_origin = callback_origin
        self.origin = ""
        self.pending = {}
        self.codes = {}
        self.access = {}
        self.jwks_requests = 0
        self.userinfo_requests = 0
        self.exchange_requests = 0
        self.token_changes = {}
        self.profile = PROFILE.copy()
        self.feishu = {
            "union_id": "fixture-union",
            "open_id": "fixture-open",
            "name": "飞书模拟用户",
            "email": "feishu@example.com",
        }
        self.algorithm = "RS256"
        self.wrong_signature = False
        self.include_profile_in_token = False
        self.userinfo_sub = None
        self.discovery_overrides = {}
        self.token_redirect = False
        self.rotate()

        self.app.get("/oidc/.well-known/openid-configuration")(self.discovery)
        self.app.get("/oidc/jwks")(self.jwks)
        self.app.get("/{kind}/authorize")(self.authorize)
        self.app.post("/{kind}/authorize")(self.approve)
        self.app.post("/{kind}/token")(self.token)
        self.app.get("/{kind}/userinfo")(self.userinfo)
        self.app.get("/health")(lambda: {"ok": True})

    @property
    def issuer(self) -> str:
        return self.origin + "/oidc"

    def rotate(self) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = secrets.token_hex(6)

    async def discovery(self):
        return {
            "issuer": self.issuer,
            "authorization_endpoint": self.issuer + "/authorize",
            "token_endpoint": self.issuer + "/token",
            "jwks_uri": self.issuer + "/jwks",
            "userinfo_endpoint": self.issuer + "/userinfo",
            "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post"],
            **self.discovery_overrides,
        }

    async def jwks(self):
        self.jwks_requests += 1
        key = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        return {"keys": [{**key, "kid": self.kid, "use": "sig", "alg": "RS256"}]}

    async def authorize(self, kind: str, request: Request):
        args = dict(request.query_params)
        expected_client = OIDC_CLIENT if kind == "oidc" else FEISHU_CLIENT
        callback = urlsplit(args["redirect_uri"])
        if callback.hostname not in {"127.0.0.1", "localhost", "coranto.example.com"} or (
            self.callback_origin
            and not args["redirect_uri"].startswith(self.callback_origin + "/api/v1/auth/oauth/")
        ):
            raise HTTPException(400)
        if (
            args["client_id"] != expected_client
            or args["response_type"] != "code"
            or args["code_challenge_method"] != "S256"
            or not args["nonce"]
        ):
            raise HTTPException(400)
        self.pending[(kind, args["state"])] = args
        return HTMLResponse(
            '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            "<title>模拟身份提供商</title></head><body><main><h1>模拟身份提供商</h1>"
            '<form method="post"><button type="submit">批准模拟授权</button></form>'
            "</main></body></html>"
        )

    async def approve(self, kind: str, state: str):
        if (args := self.pending.pop((kind, state), None)) is None:
            raise HTTPException(400)
        code = secrets.token_urlsafe(32)
        self.codes[(kind, code)] = args
        return RedirectResponse(
            args["redirect_uri"] + "?" + urlencode({"state": state, "code": code}), status_code=302
        )

    async def token(self, kind: str, request: Request):
        self.exchange_requests += 1
        if self.token_redirect:
            return RedirectResponse(self.origin + "/redirect-must-not-be-followed", status_code=307)
        if kind == "feishu":
            form = await request.json()
            if form.get("client_secret") != MOCK_SECRET or form.get("client_id") != FEISHU_CLIENT:
                raise HTTPException(401)
        else:
            form = {
                key: values[0] for key, values in parse_qs((await request.body()).decode()).items()
            }
            basic = "Basic " + base64.b64encode(f"{OIDC_CLIENT}:{MOCK_SECRET}".encode()).decode()
            valid_post = (
                form.get("client_id") == OIDC_CLIENT and form.get("client_secret") == MOCK_SECRET
            )
            if request.headers.get("Authorization") != basic and not valid_post:
                raise HTTPException(401)
        args = self.codes.pop((kind, form.get("code")), None)
        if not args or form.get("redirect_uri") != args["redirect_uri"]:
            raise HTTPException(400)
        challenge = base64.urlsafe_b64encode(sha256(form["code_verifier"].encode()).digest())
        if not compare_digest(challenge.decode().rstrip("="), args["code_challenge"]):
            raise HTTPException(400)
        access_token = secrets.token_urlsafe(32)
        self.access[(kind, access_token)] = True
        response = {"access_token": access_token, "token_type": "Bearer"}
        if kind == "feishu":
            return {"code": 0, **response}
        now = int(datetime.now(UTC).timestamp())
        claims = {
            "sub": self.profile["sub"],
            "iss": self.issuer,
            "aud": OIDC_CLIENT,
            "nonce": args["nonce"],
            "exp": now + 120,
            "iat": now,
            "nbf": now - 1,
        }
        if self.include_profile_in_token:
            claims.update(self.profile)
        claims.update(self.token_changes)
        if self.algorithm == "none":
            signing_key = None
        elif self.algorithm == "HS256":
            signing_key = secrets.token_bytes(32)
        elif self.wrong_signature:
            signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        else:
            signing_key = self.key
        response["id_token"] = jwt.encode(
            claims, signing_key, algorithm=self.algorithm, headers={"kid": self.kid}
        )
        return response

    async def userinfo(self, kind: str, request: Request):
        self.userinfo_requests += 1
        token = request.headers.get("Authorization", "").removeprefix("Bearer ")
        if (kind, token) not in self.access:
            raise HTTPException(401)
        if kind == "feishu":
            return {"code": 0, "data": self.feishu}
        return {**self.profile, "sub": self.userinfo_sub or self.profile["sub"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--callback-origin", required=True)
    args = parser.parse_args()
    fixture = MockOAuthIdP(callback_origin=args.callback_origin)
    fixture.origin = f"http://127.0.0.1:{args.port}"
    run(fixture.app, host="127.0.0.1", port=args.port, access_log=False)
