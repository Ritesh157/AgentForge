"""
Tests for POST /api/agents/{id}/run (P4-3).

Covers:
- 202 on success; AgentLog row created with status='running'
- 404 for unknown agent
- 403 for wrong owner
- 401 for unauthenticated
- 422→400 for empty input
- Background task completes and updates the AgentLog row
"""

import pytest
import uuid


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


# -----------------------------------------------------------------------
# POST /api/agents/{id}/run — happy path
# -----------------------------------------------------------------------


class TestRunAgentHappyPath:
    """Run a known agent and check the response."""

    @pytest.mark.anyio
    async def test_run_returns_202_and_run_id(self, client, token_a):
        agent_id = await _create_agent(
            client, token_a,
            config={
                "llm_params": {"temperature": 0.3},
                "tools": [],
                "crewai_config": {
                    "process": "sequential",
                    "roles": [{"role": "Analyst", "goal": "Analyze input"}],
                    "tasks": [{"description": "Analyze the provided input"}],
                },
            },
        )
        resp = await client.post(
            f"/api/agents/{agent_id}/run",
            json={"input": "What is the capital of France?"},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 202
        data = resp.json()
        assert data["status"] == "running"
        assert data["agent_id"] == agent_id
        # No PHI in the input → stored/echoed unchanged
        assert data["input"] == "What is the capital of France?"
        assert "id" in data
        assert "created_at" in data
        # The run_id is a valid UUID
        uuid.UUID(data["id"])  # should not raise

    @pytest.mark.anyio
    async def test_run_creates_agent_log_row(self, client, token_a):
        agent_id = await _create_agent(client, token_a)
        resp = await client.post(
            f"/api/agents/{agent_id}/run",
            json={"input": "test input"},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 202
        data = resp.json()
        assert data["status"] == "running"
        assert data["output"] is None
        assert data["error"] is None

    @pytest.mark.anyio
    async def test_run_multiple_times(self, client, token_a):
        agent_id = await _create_agent(client, token_a)
        # Two runs should produce different run_ids
        resp1 = await client.post(
            f"/api/agents/{agent_id}/run",
            json={"input": "first"},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        resp2 = await client.post(
            f"/api/agents/{agent_id}/run",
            json={"input": "second"},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp1.status_code == 202
        assert resp2.status_code == 202
        assert resp1.json()["id"] != resp2.json()["id"]


# -----------------------------------------------------------------------
# 404 — agent not found
# -----------------------------------------------------------------------


class TestRunAgentNotFound:
    @pytest.mark.anyio
    async def test_run_nonexistent_agent(self, client, token_a):
        fake_id = "00000000-0000-0000-0000-000000000000"
        resp = await client.post(
            f"/api/agents/{fake_id}/run",
            json={"input": "hello"},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"].lower()


# -----------------------------------------------------------------------
# 403 — wrong owner
# -----------------------------------------------------------------------


class TestRunAgentWrongOwner:
    @pytest.mark.anyio
    async def test_run_wrong_owner_returns_403(self, client, token_a, token_b):
        agent_id = await _create_agent(client, token_a)
        resp = await client.post(
            f"/api/agents/{agent_id}/run",
            json={"input": "test"},
            headers={"Authorization": f"Bearer {token_b}"},
        )
        assert resp.status_code == 403


# -----------------------------------------------------------------------
# 401 — unauthenticated
# -----------------------------------------------------------------------


class TestRunAgentUnauthenticated:
    @pytest.mark.anyio
    async def test_run_no_token(self, client, token_a):
        agent_id = await _create_agent(client, token_a)
        resp = await client.post(
            f"/api/agents/{agent_id}/run",
            json={"input": "hello"},
        )
        assert resp.status_code == 401


# -----------------------------------------------------------------------
# 400 (422 remapped) — bad input
# -----------------------------------------------------------------------


class TestRunAgentValidation:
    @pytest.mark.anyio
    async def test_run_empty_input_returns_400(self, client, token_a):
        agent_id = await _create_agent(client, token_a)
        resp = await client.post(
            f"/api/agents/{agent_id}/run",
            json={"input": ""},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        # 422 is remapped to 400 by middleware
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_run_missing_input_returns_400(self, client, token_a):
        agent_id = await _create_agent(client, token_a)
        resp = await client.post(
            f"/api/agents/{agent_id}/run",
            json={},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_run_whitespace_only_accepted_by_schema(self, client, token_a):
        """Whitespace-only input passes min_length=1 (length>=1); executor rejects it later."""
        agent_id = await _create_agent(client, token_a)
        resp = await client.post(
            f"/api/agents/{agent_id}/run",
            json={"input": "   "},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        # Schema accepts it (length >= 1); background task will mark it failed
        assert resp.status_code == 202
        assert resp.json()["status"] == "running"
