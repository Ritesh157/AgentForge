"""
AgentForge — Agent Library Router (P5-2)

Endpoints:
- GET /api/library/       — list available agent templates
- GET /api/library/{id}/  — get one template by id

All endpoints require authentication. Templates are read through the
:class:`app.services.agent_library.AgentForgeAgentLibrary` registry;
inactive templates are never exposed.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status

from ..auth_manager import auth_manager
from ..models.user import User
from ..schemas.library import TemplateListResponse, TemplateResponse
from ..models.agent_template import AgentTemplate
from ..services.agent_library import AgentForgeAgentLibrary, agent_library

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