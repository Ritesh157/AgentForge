"""
P7-4 — Agent Library UI tests.

Covers the library page logic (ui/pages/library.py) and the new client
methods: template loading with filters, search, import payload
validation, import (POST /api/library/import) and export
(GET /api/library/{id}/export). Deterministic and offline —
httpx.MockTransport only, no Streamlit runtime, mirroring test_ui_builder.py.
"""

import json

import httpx

from ui.api_client import APIClient

BASE_URL = "http://testserver"

FINANCE_TEMPLATE = {
    "id": "finance-portfolio-analyser",
    "name": "Portfolio Analyser",
    "description": "Analyses an investment portfolio.",
    "category": "finance",
    "config": {
        "llm_params": {"model": "gpt-4o", "temperature": 0.2},
        "tools": ["portfolio_analysis"],
        "crewai_config": {"process": "sequential"},
    },
    "is_official": True,
    "created_at": "2026-12-08T00:00:00+00:00",
}

HEALTHCARE_TEMPLATE = {
    "id": "healthcare-drug-check",
    "name": "Drug Interaction Checker",
    "description": "Checks drug interactions against synthetic patient data.",
    "category": "healthcare",
    "config": {"llm_params": {}, "tools": ["drug_interaction_check"]},
    "is_official": False,
    "created_at": "2026-12-08T00:00:00+00:00",
}

ALL_TEMPLATES = [FINANCE_TEMPLATE, HEALTHCARE_TEMPLATE]

IMPORT_PAYLOAD = {
    "id": "community-risk-assessor",
    "name": "Community Risk Assessor",
    "description": "Imported from an export file.",
    "category": "finance",
    "config": {"llm_params": {}, "tools": ["risk_assessment"]},
}


def make_client(handler):
    """APIClient wired to a MockTransport so no network is touched."""
    return APIClient(base_url=BASE_URL, transport=httpx.MockTransport(handler))


def library_handler(templates=None, import_status=201, import_body=None):
    """Handler answering the library list, export and import endpoints."""
    templates = templates if templates is not None else ALL_TEMPLATES

    def handler(request):
        path = request.url.path
        if path == "/api/library/":
            category = request.url.params.get("category")
            result = templates
            if category:
                result = [t for t in result
                          if (t.get("category") or "").lower() == category.lower()]
            return httpx.Response(200, json={"templates": result,
                                             "total": len(result)})
        if path.endswith("/export"):
            template_id = path.split("/")[3]
            for tpl in templates:
                if tpl["id"] == template_id:
                    return httpx.Response(200, json=tpl)
            return httpx.Response(404, json={"detail": "Template not found"})
        if path == "/api/library/import" and request.method == "POST":
            return httpx.Response(import_status, json=import_body or {
                "template": IMPORT_PAYLOAD | {"is_official": False},
                "message": "Template 'Community Risk Assessor' imported successfully",
            })
        return httpx.Response(404, json={"detail": "not found"})

    return handler


# ---------------------------------------------------------------------------
# Template loading and search
# ---------------------------------------------------------------------------


class TestFetchTemplates:
    def test_returns_all_templates_on_success(self):
        from ui.pages.library import fetch_templates

        templates, error = fetch_templates(make_client(library_handler()))
        assert error is None
        assert [t["id"] for t in templates] == ["finance-portfolio-analyser",
                                                "healthcare-drug-check"]

    def test_passes_category_filter_to_api(self):
        from ui.pages.library import fetch_templates

        client = make_client(library_handler())
        templates, error = fetch_templates(client, category="finance")
        assert error is None
        assert [t["id"] for t in templates] == ["finance-portfolio-analyser"]

    def test_returns_error_message_on_failure(self):
        from ui.pages.library import fetch_templates

        def handler(request):
            return httpx.Response(500, json={"detail": "boom"})

        templates, error = fetch_templates(make_client(handler))
        assert templates is None
        assert "boom" in error

    def test_empty_library(self):
        from ui.pages.library import fetch_templates

        client = make_client(library_handler(templates=[]))
        templates, error = fetch_templates(client)
        assert templates == []
        assert error is None


class TestSearchTemplates:
    def test_empty_query_returns_all(self):
        from ui.pages.library import search_templates

        assert search_templates(ALL_TEMPLATES, "") == ALL_TEMPLATES
        assert search_templates(ALL_TEMPLATES) == ALL_TEMPLATES

    def test_case_insensitive_name_match(self):
        from ui.pages.library import search_templates

        matches = search_templates(ALL_TEMPLATES, "PORTFOLIO")
        assert [t["id"] for t in matches] == ["finance-portfolio-analyser"]

    def test_matches_description(self):
        from ui.pages.library import search_templates

        matches = search_templates(ALL_TEMPLATES, "drug interactions")
        assert [t["id"] for t in matches] == ["healthcare-drug-check"]

    def test_matches_id(self):
        from ui.pages.library import search_templates

        matches = search_templates(ALL_TEMPLATES, "healthcare-drug")
        assert [t["id"] for t in matches] == ["healthcare-drug-check"]

    def test_no_match_returns_empty(self):
        from ui.pages.library import search_templates

        assert search_templates(ALL_TEMPLATES, "nonexistent") == []

    def test_none_input(self):
        from ui.pages.library import search_templates

        assert search_templates(None, "x") == []


class TestTemplateCategories:
    def test_sorted_unique_non_empty(self):
        from ui.pages.library import template_categories

        templates = [FINANCE_TEMPLATE, HEALTHCARE_TEMPLATE,
                     dict(FINANCE_TEMPLATE, id="x", category="finance")]
        assert template_categories(templates) == ["finance", "healthcare"]

    def test_empty_list(self):
        from ui.pages.library import template_categories

        assert template_categories([]) == []
        assert template_categories(None) == []


# ---------------------------------------------------------------------------
# Import payload validation
# ---------------------------------------------------------------------------


class TestValidateImportPayload:
    def test_valid_payload(self):
        from ui.pages.library import validate_import_payload

        payload, error = validate_import_payload(json.dumps(IMPORT_PAYLOAD))
        assert error is None
        assert payload["id"] == "community-risk-assessor"

    def test_blank_input(self):
        from ui.pages.library import validate_import_payload

        payload, error = validate_import_payload("   ")
        assert payload is None
        assert "Paste" in error

    def test_invalid_json(self):
        from ui.pages.library import validate_import_payload

        payload, error = validate_import_payload("{not json")
        assert payload is None
        assert "Invalid JSON" in error

    def test_json_array_rejected(self):
        from ui.pages.library import validate_import_payload

        payload, error = validate_import_payload("[1, 2, 3]")
        assert payload is None
        assert "JSON object" in error

    def test_missing_id_rejected(self):
        from ui.pages.library import validate_import_payload

        payload = dict(IMPORT_PAYLOAD)
        payload.pop("id")
        parsed, error = validate_import_payload(json.dumps(payload))
        assert parsed is None
        assert "'id'" in error

    def test_blank_name_rejected(self):
        from ui.pages.library import validate_import_payload

        payload = dict(IMPORT_PAYLOAD, name="   ")
        parsed, error = validate_import_payload(json.dumps(payload))
        assert parsed is None
        assert "'name'" in error


class TestImportTemplate:
    def test_import_success(self):
        from ui.pages.library import import_template

        response, error = import_template(make_client(library_handler()),
                                          IMPORT_PAYLOAD)
        assert error is None
        assert response["template"]["id"] == "community-risk-assessor"

    def test_import_conflict_409(self):
        from ui.pages.library import import_template

        client = make_client(library_handler(import_status=409, import_body={
            "detail": "Template 'community-risk-assessor' already exists "
                      "with different data",
        }))
        response, error = import_template(client, IMPORT_PAYLOAD)
        assert response is None
        assert "already exists" in error

    def test_import_bad_request_400(self):
        from ui.pages.library import import_template

        client = make_client(library_handler(import_status=400, import_body={
            "detail": "Template 'id' must be a non-empty string",
        }))
        response, error = import_template(client, IMPORT_PAYLOAD)
        assert response is None
        assert "non-empty" in error


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------


class TestExportTemplate:
    def test_export_returns_payload(self):
        from ui.pages.library import export_template

        payload, error = export_template(make_client(library_handler()),
                                         "finance-portfolio-analyser")
        assert error is None
        assert payload["id"] == "finance-portfolio-analyser"
        assert payload["config"]["tools"] == ["portfolio_analysis"]

    def test_export_missing_template(self):
        from ui.pages.library import export_template

        payload, error = export_template(make_client(library_handler()),
                                         "nope")
        assert payload is None
        assert error  # APIError message


class TestTemplateDetailsLines:
    def test_lines_include_key_fields(self):
        from ui.pages.library import template_details_lines

        lines = "\n".join(template_details_lines(FINANCE_TEMPLATE))
        assert "Portfolio Analyser" in lines
        assert "finance-portfolio-analyser" in lines
        assert "finance" in lines
        assert "portfolio_analysis" in lines
        assert "gpt-4o" in lines

    def test_community_template_marked(self):
        from ui.pages.library import template_details_lines

        lines = "\n".join(template_details_lines(HEALTHCARE_TEMPLATE))
        assert "community" in lines

    def test_empty_template_does_not_crash(self):
        from ui.pages.library import template_details_lines

        lines = "\n".join(template_details_lines(None))
        assert "—" in lines


# ---------------------------------------------------------------------------
# API client methods
# ---------------------------------------------------------------------------


class TestClientLibraryMethods:
    def test_list_templates_sends_category_param(self):
        seen = {}

        def handler(request):
            seen["query"] = str(request.url)
            return httpx.Response(200, json={"templates": [], "total": 0})

        make_client(handler).list_templates(category="finance", is_official=True)
        assert "category=finance" in seen["query"]
        assert "is_official=true" in seen["query"]

    def test_get_template_path(self):
        seen = {}

        def handler(request):
            seen["path"] = request.url.path
            return httpx.Response(200, json=FINANCE_TEMPLATE)

        result = make_client(handler).get_template("finance-portfolio-analyser")
        assert seen["path"] == "/api/library/finance-portfolio-analyser/"
        assert result["name"] == "Portfolio Analyser"

    def test_export_template_path(self):
        seen = {}

        def handler(request):
            seen["path"] = request.url.path
            return httpx.Response(200, json=FINANCE_TEMPLATE)

        make_client(handler).export_template("finance-portfolio-analyser")
        assert seen["path"] == "/api/library/finance-portfolio-analyser/export"

    def test_import_template_posts_json(self):
        seen = {}

        def handler(request):
            seen["path"] = request.url.path
            seen["body"] = json.loads(request.content)
            return httpx.Response(201, json={"template": IMPORT_PAYLOAD,
                                             "message": "ok"})

        make_client(handler).import_template(IMPORT_PAYLOAD)
        assert seen["path"] == "/api/library/import"
        assert seen["body"]["id"] == "community-risk-assessor"