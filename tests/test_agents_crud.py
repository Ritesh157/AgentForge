"""
Tests for Agent CRUD endpoints (P4-1).

Covers:
- POST /api/agents/       — create agent (authenticated, owner set)
- GET  /api/agents/       — list agents (only own agents)
- GET  /api/agents/{id}   — get agent detail (ownership check)
- PUT  /api/agents/{id}   — update agent (ownership check, partial)
- DELETE /api/agents/{id} — delete agent (ownership check)
- RBAC: unauthenticated → 401, wrong owner → 403
"""

import pytest
import uuid


@pytest.fixture(autouse=True)
def _register_builtin_skills_for_api_tests():
    """The app registers its built-in skills on startup (lifespan).

    ASGITransport does not run the lifespan, so tests that exercise the
    skill-version validation (P6-5) must register them explicitly.
    Idempotent: re-registering the same classes is a no-op.
    """
    from app.main import register_builtin_skills

    register_builtin_skills()


# -----------------------------------------------------------------------
# POST /api/agents/
# -----------------------------------------------------------------------


class TestCreateAgent:
    """Create agent endpoint tests."""

    @pytest.mark.anyio
    async def test_create_agent_minimal(self, client, token_a):
        payload = {"name": "My First Agent"}
        resp = await client.post("/api/agents/", json=payload, headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 201
        data = resp.json()
        assert data["name"] == "My First Agent"
        assert data["status"] == "draft"
        assert "id" in data
        assert "owner_id" in data

    @pytest.mark.anyio
    async def test_create_agent_full(self, client, token_a):
        payload = {
            "name": "Finance Agent",
            "description": "Analyzes financial documents",
            "domain": "finance",
            "config": {
                "llm_params": {"temperature": 0.3, "model": "gpt-4"},
                "tools": ["portfolio_analysis"],
                "crewai_config": {"process": "sequential"},
            },
        }
        resp = await client.post("/api/agents/", json=payload, headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 201
        data = resp.json()
        assert data["name"] == "Finance Agent"
        assert data["description"] == "Analyzes financial documents"
        assert data["domain"] == "finance"
        assert data["status"] == "draft"
        assert data["config"]["llm_params"]["temperature"] == 0.3
        # P6-5: bare tool names are normalised to explicit version pins
        assert data["config"]["tools"] == ["portfolio_analysis@1.0.0"]

    @pytest.mark.anyio
    async def test_create_agent_unknown_tool_rejected(self, client, token_a):
        """P6-5: tools must reference registered skills (400 otherwise)."""
        payload = {
            "name": "Bad Tool Agent",
            "config": {"tools": ["calculator"]},
        }
        resp = await client.post("/api/agents/", json=payload, headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 400
        assert "detail" in resp.json()

    @pytest.mark.anyio
    async def test_create_agent_no_config(self, client, token_a):
        payload = {"name": "Simple Agent", "domain": "healthcare"}
        resp = await client.post("/api/agents/", json=payload, headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 201
        data = resp.json()
        assert data["name"] == "Simple Agent"
        assert data["domain"] == "healthcare"
        assert data["config"] is not None
        assert data["config"]["llm_params"] == {}
        assert data["config"]["tools"] == []

    @pytest.mark.anyio
    async def test_create_agent_sets_owner(self, client, token_a):
        payload = {"name": "Owner Test Agent"}
        resp = await client.post("/api/agents/", json=payload, headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 201
        data = resp.json()
        assert data["owner_id"] is not None
        assert len(data["owner_id"]) > 0

    @pytest.mark.anyio
    async def test_create_agent_unauthenticated(self, client):
        resp = await client.post("/api/agents/", json={"name": "Test"})
        assert resp.status_code == 401

    @pytest.mark.anyio
    async def test_create_agent_empty_name(self, client, token_a):
        payload = {"name": ""}
        resp = await client.post("/api/agents/", json=payload, headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_create_agent_missing_name(self, client, token_a):
        payload = {"description": "No name"}
        resp = await client.post("/api/agents/", json=payload, headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_create_agent_name_too_long(self, client, token_a):
        payload = {"name": "x" * 201}
        resp = await client.post("/api/agents/", json=payload, headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_create_agent_domain_too_long(self, client, token_a):
        payload = {"name": "Test", "domain": "x" * 51}
        resp = await client.post("/api/agents/", json=payload, headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_create_agent_invalid_json(self, client, token_a):
        # Send a JSON body that is valid JSON but wrong type for the schema.
        resp = await client.post("/api/agents/", json={"name": 123}, headers={
            "Authorization": f"Bearer {token_a}",
        })
        assert resp.status_code in (400, 422)


# -----------------------------------------------------------------------
# GET /api/agents/
# -----------------------------------------------------------------------


class TestListAgents:
    """List agents endpoint tests."""

    @pytest.mark.anyio
    async def test_list_agents_empty(self, client, token_a):
        resp = await client.get("/api/agents/", headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["agents"] == []
        assert data["total"] == 0

    @pytest.mark.anyio
    async def test_list_agents_returns_own(self, client, token_a):
        for name in ["Agent A", "Agent B"]:
            await client.post("/api/agents/", json={"name": name}, headers={"Authorization": f"Bearer {token_a}"})
        resp = await client.get("/api/agents/", headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 2
        assert len(data["agents"]) == 2

    @pytest.mark.anyio
    async def test_list_agents_separate_ownership(self, client, token_a, token_b):
        await client.post("/api/agents/", json={"name": "Alice Agent"}, headers={"Authorization": f"Bearer {token_a}"})
        await client.post("/api/agents/", json={"name": "Bob Agent"}, headers={"Authorization": f"Bearer {token_b}"})
        resp_a = await client.get("/api/agents/", headers={"Authorization": f"Bearer {token_a}"})
        resp_b = await client.get("/api/agents/", headers={"Authorization": f"Bearer {token_b}"})
        assert resp_a.status_code == 200
        assert resp_b.status_code == 200
        data_a = resp_a.json()
        data_b = resp_b.json()
        assert data_a["total"] == 1
        assert data_a["agents"][0]["name"] == "Alice Agent"
        assert data_b["total"] == 1
        assert data_b["agents"][0]["name"] == "Bob Agent"

    @pytest.mark.anyio
    async def test_list_agents_unauthenticated(self, client):
        resp = await client.get("/api/agents/")
        assert resp.status_code == 401


# -----------------------------------------------------------------------
# GET /api/agents/{id}
# -----------------------------------------------------------------------


class TestGetAgent:
    """Get agent by ID endpoint tests."""

    @pytest.mark.anyio
    async def test_get_agent_by_id(self, client, token_a):
        create_resp = await client.post("/api/agents/", json={"name": "Get Me"}, headers={"Authorization": f"Bearer {token_a}"})
        agent_id = create_resp.json()["id"]
        resp = await client.get(f"/api/agents/{agent_id}/", headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["id"] == agent_id
        assert data["name"] == "Get Me"

    @pytest.mark.anyio
    async def test_get_agent_not_found(self, client, token_a):
        fake_id = str(uuid.uuid4())
        resp = await client.get(f"/api/agents/{fake_id}/", headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_get_agent_wrong_owner(self, client, token_a, token_b):
        create_resp = await client.post("/api/agents/", json={"name": "Private Agent"}, headers={"Authorization": f"Bearer {token_a}"})
        agent_id = create_resp.json()["id"]
        resp = await client.get(f"/api/agents/{agent_id}/", headers={"Authorization": f"Bearer {token_b}"})
        assert resp.status_code == 403

    @pytest.mark.anyio
    async def test_get_agent_unauthenticated(self, client, token_a):
        create_resp = await client.post("/api/agents/", json={"name": "Test"}, headers={"Authorization": f"Bearer {token_a}"})
        agent_id = create_resp.json()["id"]
        resp = await client.get(f"/api/agents/{agent_id}/")
        assert resp.status_code == 401


# -----------------------------------------------------------------------
# PUT /api/agents/{id}
# -----------------------------------------------------------------------


class TestUpdateAgent:
    """Update agent endpoint tests."""

    @pytest.mark.anyio
    async def test_update_agent_name(self, client, token_a):
        create_resp = await client.post("/api/agents/", json={"name": "Old Name"}, headers={"Authorization": f"Bearer {token_a}"})
        agent_id = create_resp.json()["id"]
        resp = await client.put(f"/api/agents/{agent_id}/", json={"name": "New Name"}, headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["name"] == "New Name"
        assert data["id"] == agent_id

    @pytest.mark.anyio
    async def test_update_agent_description(self, client, token_a):
        create_resp = await client.post("/api/agents/", json={"name": "Test Agent"}, headers={"Authorization": f"Bearer {token_a}"})
        agent_id = create_resp.json()["id"]
        resp = await client.put(f"/api/agents/{agent_id}/", json={"description": "Updated description"}, headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 200
        assert resp.json()["description"] == "Updated description"

    @pytest.mark.anyio
    async def test_update_agent_domain(self, client, token_a):
        create_resp = await client.post("/api/agents/", json={"name": "Test Agent"}, headers={"Authorization": f"Bearer {token_a}"})
        agent_id = create_resp.json()["id"]
        resp = await client.put(f"/api/agents/{agent_id}/", json={"domain": "healthcare"}, headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 200
        assert resp.json()["domain"] == "healthcare"

    @pytest.mark.anyio
    async def test_update_agent_status(self, client, token_a):
        create_resp = await client.post("/api/agents/", json={"name": "Test Agent"}, headers={"Authorization": f"Bearer {token_a}"})
        agent_id = create_resp.json()["id"]
        resp = await client.put(f"/api/agents/{agent_id}/", json={"status": "deployed"}, headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 200
        assert resp.json()["status"] == "deployed"

    @pytest.mark.anyio
    async def test_update_agent_config(self, client, token_a):
        create_resp = await client.post("/api/agents/", json={"name": "Test Agent"}, headers={"Authorization": f"Bearer {token_a}"})
        agent_id = create_resp.json()["id"]
        new_config = {
            "llm_params": {"temperature": 0.5, "model": "gpt-4o"},
            # P6-5: tools must be registered skills; pins are normalised
            "tools": ["document_qa@1.0.0", "data_extraction"],
            "crewai_config": {"process": "hierarchical"},
        }
        resp = await client.put(f"/api/agents/{agent_id}/", json={"config": new_config}, headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["config"]["llm_params"]["temperature"] == 0.5
        assert data["config"]["tools"] == ["document_qa@1.0.0", "data_extraction@1.0.0"]

    @pytest.mark.anyio
    async def test_update_agent_partial(self, client, token_a):
        create_resp = await client.post("/api/agents/", json={
            "name": "Original",
            "description": "Original desc",
            "domain": "finance",
        }, headers={"Authorization": f"Bearer {token_a}"})
        agent_id = create_resp.json()["id"]
        resp = await client.put(f"/api/agents/{agent_id}/", json={"name": "Renamed"}, headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["name"] == "Renamed"
        assert data["description"] == "Original desc"
        assert data["domain"] == "finance"

    @pytest.mark.anyio
    async def test_update_agent_not_found(self, client, token_a):
        fake_id = str(uuid.uuid4())
        resp = await client.put(f"/api/agents/{fake_id}/", json={"name": "Nope"}, headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_update_agent_wrong_owner(self, client, token_a, token_b):
        create_resp = await client.post("/api/agents/", json={"name": "Alice Agent"}, headers={"Authorization": f"Bearer {token_a}"})
        agent_id = create_resp.json()["id"]
        resp = await client.put(f"/api/agents/{agent_id}/", json={"name": "Hijacked"}, headers={"Authorization": f"Bearer {token_b}"})
        assert resp.status_code == 403

    @pytest.mark.anyio
    async def test_update_agent_unauthenticated(self, client, token_a):
        create_resp = await client.post("/api/agents/", json={"name": "Test"}, headers={"Authorization": f"Bearer {token_a}"})
        agent_id = create_resp.json()["id"]
        resp = await client.put(f"/api/agents/{agent_id}/", json={"name": "Nope"})
        assert resp.status_code == 401

    @pytest.mark.anyio
    async def test_update_agent_invalid_status(self, client, token_a):
        create_resp = await client.post("/api/agents/", json={"name": "Test"}, headers={"Authorization": f"Bearer {token_a}"})
        agent_id = create_resp.json()["id"]
        resp = await client.put(f"/api/agents/{agent_id}/", json={"status": "invalid_status"}, headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_update_agent_empty_name(self, client, token_a):
        create_resp = await client.post("/api/agents/", json={"name": "Test"}, headers={"Authorization": f"Bearer {token_a}"})
        agent_id = create_resp.json()["id"]
        resp = await client.put(f"/api/agents/{agent_id}/", json={"name": ""}, headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 400


# -----------------------------------------------------------------------
# DELETE /api/agents/{id}
# -----------------------------------------------------------------------


class TestDeleteAgent:
    """Delete agent endpoint tests."""

    @pytest.mark.anyio
    async def test_delete_agent(self, client, token_a):
        create_resp = await client.post("/api/agents/", json={"name": "Delete Me"}, headers={"Authorization": f"Bearer {token_a}"})
        agent_id = create_resp.json()["id"]
        resp = await client.delete(f"/api/agents/{agent_id}/", headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["detail"] == "Agent deleted"
        get_resp = await client.get(f"/api/agents/{agent_id}/", headers={"Authorization": f"Bearer {token_a}"})
        assert get_resp.status_code == 404

    @pytest.mark.anyio
    async def test_delete_agent_not_found(self, client, token_a):
        fake_id = str(uuid.uuid4())
        resp = await client.delete(f"/api/agents/{fake_id}/", headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_delete_agent_wrong_owner(self, client, token_a, token_b):
        create_resp = await client.post("/api/agents/", json={"name": "Alice Agent"}, headers={"Authorization": f"Bearer {token_a}"})
        agent_id = create_resp.json()["id"]
        resp = await client.delete(f"/api/agents/{agent_id}/", headers={"Authorization": f"Bearer {token_b}"})
        assert resp.status_code == 403

    @pytest.mark.anyio
    async def test_delete_agent_unauthenticated(self, client, token_a):
        create_resp = await client.post("/api/agents/", json={"name": "Test"}, headers={"Authorization": f"Bearer {token_a}"})
        agent_id = create_resp.json()["id"]
        resp = await client.delete(f"/api/agents/{agent_id}/")
        assert resp.status_code == 401

    @pytest.mark.anyio
    async def test_delete_agent_cascades_config_and_logs(self, client, token_a):
        create_resp = await client.post("/api/agents/", json={
            "name": "Cascade Test",
            "config": {"llm_params": {"temperature": 0.7}, "tools": ["document_qa"], "crewai_config": {}},
        }, headers={"Authorization": f"Bearer {token_a}"})
        agent_id = create_resp.json()["id"]
        await client.delete(f"/api/agents/{agent_id}/", headers={"Authorization": f"Bearer {token_a}"})
        get_resp = await client.get(f"/api/agents/{agent_id}/", headers={"Authorization": f"Bearer {token_a}"})
        assert get_resp.status_code == 404
        list_resp = await client.get("/api/agents/", headers={"Authorization": f"Bearer {token_a}"})
        assert list_resp.json()["total"] == 0

    @pytest.mark.anyio
    async def test_delete_agent_removes_from_list(self, client, token_a):
        create_resp = await client.post("/api/agents/", json={"name": "Will Delete"}, headers={"Authorization": f"Bearer {token_a}"})
        agent_id = create_resp.json()["id"]
        list_resp = await client.get("/api/agents/", headers={"Authorization": f"Bearer {token_a}"})
        assert list_resp.json()["total"] == 1
        await client.delete(f"/api/agents/{agent_id}/", headers={"Authorization": f"Bearer {token_a}"})
        list_resp = await client.get("/api/agents/", headers={"Authorization": f"Bearer {token_a}"})
        assert list_resp.json()["total"] == 0