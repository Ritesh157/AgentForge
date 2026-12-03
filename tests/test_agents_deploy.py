"""
Tests for POST /api/agents/{id}/deploy (P4-2).

Covers:
- Successful deploy from draft status
- 404 when agent does not exist
- 403 when not the owner
- 401 when unauthenticated
- 400 when agent already deployed
- 400 when agent is archived
"""

import uuid

import pytest


class TestDeployAgent:
    """Deploy agent endpoint tests."""

    @pytest.mark.anyio
    async def test_deploy_agent_success(self, client, token_a):
        create_resp = await client.post(
            "/api/agents/", json={"name": "Deploy Me"}, headers={"Authorization": f"Bearer {token_a}"}
        )
        agent_id = create_resp.json()["id"]
        assert create_resp.json()["status"] == "draft"

        resp = await client.post(
            f"/api/agents/{agent_id}/deploy", headers={"Authorization": f"Bearer {token_a}"}
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["id"] == agent_id
        assert data["status"] == "deployed"
        assert data["message"] == "Agent deployed successfully"

    @pytest.mark.anyio
    async def test_deploy_agent_not_found(self, client, token_a):
        fake_id = str(uuid.uuid4())
        resp = await client.post(
            f"/api/agents/{fake_id}/deploy", headers={"Authorization": f"Bearer {token_a}"}
        )
        assert resp.status_code == 404
        assert resp.json()["detail"] == "Agent not found"

    @pytest.mark.anyio
    async def test_deploy_agent_wrong_owner(self, client, token_a, token_b):
        create_resp = await client.post(
            "/api/agents/", json={"name": "Alice Agent"}, headers={"Authorization": f"Bearer {token_a}"}
        )
        agent_id = create_resp.json()["id"]
        resp = await client.post(
            f"/api/agents/{agent_id}/deploy", headers={"Authorization": f"Bearer {token_b}"}
        )
        assert resp.status_code == 403

    @pytest.mark.anyio
    async def test_deploy_agent_unauthenticated(self, client, token_a):
        create_resp = await client.post(
            "/api/agents/", json={"name": "Test"}, headers={"Authorization": f"Bearer {token_a}"}
        )
        agent_id = create_resp.json()["id"]
        resp = await client.post(f"/api/agents/{agent_id}/deploy")
        assert resp.status_code == 401

    @pytest.mark.anyio
    async def test_deploy_agent_already_deployed(self, client, token_a):
        create_resp = await client.post(
            "/api/agents/", json={"name": "Already Deployed"}, headers={"Authorization": f"Bearer {token_a}"}
        )
        agent_id = create_resp.json()["id"]

        # Deploy once
        await client.post(
            f"/api/agents/{agent_id}/deploy", headers={"Authorization": f"Bearer {token_a}"}
        )
        # Deploy again — should fail
        resp = await client.post(
            f"/api/agents/{agent_id}/deploy", headers={"Authorization": f"Bearer {token_a}"}
        )
        assert resp.status_code == 400
        assert "Cannot deploy agent with status 'deployed'" in resp.json()["detail"]

    @pytest.mark.anyio
    async def test_deploy_agent_archived(self, client, token_a):
        create_resp = await client.post(
            "/api/agents/", json={"name": "Archived Agent"}, headers={"Authorization": f"Bearer {token_a}"}
        )
        agent_id = create_resp.json()["id"]

        # Set to archived via update
        await client.put(
            f"/api/agents/{agent_id}/",
            json={"status": "archived"},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        # Try deploy — should fail
        resp = await client.post(
            f"/api/agents/{agent_id}/deploy", headers={"Authorization": f"Bearer {token_a}"}
        )
        assert resp.status_code == 400
        assert "Cannot deploy agent with status 'archived'" in resp.json()["detail"]