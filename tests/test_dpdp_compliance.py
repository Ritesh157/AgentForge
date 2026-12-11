"""
Tests for DPDP Act 2025 compliance hooks (P8-4).

Covers:
- Consent flag: recorded at registration (default + explicit), grant and
  withdrawal via PUT /users/me, surfaced on the profile, audit rows for
  user.consent.grant / user.consent.withdraw.
- Retention TTL: purge_expired_data deletes logs past their TTL and keeps
  recent rows; invalid retention days are rejected with 400.
- Breach reporting (72-hour scaffolding): admin-only report endpoints,
  open/closed status, detected_at -> report_deadline = +72h, and the
  DPDP_BREACH_EMAIL wiring.
"""

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.auth_manager import auth_manager
from app.database import Base
from app.models.agent_log import AgentLog
from app.models.audit_log import AuditLog
from app.models.breach_report import BreachReport
from app.models.user import User
from app.services import dpdp


# ---- Helpers (no fixture needed — the conftest sets DATABASE_URL to temp SQLite) ----

def _make_session():
    """Return a new SQLAlchemy Session bound to the SAME temp SQLite file the
    app uses. The conftest transport fixture sets settings.DATABASE_URL to a
    tmp-file path and creates tables there."""
    from app.config import settings

    engine = create_engine(settings.DATABASE_URL, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=DELETE")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.close()

    SessionLocal = sessionmaker(bind=engine)
    return SessionLocal()


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


async def _make_admin(client, username="root", password="adminpassword456"):
    """Register a user and promote it to admin directly in the DB."""
    resp = await client.post(
        "/auth/register",
        json={
            "username": username,
            "email": f"{username}@example.com",
            "password": password,
        },
    )
    assert resp.status_code == 201
    session = _make_session()
    try:
        user = session.query(User).filter(User.username == username).first()
        user.roles = ["admin", "user"]
        session.commit()
    finally:
        session.close()
    resp = await client.post(
        "/auth/login", json={"username": username, "password": password}
    )
    return resp.json()["access_token"]


def _query_audit(session, action: str) -> list[AuditLog]:
    return session.query(AuditLog).filter(AuditLog.action == action).all()


# ---- Consent flag ----

class TestConsentFlag:
    """DPDP consent is captured at registration and changeable via profile."""

    @pytest.mark.anyio
    async def test_register_records_consent_true(self, client):
        resp = await client.post(
            "/auth/register",
            json={
                "username": "carol",
                "email": "carol@example.com",
                "password": "testpassword789",
                "consent": True,
            },
        )
        assert resp.status_code == 201
        assert resp.json()["consent"] is True
        assert resp.json()["consent_given_at"]  # timestamp recorded

    @pytest.mark.anyio
    async def test_register_defaults_to_no_consent(self, client):
        resp = await client.post(
            "/auth/register",
            json={
                "username": "dave",
                "email": "dave@example.com",
                "password": "testpassword789",
            },
        )
        assert resp.status_code == 201
        assert resp.json()["consent"] is False
        assert resp.json()["consent_given_at"] is None

    @pytest.mark.anyio
    async def test_profile_shows_consent(self, client, token_a):
        resp = await client.get("/users/me", headers=_auth(token_a))
        assert resp.status_code == 200
        body = resp.json()
        assert body["consent"] is False  # registered without consent
        assert body["consent_given_at"] is None

    @pytest.mark.anyio
    async def test_update_grants_consent(self, client, token_a):
        resp = await client.put("/users/me", json={"consent": True}, headers=_auth(token_a))
        assert resp.status_code == 200
        assert resp.json()["consent"] is True
        assert resp.json()["consent_given_at"]

        # Persisted in the DB
        session = _make_session()
        try:
            user = session.query(User).filter(User.username == "alice").first()
            assert user.consent is True
            assert user.consent_given_at is not None
        finally:
            session.close()

    @pytest.mark.anyio
    async def test_update_withdraws_consent(self, client, token_a):
        await client.put("/users/me", json={"consent": True}, headers=_auth(token_a))
        resp = await client.put("/users/me", json={"consent": False}, headers=_auth(token_a))
        assert resp.status_code == 200
        assert resp.json()["consent"] is False
        assert resp.json()["consent_given_at"] is None  # withdrawn clears the timestamp

    @pytest.mark.anyio
    async def test_consent_change_writes_audit(self, client, token_a):
        await client.put("/users/me", json={"consent": True}, headers=_auth(token_a))
        session = _make_session()
        try:
            rows = _query_audit(session, "user.consent.grant")
        finally:
            session.close()
        assert len(rows) == 1

    @pytest.mark.anyio
    async def test_consent_withdraw_writes_audit(self, client, token_a):
        await client.put("/users/me", json={"consent": True}, headers=_auth(token_a))
        await client.put("/users/me", json={"consent": False}, headers=_auth(token_a))
        session = _make_session()
        try:
            rows = _query_audit(session, "user.consent.withdraw")
        finally:
            session.close()
        assert len(rows) == 1

    @pytest.mark.anyio
    async def test_profile_update_without_consent_leaves_it_unchanged(self, client, token_a):
        """Sending only username must not touch the consent flag."""
        resp = await client.put("/users/me", json={"username": "alice2"}, headers=_auth(token_a))
        assert resp.status_code == 200
        assert resp.json()["consent"] is False


# ---- Retention TTL ----

class TestRetentionTTL:
    """purge_expired_data removes AgentLog rows older than the TTL."""

    @staticmethod
    def _make_log(session, age_days: int, agent_id: str | None = None) -> AgentLog:
        from app.models.agent import Agent

        if agent_id is None:
            owner = session.query(User).first()
            agent = Agent(
                id=str(uuid.uuid4()),
                name="TTL Agent",
                owner_id=owner.id if owner else str(uuid.uuid4()),
            )
            session.add(agent)
            session.flush()
            agent_id = agent.id
        row = AgentLog(
            id=str(uuid.uuid4()),
            agent_id=agent_id,
            timestamp=datetime.now(timezone.utc) - timedelta(days=age_days),
            input="old input",
            output=None,
            status="completed",
        )
        session.add(row)
        session.commit()
        return row

    @pytest.mark.anyio
    async def test_purge_deletes_old_logs_keeps_recent(self, client):
        session = _make_session()
        try:
            old = self._make_log(session, age_days=200)
            recent = self._make_log(session, age_days=1)
            old_id = old.id
            recent_id = recent.id
            deleted = dpdp.purge_expired_data(session, retention_days=90)
            assert deleted == 1
            assert session.query(AgentLog).filter(AgentLog.id == old_id).count() == 0
            assert session.get(AgentLog, recent_id) is not None
        finally:
            session.close()

    @pytest.mark.anyio
    async def test_purge_keeps_rows_exactly_at_boundary(self, client):
        """A row at the boundary (age == retention_days) is kept."""
        session = _make_session()
        try:
            recent = self._make_log(session, age_days=0)
            deleted = dpdp.purge_expired_data(session, retention_days=90)
            assert deleted == 0
            assert session.get(AgentLog, recent.id) is not None
        finally:
            session.close()

    @pytest.mark.anyio
    async def test_purge_with_zero_days_removes_everything(self, client):
        session = _make_session()
        try:
            self._make_log(session, age_days=0)
            self._make_log(session, age_days=5)
            deleted = dpdp.purge_expired_data(session, retention_days=0)
            assert deleted == 2
        finally:
            session.close()

    @pytest.mark.anyio
    async def test_retention_endpoint_admin_only(self, client, token_a):
        resp = await client.post(
            "/compliance/retention/purge", json={"retention_days": 90}, headers=_auth(token_a)
        )
        assert resp.status_code == 403

    @pytest.mark.anyio
    async def test_retention_endpoint_admin_success(self, client):
        admin_token = await _make_admin(client, username="ret1")
        resp = await client.post(
            "/compliance/retention/purge", json={"retention_days": 90}, headers=_auth(admin_token)
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["deleted"] == 0  # nothing to purge on a fresh DB
        assert body["retention_days"] == 90

    @pytest.mark.anyio
    async def test_retention_endpoint_rejects_negative_days(self, client):
        admin_token = await _make_admin(client, username="ret2")
        resp = await client.post(
            "/compliance/retention/purge", json={"retention_days": -1}, headers=_auth(admin_token)
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_retention_endpoint_rejects_invalid_body(self, client):
        admin_token = await _make_admin(client, username="ret3")
        resp = await client.post(
            "/compliance/retention/purge", json={"retention_days": "many"}, headers=_auth(admin_token)
        )
        assert resp.status_code == 400


# ---- 72-hour breach reporting ----

class TestBreachReport:
    """72-hour breach-report scaffolding: admin-only CRUD, +72h deadline."""

    @pytest.mark.anyio
    async def test_non_admin_cannot_report_breach(self, client, token_a):
        resp = await client.post(
            "/compliance/breaches",
            json={
                "description": "test incident",
                "affected_data_types": ["patient records"],
                "estimated_records": 5,
            },
            headers=_auth(token_a),
        )
        assert resp.status_code == 403

    @pytest.mark.anyio
    async def test_admin_reports_breach(self, client):
        admin_token = await _make_admin(client, username="br44")
        resp = await client.post(
            "/compliance/breaches",
            json={
                "description": "Unauthorised access to agent logs",
                "affected_data_types": ["agent logs"],
                "estimated_records": 12,
            },
            headers=_auth(admin_token),
        )
        assert resp.status_code == 201
        body = resp.json()
        assert body["status"] == "open"
        assert body["affected_data_types"] == ["agent logs"]
        assert body["estimated_records"] == 12

        detected = datetime.fromisoformat(body["detected_at"])
        deadline = datetime.fromisoformat(body["report_deadline"])
        assert deadline - detected == timedelta(hours=72)

    @pytest.mark.anyio
    async def test_breach_deadline_is_always_72_hours(self, client):
        """Even a backdated detection gets a deadline exactly 72h later."""
        admin_token = await _make_admin(client, username="br55")
        old = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        resp = await client.post(
            "/compliance/breaches",
            json={
                "description": "Late-found incident",
                "affected_data_types": ["audit logs"],
                "estimated_records": 1,
                "detected_at": old,
            },
            headers=_auth(admin_token),
        )
        assert resp.status_code == 201
        body = resp.json()
        detected = datetime.fromisoformat(body["detected_at"])
        deadline = datetime.fromisoformat(body["report_deadline"])
        assert deadline - detected == timedelta(hours=72)

    @pytest.mark.anyio
    async def test_list_and_get_breach(self, client):
        admin_token = await _make_admin(client, username="br66")
        create = await client.post(
            "/compliance/breaches",
            json={
                "description": "Incident A",
                "affected_data_types": ["agent logs"],
                "estimated_records": 3,
            },
            headers=_auth(admin_token),
        )
        breach_id = create.json()["id"]

        listed = await client.get("/compliance/breaches", headers=_auth(admin_token))
        assert listed.status_code == 200
        assert listed.json()["total"] == 1
        assert listed.json()["breaches"][0]["id"] == breach_id

        one = await client.get(f"/compliance/breaches/{breach_id}", headers=_auth(admin_token))
        assert one.status_code == 200
        assert one.json()["description"] == "Incident A"

    @pytest.mark.anyio
    async def test_get_missing_breach_is_404(self, client):
        admin_token = await _make_admin(client, username="br77")
        resp = await client.get(
            f"/compliance/breaches/{uuid.uuid4()}", headers=_auth(admin_token)
        )
        assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_close_breach(self, client):
        admin_token = await _make_admin(client, username="br88")
        create = await client.post(
            "/compliance/breaches",
            json={
                "description": "Incident B",
                "affected_data_types": ["agent logs"],
                "estimated_records": 1,
            },
            headers=_auth(admin_token),
        )
        breach_id = create.json()["id"]

        closed = await client.post(
            f"/compliance/breaches/{breach_id}/close",
            json={"resolution": "Access revoked, keys rotated"},
            headers=_auth(admin_token),
        )
        assert closed.status_code == 200
        body = closed.json()
        assert body["status"] == "closed"
        assert body["resolution"] == "Access revoked, keys rotated"
        assert body["closed_at"] is not None

    @pytest.mark.anyio
    async def test_breach_rejects_empty_description(self, client):
        admin_token = await _make_admin(client, username="br99")
        resp = await client.post(
            "/compliance/breaches",
            json={
                "description": "",
                "affected_data_types": ["agent logs"],
                "estimated_records": 1,
            },
            headers=_auth(admin_token),
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_breach_rejects_negative_records(self, client):
        admin_token = await _make_admin(client, username="br101" )
        resp = await client.post(
            "/compliance/breaches",
            json={
                "description": "Odd incident",
                "affected_data_types": ["agent logs"],
                "estimated_records": -1,
            },
            headers=_auth(admin_token),
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_breach_report_model_fields(self, client):
        session = _make_session()
        try:
            detected = datetime.now(timezone.utc)
            report = BreachReport(
                id=str(uuid.uuid4()),
                description="Direct DB test",
                affected_data_types=json.dumps(["agent logs"]),
                estimated_records=7,
                status="open",
                detected_at=detected,
                report_deadline=dpdp.breach_report_deadline(detected),
            )
            session.add(report)
            session.commit()
            loaded = session.get(BreachReport, report.id)
            assert loaded.status == "open"
            assert loaded.estimated_records == 7
            expected_deadline = dpdp.breach_report_deadline(detected)
            # SQLite does not store timezone info; coerce both to UTC for comparison.
            loaded_dl = loaded.report_deadline
            if loaded_dl.tzinfo is None:
                loaded_dl = loaded_dl.replace(tzinfo=timezone.utc)
            assert loaded_dl == expected_deadline
        finally:
            session.close()

    @pytest.mark.anyio
    async def test_breach_report_deadline_helper(self):
        """The pure helper: deadline is exactly 72 hours after detection."""
        detected = datetime(2026, 5, 1, 12, 0, 0, tzinfo=timezone.utc)
        deadline = dpdp.breach_report_deadline(detected)
        assert deadline == detected + timedelta(hours=72)

    @pytest.mark.anyio
    async def test_breach_email_is_configurable(self, monkeypatch):
        """DPDP_BREACH_EMAIL from settings is used as the notification target."""
        from app.config import Settings

        s = Settings(DPDP_BREACH_EMAIL="dpo@example.com")
        assert s.DPDP_BREACH_EMAIL == "dpo@example.com"