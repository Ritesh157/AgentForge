"""
Tests for AuditLog recording (P8-1).

Covers:
- Each mutating action writes exactly one AuditLog row with the right
  action name and user id
- Audit entry exists only after the action succeeded
- agent.run audit stores the MASKED input (PHI hard rule)
- Audit failures never break the endpoint (fail-open)
"""

import json
import uuid

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models.audit_log import AuditLog


@pytest.fixture
def engine():
    """A separate engine bound to the SAME temp SQLite file as the app's
    overridden get_db, so tests can read back what the endpoints wrote."""
    from app.config import settings

    test_engine = create_engine(settings.DATABASE_URL, connect_args={"check_same_thread": False})
    # The app's SQLite file uses the default journal mode (DELETE); the
    # reader must match it or it cannot see the app's committed rows.
    @event.listens_for(test_engine, "connect")
    def _set_sqlite_pragma(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=DELETE")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.close()

    yield test_engine
    test_engine.dispose()


@pytest.fixture
def audit_rows(engine):
    """Callable that returns all AuditLog rows committed so far."""
    Session = sessionmaker(bind=engine)

    def _rows():
        session = Session()
        try:
            return session.query(AuditLog).all()
        finally:
            session.close()

    return _rows


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


class TestAuditOnAgentActions:
    """create / update / delete / deploy / run each write an audit row."""

    @pytest.mark.anyio
    async def test_create_agent_writes_audit(self, client, audit_rows, token_a):
        resp = await client.post("/api/agents/", json={"name": "Audit Me"}, headers=_auth(token_a))
        assert resp.status_code == 201
        agent_id = resp.json()["id"]

        rows = [r for r in audit_rows() if r.action == "agent.create"]
        assert len(rows) == 1
        assert rows[0].user_id
        assert json.loads(rows[0].details)["agent_id"] == agent_id

    @pytest.mark.anyio
    async def test_update_agent_writes_audit(self, client, audit_rows, token_a):
        resp = await client.post("/api/agents/", json={"name": "Old Name"}, headers=_auth(token_a))
        agent_id = resp.json()["id"]

        await client.put(
            f"/api/agents/{agent_id}/", json={"name": "New Name"}, headers=_auth(token_a)
        )

        rows = [r for r in audit_rows() if r.action == "agent.update"]
        assert len(rows) == 1
        details = json.loads(rows[0].details)
        assert details["agent_id"] == agent_id
        assert "name" in details["changed_fields"]

    @pytest.mark.anyio
    async def test_delete_agent_writes_audit(self, client, audit_rows, token_a):
        resp = await client.post("/api/agents/", json={"name": "Doomed"}, headers=_auth(token_a))
        agent_id = resp.json()["id"]

        await client.delete(f"/api/agents/{agent_id}/", headers=_auth(token_a))

        rows = [r for r in audit_rows() if r.action == "agent.delete"]
        assert len(rows) == 1
        assert json.loads(rows[0].details)["agent_id"] == agent_id

    @pytest.mark.anyio
    async def test_deploy_agent_writes_audit(self, client, audit_rows, token_a):
        resp = await client.post("/api/agents/", json={"name": "Ship It"}, headers=_auth(token_a))
        agent_id = resp.json()["id"]

        await client.post(f"/api/agents/{agent_id}/deploy", headers=_auth(token_a))

        rows = [r for r in audit_rows() if r.action == "agent.deploy"]
        assert len(rows) == 1
        assert json.loads(rows[0].details)["agent_id"] == agent_id

    @pytest.mark.anyio
    async def test_run_agent_writes_audit(self, client, audit_rows, token_a):
        resp = await client.post("/api/agents/", json={"name": "Runner"}, headers=_auth(token_a))
        agent_id = resp.json()["id"]

        run_resp = await client.post(
            f"/api/agents/{agent_id}/run",
            json={"input": "hello"},
            headers=_auth(token_a),
        )
        assert run_resp.status_code == 202
        run_id = run_resp.json()["id"]

        rows = [r for r in audit_rows() if r.action == "agent.run"]
        assert len(rows) == 1
        details = json.loads(rows[0].details)
        assert details["run_id"] == run_id
        assert details["input"] == "hello"

    @pytest.mark.anyio
    async def test_run_audit_masks_phi(self, client, audit_rows, token_a):
        """Hard rule: the audit details must contain the masked input, not raw PHI."""
        resp = await client.post("/api/agents/", json={"name": "Masker"}, headers=_auth(token_a))
        agent_id = resp.json()["id"]

        run_resp = await client.post(
            f"/api/agents/{agent_id}/run",
            json={"input": "Patient Priya Sharma, MRN 12345 has fever"},
            headers=_auth(token_a),
        )
        assert run_resp.status_code == 202

        rows = [r for r in audit_rows() if r.action == "agent.run"]
        assert len(rows) == 1
        stored_input = json.loads(rows[0].details)["input"]
        assert "Priya" not in stored_input
        assert "Sharma" not in stored_input
        assert stored_input == run_resp.json()["input"]  # same masked text as the response

    @pytest.mark.anyio
    async def test_failed_action_writes_no_audit(self, client, audit_rows, token_a):
        """403/404 actions must not create audit rows."""
        before = len(audit_rows())

        await client.post(f"/api/agents/{uuid.uuid4()}/deploy", headers=_auth(token_a))
        resp = await client.put(
            f"/api/agents/{uuid.uuid4()}/", json={"name": "ghost"}, headers=_auth(token_a)
        )
        assert resp.status_code == 404

        assert len(audit_rows()) == before


class TestAuditOnAuthActions:
    """register and login write audit rows."""

    @pytest.mark.anyio
    async def test_register_writes_audit(self, client, audit_rows, user_a):
        await client.post("/auth/register", json=user_a)

        rows = [r for r in audit_rows() if r.action == "user.register"]
        assert len(rows) == 1

    @pytest.mark.anyio
    async def test_login_writes_audit(self, client, audit_rows, user_a):
        await client.post("/auth/register", json=user_a)
        await client.post("/auth/login", json={"username": "alice", "password": "testpassword123"})

        rows = [r for r in audit_rows() if r.action == "user.login"]
        assert len(rows) == 1
        assert json.loads(rows[0].details)["username"] == "alice"

    @pytest.mark.anyio
    async def test_failed_login_writes_no_audit(self, client, audit_rows, user_a):
        await client.post("/auth/register", json=user_a)
        resp = await client.post(
            "/auth/login", json={"username": "alice", "password": "wrongpassword"}
        )
        assert resp.status_code in (400, 401)

        rows = [r for r in audit_rows() if r.action == "user.login"]
        assert len(rows) == 0


class TestAuditServiceFailureIsFailOpen:
    """record_audit never breaks the request."""

    def test_record_audit_returns_none_on_commit_error(self):
        from app.services.audit import record_audit

        class BrokenSession:
            def add(self, obj):
                pass

            def commit(self):
                raise RuntimeError("db down")

            def rollback(self):
                pass

        result = record_audit(BrokenSession(), user_id="u1", action="test.action")
        assert result is None

    @pytest.mark.anyio
    async def test_agent_create_still_succeeds_when_audit_fails(self, client, token_a, monkeypatch):
        import app.routers.agents as agents_router

        monkeypatch.setattr(
            agents_router, "record_audit", lambda *a, **kw: None
        )
        resp = await client.post("/api/agents/", json={"name": "No Audit"}, headers=_auth(token_a))
        assert resp.status_code == 201