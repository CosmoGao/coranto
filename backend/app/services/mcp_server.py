import json
import logging
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from mcp import types
from mcp.server import Server
from mcp.server.lowlevel.helper_types import ReadResourceContents
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.shared.exceptions import McpError
from mcp.shared.version import SUPPORTED_PROTOCOL_VERSIONS
from pydantic import AnyUrl, BeforeValidator, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import MutableHeaders, State
from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response
from starlette.types import Message, Receive, Scope, Send

from app.core.errors import AppError, error_response
from app.core.security import Identity, bearer_value, get_identity, require_scope
from app.models.accounts import User
from app.models.sources import Source, Subscription
from app.schemas.accounts import InputModel
from app.schemas.api_keys import ApiKeyScope
from app.schemas.clusters import ClusterWindow
from app.schemas.reader import ArticleFilter, ArticleSearchQuery, ArticleSort, FilterIDs
from app.schemas.reports import ArticleIDs, ReportCreate
from app.schemas.sources import Health, SourceType
from app.services import article_service, clustering_service, report_service, tag_service
from app.services.ai.cli_runner_client import app_cli_runner
from app.services.ai.language import locale_key
from app.services.ai.quota import Quota
from app.services.ai.translator import get_translation
from app.services.report_stream import run_report_generation
from app.services.search_service import search_articles
from app.services.source_service import article_counts, filtered_source_rows

logger = logging.getLogger(__name__)
MCP_PATH = "/api/v1/mcp"
VERSION_HEADER = "MCP-Protocol-Version"
JSON = "application/json"
SSE = "text/event-stream"
MARKDOWN = "text/markdown"
MAX_BODY = 1024 * 1024
REQUEST_TYPES = {
    "initialize": types.InitializeRequest,
    "ping": types.PingRequest,
    "tools/list": types.ListToolsRequest,
    "tools/call": types.CallToolRequest,
    "resources/list": types.ListResourcesRequest,
    "resources/templates/list": types.ListResourceTemplatesRequest,
    "resources/read": types.ReadResourceRequest,
}


def _as_source_ids(value):
    return [value] if isinstance(value, str) else value


SourceIDs = Annotated[
    FilterIDs, BeforeValidator(_as_source_ids, json_schema_input_type=UUID | FilterIDs)
]


class PageArgs(InputModel):
    page: Annotated[int, Field(ge=1, le=2**31 - 1)] = 1
    page_size: Annotated[int, Field(ge=1, le=100)] = 20


class SearchArgs(ArticleSearchQuery):
    source_id: SourceIDs = Field(default_factory=list)
    limit: Annotated[int, Field(ge=1, le=30)] = 10


class ListArticlesArgs(ArticleFilter, PageArgs):
    source_id: SourceIDs = Field(default_factory=list)
    sort: ArticleSort = "published_desc"


class ArticleArgs(InputModel):
    article_id: UUID
    include_content: bool = True
    max_content_chars: Annotated[int, Field(ge=1000, le=64000)] = 16000
    include_translation: bool = False


class SourcesArgs(PageArgs):
    q: Annotated[str, Field(max_length=255)] = ""
    source_type: SourceType | None = None
    health_status: Health | None = None


class ClustersArgs(PageArgs):
    window: ClusterWindow = "72h"
    multi_source_only: bool = True


class ClusterArgs(InputModel):
    cluster_id: UUID


class ReportArgs(InputModel):
    report_id: UUID
    format: Literal["structured", "markdown"] = "structured"


class GenerateArgs(InputModel):
    title: Annotated[str, Field(min_length=1, max_length=255)] | None = None
    template_id: UUID | None = None
    extra_instructions: Annotated[str, Field(max_length=4000)] | None = None
    article_ids: ArticleIDs | None = None
    filters: ArticleFilter | None = None
    max_articles: Annotated[int, Field(ge=1, le=200)] = 20
    wait: bool = True


@dataclass(frozen=True)
class CallContext:
    state: State
    db: AsyncSession
    user: User

    def quota(self) -> Quota:
        return Quota(self.state.sessions, self.state.settings)


async def _search(ctx: CallContext, args: SearchArgs):
    return await search_articles(ctx.db, ctx.user, args, ctx.state.settings, ctx.quota())


async def _articles(ctx: CallContext, args: ListArticlesArgs):
    page = await article_service.list_articles(
        ctx.db, ctx.user, args, args.sort, args.page, args.page_size
    )
    summaries = await clustering_service.cluster_summaries(
        ctx.db, ctx.user.id, [item.id for item in page.items]
    )
    for item in page.items:
        item.cluster = summaries.get(item.id)
    return page


async def _article(ctx: CallContext, args: ArticleArgs) -> dict:
    row = await article_service.article_row(ctx.db, ctx.user, args.article_id)
    article, _, enrichment, _ = row
    tags = await tag_service.article_tags(ctx.db, ctx.user.id, [article.id])
    item = article_service.item_view(row, tags.get(article.id, []))
    summaries = await clustering_service.cluster_summaries(ctx.db, ctx.user.id, [article.id])
    item.cluster = summaries.get(article.id)
    content = article.content_markdown
    result = {
        **item.model_dump(mode="json"),
        "original_url": article.original_url,
        "author": article.author,
        "language": article.language,
        "key_points": enrichment.key_points if enrichment else [],
        "content_truncated": args.include_content and len(content) > args.max_content_chars,
    }
    if args.include_content:
        result["content_markdown"] = content[: args.max_content_chars]
    if args.include_translation:
        lang = locale_key(ctx.user.preferred_lang)
        translation = await get_translation(ctx.db, article.id, lang)
        if translation and translation.status == "completed" and translation.translated_markdown:
            text = translation.translated_markdown
            result["translation"] = {
                "target_lang": lang,
                "status": translation.status,
                "translated_markdown": text[: args.max_content_chars],
                "content_truncated": len(text) > args.max_content_chars,
            }
        else:
            result["translation"] = None
    return result


async def _sources(ctx: CallContext, args: SourcesArgs) -> dict:
    query = filtered_source_rows(ctx.user.id, args.q, args.source_type, args.health_status)
    total = await ctx.db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (
        await ctx.db.execute(
            query.order_by(Subscription.created_at.desc(), Source.id.desc())
            .offset((args.page - 1) * args.page_size)
            .limit(args.page_size)
        )
    ).all()
    counts = await article_counts(ctx.db, ctx.user.id, [source.id for source, _ in rows])
    return {
        "items": [
            {
                "id": str(source.id),
                "title": subscription.custom_title or source.title,
                "source_type": source.source_type,
                "visibility": source.visibility,
                "health_status": source.health_status,
                "article_count": counts.get(source.id, (0, 0))[0],
                "unread_count": counts.get(source.id, (0, 0))[1],
            }
            for source, subscription in rows
        ],
        "total": total,
        "page": args.page,
        "page_size": args.page_size,
        "has_next": args.page * args.page_size < total,
    }


async def _tags(ctx: CallContext, _: InputModel):
    return await tag_service.list_tags(ctx.db, ctx.user.id)


async def _clusters(ctx: CallContext, args: ClustersArgs):
    return await clustering_service.list_clusters(
        ctx.db, ctx.user, args.window, args.multi_source_only, args.page, args.page_size
    )


async def _cluster(ctx: CallContext, args: ClusterArgs):
    return await clustering_service.cluster_detail(ctx.db, ctx.user, args.cluster_id)


async def _reports(ctx: CallContext, args: PageArgs):
    return await report_service.list_reports(ctx.db, ctx.user.id, args.page, args.page_size)


async def _report(ctx: CallContext, args: ReportArgs):
    report = await report_service.report_detail(ctx.db, ctx.user.id, args.report_id)
    if args.format == "structured":
        return report
    if report.status != "completed":
        raise AppError(409, "CONFLICT", "报告完成后才能导出 Markdown。")
    return {"markdown": report_service.markdown_export(report)}


async def _templates(ctx: CallContext, _: InputModel):
    return await report_service.list_templates(ctx.db, ctx.user)


async def _generate(ctx: CallContext, args: GenerateArgs):
    data = ReportCreate(
        **args.model_dump(exclude={"wait"}), execution_mode="stream" if args.wait else "async"
    )
    settings = ctx.state.settings
    quota = ctx.quota()
    created = await report_service.create_report(
        ctx.db, ctx.user, settings, quota, data, trigger_mode="mcp"
    )
    if not args.wait:
        await ctx.db.commit()
        await report_service.enqueue_report_generation(ctx.state.redis, created.id)
        return {"report_id": str(created.id), "status": created.status}
    # 创建和认领先在同一事务内完成，避免 Worker 抢占同步成稿。
    claimed = await report_service.claim_report(
        ctx.db, ctx.user, created.id, settings, quota, runner=app_cli_runner(ctx.state)
    )
    if claimed is not None:
        report, generation = claimed
        if generation:
            await run_report_generation(ctx.state.sessions, ctx.state.redis, report, generation)
    async with ctx.state.sessions() as db:
        result = await report_service.report_detail(db, ctx.user.id, created.id)
    if result.status != "completed":
        raise AppError(500, result.error_code or "REPORT_FAILED", "报告未能完成。")
    return result


@dataclass(frozen=True)
class Tool:
    scope: ApiKeyScope
    description: str
    schema: type[InputModel]
    run: Callable[..., Awaitable[object]]


TOOLS = {
    "search_articles": Tool("read:articles", "搜索可见文章。", SearchArgs, _search),
    "list_articles": Tool("read:articles", "筛选并分页读取文章。", ListArticlesArgs, _articles),
    "get_article": Tool("read:articles", "读取文章、摘要与可选正文和译文。", ArticleArgs, _article),
    "list_sources": Tool("read:sources", "列出当前用户订阅的信息源。", SourcesArgs, _sources),
    "list_tags": Tool("read:articles", "列出个人标签树与文章计数。", InputModel, _tags),
    "list_clusters": Tool("read:articles", "列出近期可见事件簇。", ClustersArgs, _clusters),
    "get_cluster": Tool("read:articles", "读取事件簇及其可见成员文章。", ClusterArgs, _cluster),
    "list_reports": Tool("read:reports", "列出个人报告归档。", PageArgs, _reports),
    "get_report": Tool(
        "read:reports", "读取报告与原文引用，或导出 Markdown。", ReportArgs, _report
    ),
    "list_report_templates": Tool("read:reports", "列出可用报告模板。", InputModel, _templates),
    "generate_report": Tool(
        "write:reports", "按选材直接成稿或提交异步任务。", GenerateArgs, _generate
    ),
}


async def _article_markdown(ctx: CallContext, args: ArticleArgs) -> str:
    item = await _article(ctx, args)
    lines = [f"# {item['title']}"]
    if item["title_translated"] and item["title_translated"] != item["title"]:
        lines.append(item["title_translated"])
    lines += [f"来源：{item['source_title']}", f"原文：{item['original_url']}"]
    if summary := item["one_liner"]:
        lines.append(summary)
    lines.extend(f"- {point}" for point in item["key_points"])
    lines.append(item["content_markdown"])
    if item["content_truncated"]:
        lines.append("（正文已截断）")
    return "\n\n".join(lines)


async def _report_markdown(ctx: CallContext, args: ReportArgs) -> str:
    return (await _report(ctx, args))["markdown"]


@dataclass(frozen=True)
class Resource:
    scope: ApiKeyScope
    name: str
    mime: str
    read: Callable[..., Awaitable[object]]
    args: InputModel


RESOURCES = {
    "coranto://sources": Resource("read:sources", "订阅信息源", JSON, _sources, SourcesArgs()),
    "coranto://tags": Resource("read:articles", "个人标签", JSON, _tags, InputModel()),
    "coranto://clusters/recent": Resource(
        "read:articles", "近 72 小时事件簇", JSON, _clusters, ClustersArgs()
    ),
    "coranto://reports/recent": Resource(
        "read:reports", "最近 20 份报告", JSON, _reports, PageArgs()
    ),
}

TEMPLATES = {
    "coranto://articles/{article_id}": ("read:articles", "文章 Markdown"),
    "coranto://reports/{report_id}": ("read:reports", "报告 Markdown"),
}


def _find_resource(uri: str) -> Resource | None:
    if entry := RESOURCES.get(uri):
        return entry
    prefix, _, raw_id = uri.rpartition("/")
    if prefix not in {"coranto://articles", "coranto://reports"}:
        return None
    try:
        resource_id = UUID(raw_id)
    except ValueError:
        return None
    if prefix == "coranto://articles":
        return Resource(
            "read:articles",
            "文章 Markdown",
            MARKDOWN,
            _article_markdown,
            ArticleArgs(article_id=resource_id),
        )
    return Resource(
        "read:reports",
        "报告 Markdown",
        MARKDOWN,
        _report_markdown,
        ReportArgs(report_id=resource_id, format="markdown"),
    )


def _public_error(error: Exception) -> dict[str, str]:
    if isinstance(error, AppError):
        if error.status == 404:
            return {"code": "NOT_FOUND", "message": "找不到该资源。"}
        return {"code": error.code, "message": error.message}
    if isinstance(error, ValidationError):
        return {"code": "VALIDATION_ERROR", "message": "请检查参数。"}
    logger.error("MCP 调用失败", extra={"exception_type": type(error).__name__})
    return {"code": "INTERNAL_ERROR", "message": "请求未能完成，请稍后重试。"}


def _create_server() -> Server:
    server = Server("Coranto")

    @server.list_tools()
    async def tools() -> list[types.Tool]:
        return [
            types.Tool(
                name=name, description=tool.description, inputSchema=tool.schema.model_json_schema()
            )
            for name, tool in TOOLS.items()
        ]

    @server.call_tool(validate_input=False)
    async def call(name: str, arguments: dict) -> types.CallToolResult:
        tool = TOOLS[name]
        request = server.request_context.request
        identity = request.state.mcp_identity
        try:
            await require_scope(tool.scope)(identity)
            args = tool.schema.model_validate(arguments)
            state = request.app.state
            async with state.sessions() as db:
                payload = jsonable_encoder(
                    await tool.run(CallContext(state, db, identity.user), args)
                )
        except Exception as error:
            data = _public_error(error)
            return types.CallToolResult(
                isError=True,
                content=[types.TextContent(type="text", text=f"{data['code']}：{data['message']}")],
                structuredContent={"error": data},
            )
        result = payload if isinstance(payload, dict) else {"items": payload}
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=json.dumps(result, ensure_ascii=False))],
            structuredContent=result,
        )

    @server.list_resources()
    async def resources() -> list[types.Resource]:
        return [
            types.Resource(uri=uri, name=entry.name, mimeType=entry.mime)
            for uri, entry in RESOURCES.items()
        ]

    @server.list_resource_templates()
    async def templates() -> list[types.ResourceTemplate]:
        return [
            types.ResourceTemplate(uriTemplate=uri, name=name, mimeType=MARKDOWN)
            for uri, (_, name) in TEMPLATES.items()
        ]

    @server.read_resource()
    async def read(uri: AnyUrl) -> list[ReadResourceContents]:
        request = server.request_context.request
        identity = request.state.mcp_identity
        try:
            entry = _find_resource(str(uri))
            if entry is None:
                raise AppError(404, "NOT_FOUND", "找不到该资源。")
            await require_scope(entry.scope)(identity)
            state = request.app.state
            async with state.sessions() as db:
                value = await entry.read(CallContext(state, db, identity.user), entry.args)
            if entry.mime == JSON:
                value = json.dumps(jsonable_encoder(value), ensure_ascii=False)
            return [ReadResourceContents(content=value, mime_type=entry.mime)]
        except Exception as error:
            data = _public_error(error)
            code = -32002 if data["code"] == "NOT_FOUND" else types.INTERNAL_ERROR
            raise McpError(types.ErrorData(code=code, message=data["message"], data=data)) from None

    return server


def _rpc_error(code: int, message: str, request_id=None, *, status: int = 400) -> JSONResponse:
    return JSONResponse(
        {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}},
        status_code=status,
    )


def _accepted(request: Request) -> dict[str, float]:
    accepted = {}
    for value in ",".join(request.headers.getlist("accept") or ["*/*"]).split(","):
        media, *params = value.lower().split(";")
        quality = 1.0
        for param in params:
            name, _, weight = param.strip().partition("=")
            if name == "q":
                try:
                    quality = float(weight)
                except ValueError:
                    quality = 0.0
        if 0 <= quality <= 1:
            accepted[media.strip()] = quality
    return accepted


def _negotiate(accepted: dict[str, float]) -> str:
    wildcard = accepted.get("*/*", 0)
    json_weight = accepted.get(JSON, accepted.get("application/*", wildcard))
    sse_weight = accepted.get(SSE, accepted.get("text/*", wildcard))
    if sse_weight and (sse_weight > json_weight or (SSE in accepted and sse_weight == json_weight)):
        return SSE
    if json_weight:
        return JSON
    raise AppError(406, "NOT_ACCEPTABLE", "请选择 application/json 或 text/event-stream。")


async def _authenticate(request: Request) -> Identity:
    state = request.app.state
    origins = request.headers.getlist("origin")
    if origins and (len(origins) != 1 or origins[0] not in state.settings.allowed_origins):
        raise AppError(403, "ORIGIN_REJECTED", "请求来源未通过校验。")
    if bearer_value(request):
        async with state.sessions() as db:
            try:
                return await require_scope("mcp")(await get_identity(request, db))
            except AppError as error:
                if error.status != 401:
                    raise
    raise AppError(
        401, "UNAUTHORIZED", "需要有效的 Bearer API Key。", headers={"WWW-Authenticate": "Bearer"}
    )


async def _body(request: Request) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY:
            raise AppError(413, "REQUEST_TOO_LARGE", "MCP 请求正文不能超过 1 MiB。")
        body.extend(chunk)
    return bytes(body)


class MCPServer:
    @asynccontextmanager
    async def lifespan(self):
        server = _create_server()
        self.sse = StreamableHTTPSessionManager(
            server, stateless=True, max_request_body_size=MAX_BODY
        )
        self.json = StreamableHTTPSessionManager(
            server, stateless=True, json_response=True, max_request_body_size=MAX_BODY
        )
        async with self.sse.run(), self.json.run():
            yield

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        request = Request(scope, receive)
        version = types.DEFAULT_NEGOTIATED_VERSION

        async def send_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers[VERSION_HEADER] = version
                headers["X-Accel-Buffering"] = "no"
                headers.add_vary_header("Accept")
            await send(message)

        try:
            identity = await _authenticate(request)
            request.state.mcp_identity = identity
            versions = request.headers.getlist(VERSION_HEADER)
            if versions:
                if len(versions) != 1 or versions[0] not in SUPPORTED_PROTOCOL_VERSIONS:
                    raise AppError(400, "UNSUPPORTED_PROTOCOL_VERSION", "MCP 协议版本无效。")
                version = versions[0]

            if request.method == "DELETE":
                response = Response(status_code=204)
            elif request.method == "GET":
                if not _accepted(request).get(SSE):
                    raise AppError(406, "NOT_ACCEPTABLE", "GET 请求须接受 text/event-stream。")
                if request.headers.get("last-event-id"):
                    raise AppError(400, "RESUME_UNAVAILABLE", "无状态 MCP 流不支持续传。")
                return await self.sse.handle_request(scope, receive, send_headers)
            elif request.method == "POST":
                mode = _negotiate(_accepted(request))
                response, body, version = await self._prepare_post(request, identity, version)
                if response is None:
                    # 向 SDK 提供协商后的 Accept，同一请求正文由网关校验后交给标准传输。
                    headers = MutableHeaders(raw=list(scope["headers"]))
                    headers["accept"] = f"{JSON}, {SSE}" if mode == SSE else JSON
                    headers["content-type"] = JSON
                    transport_scope = {**scope, "headers": headers.raw}
                    pending = True

                    async def replay() -> Message:
                        nonlocal pending
                        if pending:
                            pending = False
                            return {"type": "http.request", "body": body, "more_body": False}
                        return await receive()

                    manager = self.sse if mode == SSE else self.json
                    return await manager.handle_request(transport_scope, replay, send_headers)
                if mode == SSE and response.status_code == 200:
                    response = Response(
                        b"event: message\ndata: " + response.body + b"\n\n", media_type=SSE
                    )
            else:
                raise AppError(
                    405,
                    "METHOD_NOT_ALLOWED",
                    "此资源不支持该请求方法。",
                    headers={"Allow": "POST, GET, DELETE"},
                )
        except AppError as error:
            response = error_response(request, error)
        except ClientDisconnect:
            return
        await response(scope, receive, send_headers)

    async def _prepare_post(
        self, request: Request, identity: Identity, version: str
    ) -> tuple[Response | None, bytes, str]:
        content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if content_type != JSON:
            raise AppError(415, "UNSUPPORTED_MEDIA_TYPE", "MCP 请求正文须为 application/json。")
        body = await _body(request)
        try:
            raw = json.loads(body.decode())
        except (ValueError, RecursionError):
            return _rpc_error(types.PARSE_ERROR, "无效的 JSON。"), body, version
        try:
            rpc = types.JSONRPCMessage.model_validate(raw).root
        except ValidationError:
            return _rpc_error(types.INVALID_REQUEST, "无效的 JSON-RPC 请求。"), body, version

        # 无状态服务没有待接收的响应或可跨连接取消的会话。
        if not isinstance(rpc, types.JSONRPCRequest):
            return Response(status_code=202), body, version

        schema = REQUEST_TYPES.get(rpc.method)
        if schema is None:
            return (
                _rpc_error(types.METHOD_NOT_FOUND, "找不到该方法。", rpc.id, status=200),
                body,
                version,
            )
        try:
            call = schema.model_validate(raw)
        except ValidationError:
            return (
                _rpc_error(types.INVALID_PARAMS, "请检查参数。", rpc.id, status=200),
                body,
                version,
            )

        if isinstance(call, types.InitializeRequest):
            requested = call.params.protocolVersion
            version = (
                requested
                if requested in SUPPORTED_PROTOCOL_VERSIONS
                else types.LATEST_PROTOCOL_VERSION
            )
        elif isinstance(call, types.CallToolRequest):
            tool = TOOLS.get(call.params.name)
            if tool is None:
                return (
                    _rpc_error(types.INVALID_PARAMS, "找不到该工具。", rpc.id, status=200),
                    body,
                    version,
                )
            await require_scope(tool.scope)(identity)
        elif isinstance(call, types.ReadResourceRequest):
            entry = _find_resource(str(call.params.uri))
            if entry is not None:
                await require_scope(entry.scope)(identity)
        return None, body, version
