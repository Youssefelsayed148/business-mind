"""Pydantic request/response schemas for auth (typed contracts, docs/05)."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

PASSWORD_MIN_LENGTH = 8


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    invite_token: str | None = Field(default=None, min_length=16, max_length=200)
    email: EmailStr
    password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=200)
    # A6 honeypot: the sign-up form hides this field from people; only automation fills it.
    website: str | None = Field(default=None, max_length=200)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)
    # Identity v2 only: a TOTP or recovery code, for people who enrolled MFA.
    mfa_code: str | None = Field(default=None, min_length=6, max_length=32)


class ChangePasswordRequest(BaseModel):
    """Self-service password change (S4). The new password shares the exact
    registration policy (PASSWORD_MIN_LENGTH) used at signup and by staff."""

    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=200)


class MembershipOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    tenant_id: UUID
    tenant_name: str
    tenant_slug: str
    role: Literal["admin", "editor", "viewer"]


class MeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    email: str
    is_platform_staff: bool
    memberships: list[MembershipOut]
    # W1.2: only present while email verification is enabled (None is dropped from the JSON,
    # so the flag-off answer is byte-for-byte what it was).
    email_verified: bool | None = None
    # Agency accounts only (dropped otherwise): the limit and how much of it is used.
    organization_limit: int | None = None
    organizations_used: int | None = None


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=10, max_length=256)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    email: str
    is_platform_staff: bool


class OkResponse(BaseModel):
    ok: bool = True
