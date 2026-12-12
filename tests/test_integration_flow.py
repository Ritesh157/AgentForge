"""
Tests for P9-2 — Integration tests against a REAL PostgreSQL database.

Covers the full create → deploy → run → log flow end-to-end:
- Register + login over HTTP
- Create an agent with a real crewai_config
- Deploy it
- Run it (async background task) with a FAKE LLM (crewai + ChatOpenAI
  patched, no network)
- Poll the run-status endpoint until it reaches a terminal state
- Verify the AgentLog, AuditLog and User rows as they landed in
  PostgreSQL (JSON columns, timestamps, masked input, statuses)

The database is a real PostgreSQL server started by the pytest-postgresql
plugin (initdb into a temp dir). If no PostgreSQL binaries are available
on the machine the whole module is skipped — the rest of the suite still
runs on SQLite.
"""

import asyncio
import os
import uuid
from unittest.mock import MagicMock, patch

import pytest

pytest.importorskip(
    "pytest_postgresql",
    reason="pytest-postgresql not installed (pip install -r requirements.txt)",
)

# If the environment variable TEST_POSTGRES_URL is set, use that directly
# (e.g. the user started the docker-compose postgres service).
# Otherwise try to start a private PostgreSQL server (requires PostgreSQL
# binaries on the machine, which is uncommon on Windows).

_CI_POSTGRES = os.environ.get("TEST_POSTGRES_URL")
if _CI_POSTGRES:
    _PG_URL = _CI_POSTGRES
else:
    # No env var and no easy way to spin up PostgreSQL on plain Windows
    # without binaries — skip the whole module.
    pytest.skip(
        "Integration tests require a running PostgreSQL server. "
        "Set TEST_POSTGRES_URL env var, e.g.:\n"
        "  $env:TEST_POSTGRES_URL = 'postgresql+psycopg2://postgres:password@localhost:5432/postgres'\n"
        "or run docker-compose up -d postgres first.",
        allow_module_level=True,
    )


# ---------------------------------------------------------------------------
# Module-scoped real PostgreSQL database management
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def postgres_db():
    """Create/drop a dedicated database for this module on the real server.

    Uses the PostgreSQL at TEST_POSTGRES_URL (env var). The database is
    named 'agentforge_integration' and is created before the module runs
    and dropped afterwards.
    """
    from sqlalchemy import create_engine, text

    admin_url = _PG_URL
    admin_engine = create_engine(admin_url)
    conn = admin_engine.connect()
    conn.execute(text("COMMIT"))  # leave the auto-begin so CREATE DATABASE works
    conn.execute(text('DROP DATABASE IF EXISTS "agentforge_integration" WITH (FORCE)'))
    conn.execute(text('CREATE DATABASE "agentforge_integration"'))
    conn.close()
    admin_engine.dispose()

    db_url = _PG_URL.rsplit("/", 1)[0] + "/" + "agentforge_integration"
    yield db_url

    admin_engine = create_engine(admin_url)
    conn = admin_engine.connect()
    conn.execute(text("COMMIT"))
    conn.execute(text('DROP DATABASE IF EXISTS "agentforge_integration" WITH (FORCE)'))
    conn.close()
    admin_engine.dispose()


# ---------------------------------------------------------------------------
# App fixture bound to the real PostgreSQL
# ---------------------------------------------------------------------------


@pytest.fixture
def pg_transport(postgres_db):
    """The FastAPI app with get_db pointed at the real PostgreSQL database."""
    from app.main import app
    from app.database import Base, get_db
    from app.config import settings

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(postgres_db)
    Base.metadata.create_all(bind=engine)

    original_url = settings.DATABASE_URL
    settings.DATABASE_URL = postgres_db

    def override_get_db():
        SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        from httpx import ASGITransport

        yield ASGITransport(app=app)
    finally:
        settings.DATABASE_URL = original_url
        app.dependency_overrides.clear()
        engine.dispose()


@pytest.fixture
async def pg_client(pg_transport):
    from httpx import AsyncClient

    async with AsyncClient(transport=pg_transport, base_url="http://test") as ac:
        yield ac


@pytest.fixture
async def pg_token(pg_client):
    """Register + login a fresh user per test; returns (token, headers)."""
    import uuid

    username = f"integra_{uuid.uuid4().hex[:8]}"
    user = {
        "username": username,
        "email": f"{username}@example.com",
        "password": "integrationpassword1",
    }
    reg = await pg_client.post("/auth/register", json=user)
    assert reg.status_code in (200, 201)
    login = await pg_client.post(
        "/auth/login", json={"username": username, "password": "integrationpassword1"}
    )
    token = login.json()["access_token"]
    return token, {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

FAKE_OUTPUT = "FAKE ANALYSIS RESULT: quarterly revenue is trending upward."
# PHI that must never be stored raw (P9-4 hard rule)
PHI_INPUT = "Summarise patient MRN 12345 for priya sharma, email priya@example.com"


@pytest.fixture(autouse=True)
def fake_llm():
    """Patch crewai and ChatOpenAI so no network or real LLM is touched."""
    mock_result = MagicMock()
    mock_result.raw = FAKE_OUTPUT

    mock_crew_instance = MagicMock()
    mock_crew_instance.kickoff.return_value = mock_result

    with patch(
        "app.services.agent_executor._import_crewai_components"
    ) as MockCrewAI, patch(
        "app.services.openai_client.OpenAIClient.get_llm"
    ) as MockGetLLM:
        MockCrewAI.return_value = (MagicMock(return_value=mock_crew_instance), MagicMock(), MagicMock())
        MockGetLLM.return_value = MagicMock()
        # A fake key so OpenAIClient never raises; the LLM itself is mocked.
        with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-fake-key-for-integration-tests"}):
            from app.config import settings

            original = settings.OPENAI_API_KEY
            settings.OPENAI_API_KEY = "sk-fake-key-for-integration-tests"
            try:
                yield
            finally:
                settings.OPENAI_API_KEY = original


def _create_agent_payload():
    return {
        "name": "Integration Test Agent",
        "description": "Created by the P9-2 integration test",
        "domain": "finance",
        "config": {
            "llm_params": {"model": "gpt-4o", "temperature": 0.2},
            "tools": [],
            "crewai_config": {
                "process": "sequential",
                "roles": [{"role": "Analyst", "goal": "Analyse the input"}],
                "tasks": [{"description": "Summarise {input}", "expected_output": "A summary."}],
            },
        },
    }


async def _wait_for_terminal(client, headers, agent_id, run_id, timeout_s=10.0):
    """Poll GET /runs/{run_id} until status is not 'running'."""
    loop = asyncio.get_event_loop()
    deadline = loop.time() + timeout_s
    while loop.time() < deadline:
        resp = await client.get(f"/api/agents/{agent_id}/runs/{run_id}/", headers=headers)
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] != "running":
            return body
        await asyncio.sleep(0.05)
    raise AssertionError(f"Run {run_id} still 'running' after {timeout_s}s")


# ---------------------------------------------------------------------------
# Integration tests
# ---------------------------------------------------------------------------


class TestFullCreateRunLogFlow:
    """create → deploy → run → log against real PostgreSQL."""

    @pytest.mark.anyio
    async def test_full_flow_records_agent_config_and_log(self, pg_client, pg_token, postgres_db):
        token, headers = pg_token

        # --- create (201) ---
        resp = await pg_client.post("/api/agents/", json=_create_agent_payload(), headers=headers)
        assert resp.status_code == 201, resp.text
        agent = resp.json()
        agent_id = agent["id"]
        assert agent["status"] == "draft"
        assert agent["domain"] == "finance"
        # JSON config survived the PostgreSQL round-trip
        assert agent["config"]["llm_params"]["temperature"] == 0.2
        assert agent["config"]["crewai_config"]["process"] == "sequential"

        # --- deploy (200) ---
        resp = await pg_client.post(f"/api/agents/{agent_id}/deploy", headers=headers)
        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == "deployed"

        # --- run (202, status 'running', masked input) ---
        resp = await pg_client.post(
            f"/api/agents/{agent_id}/run", json={"input": PHI_INPUT}, headers=headers
        )
        assert resp.status_code == 202, resp.text
        run = resp.json()
        run_id = run["id"]
        assert run["status"] == "running"
        # PHI hard rule: raw identifiers never stored or echoed
        assert "priya@example.com" not in run["input"]
        assert "MRN 12345" not in run["input"]

        # --- poll until terminal; fake LLM says completed ---
        final = await _wait_for_terminal(pg_client, headers, agent_id, run_id)
        assert final["status"] == "completed"
        assert final["output"] == FAKE_OUTPUT

        # --- runs list shows the completed run ---
        resp = await pg_client.get(f"/api/agents/{agent_id}/runs/", headers=headers)
        assert resp.status_code == 200
        runs_body = resp.json()
        assert runs_body["total"] == 1
        assert runs_body["runs"][0]["status"] == "completed"

        # --- verify what landed in PostgreSQL ---
        from sqlalchemy import create_engine, text

        engine = create_engine(postgres_db)
        conn = engine.connect()
        agent_row = conn.execute(
            text("SELECT status, domain FROM agents WHERE id = :id"), {"id": agent_id}
        ).fetchone()
        assert agent_row is not None
        assert agent_row[0] == "deployed"
        assert agent_row[1] == "finance"

        cfg_row = conn.execute(
            text("SELECT llm_params, tools, crewai_config FROM agent_configs WHERE agent_id = :id"),
            {"id": agent_id},
        ).fetchone()
        assert cfg_row is not None
        # JSON columns round-tripped through PostgreSQL
        assert cfg_row[0]["temperature"] == 0.2
        assert cfg_row[0]["model"] == "gpt-4o"
        assert cfg_row[1] == []
        assert cfg_row[2]["roles"][0]["role"] == "Analyst"

        log_row = conn.execute(
            text("SELECT status, input, output, error, timestamp FROM agent_logs WHERE id = :id"),
            {"id": run_id},
        ).fetchone()
        assert log_row is not None
        assert log_row[0] == "completed"
        assert log_row[1] is not None
        assert "priya@example.com" not in log_row[1]
        assert log_row[2] == FAKE_OUTPUT
        assert log_row[3] is None
        assert log_row[4] is not None  # timestamp written before execution

        audit_rows = conn.execute(
            text("SELECT action FROM audit_logs ORDER BY timestamp"),
        ).fetchall()
        actions = [r[0] for r in audit_rows]
        assert "agent.create" in actions
        assert "agent.deploy" in actions
        assert "agent.run" in actions

        conn.close()
        engine.dispose()

    @pytest.mark.anyio
    async def test_failed_run_recorded_in_postgres(self, pg_client, pg_token, postgres_db):
        """Executor failure is still recorded: status 'failed', never 'running'."""
        token, headers = pg_token

        resp = await pg_client.post("/api/agents/", json=_create_agent_payload(), headers=headers)
        agent_id = resp.json()["id"]
        await pg_client.post(f"/api/agents/{agent_id}/deploy", headers=headers)

        # Break the fake crew so kickoff raises inside the executor.
        # With the ASGI transport, the run's background task executes while
        # the POST request itself is being served, so the patch must already
        # be in place BEFORE the run request is sent.
        exploding_crew = MagicMock()
        exploding_crew.return_value.kickoff.side_effect = RuntimeError("fake LLM outage")
        with patch(
            "app.services.agent_executor._import_crewai_components"
        ) as MockCrewAI:
            MockCrewAI.return_value = (exploding_crew, MagicMock(), MagicMock())
            resp = await pg_client.post(
                f"/api/agents/{agent_id}/run", json={"input": "Analyse quarterly revenue"}, headers=headers
            )
            run_id = resp.json()["id"]
            final = await _wait_for_terminal(pg_client, headers, agent_id, run_id)

        assert final["status"] == "failed", f"expected 'failed' but got '{final['status']}'"
        assert final["error"]

        from sqlalchemy import create_engine, text

        engine = create_engine(postgres_db)
        conn = engine.connect()
        log_row = conn.execute(
            text("SELECT status, error FROM agent_logs WHERE id = :id"), {"id": run_id}
        ).fetchone()
        conn.close()
        engine.dispose()
        assert log_row[0] == "failed"
        assert log_row[1]

    @pytest.mark.anyio
    async def test_run_status_endpoint_404_and_ownership(self, pg_client, pg_token):
        """Missing run and missing agent return 404; foreign agent returns 403."""
        token, headers = pg_token

        resp = await pg_client.get(
            f"/api/agents/{uuid.uuid4()}/runs/{uuid.uuid4()}/", headers=headers
        )
        assert resp.status_code == 404

        # Second user cannot see or run the first user's agent
        resp = await pg_client.post(
            "/auth/register",
            json={
                "username": "other_user",
                "email": "other@example.com",
                "password": "integrationpassword2",
            },
        )
        assert resp.status_code in (200, 201)
        login = await pg_client.post(
            "/auth/login", json={"username": "other_user", "password": "integrationpassword2"}
        )
        other_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        resp = await pg_client.post("/api/agents/", json=_create_agent_payload(), headers=headers)
        agent_id = resp.json()["id"]

        resp = await pg_client.get(f"/api/agents/{agent_id}/", headers=other_headers)
        assert resp.status_code == 403
        resp = await pg_client.post(
            f"/api/agents/{agent_id}/run", json={"input": "test"}, headers=other_headers
        )
        assert resp.status_code == 403