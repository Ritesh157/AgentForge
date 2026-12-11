"""
AgentForge — AgentLog Model

Records every agent execution run: input, output, and status.
Rows are created BEFORE execution starts (status='running'), then updated.

P8-2 Hardening: failed, timed-out, and setup-error runs are ALWAYS recorded
with a terminal status ('failed' or 'timeout') — a row is never left stuck
at 'running'. The background task uses a thread-based timeout and catches
all startup/execution failures before committing.
"""

from sqlalchemy import String, Text, Column, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from datetime import datetime, timezone

from ..database import Base


class AgentLog(Base):
    """Single execution run of an agent."""

    __tablename__ = "agent_logs"

    id = Column(String, primary_key=True)
    agent_id = Column(String, ForeignKey("agents.id"), nullable=False, index=True)
    timestamp = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    input = Column(Text, nullable=True)
    output = Column(Text, nullable=True)
    error = Column(Text, nullable=True, comment="Error message on failure")
    status = Column(String(20), nullable=False, default="running", comment="running | completed | failed | timeout")

    # Relationships
    agent = relationship("Agent", back_populates="logs")
