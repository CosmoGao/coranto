import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from app.core.config import Settings
from app.core.crypto import CredentialCipher, CredentialDecryptionError, credential_aad
from app.core.errors import AppError
from app.core.security import Identity
from app.core.ssrf import SafeHttpClient
from app.models.providers import LLMUsageLog
from app.models.sources import ExtractorSpec as SpecVersion
from app.models.sources import ScraperStudioSession, Source, Subscription
from app.schemas.scraper import (
    ExtractorSpec,
    ExtractorSpecView,
    PreviewResult,
    StudioCreate,
    StudioRefine,
    StudioSave,
    StudioSessionView,
    StudioTurn,
)
from app.services.ai.provider import LLMClient, default_provider
from app.services.ai.quota import STUDIO_TASKS, Quota
from app.services.ai.scraper_builder import build_spec
from app.services.ingest.declarative import (
    invalid_spec,
    run_preview,
    stored_spec,
    validate_spec_safety,
)
from app.services.ingest.prober import cleaned_text, display_url, probe_page
from app.services.ingest.urls import (
    SecretRedactor,
    content_url,
    credential_values,
    digest,
    normalized_url,
    origin,
    sensitive_params,
)
from app.services.source_service import (
    _insert_source,
    require_group,
    require_source,
    source_credentials,
    source_scope,
    subscribe_existing_source,
)

SESSION_TTL = timedelta(hours=24)
MAX_REFINEMENTS = 10
DECLARATIVE_TYPE = "ai_declarative"
DECLARATIVE_TIER = "declarative_t1"


def _session_aad(session_id: UUID) -> bytes:
    return credential_aad("scraper_studio_sessions", session_id, "encrypted_credentials")


def _credentials(session: ScraperStudioSession, settings: Settings) -> dict:
    if not session.encrypted_credentials:
        return {}
    try:
        decoded = CredentialCipher.from_settings(settings).decrypt(
            session.encrypted_credentials, aad=_session_aad(session.id)
        )
        return json.loads(decoded)
    except (ValueError, CredentialDecryptionError):
        raise AppError(
            502, "CREDENTIAL_UNAVAILABLE", "无法读取工作室访问凭据，请重新嗅探。"
        ) from None


def _spec_entry(session: ScraperStudioSession, credentials: dict, redact: SecretRedactor) -> str:
    if session.target_url is not None:
        return session.target_url
    entry_url = credentials["entry_url"]
    candidate = display_url(entry_url, redact)
    if candidate is None:
        scheme, authority = origin(entry_url)
        candidate = display_url(f"{scheme}://{authority.decode()}/", redact)
    if candidate is None:
        raise AppError(422, "SPEC_INVALID", "目标主机包含访问凭据，请使用独立的认证字段。")
    return candidate


def _check_proposal(
    spec: ExtractorSpec, entry: str, credentials: dict, redact: SecretRedactor
) -> ExtractorSpec:
    target = content_url(spec.entry_url)
    # 认证 URL 由工作室绑定到已嗅探的真实地址，模型只见到脱敏定位符。
    if (
        origin(target) != origin(entry)
        or sensitive_params(target)
        or ("entry_url" in credentials and target != content_url(entry))
    ):
        raise invalid_spec()
    values = spec.model_dump_json()
    if redact(values) != values:
        raise invalid_spec()
    spec = spec.model_copy(update={"entry_url": target})
    validate_spec_safety(spec)
    return spec


async def create_session(
    db: AsyncSession, user_id: UUID, settings: Settings, data: StudioCreate
) -> ScraperStudioSession:
    initial = data.credentials.values_for_storage() if data.credentials else {}
    probe = await probe_page(data.url, initial, SafeHttpClient())
    credentials = probe.credentials
    redact = SecretRedactor(credential_values(credentials))
    session_id = uuid7()
    session = ScraperStudioSession(
        id=session_id,
        user_id=user_id,
        target_url=probe.display_url,
        requirement=cleaned_text(data.requirement, redact),
        visibility="private" if credentials else data.visibility,
        forced_private=bool(credentials),
        encrypted_credentials=CredentialCipher.from_settings(settings).encrypt(
            json.dumps(credentials, ensure_ascii=False).encode(), aad=_session_aad(session_id)
        )
        if credentials
        else None,
        probe_result_json=probe.result.model_dump(mode="json"),
        expires_at=datetime.now(UTC) + SESSION_TTL,
    )
    db.add(session)
    return session


async def require_session(
    db: AsyncSession, user_id: UUID, session_id: UUID, *, lock: bool = False
) -> ScraperStudioSession:
    query = select(ScraperStudioSession).where(
        ScraperStudioSession.id == session_id,
        ScraperStudioSession.user_id == user_id,
        ScraperStudioSession.expires_at > func.now(),
        ScraperStudioSession.status != "expired",
    )
    if lock:
        query = query.with_for_update()
    session = await db.scalar(query)
    if session is None:
        raise AppError(404, "NOT_FOUND", "找不到该草稿，会话可能已过期。")
    return session


def session_view(session: ScraperStudioSession) -> StudioSessionView:
    return StudioSessionView(
        id=session.id,
        target_url=session.target_url,
        visibility=session.visibility,
        forced_private=session.forced_private,
        status=session.status,
        probe_result=session.probe_result_json,
        current_spec=session.current_spec_json,
        messages=session.messages_json,
        last_preview=session.last_preview_json,
        suggested_title=(session.last_preview_json or {}).get("suggested_title"),
        saved_source_id=session.saved_source_id,
        expires_at=session.expires_at,
    )


def _require_draft(session: ScraperStudioSession) -> None:
    if session.status != "draft":
        raise AppError(409, "CONFLICT", "该草稿已保存，请重新发起嗅探。")


def _preview_json(preview: PreviewResult, suggested_title: str | None) -> dict:
    return {**preview.model_dump(mode="json"), "suggested_title": suggested_title}


async def generate_or_refine(
    db: AsyncSession,
    sessions: async_sessionmaker[AsyncSession],
    settings: Settings,
    session: ScraperStudioSession,
    data: StudioRefine | None = None,
) -> None:
    _require_draft(session)
    if data is None and session.current_spec_json is not None:
        raise AppError(409, "CONFLICT", "已生成抓取规范，请使用微调继续修改。")
    if data is not None:
        if not session.current_spec_json and data.spec is None:
            raise AppError(409, "CONFLICT", "请先生成抓取规范。")
        if (
            sum(turn["instruction"] is not None for turn in session.messages_json)
            >= MAX_REFINEMENTS
        ):
            raise AppError(409, "REFINEMENT_LIMIT", "已达到 10 轮微调上限，可以保存当前规范。")

    credentials = _credentials(session, settings)
    redact = SecretRedactor(credential_values(credentials))
    entry = _spec_entry(session, credentials, redact)

    def validate(spec: ExtractorSpec) -> ExtractorSpec:
        return _check_proposal(spec, entry, credentials, redact)

    instruction = cleaned_text(data.instruction, redact) if data and data.instruction else None
    previous = session.last_preview_json or {}
    if data and data.spec is not None:
        spec = validate(data.spec)
        instruction, summary, warnings = "手动调整规范", "已试跑提交的抓取规范。", []
        title = previous.get("suggested_title")
    else:
        provider = await default_provider(db)
        proposal = await build_spec(
            LLMClient(provider, settings, Quota(sessions, settings)),
            session.user_id,
            session.id,
            context={
                "entry_url": entry,
                "user_requirement": session.requirement,
                "untrusted_page": session.probe_result_json,
                "previous": {
                    "spec": session.current_spec_json,
                    "diagnostics": previous.get("diagnostics"),
                    "conversation": session.messages_json,
                },
            },
            refinement=instruction,
            validate=validate,
        )
        spec = proposal.spec
        summary = cleaned_text(proposal.summary, redact)
        title = cleaned_text(proposal.suggested_title, redact)
        warnings = [cleaned_text(warning, redact) for warning in proposal.warnings]
    preview = await run_preview(
        spec, SafeHttpClient(), credentials, shared=session.visibility == "shared"
    )
    preview.diagnostics.warnings.extend(warnings)
    session.current_spec_json = spec.model_dump(mode="json")
    session.last_preview_json = _preview_json(preview, title)
    session.messages_json = [
        *session.messages_json,
        StudioTurn(instruction=instruction, summary=summary).model_dump(mode="json"),
    ][-MAX_REFINEMENTS:]


async def preview_session(
    settings: Settings, session: ScraperStudioSession, spec: ExtractorSpec | None
) -> PreviewResult:
    _require_draft(session)
    if spec is None and not session.current_spec_json:
        raise AppError(409, "CONFLICT", "请先生成抓取规范。")
    credentials = _credentials(session, settings)
    redact = SecretRedactor(credential_values(credentials))
    current = spec or stored_spec(session.current_spec_json)
    entry = _spec_entry(session, credentials, redact)
    current = _check_proposal(current, entry, credentials, redact)
    result = await run_preview(
        current, SafeHttpClient(), credentials, shared=session.visibility == "shared"
    )
    if spec is None:
        title = (session.last_preview_json or {}).get("suggested_title")
        session.last_preview_json = _preview_json(result, title)
    return result


def active_spec_query(source_id: UUID):
    return select(SpecVersion).where(
        SpecVersion.source_id == source_id,
        SpecVersion.tier == DECLARATIVE_TIER,
        SpecVersion.is_active,
    )


async def save_session(
    db: AsyncSession, settings: Settings, session: ScraperStudioSession, data: StudioSave
) -> tuple[Source, Subscription]:
    if session.status == "saved" and session.saved_source_id:
        return await require_source(db, session.user_id, session.saved_source_id)
    _require_draft(session)
    if not session.current_spec_json or not session.last_preview_json:
        raise AppError(409, "CONFLICT", "请先生成并试跑抓取规范。")
    if session.forced_private and data.visibility == "shared":
        raise AppError(422, "PRIVATE_REQUIRED", "含凭据或签名地址的抓取器必须保存为私有信息源。")
    if data.group_id is not None:
        await require_group(db, session.user_id, data.group_id)
    credentials = _credentials(session, settings)
    spec = stored_spec(session.current_spec_json)
    snapshot = PreviewResult.model_validate(session.last_preview_json)
    if data.visibility == "shared" and session.visibility != "shared":
        snapshot = await run_preview(spec, SafeHttpClient(), credentials, shared=True)
    private = data.visibility == "private"
    redact = SecretRedactor(credential_values(credentials))
    title = cleaned_text(data.title, redact).strip() or "AI 声明式抓取器"
    entry = credentials.get("entry_url") or spec.entry_url
    locator = normalized_url(entry) if not sensitive_params(entry) else entry
    if len(locator) > 2048 and not private:
        raise invalid_spec()
    source, created = await _insert_source(
        db,
        session.user_id,
        settings,
        DECLARATIVE_TYPE,
        {
            "visibility": data.visibility,
            "owner_user_id": session.user_id if private else None,
            "site_url": None if "entry_url" in credentials else spec.entry_url,
            "title": title[:255],
            "canonical_locator": "sha256:" + digest(locator) if private else locator,
        },
        credentials,
        data.fetch_interval_minutes,
        source_id=session.id,
    )
    if created:
        summary = session.messages_json[-1]["summary"] if session.messages_json else None
        db.add(
            SpecVersion(
                source_id=source.id,
                version=1,
                tier=DECLARATIVE_TIER,
                spec_json=session.current_spec_json,
                origin="ai_generated",
                created_by_user_id=session.user_id,
                change_summary=summary,
                sample_preview_json=[sample.model_dump(mode="json") for sample in snapshot.samples],
                diagnostics_json=snapshot.diagnostics.model_dump(mode="json"),
            )
        )
    else:
        current = await db.scalar(active_spec_query(source.id))
        if (
            current is None
            or current.spec_json != session.current_spec_json
            or (private and credentials != source_credentials(source, settings))
        ):
            raise AppError(
                409,
                "CONFLICT",
                "该地址已有采用其他规范或凭据的信息源，请检查已有源或改用其他地址。",
            )
        await db.execute(
            update(LLMUsageLog)
            .where(
                LLMUsageLog.source_id == session.id,
                LLMUsageLog.user_id == session.user_id,
                LLMUsageLog.task_type.in_(STUDIO_TASKS),
            )
            .values(source_id=source.id)
        )
    subscription, _ = await subscribe_existing_source(
        db, session.user_id, source, title, data.group_id
    )
    session.status = "saved"
    session.saved_source_id = source.id
    session.encrypted_credentials = None
    session.visibility = data.visibility
    return source, subscription


def _require_declarative(source: Source | None) -> Source:
    if source is None or source.source_type != DECLARATIVE_TYPE:
        raise AppError(404, "NOT_FOUND", "找不到该信息源的抓取规范。")
    return source


async def list_versions(
    db: AsyncSession, user_id: UUID, source_id: UUID
) -> list[ExtractorSpecView]:
    source, _ = await require_source(db, user_id, source_id)
    _require_declarative(source)
    rows = await db.scalars(
        select(SpecVersion)
        .where(SpecVersion.source_id == source_id, SpecVersion.tier == DECLARATIVE_TIER)
        .order_by(SpecVersion.version.desc())
    )
    return [ExtractorSpecView.model_validate(row) for row in rows]


async def rollback_version(
    db: AsyncSession, identity: Identity, source_id: UUID, version: int
) -> tuple[Source, SpecVersion]:
    user = identity.user
    if user.role == "admin":
        source = await db.scalar(
            select(Source)
            .where(Source.id == source_id, Source.deleted_at.is_(None), source_scope(user.id))
            .with_for_update()
        )
    else:
        source, _ = await require_source(db, user.id, source_id, lock=True)
    source = _require_declarative(source)
    if source.visibility == "shared" and user.role != "admin":
        raise AppError(403, "FORBIDDEN", "公共信息源的规范由管理员回滚。")

    target = await db.scalar(
        select(SpecVersion).where(
            SpecVersion.source_id == source.id,
            SpecVersion.version == version,
            SpecVersion.tier == DECLARATIVE_TIER,
        )
    )
    if target is None:
        raise AppError(404, "NOT_FOUND", "找不到该抓取规范版本。")
    validate_spec_safety(stored_spec(target.spec_json))
    last_version = await db.scalar(
        select(func.max(SpecVersion.version)).where(SpecVersion.source_id == source.id)
    )
    await db.execute(
        update(SpecVersion)
        .where(SpecVersion.source_id == source.id, SpecVersion.is_active)
        .values(is_active=False)
    )
    row = SpecVersion(
        source_id=source.id,
        version=last_version + 1,
        tier=DECLARATIVE_TIER,
        spec_json=target.spec_json,
        is_active=True,
        created_by_user_id=user.id,
        origin="rollback",
        parent_version=target.version,
        change_summary=f"回滚至 v{target.version}",
        sample_preview_json=target.sample_preview_json,
        diagnostics_json=target.diagnostics_json,
    )
    db.add(row)
    source.etag = source.last_modified = None
    source.next_fetch_at = datetime.now(UTC)
    await db.flush()
    return source, row


async def cleanup_expired_studio_sessions(db: AsyncSession) -> int:
    result = await db.execute(
        delete(ScraperStudioSession).where(
            ScraperStudioSession.status.in_(("draft", "expired")),
            ScraperStudioSession.expires_at <= func.now(),
        )
    )
    return result.rowcount
