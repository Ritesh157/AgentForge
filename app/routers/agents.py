"""
AgentForge — Agent CRUD Router

Endpoints:
- GET    /api/agents/        — list agents owned by the current user
- POST   /api/agents/        — create a new agent
- GET    /api/agents/{id}/   — get agent detail
- PUT    /api/agents/{id}/   — update agent (partial)
- DELETE /api/agents/{id}/   — delete agent
- POST   /api/agents/{id}/deploy — mark agent as deployed
- POST   /api/agents/{id}/run       — run agent (async background task)
- GET    /api/agents/{id}/runs/     — list all runs for an agent
- GET    /api/agents/{id}/runs/{run_id}/ — get status of a specific run

All endpoints require authentication. Only the owner can modify/delete their agents.
"""

import logging
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..config import settings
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
from ..schemas.agent_executor import AgentConfigSchema, AgentRunRequest, AgentRunStatus, AgentRunListResponse
from ..models.agent_log import AgentLog
from ..services.audit import record_audit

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


def _validate_tool_pins(tools: list[str]) -> list[str]:
    """Validate skill version pins (P6-5) and return them normalised.

    Each entry must be ``"name"`` or ``"name@version"`` and must resolve
    to a registered skill version in the global skill registry. Bare
    names are normalised to explicit pins at their registered version
    (e.g. ``"risk_assessment"`` -> ``"risk_assessment@1.0.0"``).

    Raises:
        HTTPException 400: On a malformed pin, unknown skill or version
            that is not registered.
    """
    from ..skills.registry import SkillVersionMismatch, skill_registry

    try:
        return skill_registry.validate(tools)
    except SkillVersionMismatch as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid tool pin: {exc}",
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
            tools=_validate_tool_pins(body.config.tools or []),
            crewai_config=body.config.crewai_config or {},
        )
        db.add(config)

    db.commit()
    db.refresh(agent)

    logger.info("Agent created: %s by user %s", agent_id, user.id)
    record_audit(
        db,
        user_id=user.id,
        action="agent.create",
        details={"agent_id": agent_id, "name": agent.name, "domain": agent.domain},
    )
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
        tools = _validate_tool_pins(body.config.tools or [])
        if agent.config:
            agent.config.llm_params = body.config.llm_params or {}
            agent.config.tools = tools
            agent.config.crewai_config = body.config.crewai_config or {}
        else:
            # Agent had no config — create one
            config = AgentConfig(
                id=str(uuid.uuid4()),
                agent_id=agent_id,
                llm_params=body.config.llm_params or {},
                tools=tools,
                crewai_config=body.config.crewai_config or {},
            )
            db.add(config)

    db.commit()
    db.refresh(agent)

    logger.info("Agent updated: %s by user %s", agent_id, user.id)
    record_audit(
        db,
        user_id=user.id,
        action="agent.update",
        details={"agent_id": agent_id, "changed_fields": sorted(body.model_dump(exclude_unset=True).keys())},
    )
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
    record_audit(
        db,
        user_id=user.id,
        action="agent.delete",
        details={"agent_id": agent_id, "name": agent.name},
    )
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
    record_audit(
        db,
        user_id=user.id,
        action="agent.deploy",
        details={"agent_id": agent_id, "name": agent.name},
    )
    return DeployResponse(
        id=agent.id,
        status=agent.status,
        message="Agent deployed successfully",
    )


# -----------------------------------------------------------------------
# Run agent (async background task)
# -----------------------------------------------------------------------

def _execute_agent(agent_id: str, run_id: str, input_text: str, db_url: str):
    """Background task: run the agent and update the AgentLog row.

    Hardening (P8-2):
    - Opens its own DB session so it works outside the request lifecycle.
    - Uses a thread-based timeout so hung runs are recorded as 'timeout'.
    - Catches startup failures (import errors, config issues) and still
      marks the AgentLog row as 'failed' — never leaves it as 'running'.
    - Always commits the final status, even on unexpected errors.
    """
    import concurrent.futures

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    connect_args = {}
    if db_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    engine = create_engine(db_url, connect_args=connect_args)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionLocal()

    timeout_seconds = settings.RUN_TIMEOUT_SECONDS

    try:
        log_entry = db.query(AgentLog).filter(AgentLog.id == run_id).first()
        if log_entry is None:
            logger.error("AgentLog %s not found for agent %s", run_id, agent_id)
            return

        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if agent is None:
            log_entry.status = "failed"
            log_entry.error = "Agent no longer exists"
            db.commit()
            return

        # Build executor config from the agent's stored config
        try:
            from ..services.agent_executor import AgentExecutor

            executor = AgentExecutor()
            llm_params = agent.config.llm_params if agent.config else {}
            tools = agent.config.tools if agent.config else []
            crewai_config = agent.config.crewai_config if agent.config else {}
            config = executor.load_config(
                llm_params=llm_params, tools=tools, crewai_config=crewai_config
            )
        except Exception as exc:
            # Startup failure: executor import or config loading blew up
            logger.exception("Agent run setup failed for agent %s", agent_id)
            log_entry.status = "failed"
            log_entry.error = f"Setup error: {exc}"
            db.commit()
            return

        # Run with timeout in a thread so hung runs are recorded
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(executor.run, input_text, config)
                try:
                    result = future.result(timeout=timeout_seconds)
                    log_entry.status = result.status
                    log_entry.output = result.output
                    log_entry.error = result.error
                except concurrent.futures.TimeoutError:
                    future.cancel()
                    logger.warning(
                        "Agent run timed out after %ds for agent %s, run %s",
                        timeout_seconds,
                        agent_id,
                        run_id,
                    )
                    log_entry.status = "timeout"
                    log_entry.error = f"Run timed out after {timeout_seconds} seconds"
        except Exception as exc:
            # Any other execution failure
            logger.exception("Agent run failed for agent %s", agent_id)
            log_entry.status = "failed"
            log_entry.error = str(exc)

        db.commit()
    except Exception:
        logger.exception("Background task error for run %s", run_id)
        try:
            db.rollback()
            # Re-query and mark as failed so the row is never stuck 'running'
            db2 = SessionLocal()
            try:
                log_entry = db2.query(AgentLog).filter(AgentLog.id == run_id).first()
                if log_entry is not None:
                    log_entry.status = "failed"
                    log_entry.error = "Background task error — run terminated unexpectedly"
                    db2.commit()
            finally:
                db2.close()
        except Exception:
            logger.exception("Could not record failure for run %s", run_id)
    finally:
        db.close()
        engine.dispose()


@router.post("/{agent_id}/run", status_code=status.HTTP_202_ACCEPTED)
def run_agent(
    agent_id: str,
    body: AgentRunRequest,
    background_tasks: BackgroundTasks,
    user: User = Depends(auth_manager.require_user),
    db: Session = Depends(get_db),
) -> AgentRunStatus:
    """Start an agent run as a background task.

    Writes an AgentLog row with status='running' **before** executing,
    then returns 202 immediately. The caller polls GET /runs/{run_id}.
    """
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if agent is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent not found",
        )
    _check_ownership(agent, user)

    # PHI masking (hard rule): identifiers stay out of logs. Store the
    # MASKED input in the AgentLog row and the run-status response; the
    # original is passed to the executor only, which masks again before
    # the OpenAI call and restores tokens in the output.
    from ..services.phi_masking import PHIMasker

    mask_result = PHIMasker().mask(body.input)

    # Write the log row BEFORE execution (status='running')
    run_id = str(uuid.uuid4())
    log_entry = AgentLog(
        id=run_id,
        agent_id=agent_id,
        input=mask_result.masked_text,
        status="running",
    )
    db.add(log_entry)
    db.commit()
    db.refresh(log_entry)

    # Audit (P8-1): record the run request. PHI hard rule — store only the
    # masked input (and never the raw text) in the audit details.
    record_audit(
        db,
        user_id=user.id,
        action="agent.run",
        details={"agent_id": agent_id, "run_id": run_id, "input": mask_result.masked_text},
    )

    # Schedule the actual execution in the background
    background_tasks.add_task(
        _execute_agent,
        agent_id=agent_id,
        run_id=run_id,
        input_text=body.input,
        db_url=str(settings.DATABASE_URL),
    )

    logger.info("Agent run started: run_id=%s for agent %s by user %s", run_id, agent_id, user.id)

    return AgentRunStatus(
        id=run_id,
        agent_id=agent_id,
        status="running",
        input=mask_result.masked_text,
        output=None,
        error=None,
        created_at=log_entry.timestamp.isoformat(),
    )


# -----------------------------------------------------------------------
# Helper: convert an AgentLog row to AgentRunStatus
# -----------------------------------------------------------------------

def _log_to_run_status(log_entry: AgentLog) -> AgentRunStatus:
    """Convert a DB AgentLog row to an AgentRunStatus dict."""
    return AgentRunStatus(
        id=log_entry.id,
        agent_id=log_entry.agent_id,
        status=log_entry.status,
        input=log_entry.input,
        output=log_entry.output,
        error=log_entry.error,
        created_at=log_entry.timestamp.isoformat() if log_entry.timestamp else "",
    )


# -----------------------------------------------------------------------
# List runs for an agent
# -----------------------------------------------------------------------

@router.get("/{agent_id}/runs/")
def list_runs(
    agent_id: str,
    user: User = Depends(auth_manager.require_user),
    db: Session = Depends(get_db),
) -> AgentRunListResponse:
    """List all runs for an agent. Only the owner can view their agent's runs."""
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if agent is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent not found",
        )
    _check_ownership(agent, user)

    logs = (
        db.query(AgentLog)
        .filter(AgentLog.agent_id == agent_id)
        .order_by(AgentLog.timestamp.desc())
        .all()
    )

    return AgentRunListResponse(
        runs=[_log_to_run_status(log) for log in logs],
        total=len(logs),
    )


# -----------------------------------------------------------------------
# Get a specific run
# -----------------------------------------------------------------------

@router.get("/{agent_id}/runs/{run_id}/")
def get_run(
    agent_id: str,
    run_id: str,
    user: User = Depends(auth_manager.require_user),
    db: Session = Depends(get_db),
) -> AgentRunStatus:
    """Get status of a specific run. Only the agent's owner can view runs."""
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if agent is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent not found",
        )
    _check_ownership(agent, user)

    log_entry = db.query(AgentLog).filter(
        AgentLog.id == run_id,
        AgentLog.agent_id == agent_id,
    ).first()
    if log_entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Run not found",
        )

    return _log_to_run_status(log_entry)
