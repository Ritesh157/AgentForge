"""
P7-3 — Agent Builder wizard tests.

Covers the builder page logic (ui/pages/builder.py): step navigation,
client-side validation mirroring app/schemas/agent.py, template loading
through the mocked library endpoint, agent creation (POST /api/agents/)
and deployment (POST /api/agents/{id}/deploy). Deterministic and offline —
httpx.MockTransport only, no Streamlit runtime.
"""

import json

import httpx
import pytest

from ui.api_client import APIClient

BASE_URL = "http://testserver"

TEMPLATE = {
    "id": "finance-portfolio-analyser",
    "name": "Portfolio Analyser",
    "description": "Analyses an investment portfolio.",
    "category": "finance",
    "config": {
        "llm_params": {"model": "gpt-4o", "temperature": 0.2, "max_tokens": 2048},
        "tools": ["portfolio_analysis"],
        "crewai_config": {"process": "sequential", "roles": []},
    },
    "is_official": True,
    "created_at": "2026-12-08T00:00:00+00:00",
}

CREATED_AGENT = {
    "id": "agent-1",
    "name": "My Analyst",
    "description": "Portfolio helper",
    "owner_id": "u-1",
    "domain": "finance",
    "status": "draft",
    "created_at": "2026-12-08T00:00:00+00:00",
}


def make_client(handler):
    """APIClient wired to a MockTransport so no network is touched."""
    return APIClient(base_url=BASE_URL, transport=httpx.MockTransport(handler))


def builder_handler(create_status=201, create_body=None, deploy_status=200,
                    deploy_body=None, templates=None):
    """Handler answering the library, agent-create and deploy endpoints."""
    templates = templates if templates is not None else [TEMPLATE]

    def handler(request):
        path = request.url.path
        if path == "/api/library/":
            return httpx.Response(200, json={"templates": templates,
                                             "total": len(templates)})
        if path == "/api/agents/" and request.method == "POST":
            return httpx.Response(create_status,
                                  json=create_body or CREATED_AGENT)
        if path.endswith("/deploy"):
            return httpx.Response(deploy_status, json=deploy_body or {
                "id": CREATED_AGENT["id"], "status": "deployed",
                "message": "Agent deployed",
            })
        return httpx.Response(404, json={"detail": "not found"})

    return handler


# ---------------------------------------------------------------------------
# Step navigation
# ---------------------------------------------------------------------------


class TestWizardSteps:
    def test_steps_order(self):
        from ui.pages.builder import STEPS

        assert STEPS == ("Select template", "Configure", "Preview", "Deploy")

    def test_next_step_moves_forward(self):
        from ui.pages.builder import next_step

        assert next_step("Select template") == "Configure"
        assert next_step("Configure") == "Preview"
        assert next_step("Preview") == "Deploy"

    def test_next_step_on_last_returns_none(self):
        from ui.pages.builder import next_step

        assert next_step("Deploy") is None

    def test_previous_step_moves_back(self):
        from ui.pages.builder import previous_step

        assert previous_step("Preview") == "Configure"
        assert previous_step("Configure") == "Select template"

    def test_previous_step_on_first_returns_none(self):
        from ui.pages.builder import previous_step

        assert previous_step("Select template") is None

    def test_set_step_stores_known_step(self):
        from ui.pages.builder import set_step

        state = {}
        assert set_step(state, "Preview") == "Preview"
        assert state["builder_step"] == "Preview"

    def test_set_step_resets_unknown_step(self):
        from ui.pages.builder import STEPS, set_step

        state = {}
        set_step(state, "Nonsense")
        assert state["builder_step"] == STEPS[0]


# ---------------------------------------------------------------------------
# Template loading and option mapping
# ---------------------------------------------------------------------------


class TestFetchTemplates:
    def test_returns_templates_on_success(self):
        from ui.pages.builder import fetch_templates

        client = make_client(builder_handler())
        templates, error = fetch_templates(client)
        assert error is None
        assert [t["id"] for t in templates] == ["finance-portfolio-analyser"]

    def test_returns_error_message_on_failure(self):
        from ui.pages.builder import fetch_templates

        def handler(request):
            return httpx.Response(500, json={"detail": "boom"})

        templates, error = fetch_templates(make_client(handler))
        assert templates is None
        assert "boom" in error

    def test_empty_library(self):
        from ui.pages.builder import fetch_templates

        client = make_client(builder_handler(templates=[]))
        templates, error = fetch_templates(client)
        assert templates == []
        assert error is None

    def test_template_options_label_and_id(self):
        from ui.pages.builder import template_options

        options = template_options([TEMPLATE])
        assert options == {"Portfolio Analyser — finance": "finance-portfolio-analyser"}

    def test_template_options_defaults_missing_category(self):
        from ui.pages.builder import template_options

        tpl = dict(TEMPLATE, category=None)
        options = template_options([tpl])
        assert list(options) == ["Portfolio Analyser — general"]

    def test_get_template_by_id_found_and_missing(self):
        from ui.pages.builder import get_template_by_id

        assert get_template_by_id([TEMPLATE], TEMPLATE["id"]) is TEMPLATE
        assert get_template_by_id([TEMPLATE], "nope") is None
        assert get_template_by_id(None, "x") is None

    def test_base_config_from_template_extracts_three_keys(self):
        from ui.pages.builder import base_config_from_template

        config = base_config_from_template(TEMPLATE)
        assert config["llm_params"] == {"model": "gpt-4o", "temperature": 0.2,
                                        "max_tokens": 2048}
        assert config["tools"] == ["portfolio_analysis"]
        assert config["crewai_config"] == {"process": "sequential", "roles": []}

    def test_base_config_from_empty_template(self):
        from ui.pages.builder import base_config_from_template

        assert base_config_from_template(None) == {
            "llm_params": {}, "tools": [], "crewai_config": {}}


# ---------------------------------------------------------------------------
# Field parsing and validation
# ---------------------------------------------------------------------------


class TestParseFields:
    def test_temperature_defaults_when_blank(self):
        from ui.pages.builder import parse_temperature

        assert parse_temperature("") == (0.7, None)

    def test_temperature_parses_valid(self):
        from ui.pages.builder import parse_temperature

        assert parse_temperature("0.2") == (0.2, None)

    def test_temperature_rejects_out_of_range(self):
        from ui.pages.builder import parse_temperature

        value, error = parse_temperature("3")
        assert value is None
        assert "between 0 and 2" in error

    def test_temperature_rejects_non_numeric(self):
        from ui.pages.builder import parse_temperature

        value, error = parse_temperature("hot")
        assert value is None
        assert error

    def test_max_tokens_blank_means_not_set(self):
        from ui.pages.builder import parse_max_tokens

        assert parse_max_tokens("") == (None, None)

    def test_max_tokens_parses_valid(self):
        from ui.pages.builder import parse_max_tokens

        assert parse_max_tokens("2048") == (2048, None)

    def test_max_tokens_rejects_zero_and_negative(self):
        from ui.pages.builder import parse_max_tokens

        assert parse_max_tokens("0")[1]
        assert parse_max_tokens("-5")[1]

    def test_max_tokens_rejects_fraction(self):
        from ui.pages.builder import parse_max_tokens

        assert parse_max_tokens("1.5")[1]


class TestValidateBuilder:
    def test_valid_input_has_no_errors(self):
        from ui.pages.builder import validate_builder

        assert validate_builder("My Agent", "desc", {"temperature": 0.2}, ["t"]) == []

    def test_missing_name(self):
        from ui.pages.builder import validate_builder

        errors = validate_builder("", None, {}, [])
        assert "Agent name is required." in errors

    def test_name_too_long(self):
        from ui.pages.builder import validate_builder

        errors = validate_builder("x" * 201, None, {}, [])
        assert any("200" in e for e in errors)

    def test_bad_temperature_flagged(self):
        from ui.pages.builder import validate_builder

        errors = validate_builder("A", None, {"temperature": 5}, [])
        assert any("Temperature" in e for e in errors)

    def test_bad_max_tokens_flagged(self):
        from ui.pages.builder import validate_builder

        errors = validate_builder("A", None, {"max_tokens": 0}, [])
        assert any("Max tokens" in e for e in errors)

    def test_empty_tool_name_flagged(self):
        from ui.pages.builder import validate_builder

        errors = validate_builder("A", None, {}, ["  "])
        assert any("Tool names" in e for e in errors)


# ---------------------------------------------------------------------------
# Payload building, create and deploy flows
# ---------------------------------------------------------------------------


class TestBuildAgentPayload:
    def test_payload_shape_matches_create_agent_schema(self):
        from ui.pages.builder import build_agent_payload

        payload = build_agent_payload("  My Agent  ", " desc ", " finance ",
                                      {"model": "gpt-4o", "temperature": 0.2,
                                       "max_tokens": None},
                                      ["tool_a", " ", "tool_b"])
        assert payload == {
            "name": "My Agent",
            "description": "desc",
            "domain": "finance",
            "config": {
                "llm_params": {"model": "gpt-4o", "temperature": 0.2},
                "tools": ["tool_a", "tool_b"],
                "crewai_config": {},
            },
        }

    def test_blank_description_and_domain_become_none(self):
        from ui.pages.builder import build_agent_payload

        payload = build_agent_payload("A", "  ", "  ", {}, [])
        assert payload["description"] is None
        assert payload["domain"] is None


class TestCreateAgent:
    def test_posts_to_api_agents_and_returns_agent(self):
        from ui.pages.builder import create_agent

        seen = {}

        def handler(request):
            seen["path"] = request.url.path
            seen["body"] = json.loads(request.content)
            return httpx.Response(201, json=CREATED_AGENT)

        client = make_client(handler)
        agent, error = create_agent(client, "My Analyst", "Portfolio helper",
                                    "finance", {"model": "gpt-4o"}, ["t"])
        assert error is None
        assert agent["id"] == "agent-1"
        assert seen["path"] == "/api/agents/"
        assert seen["body"]["name"] == "My Analyst"
        assert seen["body"]["config"]["tools"] == ["t"]

    def test_keeps_template_crewai_config(self):
        from ui.pages.builder import create_agent

        seen = {}

        def handler(request):
            seen["body"] = json.loads(request.content)
            return httpx.Response(201, json=CREATED_AGENT)

        client = make_client(handler)
        create_agent(client, "A", None, "finance", {"model": "gpt-4o"}, [],
                     template=TEMPLATE)
        assert seen["body"]["config"]["crewai_config"] == TEMPLATE["config"]["crewai_config"]

    def test_invalid_name_short_circuits_without_api_call(self):
        from ui.pages.builder import create_agent

        def handler(request):
            raise AssertionError("API must not be called for invalid input")

        agent, error = create_agent(make_client(handler), "", None, None, {}, [])
        assert agent is None
        assert isinstance(error, list)
        assert "Agent name is required." in error

    def test_api_error_is_returned_as_message(self):
        from ui.pages.builder import create_agent

        def handler(request):
            return httpx.Response(400, json={"detail": "Invalid agent config"})

        agent, error = create_agent(make_client(handler), "A", None, None, {}, [])
        assert agent is None
        assert isinstance(error, str)
        assert "Invalid agent config" in error


class TestDeployAgent:
    def test_posts_deploy_endpoint(self):
        from ui.pages.builder import deploy_agent

        seen = {}

        def handler(request):
            seen["path"] = request.url.path
            seen["method"] = request.method
            return httpx.Response(200, json={"id": "agent-1", "status": "deployed",
                                             "message": "Agent deployed"})

        response, error = deploy_agent(make_client(handler), CREATED_AGENT)
        assert error is None
        assert response["status"] == "deployed"
        assert seen["path"] == "/api/agents/agent-1/deploy"
        assert seen["method"] == "POST"

    def test_missing_agent_id_is_reported(self):
        from ui.pages.builder import deploy_agent

        def handler(request):
            raise AssertionError("API must not be called without an agent id")

        response, error = deploy_agent(make_client(handler), {})
        assert response is None
        assert error == "No agent to deploy."

    def test_deploy_api_error_is_returned(self):
        from ui.pages.builder import deploy_agent

        def handler(request):
            return httpx.Response(400, json={"detail": "Agent is not in draft status"})

        response, error = deploy_agent(make_client(handler), CREATED_AGENT)
        assert response is None
        assert "not in draft status" in error


class TestPreviewSummary:
    def test_summary_carries_all_shown_fields(self):
        from ui.pages.builder import preview_summary

        summary = preview_summary(
            " My Analyst ", " Portfolio helper ", " finance ", TEMPLATE,
            {"model": "gpt-4o", "temperature": 0.2, "max_tokens": 2048},
            ["portfolio_analysis"],
        )
        assert summary["name"] == "My Analyst"
        assert summary["template"] == "Portfolio Analyser"
        assert summary["category"] == "finance"
        assert summary["model"] == "gpt-4o"
        assert summary["tools"] == ["portfolio_analysis"]
        assert summary["status_after_create"] == "draft"
        assert summary["status_after_deploy"] == "deployed"

    def test_summary_handles_empty_template_and_params(self):
        from ui.pages.builder import preview_summary

        summary = preview_summary("A", "", "", None, {}, [])
        assert summary["template"] == ""
        assert summary["tools"] == []


# ---------------------------------------------------------------------------
# Hard rules
# ---------------------------------------------------------------------------


class TestBuilderHardRules:
    def test_builder_module_does_not_import_backend_internals(self):
        import ast
        import pathlib

        builder = pathlib.Path(__file__).resolve().parent.parent / "ui" / "pages" / "builder.py"
        tree = ast.parse(builder.read_text(encoding="utf-8"))
        forbidden_roots = {"sqlalchemy", "psycopg2", "crewai", "app"}
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
        for module in imported:
            assert module.split(".")[0] not in forbidden_roots, \
                f"builder.py must not import {module}"

    def test_no_api_key_field_in_wizard(self):
        """The single OpenAI key stays server-side — no key input in the UI."""
        import pathlib

        builder = pathlib.Path(__file__).resolve().parent.parent / "ui" / "pages" / "builder.py"
        source = builder.read_text(encoding="utf-8").lower()
        assert "api_key" not in source
        assert "openai_api_key" not in source