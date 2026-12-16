from fastapi import APIRouter, Request, Response
from sqlalchemy import func, select, update

from app.core.db import DB
from app.core.errors import AppError
from app.core.security import (
    SessionSignedIn,
    SignedIn,
    clear_session_cookie,
    create_session,
    get_identity,
    hash_password,
    limit_login,
    revoke_sessions,
    set_session_cookie,
    unauthorized,
    verify_password,
)
from app.models.accounts import User, UserSession
from app.schemas.accounts import Login, NewAccount, Preferences, UserView
from app.services.auth_service import (
    add_account,
    flush_account,
    initialized,
    lock_account_writes,
    lock_user,
    user_view,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _already_initialized() -> AppError:
    return AppError(403, "SETUP_COMPLETE", "初始化已完成，请登录。")


@router.get("/setup-status")
async def setup_status(db: DB) -> dict[str, bool]:
    return {"initialized": await initialized(db)}


@router.post("/setup", status_code=201)
async def setup(data: NewAccount, request: Request, response: Response, db: DB) -> UserView:
    if "authorization" in request.headers:
        raise unauthorized()
    if await initialized(db):
        raise _already_initialized()
    password_hash = await hash_password(data.password.get_secret_value())
    await lock_account_writes(db)
    if await initialized(db):
        raise _already_initialized()
    user = add_account(
        db,
        email=data.email,
        username=data.username,
        display_name=data.display_name,
        password_hash=password_hash,
        role="admin",
        quota=request.app.state.settings.coranto_default_user_daily_token_quota,
    )
    await flush_account(db)
    token = create_session(request, db, user)
    await db.commit()
    set_session_cookie(request, response, token)
    return UserView.model_validate(user)


@router.post("/login")
async def login(data: Login, request: Request, response: Response, db: DB) -> UserView:
    if "authorization" in request.headers:
        raise unauthorized()
    await limit_login(request)
    identifier = data.identifier.lower()
    field = User.email if "@" in identifier else User.username
    user = await db.scalar(select(User).where(field == identifier))
    observed_hash = user.password_hash if user else request.app.state.dummy_password_hash
    verified = await verify_password(observed_hash, data.password.get_secret_value())

    if not verified or user is None or not user.is_active:
        raise AppError(401, "INVALID_LOGIN", "邮箱、用户名或密码不正确，或账号已停用。")

    user = await lock_user(db, user.id)
    if user is None or not user.is_active or user.password_hash != observed_hash:
        raise unauthorized()

    token = create_session(request, db, user)
    await flush_account(db)
    result = await user_view(db, user, request.app.state.settings)
    await db.commit()
    set_session_cookie(request, response, token)
    return result


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response, identity: SessionSignedIn, db: DB) -> None:
    await db.execute(
        update(UserSession)
        .where(UserSession.id == identity.session_id)
        .values(revoked_at=func.now())
    )
    await db.commit()
    clear_session_cookie(request, response)


@router.get("/me")
async def me(request: Request, identity: SignedIn, db: DB) -> UserView:
    return await user_view(db, identity.user, request.app.state.settings)


@router.patch("/me/preferences")
async def update_preferences(
    data: Preferences, request: Request, identity: SessionSignedIn, db: DB
) -> UserView:
    user = await lock_user(db, identity.user.id)
    if user is None:
        raise unauthorized()
    await get_identity(request, db)

    if data.current_password is not None or data.new_password is not None:
        if data.new_password is None or (user.has_local_password and data.current_password is None):
            raise AppError(422, "VALIDATION_ERROR", "修改密码需要填写当前密码和新密码。")
        if (
            user.has_local_password
            and data.current_password is not None
            and not await verify_password(
                user.password_hash, data.current_password.get_secret_value()
            )
        ):
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "当前密码不正确。",
                details={"fields": {"current_password": "当前密码不正确。"}},
            )
        user.password_hash = await hash_password(data.new_password.get_secret_value())
        await revoke_sessions(db, user.id, keep=identity.session_id)

    for field, value in data.model_dump(
        exclude_none=True, exclude={"current_password", "new_password"}
    ).items():
        setattr(user, field, value)
    await flush_account(db)
    result = await user_view(db, user, request.app.state.settings)
    await db.commit()
    return result
