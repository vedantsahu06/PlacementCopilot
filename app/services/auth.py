"""Password hashing, access and refresh tokens, login throttling, and user storage.

* Passwords: ``hashlib.scrypt`` (memory-hard, standard library), random 16-byte salt,
  constant-time comparison. The parameters are stored with each hash so they can be
  raised later without invalidating existing accounts.
* Access tokens: short-lived HS256 JWTs (``sub``, ``iat``, ``exp``, ``iss``, ``jti``,
  ``typ=access``) signed with ``JWT_SECRET``. Production refuses to start without one.
* Refresh tokens: opaque random strings, stored only as SHA-256 hashes, grouped in a
  family per sign-in. Each refresh rotates the token: the old one is marked used with an
  atomic conditional update. Presenting a used token again is treated as theft and
  revokes the whole family. Logout revokes the family.
* Login throttling: failed attempts are counted per email (hashed) and per client IP;
  over the limit, login answers 429 before checking the password.
"""

import base64
import hashlib
import hmac
import logging
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import uuid4

import jwt
from pymongo import ASCENDING, ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.config import Settings
from app.db.mongo import get_db
from app.metrics import metrics
from app.schemas.auth import RegisterRequest, TokenResponse, UserPublic, UserRecord
from app.services.rate_limit import RateLimiter, hashed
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


class TooManyAttemptsError(WorkspaceError):
    status_code = 429
    code = "TOO_MANY_ATTEMPTS"

    def __init__(self, message: str, retry_after: int) -> None:
        super().__init__(message)
        self.retry_after = retry_after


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
    def __init__(self, secret: str, ttl_minutes: int, refresh_ttl_days: int = 14) -> None:
        self.secret = secret
        self.ttl = timedelta(minutes=ttl_minutes)
        self.refresh_ttl = timedelta(days=refresh_ttl_days)

    @classmethod
    def from_settings(cls, settings: Settings) -> "TokenService":
        secret = settings.jwt_secret
        if not secret:
            if settings.is_production:
                raise RuntimeError("JWT_SECRET must be set in production")
            secret = secrets.token_urlsafe(48)
            logger.warning("JWT_SECRET is not set; using an ephemeral secret (dev only)")
        return cls(secret, settings.jwt_ttl_minutes, settings.refresh_ttl_days)

    def issue(self, user_id: str) -> tuple[str, int]:
        now = datetime.now(UTC)
        payload = {
            "sub": user_id,
            "iat": now,
            "exp": now + self.ttl,
            "iss": ISSUER,
            "jti": uuid4().hex,
            "typ": "access",
        }
        return jwt.encode(payload, self.secret, algorithm="HS256"), int(self.ttl.total_seconds())

    def verify(self, token: str) -> str:
        try:
            payload = jwt.decode(
                token,
                self.secret,
                algorithms=["HS256"],
                issuer=ISSUER,
                options={"require": ["sub", "exp", "iat", "iss", "typ"]},
            )
        except jwt.ExpiredSignatureError as exc:
            raise AuthError("Your session has expired. Please sign in again.") from exc
        except jwt.InvalidTokenError as exc:
            raise AuthError("Invalid authentication token.") from exc
        if payload.get("typ") != "access":
            raise AuthError("Invalid authentication token.")
        return str(payload["sub"])


# --- refresh tokens ------------------------------------------------------------------


def _token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


@dataclass
class RefreshRecord:
    token_hash: str
    user_id: str
    family_id: str
    expires_at: datetime
    used_at: datetime | None = None
    revoked: bool = False


class RefreshStore(Protocol):
    async def initialize(self) -> None: ...

    async def add(self, record: RefreshRecord) -> None: ...

    async def consume(self, token_hash: str, now: datetime) -> RefreshRecord | None:
        """Atomically mark an unused, unrevoked, unexpired token as used; return it."""
        ...

    async def get(self, token_hash: str) -> RefreshRecord | None: ...

    async def revoke_family(self, family_id: str) -> None: ...


class MemoryRefreshStore:
    def __init__(self) -> None:
        self.records: dict[str, RefreshRecord] = {}

    async def initialize(self) -> None:
        return None

    async def add(self, record: RefreshRecord) -> None:
        self.records[record.token_hash] = record

    async def consume(self, token_hash: str, now: datetime) -> RefreshRecord | None:
        # No await between the check and the write, so this is atomic on the event loop.
        record = self.records.get(token_hash)
        if record is None or record.used_at or record.revoked or record.expires_at <= now:
            return None
        record.used_at = now
        return record

    async def get(self, token_hash: str) -> RefreshRecord | None:
        return self.records.get(token_hash)

    async def revoke_family(self, family_id: str) -> None:
        for record in self.records.values():
            if record.family_id == family_id:
                record.revoked = True


class MongoRefreshStore:
    def __init__(self, collection: Any) -> None:
        self.collection = collection

    @classmethod
    def from_db(cls) -> "MongoRefreshStore":
        return cls(get_db()["refresh_tokens"])

    async def initialize(self) -> None:
        await self.collection.create_index(
            [("expires_at", ASCENDING)], expireAfterSeconds=0, name="ttl_refresh_expiry"
        )
        await self.collection.create_index([("family_id", ASCENDING)], name="ix_refresh_family")

    async def add(self, record: RefreshRecord) -> None:
        await self.collection.insert_one(
            {
                "_id": record.token_hash,
                "user_id": record.user_id,
                "family_id": record.family_id,
                "expires_at": record.expires_at,
                "used_at": None,
                "revoked": False,
            }
        )

    async def consume(self, token_hash: str, now: datetime) -> RefreshRecord | None:
        document = await self.collection.find_one_and_update(
            {"_id": token_hash, "used_at": None, "revoked": False, "expires_at": {"$gt": now}},
            {"$set": {"used_at": now}},
            return_document=ReturnDocument.AFTER,
        )
        return _refresh(document)

    async def get(self, token_hash: str) -> RefreshRecord | None:
        return _refresh(await self.collection.find_one({"_id": token_hash}))

    async def revoke_family(self, family_id: str) -> None:
        await self.collection.update_many({"family_id": family_id}, {"$set": {"revoked": True}})


def _refresh(document: dict[str, Any] | None) -> RefreshRecord | None:
    if document is None:
        return None
    expires_at = document["expires_at"]
    if expires_at.tzinfo is None:  # PyMongo returns naive UTC datetimes by default
        expires_at = expires_at.replace(tzinfo=UTC)
    return RefreshRecord(
        token_hash=document["_id"],
        user_id=document["user_id"],
        family_id=document["family_id"],
        expires_at=expires_at,
        used_at=document.get("used_at"),
        revoked=bool(document.get("revoked")),
    )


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


@dataclass(frozen=True)
class Session:
    """A signed-in session: the API response plus the refresh token for the cookie."""

    response: TokenResponse
    refresh_token: str
    refresh_expires_at: datetime


@dataclass(frozen=True)
class AuthContext:
    users: "UserStore"
    tokens: TokenService
    refresh: RefreshStore
    limiter: RateLimiter
    settings: Settings


def public(user: UserRecord) -> UserPublic:
    return UserPublic(
        user_id=user.user_id, email=user.email, name=user.name, created_at=user.created_at
    )


async def _start_session(
    ctx: AuthContext, user: UserRecord, family_id: str | None = None
) -> Session:
    token, expires = ctx.tokens.issue(user.user_id)
    raw = secrets.token_urlsafe(48)
    expires_at = datetime.now(UTC) + ctx.tokens.refresh_ttl
    await ctx.refresh.add(
        RefreshRecord(
            token_hash=_token_hash(raw),
            user_id=user.user_id,
            family_id=family_id or uuid4().hex,
            expires_at=expires_at,
        )
    )
    return Session(
        response=TokenResponse(access_token=token, expires_in=expires, user=public(user)),
        refresh_token=raw,
        refresh_expires_at=expires_at,
    )


async def register(ctx: AuthContext, request: RegisterRequest, client_ip: str) -> Session:
    decision = await ctx.limiter.hit(
        "register", f"ip:{client_ip}", ctx.settings.registrations_per_ip_per_hour, 3600
    )
    if not decision.allowed:
        logger.warning("auth.register_throttled")
        metrics.inc("auth_failures_total", reason="register_throttled")
        raise TooManyAttemptsError(
            "Too many sign-ups from this network. Try again later.", decision.retry_after
        )
    user = UserRecord(
        user_id=f"usr_{uuid4().hex}",
        email=request.email,
        name=request.name,
        password_hash=hash_password(request.password),
    )
    await ctx.users.create(user)
    logger.info("auth.registered user=%s", user.user_id)
    return await _start_session(ctx, user)


async def login(ctx: AuthContext, email: str, password: str, client_ip: str) -> Session:
    window = ctx.settings.login_lockout_minutes * 60
    limit = ctx.settings.login_max_failures
    email_key = f"email:{hashed(email)}"
    ip_key = f"ip:{client_ip}"
    # The IP allowance is wider so one shared network (a campus) is not locked out by
    # a single person, while one email cannot be brute-forced from many IPs.
    email_failures = await ctx.limiter.count("login_fail", email_key, window)
    ip_failures = await ctx.limiter.count("login_fail", ip_key, window)
    if email_failures >= limit or ip_failures >= limit * 4:
        logger.warning("auth.login_throttled")
        metrics.inc("auth_failures_total", reason="login_throttled")
        raise TooManyAttemptsError(
            "Too many failed sign-in attempts. Try again in a few minutes.", window
        )

    user = await ctx.users.by_email(email)
    # Verify against a dummy hash when the user is unknown, so timing does not reveal
    # which emails have accounts.
    valid = verify_password(password, user.password_hash if user else _DUMMY_HASH)
    if user is None or not valid:
        await ctx.limiter.hit("login_fail", email_key, limit, window)
        await ctx.limiter.hit("login_fail", ip_key, limit * 4, window)
        logger.warning("auth.login_failed")
        metrics.inc("auth_failures_total", reason="bad_credentials")
        raise AuthError("Incorrect email or password.")
    await ctx.limiter.reset("login_fail", email_key, window)
    logger.info("auth.login user=%s", user.user_id)
    return await _start_session(ctx, user)


async def refresh(ctx: AuthContext, raw_token: str | None) -> Session:
    if not raw_token:
        raise AuthError("Your session has expired. Please sign in again.")
    token_hash = _token_hash(raw_token)
    now = datetime.now(UTC)
    record = await ctx.refresh.consume(token_hash, now)
    if record is None:
        existing = await ctx.refresh.get(token_hash)
        if existing is not None and existing.used_at is not None and not existing.revoked:
            # A rotated token came back: someone else may hold it. End the whole session.
            await ctx.refresh.revoke_family(existing.family_id)
            logger.warning("auth.refresh_reuse_detected user=%s", existing.user_id)
            metrics.inc("auth_failures_total", reason="refresh_reuse")
        raise AuthError("Your session has expired. Please sign in again.")
    user = await ctx.users.by_id(record.user_id)
    if user is None:
        await ctx.refresh.revoke_family(record.family_id)
        raise AuthError("This account no longer exists.")
    return await _start_session(ctx, user, family_id=record.family_id)


async def logout(ctx: AuthContext, raw_token: str | None) -> None:
    if not raw_token:
        return
    record = await ctx.refresh.get(_token_hash(raw_token))
    if record is not None:
        await ctx.refresh.revoke_family(record.family_id)
        logger.info("auth.logout user=%s", record.user_id)


_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))
