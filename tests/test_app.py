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
    """GET /health returns 200 with status ok (liveness, never 503)."""
    response = await client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["app"] == "AgentForge"


@pytest.mark.anyio
async def test_ready_when_db_up(client):
    """GET /ready returns 200 with checks showing the DB reachable."""
    response = await client.get("/ready")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ready"
    assert data["checks"]["database"] == "ok"


@pytest.mark.anyio
async def test_ready_returns_503_when_db_down(client, monkeypatch):
    """GET /ready returns 503 with a failed check when the DB is unreachable."""

    def db_unavailable():
        return False

    import app.main

    monkeypatch.setattr(app.main, "_check_database", db_unavailable)

    response = await client.get("/ready")
    assert response.status_code == 503
    data = response.json()
    assert data["status"] == "not_ready"
    assert "database" in data["checks"]
