"""
AgentForge — Compliance Router (P8-4, DPDP Act 2025)

Endpoints (all admin-only except consent management on /users/me):
- POST /compliance/retention/purge  — delete AgentLog rows past the TTL
- POST /compliance/breaches         — report a personal-data breach (72h clock starts)
- GET  /compliance/breaches         — list breach reports
- GET  /compliance/breaches/{id}    — fetch one breach report
- POST /compliance/breaches/{id}/close — close a breach with a resolution

Consent is managed on the profile (PUT /users/me with {"consent": true|false}).

Hard rules honoured:
- No PHI in request bodies or responses — counts and data types only.
- All breach mutations are admin-only (RBAC).
"""

import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..auth_manager import auth_manager, oauth2_scheme
from ..config import settings
from ..database import get_db
from ..models.breach_report import BreachReport
from ..schemas.compliance import (
    BreachCloseRequest,
    BreachReportCreate,
    BreachReportListResponse,
    BreachReportResponse,
    RetentionPurgeRequest,
    RetentionPurgeResponse,
)
from ..services.dpdp import purge_expired_data, report_breach, breach_report_deadline
from ..services.audit import record_audit

logger = logging.getLogger("agentforge.compliance")

router = APIRouter(prefix="/compliance", tags=["compliance"])


def _breach_to_response(row: BreachReport) -> BreachReportResponse:
    """Convert a BreachReport ORM row to its response schema."""
    return BreachReportResponse(
        id=row.id,
        description=row.description,
        affected_data_types=(
            list(row.affected_data_types)
            if hasattr(row.affected_data_types, "__iter__")
            else row.affected_data_types
        ),
        estimated_records=row.estimated_records,
        status=row.status,
        detected_at=row.detected_at.isoformat() if row.detected_at else "",
        report_deadline=row.report_deadline.isoformat() if row.report_deadline else "",
        closed_at=row.closed_at.isoformat() if row.closed_at else None,
        resolution=row.resolution,
    )


# ------------------------------------------------------------------
# Retention TTL
# ------------------------------------------------------------------


@router.post(
    "/retention/purge",
    response_model=RetentionPurgeResponse,
    summary="Purge AgentLog rows past the retention TTL",
)
def retention_purge(
    request: RetentionPurgeRequest,
    db: Session = Depends(get_db),
    token: str = Depends(oauth2_scheme),
) -> RetentionPurgeResponse:
    """Delete AgentLog rows older than ``retention_days``. Admin only.

    ``retention_days = 0`` purges every row. The default TTL comes from
    ``settings.DATA_RETENTION_DAYS``; callers may pass a shorter value.
    """
    admin = auth_manager.require_admin(db, token)
    deleted = purge_expired_data(db, retention_days=request.retention_days)
    record_audit(
        db,
        user_id=str(admin.id),
        action="compliance.retention.purge",
        details={"deleted": deleted, "retention_days": request.retention_days},
    )
    return RetentionPurgeResponse(deleted=deleted, retention_days=request.retention_days)


# ------------------------------------------------------------------
# 72-hour breach reporting (scaffolding)
# ------------------------------------------------------------------


@router.post(
    "/breaches",
    response_model=BreachReportResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Report a personal-data breach (starts the 72-hour clock)",
)
def create_breach(
    request: BreachReportCreate,
    db: Session = Depends(get_db),
    token: str = Depends(oauth2_scheme),
) -> BreachReportResponse:
    """Record a personal-data breach incident. Admin only.

    The response carries ``report_deadline`` = ``detected_at + 72 hours``
    (DPDP Act 2025 breach-reporting duty). When ``settings.DPDP_BREACH_EMAIL``
    is set, the notification target for the data-protection officer.
    """
    admin = auth_manager.require_admin(db, token)
    detected_at = request.detected_at or datetime.now(timezone.utc)
    report = report_breach(
        db,
        description=request.description.strip(),
        affected_data_types=request.affected_data_types,
        estimated_records=request.estimated_records,
        detected_at=detected_at,
    )
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not record the breach report",
        )
    record_audit(
        db,
        user_id=str(admin.id),
        action="compliance.breach.report",
        details={"breach_id": report.id, "estimated_records": report.estimated_records},
    )
    if settings.DPDP_BREACH_EMAIL:
        logger.info(
            "Breach %s recorded; notify data-protection officer at %s",
            report.id,
            settings.DPDP_BREACH_EMAIL,
        )
    else:
        logger.warning(
            "Breach %s recorded but DPDP_BREACH_EMAIL is not set — "
            "no notification target configured",
            report.id,
        )
    return _breach_to_response(report)


@router.get(
    "/breaches",
    response_model=BreachReportListResponse,
    summary="List breach reports",
)
def list_breaches(
    db: Session = Depends(get_db),
    token: str = Depends(oauth2_scheme),
) -> BreachReportListResponse:
    """Return all breach reports, newest first. Admin only."""
    admin = auth_manager.require_admin(db, token)
    rows = (
        db.query(BreachReport)
        .order_by(BreachReport.detected_at.desc())
        .all()
    )
    return BreachReportListResponse(
        breaches=[_breach_to_response(r) for r in rows],
        total=len(rows),
    )


@router.get(
    "/breaches/{breach_id}",
    response_model=BreachReportResponse,
    summary="Fetch one breach report",
)
def get_breach(
    breach_id: str,
    db: Session = Depends(get_db),
    token: str = Depends(oauth2_scheme),
) -> BreachReportResponse:
    """Return one breach report by id. Admin only. 404 if missing."""
    admin = auth_manager.require_admin(db, token)
    row = db.query(BreachReport).filter(BreachReport.id == breach_id).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Breach report not found",
        )
    return _breach_to_response(row)


@router.post(
    "/breaches/{breach_id}/close",
    response_model=BreachReportResponse,
    summary="Close a breach report with a resolution",
)
def close_breach(
    breach_id: str,
    request: BreachCloseRequest,
    db: Session = Depends(get_db),
    token: str = Depends(oauth2_scheme),
) -> BreachReportResponse:
    """Mark a breach report as closed and record the resolution. Admin only.

    The row is never deleted — it is the compliance record of the incident.
    """
    admin = auth_manager.require_admin(db, token)
    row = db.query(BreachReport).filter(BreachReport.id == breach_id).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Breach report not found",
        )
    if row.status == "closed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Breach report is already closed",
        )
    row.status = "closed"
    row.closed_at = datetime.now(timezone.utc)
    row.resolution = request.resolution.strip()
    db.commit()
    db.refresh(row)
    record_audit(
        db,
        user_id=str(admin.id),
        action="compliance.breach.close",
        details={"breach_id": row.id},
    )
    return _breach_to_response(row)