"""
Tests for GET /api/agents/{id}/runs/ and GET /api/agents/{id}/runs/{run_id}/ (P4-4).

Covers:
- GET /api/agents/{id}/runs/  — list runs (empty, populated, ownership)
- GET /api/agents/{id}/runs/{run_id}/ — single run status & details
- 404 for unknown agent / run, 403 for wrong owner, 401 for no token
"""

import pytest
import uuid

# -----------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------


async def _create_agent(client, token, *, name="Test Agent", config=None):
    """Create an agent and return its id."""
    payload = {"name": name}
    if config:
        payload["config"] = config
    resp = await client.post(
        "/api/agents/",
        json=payload,
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201, f"create agent failed: {resp.text}"
    return resp.json()["id"]


async def _run_agent(client, token, agent_id, input_text):
    """Run an agent and return the run_id."""
    resp = await client.post(
        f"/api/agents/{agent_id}/run",
        json={"input": input_text},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 202, f"run agent failed: {resp.text}"
    return resp.json()["id"]


_DEFAULT_CONFIG = {
    "llm_params": {"temperature": 0.3},
    "tools": [],
    "crewai_config": {
        "roles": [{"name": "General Agent", "goal": "Answer questions"}],
        "tasks": [{"description": "Process the input", "expected_output": "An answer"}],
        "process": "sequential",
    },
}


# -----------------------------------------------------------------------
# GET /api/agents/{id}/runs/ — empty list
# -----------------------------------------------------------------------


class TestListRunsEmpty:
    @pytest.mark.anyio
    async def test_list_runs_empty(self, client, token_a):
        agent_id = await _create_agent(client, token_a)
        resp = await client.get(
            f"/api/agents/{agent_id}/runs/",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["runs"] == []
        assert data["total"] == 0


# -----------------------------------------------------------------------
# GET /api/agents/{id}/runs/ — with runs
# -----------------------------------------------------------------------


class TestListRunsWithData:
    @pytest.mark.anyio
    async def test_list_runs_returns_runs(self, client, token_a):
        agent_id = await _create_agent(client, token_a)
        run1_id = await _run_agent(client, token_a, agent_id, "Question one")
        run2_id = await _run_agent(client, token_a, agent_id, "Question two")

        resp = await client.get(
            f"/api/agents/{agent_id}/runs/",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 2
        assert len(data["runs"]) == 2
        # Newest first: run2_id should be first
        assert data["runs"][0]["id"] == run2_id
        assert data["runs"][1]["id"] == run1_id

    @pytest.mark.anyio
    async def test_list_runs_contains_expected_fields(self, client, token_a):
        agent_id = await _create_agent(client, token_a, config=_DEFAULT_CONFIG)
        run_id = await _run_agent(client, token_a, agent_id, "What is 2+2?")

        resp = await client.get(
            f"/api/agents/{agent_id}/runs/",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        run = data["runs"][0]
        assert run["id"] == run_id
        assert run["agent_id"] == agent_id
        assert run["status"] in ("running", "completed", "failed")
        assert run["input"] == "What is 2+2?"
        assert "created_at" in run


# -----------------------------------------------------------------------
# GET /api/agents/{id}/runs/ — ownership
# -----------------------------------------------------------------------


class TestListRunsOwnership:
    @pytest.mark.anyio
    async def test_list_runs_wrong_owner(self, client, token_a, token_b):
        agent_id = await _create_agent(client, token_a)
        resp = await client.get(
            f"/api/agents/{agent_id}/runs/",
            headers={"Authorization": f"Bearer {token_b}"},
        )
        assert resp.status_code == 403

    @pytest.mark.anyio
    async def test_list_runs_unauthenticated(self, client, token_a):
        agent_id = await _create_agent(client, token_a)
        resp = await client.get(f"/api/agents/{agent_id}/runs/")
        assert resp.status_code == 401


# -----------------------------------------------------------------------
# GET /api/agents/{id}/runs/ — agent not found
# -----------------------------------------------------------------------


class TestListRunsNotFound:
    @pytest.mark.anyio
    async def test_list_runs_agent_not_found(self, client, token_a):
        fake_id = str(uuid.uuid4())
        resp = await client.get(
            f"/api/agents/{fake_id}/runs/",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"].lower()


# -----------------------------------------------------------------------
# GET /api/agents/{id}/runs/{run_id}/ — happy path
# -----------------------------------------------------------------------


class TestGetRunHappyPath:
    @pytest.mark.anyio
    async def test_get_run_returns_status(self, client, token_a):
        agent_id = await _create_agent(client, token_a, config=_DEFAULT_CONFIG)
        run_id = await _run_agent(client, token_a, agent_id, "Hello world")

        resp = await client.get(
            f"/api/agents/{agent_id}/runs/{run_id}/",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["id"] == run_id
        assert data["agent_id"] == agent_id
        assert data["status"] in ("running", "completed", "failed")
        assert data["input"] == "Hello world"
        assert "created_at" in data

    @pytest.mark.anyio
    async def test_get_run_valid_uuid(self, client, token_a):
        agent_id = await _create_agent(client, token_a)
        run_id = await _run_agent(client, token_a, agent_id, "test")

        resp = await client.get(
            f"/api/agents/{agent_id}/runs/{run_id}/",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        uuid.UUID(data["id"])  # should not raise


# -----------------------------------------------------------------------
# GET /api/agents/{id}/runs/{run_id}/ — run not found
# -----------------------------------------------------------------------


class TestGetRunNotFound:
    @pytest.mark.anyio
    async def test_get_run_run_not_found(self, client, token_a):
        agent_id = await _create_agent(client, token_a)
        fake_run_id = str(uuid.uuid4())
        resp = await client.get(
            f"/api/agents/{agent_id}/runs/{fake_run_id}/",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 404
        assert "run not found" in resp.json()["detail"].lower()

    @pytest.mark.anyio
    async def test_get_run_agent_not_found(self, client, token_a):
        fake_agent_id = str(uuid.uuid4())
        fake_run_id = str(uuid.uuid4())
        resp = await client.get(
            f"/api/agents/{fake_agent_id}/runs/{fake_run_id}/",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"].lower()


# -----------------------------------------------------------------------
# GET /api/agents/{id}/runs/{run_id}/ — ownership
# -----------------------------------------------------------------------


class TestGetRunOwnership:
    @pytest.mark.anyio
    async def test_get_run_wrong_owner(self, client, token_a, token_b):
        agent_id = await _create_agent(client, token_a)
        run_id = await _run_agent(client, token_a, agent_id, "secret data")

        resp = await client.get(
            f"/api/agents/{agent_id}/runs/{run_id}/",
            headers={"Authorization": f"Bearer {token_b}"},
        )
        assert resp.status_code == 403

    @pytest.mark.anyio
    async def test_get_run_unauthenticated(self, client, token_a):
        agent_id = await _create_agent(client, token_a)
        run_id = await _run_agent(client, token_a, agent_id, "test")

        resp = await client.get(
            f"/api/agents/{agent_id}/runs/{run_id}/",
        )
        assert resp.status_code == 401

    @pytest.mark.anyio
    async def test_get_run_wrong_agent_for_run_id(self, client, token_a, token_b):
        """User A creates a run on agent A, then tries to get that run_id under agent B."""
        agent_a = await _create_agent(client, token_a, name="Agent A")
        agent_b = await _create_agent(client, token_a, name="Agent B")
        run_id = await _run_agent(client, token_a, agent_a, "on agent a")

        # Agent B exists and is owned by same user, but run does not belong to it
        resp = await client.get(
            f"/api/agents/{agent_b}/runs/{run_id}/",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 404


# -----------------------------------------------------------------------
# Cross-agent separation
# -----------------------------------------------------------------------


class TestCrossAgentSeparation:
    @pytest.mark.anyio
    async def test_list_runs_separate_agents(self, client, token_a):
        agent_a = await _create_agent(client, token_a, name="Agent A")
        agent_b = await _create_agent(client, token_a, name="Agent B")
        await _run_agent(client, token_a, agent_a, "run on A")
        await _run_agent(client, token_a, agent_b, "run on B")

        resp_a = await client.get(
            f"/api/agents/{agent_a}/runs/",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        resp_b = await client.get(
            f"/api/agents/{agent_b}/runs/",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp_a.json()["total"] == 1
        assert resp_b.json()["total"] == 1
        assert resp_a.json()["runs"][0]["input"] == "run on A"
        assert resp_b.json()["runs"][0]["input"] == "run on B"
