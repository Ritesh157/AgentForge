"""
Unit tests for the SQLAlchemy models (P9-1).

Covers all models in app/models/:
- User (roles, has_role, consent fields, relationships)
- Agent (owner relationship, domain, status, config/logs)
- AgentConfig (1:1 with Agent, JSON columns)
- AgentLog (run status lifecycle, error field)
- AuditLog (user action tracking)
- AgentTemplate (official flag, active flag, JSON config)
- BreachReport (72-hour deadline, open/closed lifecycle)

Uses a temp-file SQLite database (never :memory: — a new connection per test
would create an empty DB) via a local engine created from Base.metadata.
"""

import os
import tempfile
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import (
    Agent,
    AgentConfig,
    AgentLog,
    AgentTemplate,
    AuditLog,
    BreachReport,
    User,
)


@pytest.fixture
def db():
    """Fresh SQLite file database with all tables created."""
    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    engine = create_engine(
        f"sqlite:///{db_path}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()
        try:
            os.unlink(db_path)
        except (FileNotFoundError, PermissionError):
            pass


def _user(**overrides):
    data = dict(
        id=str(uuid.uuid4()),
        username="alice",
        email="alice@example.com",
        password_hash="hashed-pw",
        roles=["user"],
        consent=True,
        consent_given_at=datetime.now(timezone.utc),
    )
    data.update(overrides)
    return data


def _agent(owner_id, **overrides):
    data = dict(
        id=str(uuid.uuid4()),
        name="Test Agent",
        owner_id=owner_id,
        domain="finance",
    )
    data.update(overrides)
    return data


# -- User --


class TestUserModel:
    def test_create_user_defaults(self, db):
        """User defaults: is_active=True, consent=False, roles preserved."""
        user = User(**_user())
        db.add(user)
        db.commit()

        fetched = db.query(User).filter(User.username == "alice").first()
        assert fetched is not None
        assert fetched.id == user.id
        assert fetched.roles == ["user"]
        assert fetched.consent is True
        assert fetched.is_active is True
        assert fetched.created_at is not None

    def test_user_defaults_without_explicit_values(self, db):
        """Omitting optional columns applies model defaults after flush."""
        user = User(
            id=str(uuid.uuid4()),
            username="minimal",
            email="min@example.com",
            password_hash="h",
            roles=[],
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        assert user.is_active is True
        assert user.consent is False
        assert user.consent_given_at is None

    def test_duplicate_username_rejected(self, db):
        """username is unique — a duplicate raises IntegrityError."""
        db.add(User(**_user(username="dup", email="dup1@example.com")))
        db.commit()
        db.add(User(**_user(username="dup", email="dup2@example.com")))
        with pytest.raises(IntegrityError):
            db.commit()

    def test_duplicate_email_rejected(self, db):
        """email is unique — a duplicate raises IntegrityError."""
        db.add(User(**_user(username="one", email="same@example.com")))
        db.commit()
        db.add(User(**_user(username="two", email="same@example.com")))
        with pytest.raises(IntegrityError):
            db.commit()

    def test_has_role(self, db):
        """has_role() checks membership in the roles list."""
        user = User(**_user(roles=["admin", "user"]))
        assert user.has_role("admin")
        assert user.has_role("user")
        assert not user.has_role("superadmin")
        assert not user.has_role("")

    def test_user_agent_relationship_cascade(self, db):
        """Deleting a user deletes their agents (cascade delete-orphan)."""
        user = User(**_user())
        db.add(user)
        db.commit()
        agent = Agent(**_agent(owner_id=user.id))
        db.add(agent)
        db.commit()

        db.delete(user)
        db.commit()
        assert db.query(Agent).filter(Agent.id == agent.id).first() is None


# -- Agent --


class TestAgentModel:
    def test_agent_defaults_and_fields(self, db):
        """Agent defaults: status='draft', description/domain nullable."""
        user = User(**_user())
        db.add(user)
        db.commit()

        agent = Agent(**_agent(owner_id=user.id))
        db.add(agent)
        db.commit()
        db.refresh(agent)

        assert agent.status == "draft"
        assert agent.description is None
        assert agent.domain == "finance"
        assert agent.created_at is not None
        assert agent.owner.username == "alice"

    def test_agent_status_values(self, db):
        """Status column accepts draft | deployed | archived."""
        user = User(**_user())
        db.add(user)
        db.commit()
        for status in ("draft", "deployed", "archived"):
            agent = Agent(**_agent(owner_id=user.id, status=status))
            db.add(agent)
        db.commit()
        assert db.query(Agent).count() == 3

    def test_agent_owner_required(self, db):
        """owner_id is NOT NULL — a missing owner raises IntegrityError."""
        agent = Agent(id=str(uuid.uuid4()), name="Orphan")
        db.add(agent)
        with pytest.raises(IntegrityError):
            db.commit()

    def test_agent_owner_agentconfig_log_graph(self, db):
        """Agent -> config (1:1) and logs (1:N) round-trip via relationships."""
        user = User(**_user())
        agent = Agent(**_agent(owner_id=user.id))
        config = AgentConfig(
            id=str(uuid.uuid4()),
            agent_id=agent.id,
            llm_params={"temperature": 0.5},
            tools=["web_search"],
            crewai_config={"process": "sequential"},
        )
        log1 = AgentLog(id=str(uuid.uuid4()), agent_id=agent.id, status="completed")
        log2 = AgentLog(id=str(uuid.uuid4()), agent_id=agent.id, status="failed")
        db.add_all([user, agent, config, log1, log2])
        db.commit()

        assert agent.config.llm_params == {"temperature": 0.5}
        assert agent.config.tools == ["web_search"]
        assert len(agent.logs) == 2
        assert {lg.status for lg in agent.logs} == {"completed", "failed"}

    def test_deleting_agent_cascades_config_and_logs(self, db):
        """Cascade delete-orphan removes config and logs with the agent."""
        user = User(**_user())
        agent = Agent(**_agent(owner_id=user.id))
        config = AgentConfig(
            id=str(uuid.uuid4()),
            agent_id=agent.id,
            llm_params={},
            tools=[],
            crewai_config={},
        )
        log = AgentLog(id=str(uuid.uuid4()), agent_id=agent.id)
        db.add_all([user, agent, config, log])
        db.commit()

        db.delete(agent)
        db.commit()
        assert db.query(AgentConfig).count() == 0
        assert db.query(AgentLog).count() == 0


# -- AgentConfig --


class TestAgentConfigModel:
    def test_json_columns_roundtrip(self, db):
        """JSON columns store and return nested dicts/lists."""
        user = User(**_user())
        agent = Agent(**_agent(owner_id=user.id))
        config = AgentConfig(
            id=str(uuid.uuid4()),
            agent_id=agent.id,
            llm_params={"model": "gpt-4o", "temperature": 0.7, "nested": {"a": [1, 2]}},
            tools=["tool_a", "tool_b"],
            crewai_config={
                "process": "sequential",
                "roles": [{"role": "Analyst", "goal": "G"}],
            },
        )
        db.add_all([user, agent, config])
        db.commit()
        db.refresh(config)

        assert config.llm_params["nested"]["a"] == [1, 2]
        assert config.tools == ["tool_a", "tool_b"]
        assert config.crewai_config["roles"][0]["role"] == "Analyst"

    def test_agent_id_unique_one_config_per_agent(self, db):
        """agent_id is unique — a second config for the same agent fails."""
        user = User(**_user())
        agent = Agent(**_agent(owner_id=user.id))
        db.add_all([user, agent])
        db.commit()

        db.add(
            AgentConfig(
                id=str(uuid.uuid4()), agent_id=agent.id, llm_params={}, tools=[], crewai_config={}
            )
        )
        db.commit()
        db.add(
            AgentConfig(
                id=str(uuid.uuid4()), agent_id=agent.id, llm_params={}, tools=[], crewai_config={}
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()


# -- AgentLog --


class TestAgentLogModel:
    def test_log_defaults_and_lifecycle(self, db):
        """AgentLog defaults: status='running'; updates to completed/failed."""
        user = User(**_user())
        agent = Agent(**_agent(owner_id=user.id))
        log = AgentLog(id=str(uuid.uuid4()), agent_id=agent.id)
        db.add_all([user, agent, log])
        db.commit()
        db.refresh(log)

        assert log.status == "running"
        assert log.timestamp is not None
        assert log.input is None
        assert log.output is None
        assert log.error is None

        log.status = "completed"
        log.output = "result"
        db.commit()
        db.refresh(log)
        assert log.status == "completed"
        assert log.output == "result"

    def test_failed_log_keeps_error(self, db):
        """A failed run records the error message (P8-2 hardening)."""
        user = User(**_user())
        agent = Agent(**_agent(owner_id=user.id))
        log = AgentLog(
            id=str(uuid.uuid4()),
            agent_id=agent.id,
            input="some input",
            status="failed",
            error="LLM timeout",
        )
        db.add_all([user, agent, log])
        db.commit()
        db.refresh(log)

        assert log.status == "failed"
        assert log.error == "LLM timeout"
        assert log.input == "some input"
        assert log.output is None

    def test_log_timestamps_ordered(self, db):
        """Two runs get timestamps in insertion order."""
        user = User(**_user())
        agent = Agent(**_agent(owner_id=user.id))
        log1 = AgentLog(id=str(uuid.uuid4()), agent_id=agent.id)
        db.add_all([user, agent, log1])
        db.commit()
        log2 = AgentLog(id=str(uuid.uuid4()), agent_id=agent.id)
        db.add(log2)
        db.commit()

        assert log2.timestamp >= log1.timestamp


# -- AuditLog --


class TestAuditLogModel:
    def test_create_audit_log(self, db):
        """AuditLog stores user actions with action and details."""
        user = User(**_user())
        audit = AuditLog(
            id=str(uuid.uuid4()),
            user_id=user.id,
            action="agent.create",
            details="Created 'Test Agent'",
        )
        db.add_all([user, audit])
        db.commit()
        db.refresh(audit)

        assert audit.action == "agent.create"
        assert audit.details == "Created 'Test Agent'"
        assert audit.timestamp is not None
        assert audit.user.username == "alice"

    def test_audit_log_details_optional(self, db):
        """details is nullable — an audit entry without details works."""
        user = User(**_user())
        audit = AuditLog(id=str(uuid.uuid4()), user_id=user.id, action="user.login")
        db.add_all([user, audit])
        db.commit()

        assert audit.details is None

    def test_deleting_user_with_audit_logs_fails(self, db):
        """AuditLog.user has no cascade — deleting a user with audit rows
        raises IntegrityError (audit trail cannot silently disappear)."""
        user = User(**_user())
        audit = AuditLog(id=str(uuid.uuid4()), user_id=user.id, action="user.login")
        db.add_all([user, audit])
        db.commit()

        db.delete(user)
        with pytest.raises(IntegrityError):
            db.commit()


# -- AgentTemplate --


class TestAgentTemplateModel:
    def test_template_defaults(self, db):
        """Template defaults: is_official=False, is_active=True, config={server default}."""
        template = AgentTemplate(
            id=str(uuid.uuid4()),
            name="Basic Agent",
            category="general",
        )
        db.add(template)
        db.commit()
        db.refresh(template)

        assert template.is_official is False
        assert template.is_active is True
        assert template.created_at is not None

    def test_template_fields(self, db):
        """Template stores config JSON, description and category."""
        template = AgentTemplate(
            id=str(uuid.uuid4()),
            name="Finance Analyst",
            description="Analyzes portfolios",
            category="finance",
            config={
                "llm_params": {"model": "gpt-4o"},
                "tools": ["portfolio_analysis"],
                "crewai_config": {"process": "sequential"},
            },
            is_official=True,
        )
        db.add(template)
        db.commit()
        db.refresh(template)

        assert template.is_official is True
        assert template.config["tools"] == ["portfolio_analysis"]
        assert template.description == "Analyzes portfolios"

    def test_inactive_template_can_be_deactivated(self, db):
        """is_active toggles for user-deactivated templates."""
        template = AgentTemplate(id=str(uuid.uuid4()), name="Temp")
        db.add(template)
        db.commit()

        template.is_active = False
        db.commit()
        db.refresh(template)
        assert template.is_active is False


# -- BreachReport --


class TestBreachReportModel:
    def _detected(self):
        return datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)

    def test_breach_defaults(self, db):
        """BreachReport defaults: status='open', estimated_records=0."""
        detected = self._detected()
        breach = BreachReport(
            id=str(uuid.uuid4()),
            description="Export misconfigured",
            affected_data_types=["agent logs"],
            detected_at=detected,
            report_deadline=detected + timedelta(hours=72),
        )
        db.add(breach)
        db.commit()
        db.refresh(breach)

        assert breach.status == "open"
        assert breach.estimated_records == 0
        assert breach.closed_at is None
        assert breach.resolution is None

    def test_72_hour_deadline(self, db):
        """report_deadline is exactly 72 hours after detected_at."""
        detected = self._detected()
        breach = BreachReport(
            id=str(uuid.uuid4()),
            description="Leaked CSV",
            affected_data_types=["audit logs", "agent logs"],
            estimated_records=42,
            detected_at=detected,
            report_deadline=detected + timedelta(hours=72),
        )
        db.add(breach)
        db.commit()

        assert breach.report_deadline - breach.detected_at == timedelta(hours=72)
        assert breach.estimated_records == 42

    def test_close_breach(self, db):
        """Closing a breach sets status='closed' with closed_at and resolution."""
        detected = self._detected()
        closed_at = detected + timedelta(hours=10)
        breach = BreachReport(
            id=str(uuid.uuid4()),
            description="Phishing",
            affected_data_types=["agent logs"],
            detected_at=detected,
            report_deadline=detected + timedelta(hours=72),
        )
        db.add(breach)
        db.commit()

        breach.status = "closed"
        breach.closed_at = closed_at
        breach.resolution = "Credentials rotated, no data exfiltration"
        db.commit()
        db.refresh(breach)

        assert breach.status == "closed"
        # SQLite drops tzinfo on round-trip; compare as instants.
        assert breach.closed_at.replace(tzinfo=timezone.utc) == closed_at
        assert breach.resolution == "Credentials rotated, no data exfiltration"

    def test_breach_json_types_roundtrip(self, db):
        """affected_data_types JSON list round-trips exactly."""
        detected = self._detected()
        types_list = ["agent logs", "audit logs", "user profiles"]
        breach = BreachReport(
            id=str(uuid.uuid4()),
            description="DB dump exposure",
            affected_data_types=types_list,
            detected_at=detected,
            report_deadline=detected + timedelta(hours=72),
        )
        db.add(breach)
        db.commit()
        db.refresh(breach)

        assert breach.affected_data_types == types_list