"""
AgentForge — Agent CRUD Router

Endpoints:
- GET    /api/agents/        — list agents owned by the current user
- POST   /api/agents/        — create a new agent
- GET    /api/agents/{id}/   — get agent detail
- PUT    /api/agents/{id}/   — update agent (partial)
- DELETE /api/agents/{id}/   — delete agent

All endpoints require authentication. Only the owner can modify/delete their agents.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..database import get_db
from ..auth_manager import auth_manager
from ..models.user import User
from ..models.agent import Agent
from ..models.agent_config import AgentConfig
from ..schemas.agent import (
    CreateAgent,
    UpdateAgent,
    AgentResponse,
    AgentListResponse,
    DeployResponse,
)
from ..schemas.agent_executor import AgentConfigSchema

logger = logging.getLogger("agentforge.routers.agents")

router = APIRouter(prefix="/api/agents", tags=["agents"])


# -----------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------

def _agent_to_response(agent: Agent) -> AgentResponse:
    """Convert a DB Agent to an AgentResponse dict."""
    config = agent.config
    config_data = AgentConfigSchema(
        llm_params=config.llm_params if config else {},
        tools=config.tools if config else [],
        crewai_config=config.crewai_config if config else {},
    )
    return AgentResponse(
        id=agent.id,
        name=agent.name,
        description=agent.description,
        owner_id=agent.owner_id,
        domain=agent.domain,
        status=agent.status,
        created_at=agent.created_at.isoformat() if agent.created_at else "",
        config=config_data,
    )


def _check_ownership(agent: Agent, user: User) -> None:
    """Raise 403 if the current user is not the agent owner."""
    if agent.owner_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not the owner of this agent",
        )


# -----------------------------------------------------------------------
# List agents
# -----------------------------------------------------------------------

@router.get("/")
def list_agents(
    user: User = Depends(auth_manager.require_user),
    db: Session = Depends(get_db),
) -> AgentListResponse:
    """List all agents owned by the current user."""
    agents = db.query(Agent).filter(Agent.owner_id == user.id).all()
    return AgentListResponse(
        agents=[_agent_to_response(a) for a in agents],
        total=len(agents),
    )


# -----------------------------------------------------------------------
# Create agent
# -----------------------------------------------------------------------

@router.post("/", status_code=status.HTTP_201_CREATED)
def create_agent(
    body: CreateAgent,
    user: User = Depends(auth_manager.require_user),
    db: Session = Depends(get_db),
) -> AgentResponse:
    """Create a new agent. Sets owner to the current user and status to 'draft'."""
    import uuid

    agent_id = str(uuid.uuid4())
    agent = Agent(
        id=agent_id,
        name=body.name,
        description=body.description,
        owner_id=user.id,
        domain=body.domain,
        status="draft",
    )
    db.add(agent)

    # Create config if provided; otherwise create an empty default config
    if body.config:
        config = AgentConfig(
            id=str(uuid.uuid4()),
            agent_id=agent_id,
            llm_params=body.config.llm_params or {},
            tools=body.config.tools or [],
            crewai_config=body.config.crewai_config or {},
        )
        db.add(config)

    db.commit()
    db.refresh(agent)

    logger.info("Agent created: %s by user %s", agent_id, user.id)
    return _agent_to_response(agent)


# -----------------------------------------------------------------------
# Get agent
# -----------------------------------------------------------------------

@router.get("/{agent_id}/")
def get_agent(
    agent_id: str,
    user: User = Depends(auth_manager.require_user),
    db: Session = Depends(get_db),
) -> AgentResponse:
    """Get agent details. Only the owner can view their agent."""
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if agent is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent not found",
        )
    _check_ownership(agent, user)
    return _agent_to_response(agent)


# -----------------------------------------------------------------------
# Update agent
# -----------------------------------------------------------------------

@router.put("/{agent_id}/")
def update_agent(
    agent_id: str,
    body: UpdateAgent,
    user: User = Depends(auth_manager.require_user),
    db: Session = Depends(get_db),
) -> AgentResponse:
    """Update an agent (partial — only supplied fields are changed)."""
    import uuid

    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if agent is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent not found",
        )
    _check_ownership(agent, user)

    # Update fields that are provided (not None)
    if body.name is not None:
        agent.name = body.name
    if body.description is not None:
        agent.description = body.description
    if body.domain is not None:
        agent.domain = body.domain
    if body.status is not None:
        agent.status = body.status

    # Update config if provided (replaces the whole config)
    if body.config is not None:
        if agent.config:
            agent.config.llm_params = body.config.llm_params or {}
            agent.config.tools = body.config.tools or []
            agent.config.crewai_config = body.config.crewai_config or {}
        else:
            # Agent had no config — create one
            config = AgentConfig(
                id=str(uuid.uuid4()),
                agent_id=agent_id,
                llm_params=body.config.llm_params or {},
                tools=body.config.tools or [],
                crewai_config=body.config.crewai_config or {},
            )
            db.add(config)

    db.commit()
    db.refresh(agent)

    logger.info("Agent updated: %s by user %s", agent_id, user.id)
    return _agent_to_response(agent)


# -----------------------------------------------------------------------
# Delete agent
# -----------------------------------------------------------------------

@router.delete("/{agent_id}/")
def delete_agent(
    agent_id: str,
    user: User = Depends(auth_manager.require_user),
    db: Session = Depends(get_db),
) -> dict:
    """Delete an agent (and its config/logs via cascade)."""
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if agent is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent not found",
        )
    _check_ownership(agent, user)

    db.delete(agent)
    db.commit()

    logger.info("Agent deleted: %s by user %s", agent_id, user.id)
    return {"detail": "Agent deleted"}


# -----------------------------------------------------------------------
# Deploy agent
# -----------------------------------------------------------------------

@router.post("/{agent_id}/deploy", status_code=status.HTTP_200_OK)
def deploy_agent(
    agent_id: str,
    user: User = Depends(auth_manager.require_user),
    db: Session = Depends(get_db),
) -> DeployResponse:
    """Mark an agent as deployed (must be draft first; must be the owner)."""
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if agent is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent not found",
        )
    _check_ownership(agent, user)

    if agent.status != "draft":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot deploy agent with status '{agent.status}'; only 'draft' agents can be deployed.",
        )

    agent.status = "deployed"
    db.commit()
    db.refresh(agent)

    logger.info("Agent deployed: %s by user %s", agent_id, user.id)
    return DeployResponse(
        id=agent.id,
        status=agent.status,
        message="Agent deployed successfully",
    )
