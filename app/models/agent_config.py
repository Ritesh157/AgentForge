"""
AgentForge — AgentConfig Model

Stores per-agent LLM parameters, enabled tools, and CrewAI workflow config.
One config row per agent.
"""

from sqlalchemy import String, Column, ForeignKey, JSON
from sqlalchemy.orm import relationship

from ..database import Base


class AgentConfig(Base):
    """Configuration attached to exactly one Agent."""

    __tablename__ = "agent_configs"

    id = Column(String, primary_key=True)
    agent_id = Column(String, ForeignKey("agents.id"), nullable=False, unique=True)
    llm_params = Column(JSON, nullable=False, server_default="{}", comment="temperature, max_tokens, model, ...")
    tools = Column(JSON, nullable=False, server_default="[]", comment="list of enabled tool names")
    crewai_config = Column(JSON, nullable=False, server_default="{}", comment="CrewAI roles, tasks, process")

    # Relationships
    agent = relationship("Agent", back_populates="config")
