import logging
import secrets
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import async_sessionmaker
from uuid6 import uuid7

from app.api.v1 import (
    admin,
    api_keys,
    articles,
    auth,
    basket,
    clusters,
    drift,
    health,
    oauth,
    processing_queue,
    reports,
    schedules,
    scraper_studio,
    sharing,
    sources,
    tags,
    wall,
    wechat,
)
from app.core.config import Settings, get_settings
from app.core.db import make_engine
from app.core.errors import AppError, add_error_handlers, error_response
from app.core.logging import configure_logging
from app.core.redis import make_redis
from app.core.security import bearer_value, check_origin, hash_password
from app.services.ai.cli_runner_client import CLIRunnerClient
from app.services.ingest.sandbox_client import SandboxClient
from app.services.mcp_server import MCP_PATH, VERSION_HEADER, MCPServer

logger = logging.getLogger(__name__)
WRITES = {"POST", "PUT", "PATCH", "DELETE"}


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    mcp = MCPServer()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configure_logging()
        app.state.sessions = async_sessionmaker(app.state.engine, expire_on_commit=False)
        app.state.dummy_password_hash = await hash_password(secrets.token_urlsafe(32))
        try:
            async with mcp.lifespan():
                yield
        finally:
            await app.state.redis.aclose()
            await app.state.engine.dispose()

    app = FastAPI(
        title="Coranto",
        docs_url="/api/docs" if settings.coranto_env == "development" else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if settings.coranto_env == "development" else None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.cli_runner = CLIRunnerClient(settings)
    app.state.sandbox = SandboxClient(settings)
    app.state.engine = make_engine(settings)
    app.state.redis = make_redis(settings)
    add_error_handlers(app)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        path = request.url.path
        request.state.request_id = f"req_{uuid7().hex}"
        try:
            if (
                path != MCP_PATH
                and request.method in WRITES
                and path.startswith("/api/")
                and not bearer_value(request)
            ):
                check_origin(request, settings)
            response = await call_next(request)
        except AppError as error:
            response = error_response(request, error)
        except Exception as error:
            logger.error(
                "请求处理失败",
                extra={
                    "request_id": request.state.request_id,
                    "exception_type": type(error).__name__,
                },
            )
            response = error_response(
                request, AppError(500, "INTERNAL_ERROR", "请求未能完成，请稍后重试。")
            )
        response.headers["X-Request-ID"] = request.state.request_id
        if path == MCP_PATH:
            response.headers["Cache-Control"] = "no-store"
        elif path == "/api/v1/version" or path.startswith(
            (
                "/api/v1/auth/",
                "/api/v1/admin/",
                "/api/v1/api-keys",
                "/api/v1/source-packs",
                "/api/v1/sources",
                "/api/v1/wechat/",
                "/api/v1/drift-alerts",
                "/api/v1/subscription",
                "/api/v1/articles",
                "/api/v1/clusters",
                "/api/v1/tags",
                "/api/v1/wall/",
                "/api/v1/basket",
                "/api/v1/processing-queue",
                "/api/v1/report",
                "/api/v1/notification-channels",
            )
        ):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        allow_headers=[
            "Content-Type",
            "Authorization",
            "Mcp-Session-Id",
            VERSION_HEADER,
            "Last-Event-ID",
            "Accept",
        ],
        expose_headers=["Retry-After", "X-Request-ID", VERSION_HEADER, "X-Accel-Buffering"],
    )
    app.add_route(MCP_PATH, mcp, methods=["POST", "GET", "DELETE"])
    for router in (
        health.router,
        auth.router,
        oauth.router,
        api_keys.router,
        admin.router,
        scraper_studio.router,
        sources.router,
        sharing.router,
        wechat.router,
        drift.router,
        articles.router,
        clusters.router,
        tags.router,
        wall.router,
        basket.router,
        processing_queue.router,
        reports.router,
        schedules.router,
    ):
        app.include_router(router, prefix="/api/v1")
    return app
