"""
AgentForge — DPDP Act 2025 Compliance Service (P8-4)

Provides:
- ``breach_report_deadline`` — pure helper: deadline = detected_at + 72 hours
- ``purge_expired_data`` — deletes AgentLog rows older than the retention TTL
- ``report_breach`` — creates a BreachReport row with the 72h deadline

DPDP Act duties addressed:
- Consent management: consent flag lives on User model (set at registration,
  changeable via PUT /users/me). This service does not touch consent; the
  router handles it.
- Retention / deletion: purge_expired_data removes AgentLog rows past the TTL.
- 72-hour breach reporting: breach_report_deadline computes the deadline;
  the compliance router creates BreachReport rows with that deadline baked in.

Hard rules honoured:
- purge_expired_data and report_breach never raise on DB errors (logged).
- Never store PHI; BreachReport stores counts and data types only.
"""

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from ..models.agent_log import AgentLog
from ..models.breach_report import BreachReport

logger = logging.getLogger("agentforge.dpdp")

#: DPDP Act 2025: personal-data breaches must be reported within 72 hours.
BREACH_REPORT_HOURS = 72


def breach_report_deadline(detected_at: datetime) -> datetime:
    """Return the 72-hour reporting deadline for a breach detected at ``detected_at``.

    The result is always ``detected_at + 72 hours``, regardless of whether
    detection is now or in the past (backdated detections get a deadline
    72 hours after the original detection time, not after "now").

    Args:
        detected_at: timezone-aware UTC datetime of when the breach was found.

    Returns:
        Timezone-aware UTC datetime exactly 72 hours after ``detected_at``.
    """
    if detected_at.tzinfo is None:
        detected_at = detected_at.replace(tzinfo=timezone.utc)
    return detected_at + timedelta(hours=BREACH_REPORT_HOURS)


def purge_expired_data(db: Session, retention_days: int) -> int:
    """Delete AgentLog rows older than ``retention_days``.

    Rows with a timestamp strictly older than ``now - retention_days`` are
    deleted. A row exactly at the boundary (age == retention_days) is kept.

    Args:
        db: the request's DB session.
        retention_days: maximum age in days; 0 means purge everything.

    Returns:
        Number of rows deleted. Returns 0 on error (fail-open, logged).
    """
    if retention_days < 0:
        logger.warning("purge_expired_data called with negative retention_days=%s", retention_days)
        return 0

    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    try:
        deleted = (
            db.query(AgentLog)
            .filter(AgentLog.timestamp < cutoff)
            .delete(synchronize_session=False)
        )
        db.commit()
        logger.info(
            "Retention purge: deleted %s AgentLog rows older than %s days",
            deleted,
            retention_days,
        )
        return deleted
    except Exception:
        logger.exception("Retention purge failed (retention_days=%s)", retention_days)
        try:
            db.rollback()
        except Exception:
            pass
        return 0


def report_breach(
    db: Session,
    description: str,
    affected_data_types: list[str],
    estimated_records: int,
    detected_at: datetime | None = None,
) -> BreachReport | None:
    """Create a BreachReport row with the 72-hour deadline baked in.

    Args:
        db: the request's DB session.
        description: human-readable description of the incident (no PHI).
        affected_data_types: list of data types affected, e.g. ["agent logs"].
        estimated_records: number of records affected (count only, no identifiers).
        detected_at: when the breach was detected; defaults to now (UTC).

    Returns:
        The created ``BreachReport`` row, or ``None`` on error (logged).
    """
    if detected_at is None:
        detected_at = datetime.now(timezone.utc)
    if detected_at.tzinfo is None:
        detected_at = detected_at.replace(tzinfo=timezone.utc)

    deadline = breach_report_deadline(detected_at)
    report = BreachReport(
        id=str(uuid.uuid4()),
        description=description,
        affected_data_types=affected_data_types,
        estimated_records=estimated_records,
        status="open",
        detected_at=detected_at,
        report_deadline=deadline,
    )
    try:
        db.add(report)
        db.commit()
        db.refresh(report)
        logger.info(
            "Breach report created: id=%s deadline=%s",
            report.id,
            deadline.isoformat(),
        )
        return report
    except Exception:
        logger.exception("Failed to create breach report")
        try:
            db.rollback()
        except Exception:
            pass
        return None