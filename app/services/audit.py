"""
AgentForge — Audit Service (P8-1)

Records user-facing actions (agent create/update/delete/deploy/run, login)
in the ``AuditLog`` table, separate from ``AgentLog`` which records agent
runs.

Hard rules honoured here:
- ``details`` must never contain PHI or secrets. Run audit entries store
  the masked input only (masking happens in the router, before the call).
- ``record_audit`` never raises: an audit write failure is logged but
  never breaks the user's request (fail-open on purpose — the action
  itself already succeeded by the time we record it).
"""

import json
import logging
import uuid

from sqlalchemy.orm import Session

from ..models.audit_log import AuditLog

logger = logging.getLogger("agentforge.audit")


def record_audit(
    db: Session,
    user_id: str,
    action: str,
    details: dict | None = None,
) -> AuditLog | None:
    """Write one AuditLog row and commit it.

    Args:
        db: the request's DB session.
        user_id: id of the user who performed the action.
        action: dotted action name, e.g. ``"agent.create"``, ``"user.login"``.
        details: optional dict of non-sensitive details (ids, names).
            Stored as JSON text. Never pass PHI, input text or secrets.

    Returns:
        The created ``AuditLog`` row, or ``None`` if the write failed
        (the failure is logged, never raised).
    """
    entry = AuditLog(
        id=str(uuid.uuid4()),
        user_id=user_id,
        action=action,
        details=json.dumps(details) if details is not None else None,
    )
    try:
        db.add(entry)
        db.commit()
        return entry
    except Exception:
        logger.exception("Failed to write audit log for action=%s user=%s", action, user_id)
        try:
            db.rollback()
        except Exception:
            pass
        return None