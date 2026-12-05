"""
AgentForge — Agent Library Schemas (P5-2, P5-5)

Pydantic models for template list/detail responses and import/export.
"""

from pydantic import BaseModel, Field


class TemplateResponse(BaseModel):
    """Public template representation."""

    id: str
    name: str
    description: str | None = None
    category: str | None = None
    config: dict = Field(default_factory=dict, description="Default llm_params, tools, crewai_config.")
    is_official: bool
    created_at: str  # ISO format string


class TemplateListResponse(BaseModel):
    """List of available library templates."""

    templates: list[TemplateResponse]
    total: int


class TemplateExport(BaseModel):
    """Full template payload used for export and import.

    Mirrors the fields of an :class:`AgentTemplate` minus the active flag,
    so an export can be re-imported as-is.
    """

    id: str
    name: str
    description: str | None = None
    category: str | None = None
    config: dict = Field(default_factory=dict, description="llm_params, tools, crewai_config.")
    is_official: bool = False
    created_at: str | None = None  # ISO format string, informational on import


class TemplateImportResponse(BaseModel):
    """Result of a successful template import."""

    template: TemplateResponse
    message: str