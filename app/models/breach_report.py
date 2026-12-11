"""
AgentForge — BreachReport Model (P8-4, DPDP Act 2025)

Records personal-data breach incidents so the platform can meet the
72-hour breach-reporting duty: every report carries a ``report_deadline``
exactly 72 hours after ``detected_at``.

Scaffolding only: the row is created when an incident is detected; closing
it (``status = 'closed'`` with a ``resolution``) records the outcome.
Actual notification to the data-protection authority is wired later via
``settings.DPDP_BREACH_EMAIL``.

Hard rule: never store patient identifiers here — only counts and types.
"""

from sqlalchemy import String, Text, Integer, Column, DateTime, JSON
from datetime import datetime, timezone

from ..database import Base


class BreachReport(Base):
    """One personal-data breach incident."""

    __tablename__ = "breach_reports"

    id = Column(String, primary_key=True)
    description = Column(Text, nullable=False, comment="What happened (no PHI)")
    affected_data_types = Column(JSON, nullable=False, comment="e.g. ['agent logs', 'audit logs']")
    estimated_records = Column(Integer, nullable=False, default=0)
    status = Column(String(20), nullable=False, default="open", comment="open | closed")
    detected_at = Column(DateTime(timezone=True), nullable=False)
    report_deadline = Column(
        DateTime(timezone=True), nullable=False, comment="detected_at + 72 hours"
    )
    closed_at = Column(DateTime(timezone=True), nullable=True)
    resolution = Column(Text, nullable=True, comment="How the incident was resolved")
    created_at = Column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )