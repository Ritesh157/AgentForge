"""
AgentForge — User Model

Tracks registered users with role-based access control.
"""

from sqlalchemy import String, Column, Boolean, DateTime, JSON
from sqlalchemy.orm import relationship
from datetime import datetime, timezone

from ..database import Base


class User(Base):
    """Registered user with authentication and role data."""

    __tablename__ = "users"

    id = Column(String, primary_key=True)
    username = Column(String(50), unique=True, nullable=False, index=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String, nullable=False)
    roles = Column(JSON, nullable=False, default=list, comment="e.g. ['admin', 'user']")
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    # DPDP Act 2025 — consent management (P8-4)
    consent = Column(Boolean, nullable=False, default=False, comment="User consented to data processing")
    consent_given_at = Column(DateTime(timezone=True), nullable=True, comment="When consent was last granted")

    # Relationships
    agents = relationship("Agent", back_populates="owner", cascade="all, delete-orphan")
    audit_logs = relationship("AuditLog", back_populates="user")

    def has_role(self, role: str) -> bool:
        return role in self.roles
