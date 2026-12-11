"""
Tests for P8-2 — AgentLog hardening.

Ensures failed / timed-out runs are ALWAYS recorded with a terminal status.
Tests the _execute_agent background task function directly (not via HTTP)
so we can control executor behaviour and verify the DB state after.
"""

import pytest
import uuid
import os
import time
from unittest.mock import patch, MagicMock

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.models.agent_log import AgentLog
from app.models.agent import Agent
from app.models.agent_config import AgentConfig
from app.database import Base
from app.routers.agents import _execute_agent


# -----------------------------------------------------------------------
# Fixtures
# -----------------------------------------------------------------------


@pytest.fixture
def db_engine():
    """Create a temporary SQLite file DB with tables."""
    import tempfile
    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    db_url = f"sqlite:///{db_path}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    yield engine, db_url
    engine.dispose()
    try:
        os.unlink(db_path)
    except (FileNotFoundError, PermissionError):
        pass


@pytest.fixture
def run_context(db_engine):
    """Create agent + AgentLog row and return (agent_id, run_id, db_url)."""
    engine, db_url = db_engine
    Session = sessionmaker(bind=engine)
    session = Session()

    agent_id = str(uuid.uuid4())
    agent = Agent(
        id=agent_id,
        name="Hardening Test Agent",
        owner_id="user-123",
        domain="finance",
        status="deployed",
    )
    session.add(agent)

    config = AgentConfig(
        id=str(uuid.uuid4()),
        agent_id=agent_id,
        llm_params={"temperature": 0.5},
        tools=[],
        crewai_config={
            "process": "sequential",
            "roles": [{"role": "Analyst", "goal": "Analyze"}],
            "tasks": [{"description": "Do it"}],
        },
    )
    session.add(config)

    run_id = str(uuid.uuid4())
    log_entry = AgentLog(
        id=run_id,
        agent_id=agent_id,
        input="test input",
        status="running",
    )
    session.add(log_entry)
    session.commit()
    session.close()

    return agent_id, run_id, db_url


def _read_log(db_url, run_id):
    """Helper: read back an AgentLog row from a SQLite file."""
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Session = sessionmaker(bind=engine)
    session = Session()
    log = session.query(AgentLog).filter(AgentLog.id == run_id).first()
    session.close()
    engine.dispose()
    return log


# -----------------------------------------------------------------------
# Tests
# -----------------------------------------------------------------------


class TestFailedRunAlwaysRecorded:
    """Executor raises an exception — AgentLog must show 'failed'."""

    def test_executor_exception_marks_log_failed(self, run_context):
        agent_id, run_id, db_url = run_context

        with patch("app.services.agent_executor.AgentExecutor") as MockExec:
            mock_instance = MagicMock()
            mock_instance.load_config.return_value = {
                "llm_params": {}, "tools": [], "crewai_config": {},
            }
            mock_instance.run.side_effect = RuntimeError("LLM connection failed")
            MockExec.return_value = mock_instance

            _execute_agent(agent_id, run_id, "test input", db_url)

        log = _read_log(db_url, run_id)
        assert log is not None
        assert log.status == "failed"
        assert "LLM connection failed" in log.error


class TestTimeoutRunAlwaysRecorded:
    """Executor hangs beyond timeout — AgentLog must show 'timeout'."""

    def test_executor_timeout_marks_log_timeout(self, run_context):
        agent_id, run_id, db_url = run_context

        from app.config import settings as app_settings
        original_timeout = app_settings.RUN_TIMEOUT_SECONDS
        app_settings.RUN_TIMEOUT_SECONDS = 1  # 1 second

        try:
            with patch("app.services.agent_executor.AgentExecutor") as MockExec:
                mock_instance = MagicMock()
                mock_instance.load_config.return_value = {
                    "llm_params": {}, "tools": [], "crewai_config": {},
                }

                def slow_run(*args, **kwargs):
                    time.sleep(5)  # longer than 1s timeout
                    from app.schemas.agent_executor import AgentRunResponse
                    return AgentRunResponse(output="done", status="completed", error=None)

                mock_instance.run.side_effect = slow_run
                MockExec.return_value = mock_instance

                _execute_agent(agent_id, run_id, "test input", db_url)
        finally:
            app_settings.RUN_TIMEOUT_SECONDS = original_timeout

        log = _read_log(db_url, run_id)
        assert log is not None
        assert log.status == "timeout"
        assert "timed out" in log.error.lower()


class TestSetupFailureAlwaysRecorded:
    """Executor import or config loading fails — AgentLog must show 'failed'."""

    def test_executor_import_failure_marks_log_failed(self, run_context):
        agent_id, run_id, db_url = run_context

        with patch("app.services.agent_executor.AgentExecutor", side_effect=ImportError("No module named crewai")):
            _execute_agent(agent_id, run_id, "test input", db_url)

        log = _read_log(db_url, run_id)
        assert log is not None
        assert log.status == "failed"
        assert "Setup error" in log.error

    def test_load_config_failure_marks_log_failed(self, run_context):
        agent_id, run_id, db_url = run_context

        with patch("app.services.agent_executor.AgentExecutor") as MockExec:
            mock_instance = MagicMock()
            mock_instance.load_config.side_effect = ValueError("Invalid crewai_config")
            MockExec.return_value = mock_instance

            _execute_agent(agent_id, run_id, "test input", db_url)

        log = _read_log(db_url, run_id)
        assert log is not None
        assert log.status == "failed"
        assert "Setup error" in log.error


class TestAgentGoneMidRun:
    """Agent row missing but log row exists — log is marked 'failed'."""

    def test_agent_missing_marks_log_failed(self, run_context):
        agent_id, run_id, db_url = run_context

        # Delete the agent using raw SQL with FK enforcement disabled,
        # so the AgentLog row survives (simulates DB migration / corruption).
        engine = create_engine(db_url, connect_args={"check_same_thread": False})
        Session = sessionmaker(bind=engine)
        session = Session()
        session.execute(text("PRAGMA foreign_keys = OFF"))
        session.execute(text("DELETE FROM agents WHERE id = :aid"), {"aid": agent_id})
        session.commit()
        # Verify the log row still exists
        log_check = session.query(AgentLog).filter(AgentLog.id == run_id).first()
        assert log_check is not None, "Log row should survive after agent deletion"
        session.close()
        engine.dispose()

        # Run the background task — agent is gone but log exists
        _execute_agent(agent_id, run_id, "test input", db_url)

        log = _read_log(db_url, run_id)
        assert log is not None
        assert log.status == "failed"
        assert "no longer exists" in log.error.lower()


class TestSuccessfulRunStillWorks:
    """Happy path: executor completes normally — log shows 'completed'."""

    def test_successful_execution_marks_log_completed(self, run_context):
        agent_id, run_id, db_url = run_context

        from app.schemas.agent_executor import AgentRunResponse

        with patch("app.services.agent_executor.AgentExecutor") as MockExec:
            mock_instance = MagicMock()
            mock_instance.load_config.return_value = {
                "llm_params": {}, "tools": [], "crewai_config": {},
            }
            mock_instance.run.return_value = AgentRunResponse(
                output="Analysis complete",
                status="completed",
                error=None,
            )
            MockExec.return_value = mock_instance

            _execute_agent(agent_id, run_id, "test input", db_url)

        log = _read_log(db_url, run_id)
        assert log is not None
        assert log.status == "completed"
        assert log.output == "Analysis complete"
        assert log.error is None


class TestLogNotFoundGracefullyHandled:
    """If the AgentLog row was somehow deleted, the task exits without crash."""

    def test_missing_log_entry_no_crash(self, db_engine):
        engine, db_url = db_engine
        # Use a run_id that doesn't exist
        _execute_agent("fake-agent", "fake-run-id", "input", db_url)
        # Should not raise — just log an error and return