"""
AgentForge — Agent Execution Schemas

Pydantic models for agent run requests, responses, and status.
"""

from typing import Any
from pydantic import BaseModel, Field


class AgentRunRequest(BaseModel):
    """Request body for POST /agents/{id}/run."""

    input: str = Field(..., min_length=1, description="Input text for the agent.")


class AgentRunResponse(BaseModel):
    """Response after a synchronous agent run completes."""

    output: str = Field(..., description="Agent output text.")
    status: str = Field(..., pattern=r"^(completed|failed)$", description="Run status: completed or failed.")
    error: str | None = Field(None, description="Error message on failure.")


class AgentRunStatus(BaseModel):
    """Current status of an async agent run (returned by GET /agents/{id}/runs/{run_id})."""

    id: str = Field(..., description="Run (log) ID.")
    agent_id: str = Field(..., description="Agent that was run.")
    status: str = Field(
        ...,
        pattern=r"^(running|completed|failed|timeout)$",
        description="Run status: running, completed, failed, or timeout.",
    )
    input: str | None = Field(None, description="Original input text.")
    output: str | None = Field(None, description="Agent output (on completion).")
    error: str | None = Field(None, description="Error message (on failure).")
    created_at: str = Field(..., description="ISO timestamp when the run was created.")


class AgentRunListResponse(BaseModel):
    """List of agent runs (logs) for an agent."""

    runs: list[AgentRunStatus] = Field(default_factory=list, description="All runs for this agent, newest first.")
    total: int = Field(..., description="Total number of runs.")


class AgentConfigSchema(BaseModel):
    """Agent configuration as consumed by the executor (from DB row to dict)."""

    llm_params: dict[str, Any] = Field(default_factory=dict, description="LLM parameters: temperature, model, max_tokens...")
    tools: list[str] = Field(default_factory=list, description="List of enabled tool names.")
    crewai_config: dict[str, Any] = Field(default_factory=dict, description="CrewAI roles, tasks, process.")
