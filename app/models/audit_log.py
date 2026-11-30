"""
AgentForge — AuditLog Model

Tracks user-facing actions (login, create agent, deploy, delete) separate from agent run logs.
"""

from sqlalchemy import String, Text, Column, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from datetime import datetime, timezone

from ..database import Base


class AuditLog(Base):
    """Records a user action for compliance and debugging."""

    __tablename__ = "audit_logs"

    id = Column(String, primary_key=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    timestamp = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    action = Column(String(100), nullable=False, comment="e.g. user.login, agent.create, agent.deploy")
    details = Column(Text, nullable=True)

    # Relationships
    user = relationship("User", back_populates="audit_logs")
