"""Authentication endpoints: setup, register, login, refresh, logout, me, change-password."""

from fastapi import APIRouter, Body, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user_allow_pw_change
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.rate_limit import enforce_auth_rate_limit
from app.db.models import User
from app.db.session import get_db
from app.schemas.auth import (
    ChangePasswordRequest,
    LoginRequest,
    LogoutResponse,
    RefreshTokenBody,
    RegisterRequest,
    SetupRequest,
    SetupStatusOut,
    TokenResponse,
    UserOut,
)
from app.services.auth import (
    authenticate_user,
    change_user_password,
    register_user,
    revoke_refresh_token,
    rotate_refresh_token,
    setup_first_admin,
)
from app.services.settings import is_registration_allowed
from app.services.users import count_users

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE_PATH = "/api/v1/auth"


def _set_refresh_cookie(response: Response, raw_refresh: str, settings: Settings) -> None:
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=raw_refresh,
        max_age=settings.refresh_token_ttl_days * 86400,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        samesite="lax",
        secure=settings.use_secure_cookie,
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        samesite="lax",
        secure=settings.use_secure_cookie,
    )


def _extract_refresh_token(
    request: Request,
    payload: RefreshTokenBody | None,
    settings: Settings,
) -> str | None:
    # Accept explicit JSON body token first (native clients / explicit requests),
    # falling back to the httpOnly cookie used by the PWA (§13).
    if payload and payload.refresh_token:
        return payload.refresh_token
    cookie_token = request.cookies.get(settings.refresh_cookie_name)
    if cookie_token:
        return cookie_token
    return None


@router.get("/setup-status", response_model=SetupStatusOut)
async def setup_status(
    db: AsyncSession = Depends(get_db),  # noqa: B008
) -> SetupStatusOut:
    needs_setup = (await count_users(db)) == 0
    allow_registration = await is_registration_allowed(db)
    return SetupStatusOut(needs_setup=needs_setup, allow_registration=allow_registration)


@router.post("/setup", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def setup(
    payload: SetupRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> TokenResponse:
    await enforce_auth_rate_limit(request, "setup", settings)
    user, access_token, raw_refresh, expires_in = await setup_first_admin(
        db,
        email=str(payload.email),
        username=payload.username,
        password=payload.password,
        timezone=payload.timezone,
        settings=settings,
        user_agent=request.headers.get("User-Agent"),
    )
    _set_refresh_cookie(response, raw_refresh, settings)
    return TokenResponse(
        access_token=access_token,
        refresh_token=raw_refresh,
        expires_in=expires_in,
        user=UserOut.model_validate(user),
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> TokenResponse:
    await enforce_auth_rate_limit(request, "register", settings)
    user, access_token, raw_refresh, expires_in = await register_user(
        db,
        email=str(payload.email),
        username=payload.username,
        password=payload.password,
        timezone=payload.timezone,
        settings=settings,
        user_agent=request.headers.get("User-Agent"),
    )
    _set_refresh_cookie(response, raw_refresh, settings)
    return TokenResponse(
        access_token=access_token,
        refresh_token=raw_refresh,
        expires_in=expires_in,
        user=UserOut.model_validate(user),
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> TokenResponse:
    await enforce_auth_rate_limit(request, "login", settings)
    user, access_token, raw_refresh, expires_in = await authenticate_user(
        db,
        login=payload.login,
        password=payload.password,
        settings=settings,
        user_agent=request.headers.get("User-Agent"),
    )
    _set_refresh_cookie(response, raw_refresh, settings)
    return TokenResponse(
        access_token=access_token,
        refresh_token=raw_refresh,
        expires_in=expires_in,
        user=UserOut.model_validate(user),
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    request: Request,
    response: Response,
    payload: RefreshTokenBody | None = Body(default=None),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> TokenResponse:
    raw_token = _extract_refresh_token(request, payload, settings)
    if not raw_token:
        raise AppError(401, "Refresh token is required.", "invalid_refresh_token")
    try:
        user, access_token, new_refresh, expires_in = await rotate_refresh_token(
            db,
            raw_refresh_token=raw_token,
            settings=settings,
            user_agent=request.headers.get("User-Agent"),
        )
    except AppError:
        _clear_refresh_cookie(response, settings)
        raise

    _set_refresh_cookie(response, new_refresh, settings)
    return TokenResponse(
        access_token=access_token,
        refresh_token=new_refresh,
        expires_in=expires_in,
        user=UserOut.model_validate(user),
    )


@router.post("/logout", response_model=LogoutResponse)
async def logout(
    request: Request,
    response: Response,
    payload: RefreshTokenBody | None = Body(default=None),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> LogoutResponse:
    raw_token = _extract_refresh_token(request, payload, settings)
    await revoke_refresh_token(db, raw_token)
    _clear_refresh_cookie(response, settings)
    return LogoutResponse(ok=True)


@router.get("/me", response_model=UserOut)
async def auth_me(
    current_user: User = Depends(get_current_user_allow_pw_change),  # noqa: B008
) -> UserOut:
    # Exposed even when must_change_password=True (§13).
    return UserOut.model_validate(current_user)


@router.post("/change-password", response_model=TokenResponse)
async def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user_allow_pw_change),  # noqa: B008
    db: AsyncSession = Depends(get_db),  # noqa: B008
    settings: Settings = Depends(get_settings),  # noqa: B008
) -> TokenResponse:
    user, access_token, new_refresh, expires_in = await change_user_password(
        db,
        user=current_user,
        current_password=payload.current_password,
        new_password=payload.new_password,
        settings=settings,
        user_agent=request.headers.get("User-Agent"),
    )
    _set_refresh_cookie(response, new_refresh, settings)
    return TokenResponse(
        access_token=access_token,
        refresh_token=new_refresh,
        expires_in=expires_in,
        user=UserOut.model_validate(user),
    )
