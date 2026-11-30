"""
AgentForge — AgentTemplate Model

Pre-built agent templates available in the library.
Supports user contributions and import/export.
"""

from sqlalchemy import String, Text, Column, DateTime, Boolean
from sqlalchemy.dialects.postgresql import JSONB
from datetime import datetime, timezone

from ..database import Base


class AgentTemplate(Base):
    """A reusable agent template in the library."""

    __tablename__ = "agent_templates"

    id = Column(String, primary_key=True)
    name = Column(String(200), nullable=False, index=True)
    description = Column(Text, nullable=True)
    category = Column(String(50), nullable=True, comment="e.g. healthcare, finance, general")
    config = Column(JSONB, nullable=False, server_default="{}", comment="default llm_params, tools, crewai_config")
    is_official = Column(Boolean, nullable=False, default=False, comment="True = shipped by AgentForge maintainers")
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
