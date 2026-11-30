"""
Tests for the FastAPI application endpoints.
"""

import pytest


@pytest.mark.anyio
async def test_root(client):
    """GET / returns 200 with a JSON message."""
    response = await client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert "message" in data
    assert data["message"] == "AgentForge API"


@pytest.mark.anyio
async def test_health(client):
    """GET /health returns 200 with status ok."""
    response = await client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["app"] == "AgentForge"
