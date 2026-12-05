"""
Tests for template import / export endpoints (P5-5).

Covers:
- GET  /api/library/{id}/export — export a template as JSON
  (200 with full payload, 404 for unknown/inactive, 401 unauthenticated)
- POST /api/library/import      — import a template from JSON
  (201 for new template, 409 for conflicting id, 400 for invalid payloads
  such as missing/empty fields, non-dict config, and malformed JSON,
  401 unauthenticated)
"""

import json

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
    app.dependency_overrides.pop(get_library, None)


def _full_template():
    return {
        "id": "tpl-import-1",
        "name": "Imported Analyser",
        "description": "Imported from an export file",
        "category": "finance",
        "config": {"llm_params": {"temperature": 0.3}, "tools": ["calculator"]},
    }


# -----------------------------------------------------------------------
# GET /api/library/{id}/export
# -----------------------------------------------------------------------


class TestExportTemplate:
    """Export endpoint tests."""

    @pytest.mark.anyio
    async def test_export_returns_full_template(self, client, token_a, library):
        library.register(_full_template())
        resp = await client.get(
            "/api/library/tpl-import-1/export",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["id"] == "tpl-import-1"
        assert data["name"] == "Imported Analyser"
        assert data["description"] == "Imported from an export file"
        assert data["category"] == "finance"
        assert data["config"] == {"llm_params": {"temperature": 0.3}, "tools": ["calculator"]}
        assert data["is_official"] is False
        assert "created_at" in data

    @pytest.mark.anyio
    async def test_export_unknown_id_returns_404(self, client, token_a, library):
        resp = await client.get(
            "/api/library/nope/export",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_export_inactive_template_returns_404(self, client, token_a, library):
        library.register({"id": "tpl-hidden", "name": "Hidden", "is_active": False})
        resp = await client.get(
            "/api/library/tpl-hidden/export",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_export_unauthenticated(self, client, library):
        resp = await client.get("/api/library/tpl-import-1/export")
        assert resp.status_code == 401

    @pytest.mark.anyio
    async def test_export_content_type_is_json(self, client, token_a, library):
        library.register({"id": "tpl-ct", "name": "Ct Check"})
        resp = await client.get(
            "/api/library/tpl-ct/export",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("application/json")

    @pytest.mark.anyio
    async def test_export_is_reimportable(self, client, token_a, library):
        """Round-trip: export then import into a fresh registry works."""
        library.register(_full_template())
        resp = await client.get(
            "/api/library/tpl-import-1/export",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        exported = resp.json()

        resp2 = await client.post(
            "/api/library/import",
            json=exported,
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp2.status_code == 201
        data = resp2.json()
        assert data["template"]["id"] == exported["id"]
        assert data["template"]["name"] == exported["name"]
        assert data["template"]["config"] == exported["config"]


# -----------------------------------------------------------------------
# POST /api/library/import
# -----------------------------------------------------------------------


class TestImportTemplate:
    """Import endpoint tests."""

    @pytest.mark.anyio
    async def test_import_new_template(self, client, token_a, library):
        resp = await client.post(
            "/api/library/import",
            json=_full_template(),
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["template"]["id"] == "tpl-import-1"
        assert data["template"]["name"] == "Imported Analyser"
        # The imported template is now available through the library.
        assert library.has("tpl-import-1")

    @pytest.mark.anyio
    async def test_import_minimal_template(self, client, token_a, library):
        resp = await client.post(
            "/api/library/import",
            json={"id": "tpl-min", "name": "Minimal"},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 201
        assert resp.json()["template"]["id"] == "tpl-min"

    @pytest.mark.anyio
    async def test_import_conflicting_id_returns_409(self, client, token_a, library):
        library.register(
            {"id": "tpl-dup", "name": "Original", "category": "finance"}
        )
        resp = await client.post(
            "/api/library/import",
            json={"id": "tpl-dup", "name": "Different Data", "category": "finance"},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 409

    @pytest.mark.anyio
    async def test_import_identical_template_is_idempotent(self, client, token_a, library):
        library.register(_full_template())
        resp = await client.post(
            "/api/library/import",
            json=_full_template(),
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 201
        assert library.has("tpl-import-1")

    @pytest.mark.anyio
    async def test_import_missing_id_returns_400(self, client, token_a, library):
        resp = await client.post(
            "/api/library/import",
            json={"name": "No Id"},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_import_empty_id_returns_400(self, client, token_a, library):
        resp = await client.post(
            "/api/library/import",
            json={"id": "   ", "name": "Blank Id"},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_import_missing_name_returns_400(self, client, token_a, library):
        resp = await client.post(
            "/api/library/import",
            json={"id": "tpl-no-name"},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_import_config_not_dict_returns_400(self, client, token_a, library):
        resp = await client.post(
            "/api/library/import",
            json={"id": "tpl-bad-cfg", "name": "Bad Config", "config": "not-a-dict"},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_import_malformed_json_returns_400(self, client, token_a, library):
        resp = await client.post(
            "/api/library/import",
            content=b'{"id": "tpl-x", broken json',
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_import_unauthenticated(self, client, library):
        resp = await client.post(
            "/api/library/import", json=_full_template()
        )
        assert resp.status_code == 401