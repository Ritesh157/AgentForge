"""
AgentForge — DPDP Compliance Schemas (P8-4)

Pydantic models for:
- Consent fields on registration and profile responses
- Retention purge request/response
- Breach report create/response
"""

from pydantic import BaseModel, Field, field_validator
from datetime import datetime


class ConsentUpdate(BaseModel):
    """Partial consent update sent with a profile update."""

    consent: bool | None = Field(
        None, description="Set to true to grant consent, false to withdraw."
    )


class RetentionPurgeRequest(BaseModel):
    """Request body for POST /compliance/retention/purge."""

    retention_days: int = Field(
        ..., ge=0, description="Delete AgentLog rows older than this many days. 0 = purge all."
    )


class RetentionPurgeResponse(BaseModel):
    """Response for POST /compliance/retention/purge."""

    deleted: int
    retention_days: int


class BreachReportCreate(BaseModel):
    """Request body for POST /compliance/breaches."""

    description: str = Field(
        ..., min_length=1, description="What happened. Never include PHI."
    )
    affected_data_types: list[str] = Field(
        ..., min_length=1, description="Data types affected, e.g. ['agent logs']."
    )
    estimated_records: int = Field(
        ..., ge=0, description="Count of affected records (no identifiers)."
    )
    detected_at: datetime | None = Field(
        None, description="When the breach was detected; defaults to now (UTC)."
    )

    @field_validator("description")
    @classmethod
    def description_not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("description must not be blank")
        return v


class BreachReportResponse(BaseModel):
    """Response for breach report endpoints."""

    id: str
    description: str
    affected_data_types: list[str]
    estimated_records: int
    status: str
    detected_at: str  # ISO format
    report_deadline: str  # ISO format — detected_at + 72 hours
    closed_at: str | None = None
    resolution: str | None = None


class BreachReportListResponse(BaseModel):
    """Response for GET /compliance/breaches."""

    breaches: list[BreachReportResponse]
    total: int


class BreachCloseRequest(BaseModel):
    """Request body for POST /compliance/breaches/{id}/close."""

    resolution: str = Field(
        ..., min_length=1, description="How the incident was resolved."
    )

    @field_validator("resolution")
    @classmethod
    def resolution_not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("resolution must not be blank")
        return v