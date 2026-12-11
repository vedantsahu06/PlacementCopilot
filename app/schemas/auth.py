"""Authentication contracts."""

from datetime import UTC, datetime

from pydantic import Field, field_validator

from app.schemas.common import NonEmptyStr, SchemaModel

_EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class RegisterRequest(SchemaModel):
    email: str = Field(pattern=_EMAIL, max_length=254)
    password: str = Field(min_length=8, max_length=128)
    name: str | None = Field(default=None, max_length=120)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, email: str) -> str:
        return email.strip().lower()


class LoginRequest(SchemaModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, email: str) -> str:
        return email.strip().lower()


class UserRecord(SchemaModel):
    """Stored user. ``password_hash`` never leaves the service layer."""

    user_id: NonEmptyStr
    email: NonEmptyStr
    name: str | None = None
    password_hash: NonEmptyStr
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class UserPublic(SchemaModel):
    user_id: NonEmptyStr
    email: NonEmptyStr
    name: str | None = None
    created_at: datetime


class TokenResponse(SchemaModel):
    access_token: NonEmptyStr
    token_type: str = "bearer"
    expires_in: int = Field(gt=0)
    user: UserPublic
