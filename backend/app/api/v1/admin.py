from datetime import date
from time import perf_counter
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, or_, select

from app.api.v1 import cli_auth
from app.api.v1.cli_auth import resolve_cli_target
from app.api.v1.oauth import reject_authorization
from app.core.db import DB
from app.core.errors import AppError
from app.core.security import Admin, get_identity, hash_password, require_admin, revoke_sessions
from app.models.accounts import User
from app.models.providers import EmbeddingProvider, LLMProvider, SearchProvider
from app.schemas.accounts import Role, UserCreate, UserPage, UserPatch, UserView
from app.schemas.ai import (
    CLIEngine,
    CLISetupCreate,
    CLIUpdates,
    CLIUpgradeRequest,
    CLIUpgradeState,
    EmbeddingModelListRequest,
    EmbeddingProviderCreate,
    EmbeddingProviderPatch,
    EmbeddingProviderTestResult,
    EmbeddingProviderView,
    LLMModelList,
    LLMModelListRequest,
    LLMProviderCreate,
    LLMProviderPatch,
    LLMProviderPreset,
    LLMProviderTestResult,
    LLMProviderView,
    ModelTier,
    QuotaTimezoneUpdate,
    QuotaTimezoneView,
    SharedQuotaUpdate,
    SharedQuotaView,
    SystemSettings,
    TaskType,
    UsagePage,
)
from app.schemas.oauth import (
    OAuthProviderCreate,
    OAuthProviderPatch,
    OAuthProviderTestResult,
    OAuthProviderView,
)
from app.schemas.sources import ProviderCreate, ProviderPatch, ProviderTestResult, ProviderView
from app.schemas.wechat import WechatBridgeCreate, WechatBridgePatch, WechatBridgeView
from app.services import oauth_provider_service as oauth_providers
from app.services import oauth_service
from app.services import wechat_bridge_service as bridges
from app.services.ai import cli_slots, model_catalog
from app.services.ai import embedding_provider as embeddings
from app.services.ai import provider as llm
from app.services.ai.cli_runner_client import app_cli_runner, parse_max_concurrency
from app.services.ai.cli_slots import acquire_client_cli_slot_waiting
from app.services.ai.quota import Quota, shared_usage_snapshot, usage_page
from app.services.auth_service import (
    add_account,
    flush_account,
    lock_account_writes,
    lock_user,
    usage_today,
    user_view,
)
from app.services.ingest.search import ADAPTERS
from app.services.search_provider_service import (
    delete_provider,
    get_provider,
    provider_view,
    save_provider,
    test_provider,
)
from app.services.system_settings_service import (
    get_quota_timezone_view,
    get_shared_quota_view,
    global_auto_enrich,
    reset_quota_timezone,
    reset_shared_quota,
    set_global_auto_enrich,
    set_quota_timezone,
    set_shared_quota,
)

router = APIRouter(prefix="/admin", tags=["admin"])
oauth_router = APIRouter(prefix="/oauth-providers", dependencies=[Depends(reject_authorization)])


@router.get("/system-settings")
async def system_settings(_identity: Admin, db: DB) -> SystemSettings:
    return SystemSettings(auto_enrich_enabled=await global_auto_enrich(db))


@router.patch("/system-settings")
async def update_system_settings(data: SystemSettings, identity: Admin, db: DB) -> SystemSettings:
    await set_global_auto_enrich(db, identity.user, data.auto_enrich_enabled)
    await db.commit()
    return data


@router.get("/shared-quota")
async def read_shared_quota(request: Request, _identity: Admin, db: DB) -> SharedQuotaView:
    settings = request.app.state.settings
    snapshot = await shared_usage_snapshot(db, settings)
    return await get_shared_quota_view(
        db,
        settings,
        used_today=snapshot.used_today,
        usage_date=snapshot.usage_date,
        timezone=snapshot.timezone,
        usage_date_utc=snapshot.usage_date_utc,
    )


@router.put("/shared-quota")
async def update_shared_quota(
    data: SharedQuotaUpdate, request: Request, identity: Admin, db: DB
) -> SharedQuotaView:
    settings = request.app.state.settings
    await set_shared_quota(db, identity.user, data)
    await db.commit()
    snapshot = await shared_usage_snapshot(db, settings)
    return await get_shared_quota_view(
        db,
        settings,
        used_today=snapshot.used_today,
        usage_date=snapshot.usage_date,
        timezone=snapshot.timezone,
        usage_date_utc=snapshot.usage_date_utc,
    )


@router.delete("/shared-quota")
async def delete_shared_quota(request: Request, _identity: Admin, db: DB) -> SharedQuotaView:
    settings = request.app.state.settings
    await reset_shared_quota(db)
    await db.commit()
    snapshot = await shared_usage_snapshot(db, settings)
    return await get_shared_quota_view(
        db,
        settings,
        used_today=snapshot.used_today,
        usage_date=snapshot.usage_date,
        timezone=snapshot.timezone,
        usage_date_utc=snapshot.usage_date_utc,
    )


@router.get("/quota-timezone")
async def read_quota_timezone(request: Request, _identity: Admin, db: DB) -> QuotaTimezoneView:
    return await get_quota_timezone_view(db, request.app.state.settings)


@router.put("/quota-timezone")
async def update_quota_timezone(
    data: QuotaTimezoneUpdate, request: Request, identity: Admin, db: DB
) -> QuotaTimezoneView:
    await set_quota_timezone(db, identity.user, data)
    await db.commit()
    return await get_quota_timezone_view(db, request.app.state.settings)


@router.delete("/quota-timezone")
async def delete_quota_timezone(request: Request, _identity: Admin, db: DB) -> QuotaTimezoneView:
    await reset_quota_timezone(db)
    await db.commit()
    return await get_quota_timezone_view(db, request.app.state.settings)


def _oauth_view(request: Request, provider: oauth_providers.Provider) -> OAuthProviderView:
    try:
        origin = oauth_providers.request_origin(request)
    except AppError:
        origin = None
    return provider.admin_view(origin)


@oauth_router.get("")
async def list_oauth_providers(
    request: Request, _identity: Admin, db: DB
) -> list[OAuthProviderView]:
    providers = await oauth_providers.list_providers(db, request.app.state.settings)
    return [_oauth_view(request, provider) for provider in providers]


@oauth_router.post("", status_code=201)
async def create_oauth_provider(
    data: OAuthProviderCreate, request: Request, _identity: Admin, db: DB
) -> OAuthProviderView:
    provider = await oauth_providers.save_provider(db, request.app.state.settings, data)
    return _oauth_view(request, provider)


@oauth_router.get("/{provider_id}")
async def get_oauth_provider(
    provider_id: str, request: Request, _identity: Admin, db: DB
) -> OAuthProviderView:
    provider = await oauth_providers.admin_provider(db, request.app.state.settings, provider_id)
    return _oauth_view(request, provider)


@oauth_router.patch("/{provider_id}")
async def update_oauth_provider(
    provider_id: str, data: OAuthProviderPatch, request: Request, _identity: Admin, db: DB
) -> OAuthProviderView:
    provider = await oauth_providers.save_provider(
        db, request.app.state.settings, data, provider_id
    )
    return _oauth_view(request, provider)


@oauth_router.delete("/{provider_id}", status_code=204)
async def remove_oauth_provider(
    provider_id: str, request: Request, _identity: Admin, db: DB
) -> None:
    await oauth_providers.delete_provider(db, request.app.state.settings, provider_id)


@oauth_router.post("/{provider_id}/test")
async def test_oauth_provider(
    provider_id: str, request: Request, _identity: Admin, db: DB
) -> OAuthProviderTestResult:
    settings = request.app.state.settings
    provider = await oauth_providers.admin_provider(db, settings, provider_id)
    await db.rollback()
    return OAuthProviderTestResult(
        ok=True, message=await oauth_service.test_connection(settings, provider)
    )


router.include_router(oauth_router)
router.include_router(cli_auth.router)


def _not_found() -> AppError:
    return AppError(404, "NOT_FOUND", "找不到该用户。")


@router.get("/users")
async def list_users(
    request: Request,
    _identity: Admin,
    db: DB,
    page: Annotated[int, Query(ge=1, le=2**31 - 1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    q: Annotated[str, Query(max_length=255)] = "",
    role: Role | None = None,
    is_active: bool | None = None,
    sort: Literal["name_asc", "name_desc", "created_desc"] = "created_desc",
) -> UserPage:
    if page_size not in (20, 50, 100):
        raise AppError(422, "VALIDATION_ERROR", "每页条数须为 20、50 或 100。")
    filters = []
    if term := q.strip():
        filters.append(
            or_(
                *(
                    field.icontains(term, autoescape=True)
                    for field in (User.display_name, User.email, User.username)
                )
            )
        )
    if role is not None:
        filters.append(User.role == role)
    if is_active is not None:
        filters.append(User.is_active == is_active)
    orders = {
        "name_asc": func.lower(User.display_name).asc(),
        "name_desc": func.lower(User.display_name).desc(),
        "created_desc": User.created_at.desc(),
    }
    total = await db.scalar(select(func.count()).select_from(User).where(*filters)) or 0
    users = (
        await db.scalars(
            select(User)
            .where(*filters)
            .order_by(orders[sort], User.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    usage = await usage_today(db, [user.id for user in users], request.app.state.settings)
    return UserPage(
        items=[
            UserView.model_validate(user).model_copy(update={"used_today": usage.get(user.id, 0)})
            for user in users
        ],
        total=total,
        page=page,
        page_size=page_size,
        has_next=page * page_size < total,
    )


@router.get("/users/{user_id}")
async def get_user(user_id: UUID, request: Request, _identity: Admin, db: DB) -> UserView:
    user = await db.get(User, user_id)
    if user is None:
        raise _not_found()
    return await user_view(db, user, request.app.state.settings)


@router.post("/users", status_code=201)
async def create_user(data: UserCreate, request: Request, _identity: Admin, db: DB) -> UserView:
    password_hash = await hash_password(data.password.get_secret_value())
    quota = data.daily_token_quota
    if quota is None:
        quota = request.app.state.settings.coranto_default_user_daily_token_quota
    await lock_account_writes(db)
    await require_admin(await get_identity(request, db))
    user = add_account(
        db,
        email=data.email,
        username=data.username,
        display_name=data.display_name,
        password_hash=password_hash,
        role=data.role,
        quota=quota,
    )
    await flush_account(db)
    await db.commit()
    return UserView.model_validate(user)


@router.patch("/users/{user_id}")
async def update_user(
    user_id: UUID, data: UserPatch, request: Request, _identity: Admin, db: DB
) -> UserView:
    password_hash = await hash_password(data.password.get_secret_value()) if data.password else None
    await lock_account_writes(db)
    await require_admin(await get_identity(request, db))
    user = await lock_user(db, user_id)
    if user is None:
        raise _not_found()
    if (
        user.is_active
        and user.role == "admin"
        and (data.is_active is False or data.role == "member")
    ):
        other_admin = await db.scalar(
            select(
                select(User.id)
                .where(User.id != user_id, User.role == "admin", User.is_active.is_(True))
                .exists()
            )
        )
        if not other_admin:
            raise AppError(409, "LAST_ADMIN", "必须保留至少一个启用的管理员账号。")

    for field, value in data.model_dump(exclude_none=True, exclude={"password"}).items():
        setattr(user, field, value.lower() if field == "email" else value)
    if password_hash is not None:
        user.password_hash = password_hash
    if data.is_active is False or password_hash is not None:
        await revoke_sessions(db, user.id)

    await flush_account(db)
    result = await user_view(db, user, request.app.state.settings)
    await db.commit()
    return result


@router.get("/search-providers")
async def list_search_providers(_identity: Admin, db: DB) -> list[ProviderView]:
    providers = await db.scalars(
        select(SearchProvider)
        .where(SearchProvider.provider_type.in_(ADAPTERS))
        .order_by(SearchProvider.is_default.desc(), SearchProvider.name)
    )
    return [provider_view(provider) for provider in providers]


@router.post("/search-providers", status_code=201)
async def create_search_provider(
    data: ProviderCreate,
    request: Request,
    _identity: Admin,
    db: DB,
) -> ProviderView:
    return provider_view(await save_provider(db, request.app.state.settings, data))


@router.get("/search-providers/{provider_id}")
async def read_search_provider(provider_id: UUID, _identity: Admin, db: DB) -> ProviderView:
    return provider_view(await get_provider(db, provider_id))


@router.patch("/search-providers/{provider_id}")
async def update_search_provider(
    provider_id: UUID,
    data: ProviderPatch,
    request: Request,
    _identity: Admin,
    db: DB,
) -> ProviderView:
    return provider_view(await save_provider(db, request.app.state.settings, data, provider_id))


@router.delete("/search-providers/{provider_id}", status_code=204)
async def remove_search_provider(provider_id: UUID, _identity: Admin, db: DB) -> None:
    await delete_provider(db, provider_id)


@router.post("/search-providers/{provider_id}/test")
async def probe_search_provider(
    provider_id: UUID,
    request: Request,
    _identity: Admin,
    db: DB,
) -> ProviderTestResult:
    return await test_provider(await get_provider(db, provider_id), request.app.state.settings)


@router.get("/wechat-bridges")
async def list_wechat_bridges(_identity: Admin, db: DB) -> list[WechatBridgeView]:
    return [
        bridges.bridge_view(provider) for provider in await db.scalars(bridges.bridge_providers())
    ]


@router.post("/wechat-bridges", status_code=201)
async def create_wechat_bridge(
    data: WechatBridgeCreate, request: Request, _identity: Admin, db: DB
) -> WechatBridgeView:
    return bridges.bridge_view(await bridges.save_bridge(db, request.app.state.settings, data))


@router.get("/wechat-bridges/{provider_id}")
async def read_wechat_bridge(provider_id: UUID, _identity: Admin, db: DB) -> WechatBridgeView:
    return bridges.bridge_view(await bridges.get_bridge(db, provider_id))


@router.patch("/wechat-bridges/{provider_id}")
async def update_wechat_bridge(
    provider_id: UUID, data: WechatBridgePatch, request: Request, _identity: Admin, db: DB
) -> WechatBridgeView:
    provider = await bridges.save_bridge(db, request.app.state.settings, data, provider_id)
    return bridges.bridge_view(provider)


@router.delete("/wechat-bridges/{provider_id}", status_code=204)
async def remove_wechat_bridge(provider_id: UUID, _identity: Admin, db: DB) -> None:
    await bridges.delete_bridge(db, provider_id)


@router.post("/wechat-bridges/{provider_id}/test")
async def probe_wechat_bridge(
    provider_id: UUID, request: Request, _identity: Admin, db: DB
) -> ProviderTestResult:
    return await bridges.test_bridge(
        await bridges.get_bridge(db, provider_id), request.app.state.settings
    )


@router.get("/cli-runner/capabilities")
async def cli_capabilities(request: Request, _identity: Admin):
    runner = request.app.state.cli_runner
    if not runner.url:
        return {"enabled": False, "healthy": False, "max_concurrency": None, "engines": []}
    try:
        data = await runner.capabilities()
        return {
            "enabled": True,
            "healthy": True,
            **data,
            "max_concurrency": parse_max_concurrency(data),
        }
    except AppError as failure:
        return {
            "enabled": True,
            "healthy": False,
            "max_concurrency": None,
            "engines": [],
            "code": failure.code,
        }


async def cli_update_report(request, path):
    runner = request.app.state.cli_runner
    if runner.url:
        try:
            return {"enabled": True, "healthy": True, **await runner.upgrade_report(path)}
        except AppError as failure:
            return {"enabled": True, "healthy": False, "engines": [], "code": failure.code}
    return {"enabled": False, "healthy": False, "engines": []}


@router.get("/cli-runner/updates", response_model=CLIUpdates)
async def cli_updates(request: Request, _identity: Admin, refresh: bool = False):
    return await cli_update_report(request, f"/v1/engines/updates?refresh={str(refresh).lower()}")


@router.get("/cli-runner/upgrades", response_model=CLIUpdates)
async def cli_upgrades(request: Request, _identity: Admin):
    return await cli_update_report(request, "/v1/engines/upgrades")


@router.post(
    "/cli-runner/engines/{engine}/upgrade",
    status_code=202,
    dependencies=[Depends(reject_authorization)],
    response_model=CLIUpgradeState,
)
async def cli_upgrade(
    request: Request, _identity: Admin, engine: CLIEngine, body: CLIUpgradeRequest | None = None
):
    if request.query_params:
        raise AppError(422, "INVALID_REQUEST", "升级仅接受引擎名称。")
    runner = request.app.state.cli_runner
    job = await runner.request(f"/v1/engines/{engine}/upgrade", method="POST")
    runner.invalidate_capabilities()
    return job


@router.get("/llm-providers")
async def list_llm_providers(_identity: Admin, db: DB) -> list[LLMProviderView]:
    providers = await db.scalars(
        select(LLMProvider).order_by(LLMProvider.is_default.desc(), LLMProvider.name)
    )
    return [llm.provider_view(row) for row in providers]


@router.get("/llm-providers/presets")
async def list_llm_provider_presets(_identity: Admin) -> tuple[LLMProviderPreset, ...]:
    return model_catalog.PRESETS


@router.post("/llm-providers/models")
async def list_llm_provider_models(
    data: LLMModelListRequest, request: Request, _identity: Admin, db: DB
) -> LLMModelList:
    if data.provider_type == "cli_native":
        if not data.provider_id or not data.cli_engine:
            raise AppError(422, "CLI_PROVIDER_REQUIRED", "请选择已绑定的原生 CLI 服务。")
        provider = await llm.get_provider(db, data.provider_id)
        target = await resolve_cli_target(provider, request, data.staging_id)
        if target.engine != data.cli_engine:
            raise AppError(422, "CLI_PROVIDER_REQUIRED", "模型目录与所选引擎不匹配。")
        await db.commit()
        return LLMModelList.model_validate(
            await request.app.state.cli_runner.request(target.path("models"))
        )
    if not data.base_url:
        raise AppError(422, "VALIDATION_ERROR", "请填写 HTTP 服务地址。")
    return LLMModelList(
        models=await model_catalog.discover_models(db, request.app.state.settings, data)
    )


@router.post("/llm-providers/cli-setup", status_code=201)
async def start_cli_setup(data: CLISetupCreate, _identity: Admin, db: DB) -> LLMProviderView:
    return llm.provider_view(await llm.create_cli_setup(db, data.cli_engine))


@router.post("/llm-providers/codex-setup", status_code=201)
async def start_codex_setup(_identity: Admin, db: DB) -> LLMProviderView:
    return llm.provider_view(await llm.create_cli_setup(db, "codex"))


@router.post("/llm-providers", status_code=201)
async def create_llm_provider(
    data: LLMProviderCreate,
    request: Request,
    _identity: Admin,
    db: DB,
) -> LLMProviderView:
    return llm.provider_view(await llm.save_provider(db, request.app.state.settings, data))


@router.get("/llm-providers/{provider_id}")
async def read_llm_provider(provider_id: UUID, _identity: Admin, db: DB) -> LLMProviderView:
    return llm.provider_view(await llm.get_provider(db, provider_id))


@router.patch("/llm-providers/{provider_id}")
async def update_llm_provider(
    provider_id: UUID,
    data: LLMProviderPatch,
    request: Request,
    _identity: Admin,
    db: DB,
) -> LLMProviderView:
    return llm.provider_view(
        await llm.save_provider(
            db,
            request.app.state.settings,
            data,
            provider_id,
            runner=request.app.state.cli_runner,
            redis=request.app.state.redis,
        ),
    )


@router.delete("/llm-providers/{provider_id}", status_code=204)
async def remove_llm_provider(
    provider_id: UUID, request: Request, _identity: Admin, db: DB
) -> None:
    await llm.delete_provider(
        db, provider_id, request.app.state.cli_runner, redis=request.app.state.redis
    )


@router.post("/llm-providers/{provider_id}/test")
async def probe_llm_provider(
    provider_id: UUID,
    request: Request,
    identity: Admin,
    db: DB,
) -> LLMProviderTestResult:
    state = request.app.state
    provider = await llm.get_provider(db, provider_id)
    if not provider.light_model or not provider.reasoning_model:
        raise AppError(422, "VALIDATION_ERROR", "请先完成模型配置并保存。")
    await db.commit()
    client = llm.LLMClient(
        provider,
        state.settings,
        Quota(state.sessions, state.settings),
        runner=app_cli_runner(state),
    )
    async with acquire_client_cli_slot_waiting(
        state.redis,
        client,
        backoff_steps=cli_slots.PROBE_CLI_SLOT_BACKOFF_STEPS,
        max_wait_seconds=cli_slots.PROBE_CLI_SLOT_MAX_WAIT_SECONDS,
    ):
        start = perf_counter()
        await client.probe(identity.user.id)
        latency_ms = round((perf_counter() - start) * 1000)
    return LLMProviderTestResult(ok=True, latency_ms=latency_ms)


@router.get("/embedding-providers")
async def list_embedding_providers(_identity: Admin, db: DB) -> list[EmbeddingProviderView]:
    rows = await db.scalars(
        select(EmbeddingProvider).order_by(
            EmbeddingProvider.is_default.desc(), EmbeddingProvider.name
        )
    )
    return [embeddings.embedding_provider_view(row) for row in rows]


@router.get("/embedding-providers/presets")
async def list_embedding_presets(_identity: Admin) -> tuple[LLMProviderPreset, ...]:
    return model_catalog.EMBEDDING_PRESETS


@router.post("/embedding-providers/models")
async def list_embedding_models(
    data: EmbeddingModelListRequest, request: Request, _identity: Admin, db: DB
) -> LLMModelList:
    return LLMModelList(
        models=await model_catalog.discover_embedding_models(db, request.app.state.settings, data)
    )


@router.post("/embedding-providers", status_code=201)
async def create_embedding_provider(
    data: EmbeddingProviderCreate, request: Request, _identity: Admin, db: DB
) -> EmbeddingProviderView:
    provider = await embeddings.save_embedding_provider(db, request.app.state.settings, data)
    return embeddings.embedding_provider_view(provider)


@router.get("/embedding-providers/{provider_id}")
async def read_embedding_provider(
    provider_id: UUID, _identity: Admin, db: DB
) -> EmbeddingProviderView:
    return embeddings.embedding_provider_view(
        await embeddings.get_embedding_provider(db, provider_id)
    )


@router.patch("/embedding-providers/{provider_id}")
async def update_embedding_provider(
    provider_id: UUID, data: EmbeddingProviderPatch, request: Request, _identity: Admin, db: DB
) -> EmbeddingProviderView:
    provider = await embeddings.save_embedding_provider(
        db, request.app.state.settings, data, provider_id
    )
    return embeddings.embedding_provider_view(provider)


@router.delete("/embedding-providers/{provider_id}", status_code=204)
async def remove_embedding_provider(provider_id: UUID, _identity: Admin, db: DB) -> None:
    await embeddings.delete_embedding_provider(db, provider_id)


@router.post("/embedding-providers/{provider_id}/test")
async def probe_embedding_provider(
    provider_id: UUID, request: Request, identity: Admin, db: DB
) -> EmbeddingProviderTestResult:
    state = request.app.state
    provider = await embeddings.get_embedding_provider(db, provider_id)
    await db.commit()
    start = perf_counter()
    try:
        client = embeddings.EmbeddingClient(
            provider, state.settings, Quota(state.sessions, state.settings)
        )
        vector = await client.embed("Coranto 向量模型连通测试", identity.user.id)
    except AppError as error:
        if error.code == "QUOTA_EXCEEDED":
            raise
        status = {
            "EMBEDDING_UNSUPPORTED": "unsupported",
            "EMBEDDING_DIMENSION_MISMATCH": "dimension_mismatch",
            "EMBEDDING_RATE_LIMITED": "rate_limited",
            "EMBEDDING_AUTH_FAILED": "auth_failed",
        }.get(error.code, "error")
        return EmbeddingProviderTestResult(
            ok=False,
            status=status,
            latency_ms=round((perf_counter() - start) * 1000),
            dimensions=error.details.get("actual_dimensions"),
            message=error.message,
        )
    return EmbeddingProviderTestResult(
        ok=True,
        status="ok",
        latency_ms=round((perf_counter() - start) * 1000),
        dimensions=len(vector),
    )


@router.get("/llm-usage")
async def llm_usage(
    request: Request,
    _identity: Admin,
    db: DB,
    user_id: UUID | None = None,
    billed_scope: Literal["user", "system_shared"] | None = None,
    task_type: TaskType | None = None,
    model_tier: ModelTier | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    page: Annotated[int, Query(ge=1, le=2**31 - 1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> UsagePage:
    if page_size not in (20, 50, 100):
        raise AppError(422, "VALIDATION_ERROR", "每页条数须为 20、50 或 100。")
    return await usage_page(
        db,
        request.app.state.settings,
        user_id=user_id,
        scope=billed_scope,
        task_type=task_type,
        model_tier=model_tier,
        date_from=date_from,
        date_to=date_to,
        page=page,
        page_size=page_size,
    )
