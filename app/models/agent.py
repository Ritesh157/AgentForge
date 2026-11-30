"""
AgentForge — Agent Model

Core entity representing a configured AI agent owned by a user.
"""

from sqlalchemy import String, Text, Column, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from datetime import datetime, timezone

from ..database import Base


class Agent(Base):
    """An AI agent owned by a user, with configuration and run logs."""

    __tablename__ = "agents"

    id = Column(String, primary_key=True)
    name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    owner_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    domain = Column(String(50), nullable=True, comment="e.g. healthcare, finance")
    status = Column(String(20), nullable=False, default="draft", comment="draft | deployed | archived")
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    # Relationships
    owner = relationship("User", back_populates="agents")
    config = relationship("AgentConfig", back_populates="agent", uselist=False, cascade="all, delete-orphan")
    logs = relationship("AgentLog", back_populates="agent", cascade="all, delete-orphan")
