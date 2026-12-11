"""
AgentForge — Agent Library Router (P5-2, P5-5)

Endpoints:
- GET  /api/library/            — list available agent templates
- GET  /api/library/{id}/       — get one template by id
- GET  /api/library/{id}/export — export a template as JSON
- POST /api/library/import      — import a template from JSON

All endpoints require authentication. Templates are read through the
:class:`app.services.agent_library.AgentForgeAgentLibrary` registry;
inactive templates are never exposed.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..auth_manager import auth_manager
from ..models.user import User
from ..schemas.library import (
    TemplateExport,
    TemplateImportResponse,
    TemplateListResponse,
    TemplateResponse,
)
from ..models.agent_template import AgentTemplate
from ..services.agent_library import AgentForgeAgentLibrary, agent_library
from ..database import get_db
from ..services.audit import record_audit

logger = logging.getLogger("agentforge.routers.library")

router = APIRouter(prefix="/api/library", tags=["library"])


def get_library() -> AgentForgeAgentLibrary:
    """Return the global template registry (dependency for tests)."""
    return agent_library


def _template_to_response(tpl: AgentTemplate) -> TemplateResponse:
    """Convert an AgentTemplate to a TemplateResponse."""
    return TemplateResponse(
        id=tpl.id,
        name=tpl.name,
        description=tpl.description,
        category=tpl.category,
        config=tpl.config or {},
        is_official=bool(tpl.is_official),
        created_at=tpl.created_at.isoformat() if tpl.created_at else "",
    )


# -----------------------------------------------------------------------
# List templates
# -----------------------------------------------------------------------

@router.get("/")
def list_templates(
    category: str | None = Query(None, description="Filter by category (case-insensitive)."),
    is_official: bool | None = Query(None, description="Filter by official templates only."),
    user: User = Depends(auth_manager.require_user),
    library: AgentForgeAgentLibrary = Depends(get_library),
) -> TemplateListResponse:
    """List available templates, sorted by name."""
    templates = library.list_templates(category=category, is_official=is_official)
    return TemplateListResponse(
        templates=[_template_to_response(t) for t in templates],
        total=len(templates),
    )


# -----------------------------------------------------------------------
# Get template
# -----------------------------------------------------------------------

@router.get("/{template_id}/")
def get_template(
    template_id: str,
    user: User = Depends(auth_manager.require_user),
    library: AgentForgeAgentLibrary = Depends(get_library),
) -> TemplateResponse:
    """Get one active template by id."""
    try:
        tpl = library.get_template(template_id)
    except KeyError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Template '{template_id}' not found",
        )
    return _template_to_response(tpl)


# -----------------------------------------------------------------------
# Export template (P5-5)
# -----------------------------------------------------------------------

@router.get("/{template_id}/export")
def export_template(
    template_id: str,
    user: User = Depends(auth_manager.require_user),
    library: AgentForgeAgentLibrary = Depends(get_library),
) -> TemplateExport:
    """Export one active template as a portable JSON payload."""
    try:
        tpl = library.get_template(template_id)
    except KeyError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Template '{template_id}' not found",
        )
    return TemplateExport(
        id=tpl.id,
        name=tpl.name,
        description=tpl.description,
        category=tpl.category,
        config=tpl.config or {},
        is_official=bool(tpl.is_official),
        created_at=tpl.created_at.isoformat() if tpl.created_at else None,
    )


# -----------------------------------------------------------------------
# Import template (P5-5)
# -----------------------------------------------------------------------

@router.post("/import", status_code=status.HTTP_201_CREATED)
def import_template(
    payload: TemplateExport,
    user: User = Depends(auth_manager.require_user),
    library: AgentForgeAgentLibrary = Depends(get_library),
    db: Session = Depends(get_db),
) -> TemplateImportResponse:
    """Import a template from a JSON payload (e.g. a previous export).

    The imported template is always treated as a community template:
    ``is_official`` from the payload is ignored (only maintainers ship
    official templates).

    Raises:
        HTTPException 400: if ``id`` or ``name`` is missing/blank or
            ``config`` is not a dict.
        HTTPException 409: if the id is already registered with different
            data (identical re-imports are idempotent).
    """
    if not payload.id or not payload.id.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Template 'id' must be a non-empty string",
        )
    if not payload.name or not payload.name.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Template 'name' must be a non-empty string",
        )
    try:
        tpl = library.register(
            {
                "id": payload.id,
                "name": payload.name,
                "description": payload.description,
                "category": payload.category,
                "config": payload.config,
                "is_official": False,  # imported templates are community-owned
            }
        )
    except ValueError as exc:
        message = str(exc)
        if "already registered" in message:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Template '{payload.id}' already exists with different data",
            )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=message,
        )
    logger.info("User %s imported template %s", user.username, tpl.id)
    record_audit(
        db,
        user_id=user.id,
        action="library.import",
        details={"template_id": tpl.id, "name": tpl.name},
    )
    return TemplateImportResponse(
        template=_template_to_response(tpl),
        message=f"Template '{tpl.name}' imported successfully",
    )