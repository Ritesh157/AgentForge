"""
AgentForge — Auth Schemas

Pydantic models for the auth endpoints (/auth/register, /auth/login).
"""

from pydantic import BaseModel, Field, field_validator

EMAIL_RE = r"^[\w.+-]+@[\w-]+\.[\w.-]+$"


class RegisterRequest(BaseModel):
    """Request body for POST /auth/register."""

    username: str = Field(
        ...,
        min_length=3,
        max_length=50,
        pattern=r"^[a-zA-Z0-9_-]+$",
        description="Username: 3-50 alphanumeric characters, underscores, hyphens.",
    )
    email: str = Field(..., pattern=EMAIL_RE, description="Valid email address.")
    password: str = Field(..., min_length=8, description="Password: at least 8 characters.")
    consent: bool = Field(
        False,
        description="DPDP Act 2025: consent to data processing. Defaults to false.",
    )


class RegisterResponse(BaseModel):
    """Response body for POST /auth/register."""

    id: str
    username: str
    email: str
    roles: list[str]
    created_at: str  # ISO format string
    consent: bool = False  # DPDP Act 2025
    consent_given_at: str | None = None  # ISO format string or None


class LoginRequest(BaseModel):
    """Request body for POST /auth/login."""

    username: str
    password: str


class TokenResponse(BaseModel):
    """Response body for POST /auth/login."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class ProfileResponse(BaseModel):
    """Public user profile (never exposes password_hash)."""

    id: str
    username: str
    email: str
    roles: list[str]
    created_at: str  # ISO format string
    consent: bool = False  # DPDP Act 2025
    consent_given_at: str | None = None  # ISO format string or None


class ProfileUpdateRequest(BaseModel):
    """Partial profile update (username, email, and DPDP consent)."""

    username: str | None = None
    email: str | None = None
    consent: bool | None = Field(
        None,
        description="DPDP Act 2025: true grants consent, false withdraws it.",
    )


class UserListResponse(BaseModel):
    """Response for admin-only GET /api/users/: list of all users."""

    users: list[ProfileResponse]
    total: int
