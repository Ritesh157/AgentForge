"""
AgentForge — Agent Library Schemas (P5-2)

Pydantic models for template list/detail responses.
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