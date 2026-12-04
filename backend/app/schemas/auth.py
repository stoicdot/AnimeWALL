"""Request and response schemas for AnimeWall authentication and MFA."""

from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)
from app.services.permissions import resolve_effective_permissions


class RegisterRequest(BaseModel):
    """Data required to register a new account."""

    username: str = Field(
        min_length=3,
        max_length=32,
        pattern=r"^[a-zA-Z0-9_]+$",
    )

    email: EmailStr

    password: SecretStr = Field(
        min_length=12,
        max_length=128,
    )


class LoginRequest(BaseModel):
    """Credentials required to log in."""

    email: EmailStr

    password: SecretStr = Field(
        min_length=1,
        max_length=128,
    )


class AuthUser(BaseModel):
    """Public user information returned after authentication."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    username: str
    email: EmailStr
    role: Literal["user", "support", "sub_admin", "admin", "owner"]
    mfa_enabled: bool = False
    dashboard_scope: Literal["user", "support", "sub_admin", "admin", "owner"] | None = None
    permissions: list[str] = Field(default_factory=list)

    @field_validator("mfa_enabled", mode="before")
    @classmethod
    def _coerce_mfa_enabled(cls, value: bool | None) -> bool:
        return bool(value) if value is not None else False

    @model_validator(mode="after")
    def _populate_scope_and_defaults(self) -> "AuthUser":
        if self.dashboard_scope is None:
            self.dashboard_scope = self.role
        if not self.permissions and self.role != "sub_admin":
            self.permissions = sorted(resolve_effective_permissions(self.role))
        return self


class AuthTokenData(BaseModel):
    """Cookie session metadata or MFA challenge metadata (no raw tokens/secrets logged)."""

    token_type: Literal["cookie", "mfa_required"] = "cookie"
    expires_in: int
    user: AuthUser
    csrf_token: str | None = None
    mfa_required: bool = False
    mfa_status: Literal["verify", "enrollment_required"] | None = None
    challenge_token: str | None = None
    mfa_verified: bool = False
    recovery_codes: list[str] | None = None


class AuthResponse(BaseModel):
    """Standard authentication response envelope."""

    data: AuthTokenData


class AuthUserResponse(BaseModel):
    """Response containing the authenticated user's details."""

    data: AuthUser


class MfaEnrollBeginRequest(BaseModel):
    """Optional login challenge token for mandatory initial staff MFA enrollment."""

    challenge_token: str | None = Field(default=None, max_length=2048)


class MfaEnrollVerifyRequest(BaseModel):
    """Verify initial TOTP setup with a live 6-digit authenticator code."""

    challenge_token: str | None = Field(default=None, max_length=2048)
    otp_code: str = Field(min_length=6, max_length=12)


class MfaVerifyRequest(BaseModel):
    """Verify login or step-up MFA challenge via OTP or single-use recovery code."""

    challenge_token: str | None = Field(default=None, max_length=2048)
    otp_code: str | None = Field(default=None, max_length=12)
    recovery_code: str | None = Field(default=None, max_length=32)


class MfaStepUpRequest(BaseModel):
    """Step-up verification request for an active authenticated session."""

    otp_code: str | None = Field(default=None, max_length=12)
    recovery_code: str | None = Field(default=None, max_length=32)


class MfaResetRequest(BaseModel):
    """Owner recovery reset justification for a staff/user account."""

    reason: str = Field(min_length=3, max_length=500)
