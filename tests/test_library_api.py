"""
Tests for Agent Library endpoints (P5-2).

Covers:
- GET /api/library/       — list templates (authenticated, filters, empty)
- GET /api/library/{id}/  — get template detail (404 for unknown/inactive)
- RBAC: unauthenticated → 401
"""

import pytest

from app.main import app
from app.routers.library import get_library
from app.services.agent_library import AgentForgeAgentLibrary


# -----------------------------------------------------------------------
# Fixtures
# -----------------------------------------------------------------------


@pytest.fixture
def library():
    """A fresh, isolated registry injected into the router dependency."""
    lib = AgentForgeAgentLibrary()
    app.dependency_overrides[get_library] = lambda: lib
    yield lib
    # Note: the conftest `client` fixture clears all dependency overrides
    # during teardown; delete here too so ordering never matters.
    app.dependency_overrides.pop(get_library, None)


def _tpl(lib, tpl_id, name, **kwargs):
    return lib.register(
        {"id": tpl_id, "name": name, "category": kwargs.get("category", "finance")}
    )


# -----------------------------------------------------------------------
# GET /api/library/
# -----------------------------------------------------------------------


class TestListLibrary:
    """List templates endpoint tests."""

    @pytest.mark.anyio
    async def test_list_empty(self, client, token_a, library):
        resp = await client.get("/api/library/", headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["templates"] == []
        assert data["total"] == 0

    @pytest.mark.anyio
    async def test_list_returns_templates_sorted(self, client, token_a, library):
        _tpl(library, "tpl-2", "Zeta Analyser")
        _tpl(library, "tpl-1", "Alpha Analyser")
        resp = await client.get("/api/library/", headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 2
        names = [t["name"] for t in data["templates"]]
        assert names == ["Alpha Analyser", "Zeta Analyser"]

    @pytest.mark.anyio
    async def test_list_template_fields(self, client, token_a, library):
        library.register(
            {
                "id": "tpl-full",
                "name": "Full Template",
                "description": "A complete template",
                "category": "healthcare",
                "config": {"llm_params": {"temperature": 0.2}},
                "is_official": True,
            }
        )
        resp = await client.get("/api/library/", headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 200
        tpl = resp.json()["templates"][0]
        assert tpl["id"] == "tpl-full"
        assert tpl["name"] == "Full Template"
        assert tpl["description"] == "A complete template"
        assert tpl["category"] == "healthcare"
        assert tpl["config"] == {"llm_params": {"temperature": 0.2}}
        assert tpl["is_official"] is True
        assert tpl["created_at"]  # ISO string, non-empty

    @pytest.mark.anyio
    async def test_list_filter_by_category(self, client, token_a, library):
        _tpl(library, "tpl-f1", "Fin One", category="finance")
        _tpl(library, "tpl-h1", "Health One", category="healthcare")
        resp = await client.get(
            "/api/library/?category=healthcare",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1
        assert data["templates"][0]["name"] == "Health One"

    @pytest.mark.anyio
    async def test_list_filter_category_case_insensitive(self, client, token_a, library):
        _tpl(library, "tpl-f1", "Fin One", category="finance")
        resp = await client.get(
            "/api/library/?category=FINANCE",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 200
        assert resp.json()["total"] == 1

    @pytest.mark.anyio
    async def test_list_filter_by_official(self, client, token_a, library):
        library.register({"id": "tpl-off", "name": "Official", "is_official": True})
        library.register({"id": "tpl-com", "name": "Community", "is_official": False})
        resp = await client.get(
            "/api/library/?is_official=true",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1
        assert data["templates"][0]["name"] == "Official"

    @pytest.mark.anyio
    async def test_list_excludes_inactive(self, client, token_a, library):
        _tpl(library, "tpl-on", "Active One")
        library.register({"id": "tpl-off2", "name": "Inactive One", "category": "finance", "is_active": False})
        resp = await client.get("/api/library/", headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1
        assert data["templates"][0]["name"] == "Active One"

    @pytest.mark.anyio
    async def test_list_filter_no_match(self, client, token_a, library):
        _tpl(library, "tpl-f1", "Fin One", category="finance")
        resp = await client.get(
            "/api/library/?category=nonexistent",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 200
        assert resp.json() == {"templates": [], "total": 0}

    @pytest.mark.anyio
    async def test_list_unauthenticated(self, client, library):
        resp = await client.get("/api/library/")
        assert resp.status_code == 401


# -----------------------------------------------------------------------
# GET /api/library/{id}/
# -----------------------------------------------------------------------


class TestGetLibraryTemplate:
    """Template detail endpoint tests."""

    @pytest.mark.anyio
    async def test_get_template(self, client, token_a, library):
        library.register(
            {
                "id": "tpl-1",
                "name": "Portfolio Analyser",
                "description": "Analyses portfolios",
                "category": "finance",
                "config": {"llm_params": {"temperature": 0.1}},
                "is_official": True,
            }
        )
        resp = await client.get("/api/library/tpl-1/", headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["id"] == "tpl-1"
        assert data["name"] == "Portfolio Analyser"
        assert data["description"] == "Analyses portfolios"
        assert data["category"] == "finance"
        assert data["config"]["llm_params"]["temperature"] == 0.1
        assert data["is_official"] is True

    @pytest.mark.anyio
    async def test_get_template_unknown_id(self, client, token_a, library):
        resp = await client.get("/api/library/does-not-exist/", headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_get_template_inactive(self, client, token_a, library):
        library.register({"id": "tpl-x", "name": "Hidden", "category": "finance", "is_active": False})
        resp = await client.get("/api/library/tpl-x/", headers={"Authorization": f"Bearer {token_a}"})
        assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_get_template_unauthenticated(self, client, library):
        resp = await client.get("/api/library/tpl-1/")
        assert resp.status_code == 401