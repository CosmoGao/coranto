import hmac
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.requests import ClientDisconnect

from app.config import MAX_REQUEST_BYTES, Settings
from app.renderer import Renderer, RenderFailure
from app.schemas import RenderRequest, RenderResponse


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    renderer = Renderer(settings.coranto_sandbox_max_concurrency)
    token = settings.coranto_sandbox_token.get_secret_value().encode()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, debug=False)
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.CRITICAL)

    @app.get("/healthz")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/v1/render", response_model=RenderResponse)
    async def render(request: Request) -> RenderResponse | JSONResponse:
        supplied = request.headers.get("X-Sandbox-Token", "").encode()
        if token and not hmac.compare_digest(supplied, token):
            return JSONResponse({"code": "SANDBOX_UNAUTHORIZED"}, status_code=403)

        body = bytearray()
        try:
            async for chunk in request.stream():
                if len(body) + len(chunk) > MAX_REQUEST_BYTES:
                    return JSONResponse({"code": "RESPONSE_TOO_LARGE"}, status_code=413)
                body.extend(chunk)
            data = RenderRequest.model_validate_json(body)
        except (ValidationError, ClientDisconnect):
            return JSONResponse({"code": "SPEC_INVALID"}, status_code=422)

        try:
            return await renderer.render(data)
        except RenderFailure as error:
            return JSONResponse({"code": error.code}, status_code=error.status)
        except Exception:
            # Playwright/HTTP 异常可能包含 URL、响应正文或私有请求头。
            return JSONResponse({"code": "SANDBOX_RENDER_FAILED"}, status_code=502)

    return app


app = create_app()
