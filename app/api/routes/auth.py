"""Registration, login, token refresh, logout, and the current user.

The access token is returned in the JSON body and kept in memory by the web app. The
refresh token is set as an ``httpOnly``, ``SameSite=Strict`` cookie scoped to
``/api/auth`` so page scripts can never read it. ``/refresh`` and ``/logout`` also require
an ``X-Requested-With`` header, which a cross-site form cannot send.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from app.api.deps import client_ip, get_auth_context, get_users, require_user
from app.config import get_settings
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse, UserPublic
from app.services import auth
from app.services.auth import AuthContext, AuthError, Session, UserStore

router = APIRouter(prefix="/auth", tags=["auth"])

Users = Annotated[UserStore, Depends(get_users)]
Ctx = Annotated[AuthContext, Depends(get_auth_context)]
IP = Annotated[str, Depends(client_ip)]

REFRESH_COOKIE = "pc_refresh"
COOKIE_PATH = "/api/auth"


def _set_session_cookie(response: Response, session: Session) -> TokenResponse:
    settings = get_settings()
    response.set_cookie(
        REFRESH_COOKIE,
        session.refresh_token,
        max_age=settings.refresh_ttl_days * 24 * 3600,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="strict",
        path=COOKIE_PATH,
    )
    response.headers["Cache-Control"] = "no-store"
    return session.response


def _clear_session_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        REFRESH_COOKIE,
        path=COOKIE_PATH,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="strict",
    )


def _require_fetch_header(request: Request) -> None:
    if not request.headers.get("x-requested-with"):
        raise AuthError("Missing X-Requested-With header.")


@router.post("/register", response_model=TokenResponse, status_code=201)
async def register(payload: RegisterRequest, response: Response, ctx: Ctx, ip: IP) -> TokenResponse:
    return _set_session_cookie(response, await auth.register(ctx, payload, ip))


@router.post("/login", response_model=TokenResponse)
async def login(payload: LoginRequest, response: Response, ctx: Ctx, ip: IP) -> TokenResponse:
    session = await auth.login(ctx, payload.email, payload.password, ip)
    return _set_session_cookie(response, session)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(request: Request, response: Response, ctx: Ctx) -> TokenResponse:
    """Rotate the refresh cookie and return a new access token."""

    _require_fetch_header(request)
    session = await auth.refresh(ctx, request.cookies.get(REFRESH_COOKIE))
    return _set_session_cookie(response, session)


@router.post("/logout", status_code=204)
async def logout(request: Request, ctx: Ctx) -> Response:
    _require_fetch_header(request)
    await auth.logout(ctx, request.cookies.get(REFRESH_COOKIE))
    response = Response(status_code=204)
    _clear_session_cookie(response)
    return response


@router.get("/me", response_model=UserPublic)
async def me(user_id: Annotated[str, Depends(require_user)], users: Users) -> UserPublic:
    user = await users.by_id(user_id)
    if user is None:
        raise AuthError("This account no longer exists.")
    return auth.public(user)
