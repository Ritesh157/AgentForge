"""
AgentForge — Agent CRUD Schemas

Pydantic models for agent creation, update, and response.
"""

from pydantic import BaseModel, Field

from .agent_executor import AgentConfigSchema


class AgentConfigInput(BaseModel):
    """Agent configuration supplied at create time."""

    llm_params: dict = Field(default_factory=dict, description="LLM parameters: temperature, model, max_tokens...")
    tools: list[str] = Field(default_factory=list, description="List of enabled tool names.")
    crewai_config: dict = Field(default_factory=dict, description="CrewAI roles, tasks, process.")


class CreateAgent(BaseModel):
    """Request body for POST /api/agents/."""

    name: str = Field(..., min_length=1, max_length=200, description="Agent name.")
    description: str | None = Field(None, description="Human-readable description.")
    domain: str | None = Field(None, min_length=1, max_length=50, description="e.g. healthcare, finance")
    config: AgentConfigInput | None = Field(None, description="Optional initial configuration.")


class UpdateAgent(BaseModel):
    """Request body for PUT /api/agents/{id}/ — all fields optional."""

    name: str | None = Field(None, min_length=1, max_length=200, description="Agent name.")
    description: str | None = Field(None, description="Human-readable description.")
    domain: str | None = Field(None, min_length=1, max_length=50, description="e.g. healthcare, finance")
    status: str | None = Field(None, pattern=r"^(draft|deployed|archived)$", description="Agent status.")
    config: AgentConfigInput | None = Field(None, description="Replace agent configuration.")


class AgentResponse(BaseModel):
    """Public agent representation (never exposes internal secrets)."""

    id: str
    name: str
    description: str | None = None
    owner_id: str
    domain: str | None = None
    status: str
    created_at: str  # ISO format string
    config: AgentConfigSchema | None = None


class AgentListResponse(BaseModel):
    """List of agents owned by the user."""

    agents: list[AgentResponse]
    total: int


class DeployResponse(BaseModel):
    """Response for POST /api/agents/{id}/deploy."""

    id: str
    status: str
    message: str


class ErrorResponse(BaseModel):
    """Standard error response."""

    detail: str
