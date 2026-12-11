"""Password hashing, JWT access tokens, and user storage.

* Passwords: ``hashlib.scrypt`` (memory-hard, standard library), random 16-byte salt,
  constant-time comparison. The parameters are stored with each hash so they can be
  raised later without invalidating existing accounts.
* Tokens: HS256 JWTs with ``sub``, ``iat``, ``exp``, and ``iss``; the secret comes from
  ``JWT_SECRET``. Production refuses to start without one.
"""

import base64
import hashlib
import hmac
import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import uuid4

import jwt
from pymongo import ASCENDING
from pymongo.errors import DuplicateKeyError

from app.config import Settings
from app.db.mongo import get_db
from app.schemas.auth import RegisterRequest, TokenResponse, UserPublic, UserRecord
from app.services.workspace import WorkspaceError

logger = logging.getLogger(__name__)

_SCRYPT = {"n": 2**14, "r": 8, "p": 1}
ISSUER = "placement-copilot"


class AuthError(WorkspaceError):
    status_code = 401
    code = "UNAUTHORIZED"


class EmailTakenError(WorkspaceError):
    status_code = 409
    code = "EMAIL_TAKEN"


# --- passwords -----------------------------------------------------------------------


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, dklen=32, **_SCRYPT)
    return "scrypt${n}${r}${p}${salt}${digest}".format(
        **_SCRYPT,
        salt=base64.b64encode(salt).decode(),
        digest=base64.b64encode(digest).decode(),
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = encoded.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(
            password.encode(),
            salt=base64.b64decode(salt),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


# --- tokens --------------------------------------------------------------------------


class TokenService:
    def __init__(self, secret: str, ttl_minutes: int) -> None:
        self.secret = secret
        self.ttl = timedelta(minutes=ttl_minutes)

    @classmethod
    def from_settings(cls, settings: Settings) -> "TokenService":
        secret = settings.jwt_secret
        if not secret:
            if settings.environment == "production":
                raise RuntimeError("JWT_SECRET must be set in production")
            secret = secrets.token_urlsafe(48)
            logger.warning("JWT_SECRET is not set; using an ephemeral secret (dev only)")
        return cls(secret, settings.jwt_ttl_minutes)

    def issue(self, user_id: str) -> tuple[str, int]:
        now = datetime.now(UTC)
        payload = {"sub": user_id, "iat": now, "exp": now + self.ttl, "iss": ISSUER}
        return jwt.encode(payload, self.secret, algorithm="HS256"), int(self.ttl.total_seconds())

    def verify(self, token: str) -> str:
        try:
            payload = jwt.decode(
                token,
                self.secret,
                algorithms=["HS256"],
                issuer=ISSUER,
                options={"require": ["sub", "exp", "iat", "iss"]},
            )
        except jwt.ExpiredSignatureError as exc:
            raise AuthError("Your session has expired. Please sign in again.") from exc
        except jwt.InvalidTokenError as exc:
            raise AuthError("Invalid authentication token.") from exc
        return str(payload["sub"])


# --- user storage --------------------------------------------------------------------


class UserStore(Protocol):
    async def initialize(self) -> None: ...

    async def create(self, user: UserRecord) -> None: ...

    async def by_email(self, email: str) -> UserRecord | None: ...

    async def by_id(self, user_id: str) -> UserRecord | None: ...


class MongoUserStore:
    def __init__(self, collection: Any) -> None:
        self.collection = collection

    @classmethod
    def from_db(cls) -> "MongoUserStore":
        return cls(get_db()["users"])

    async def initialize(self) -> None:
        await self.collection.create_index([("email", ASCENDING)], unique=True, name="uq_email")

    async def create(self, user: UserRecord) -> None:
        try:
            await self.collection.insert_one({"_id": user.user_id, **user.model_dump()})
        except DuplicateKeyError as exc:
            raise EmailTakenError("An account with this email already exists.") from exc

    async def by_email(self, email: str) -> UserRecord | None:
        document = await self.collection.find_one({"email": email})
        return _user(document)

    async def by_id(self, user_id: str) -> UserRecord | None:
        document = await self.collection.find_one({"_id": user_id})
        return _user(document)


class MemoryUserStore:
    def __init__(self) -> None:
        self.users: dict[str, UserRecord] = {}

    async def initialize(self) -> None:
        return None

    async def create(self, user: UserRecord) -> None:
        if any(existing.email == user.email for existing in self.users.values()):
            raise EmailTakenError("An account with this email already exists.")
        self.users[user.user_id] = user

    async def by_email(self, email: str) -> UserRecord | None:
        return next((u for u in self.users.values() if u.email == email), None)

    async def by_id(self, user_id: str) -> UserRecord | None:
        return self.users.get(user_id)


def _user(document: dict[str, Any] | None) -> UserRecord | None:
    if document is None:
        return None
    document = {key: value for key, value in document.items() if key != "_id"}
    return UserRecord.model_validate(document)


# --- flows ---------------------------------------------------------------------------


def public(user: UserRecord) -> UserPublic:
    return UserPublic(
        user_id=user.user_id, email=user.email, name=user.name, created_at=user.created_at
    )


async def register(
    users: UserStore, tokens: TokenService, request: RegisterRequest
) -> TokenResponse:
    user = UserRecord(
        user_id=f"usr_{uuid4().hex}",
        email=request.email,
        name=request.name,
        password_hash=hash_password(request.password),
    )
    await users.create(user)
    token, expires = tokens.issue(user.user_id)
    return TokenResponse(access_token=token, expires_in=expires, user=public(user))


async def login(users: UserStore, tokens: TokenService, email: str, password: str) -> TokenResponse:
    user = await users.by_email(email)
    # Verify against a dummy hash when the user is unknown, so timing does not reveal
    # which emails have accounts.
    valid = verify_password(password, user.password_hash if user else _DUMMY_HASH)
    if user is None or not valid:
        raise AuthError("Incorrect email or password.")
    token, expires = tokens.issue(user.user_id)
    return TokenResponse(access_token=token, expires_in=expires, user=public(user))


_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))
