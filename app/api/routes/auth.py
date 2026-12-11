"""Registration, login, and the current user."""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import get_tokens, get_users, require_user
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse, UserPublic
from app.services import auth
from app.services.auth import AuthError, TokenService, UserStore

router = APIRouter(prefix="/auth", tags=["auth"])

Users = Annotated[UserStore, Depends(get_users)]
Tokens = Annotated[TokenService, Depends(get_tokens)]


@router.post("/register", response_model=TokenResponse, status_code=201)
async def register(payload: RegisterRequest, users: Users, tokens: Tokens) -> TokenResponse:
    return await auth.register(users, tokens, payload)


@router.post("/login", response_model=TokenResponse)
async def login(payload: LoginRequest, users: Users, tokens: Tokens) -> TokenResponse:
    return await auth.login(users, tokens, payload.email, payload.password)


@router.get("/me", response_model=UserPublic)
async def me(user_id: Annotated[str, Depends(require_user)], users: Users) -> UserPublic:
    user = await users.by_id(user_id)
    if user is None:
        raise AuthError("This account no longer exists.")
    return auth.public(user)
