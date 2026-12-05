"""
Tests for pre-built finance agent templates (P5-3).

Covers:
- The three built-in templates exist: portfolio analyser, risk assessor,
  report generator (ids, names, finance category, official flag).
- Each template config is well-formed: llm_params, tools list and a
  crewai_config with at least one role and one task.
- No template ships an API key (hard rule: single global key).
- seed_finance_templates() registers all three into a library and is
  idempotent (safe to call on every startup).
- GET /api/library/ exposes the seeded templates via the real global
  registry; unknown ids still 404.
"""

import pytest

from app.main import app
from app.services.agent_library import AgentForgeAgentLibrary
from app.services.agent_library import agent_library as global_library
from app.templates.finance import (
    FINANCE_TEMPLATE_IDS,
    PORTFOLIO_ANALYSER,
    RISK_ASSESSOR,
    REPORT_GENERATOR,
    seed_finance_templates,
)


# -----------------------------------------------------------------------
# Template definitions
# -----------------------------------------------------------------------


class TestFinanceTemplateDefinitions:
    """The three built-in template dicts are well-formed."""

    @pytest.mark.parametrize(
        "tpl",
        [PORTFOLIO_ANALYSER, RISK_ASSESSOR, REPORT_GENERATOR],
        ids=["portfolio", "risk", "report"],
    )
    def test_required_fields(self, tpl):
        assert tpl["id"] and isinstance(tpl["id"], str)
        assert tpl["name"] and isinstance(tpl["name"], str)
        assert tpl["description"]
        assert tpl["category"] == "finance"
        assert tpl["is_official"] is True
        assert tpl["is_active"] is True

    def test_ids_unique_and_complete(self):
        ids = [PORTFOLIO_ANALYSER["id"], RISK_ASSESSOR["id"], REPORT_GENERATOR["id"]]
        assert len(set(ids)) == 3
        assert set(ids) == set(FINANCE_TEMPLATE_IDS)

    @pytest.mark.parametrize(
        "tpl",
        [PORTFOLIO_ANALYSER, RISK_ASSESSOR, REPORT_GENERATOR],
        ids=["portfolio", "risk", "report"],
    )
    def test_config_shape(self, tpl):
        config = tpl["config"]
        assert isinstance(config, dict)
        # llm_params: dict without any API key
        llm = config["llm_params"]
        assert isinstance(llm, dict)
        assert "api_key" not in llm
        assert "openai_api_key" not in llm
        if "temperature" in llm:
            assert isinstance(llm["temperature"], (int, float))
            assert 0 <= llm["temperature"] <= 2
        # tools: list of strings
        tools = config["tools"]
        assert isinstance(tools, list)
        assert all(isinstance(t, str) for t in tools)
        # crewai_config: sequential crew with roles and tasks
        crew = config["crewai_config"]
        assert crew.get("process") == "sequential"
        assert len(crew.get("roles", [])) >= 1
        assert len(crew.get("tasks", [])) >= 1

    @pytest.mark.parametrize(
        "tpl",
        [PORTFOLIO_ANALYSER, RISK_ASSESSOR, REPORT_GENERATOR],
        ids=["portfolio", "risk", "report"],
    )
    def test_role_and_task_fields(self, tpl):
        crew = tpl["config"]["crewai_config"]
        for role in crew["roles"]:
            assert role.get("role") and role.get("goal")
        for task in crew["tasks"]:
            assert task.get("description") and task.get("expected_output")

    def test_domain_specific_content(self):
        """Each template mentions its own subject in the role/task text."""
        portfolio_text = str(PORTFOLIO_ANALYSER)
        assert "portfolio" in portfolio_text.lower()
        risk_text = str(RISK_ASSESSOR)
        assert "risk" in risk_text.lower()
        report_text = str(REPORT_GENERATOR)
        assert "report" in report_text.lower()


# -----------------------------------------------------------------------
# Seeding
# -----------------------------------------------------------------------


class TestSeedFinanceTemplates:
    """seed_finance_templates registers the built-ins into a library."""

    def test_seeds_three_templates(self):
        lib = AgentForgeAgentLibrary()
        seeded = seed_finance_templates(lib)
        assert sorted(seeded) == sorted(FINANCE_TEMPLATE_IDS)
        templates = lib.list_templates()
        assert len(templates) == 3
        assert all(t.is_official for t in templates)
        assert all(t.category == "finance" for t in templates)

    def test_seeding_is_idempotent(self):
        lib = AgentForgeAgentLibrary()
        seed_finance_templates(lib)
        # Second call must not raise and must not duplicate.
        seed_finance_templates(lib)
        assert len(lib.list_templates()) == 3

    def test_seeded_template_config_is_usable(self):
        lib = AgentForgeAgentLibrary()
        seed_finance_templates(lib)
        tpl = lib.get_template(PORTFOLIO_ANALYSER["id"])
        config = lib.get_template_config(tpl.id)
        assert config["llm_params"]
        assert config["tools"] == PORTFOLIO_ANALYSER["config"]["tools"]
        assert config["crewai_config"]["roles"]
        assert config["crewai_config"]["tasks"]

    def test_build_agent_config_from_template_with_custom(self):
        lib = AgentForgeAgentLibrary()
        seed_finance_templates(lib)
        config = lib.build_agent_config(
            RISK_ASSESSOR["id"], {"llm_params": {"temperature": 0.1}}
        )
        assert config["llm_params"]["temperature"] == 0.1
        assert config["crewai_config"]["roles"]


# -----------------------------------------------------------------------
# REST exposure via the global registry
# -----------------------------------------------------------------------


class TestFinanceTemplatesAPI:
    """The global library exposes the seeded finance templates."""

    def test_global_library_contains_finance_templates(self):
        from app.main import seed_builtin_templates

        seed_builtin_templates()
        for tpl_id in FINANCE_TEMPLATE_IDS:
            assert global_library.has(tpl_id)

    @pytest.mark.anyio
    async def test_list_library_shows_finance_templates(
        self, client, token_a
    ):
        from app.main import seed_builtin_templates

        seed_builtin_templates()
        resp = await client.get(
            "/api/library/?category=finance&is_official=true",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        ids = {t["id"] for t in data["templates"]}
        assert set(FINANCE_TEMPLATE_IDS) <= ids

    @pytest.mark.anyio
    async def test_get_finance_template_detail(self, client, token_a):
        from app.main import seed_builtin_templates

        seed_builtin_templates()
        resp = await client.get(
            f"/api/library/{PORTFOLIO_ANALYSER['id']}/",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 200
        tpl = resp.json()
        assert tpl["name"] == PORTFOLIO_ANALYSER["name"]
        assert tpl["is_official"] is True
        assert tpl["config"]["crewai_config"]["roles"]

    @pytest.mark.anyio
    async def test_unknown_template_still_404(self, client, token_a):
        resp = await client.get(
            "/api/library/does-not-exist/",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 404