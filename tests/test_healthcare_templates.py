"""
Tests for pre-built healthcare agent templates (P5-4).

Covers:
- The two built-in templates exist: clinical summariser and
  drug-interaction checker (ids, names, healthcare category, official
  flag).
- Each template config is well-formed: llm_params, tools list and a
  crewai_config with at least one role and one task.
- No template ships an API key (hard rule: single global key).
- Healthcare templates mandate synthetic data and PHI masking (hard
  rules: synthetic patient data only; identifiers masked before any
  LLM call).
- seed_healthcare_templates() registers both into a library and is
  idempotent (safe to call on every startup).
- GET /api/library/ exposes the seeded templates via the real global
  registry.
"""

import pytest

from app.main import app
from app.services.agent_library import AgentForgeAgentLibrary
from app.services.agent_library import agent_library as global_library
from app.templates.healthcare import (
    CLINICAL_SUMMARISER,
    DRUG_INTERACTION_CHECKER,
    HEALTHCARE_TEMPLATE_IDS,
    seed_healthcare_templates,
)


# -----------------------------------------------------------------------
# Template definitions
# -----------------------------------------------------------------------


class TestHealthcareTemplateDefinitions:
    """The two built-in template dicts are well-formed."""

    @pytest.mark.parametrize(
        "tpl",
        [CLINICAL_SUMMARISER, DRUG_INTERACTION_CHECKER],
        ids=["summariser", "drug-interaction"],
    )
    def test_required_fields(self, tpl):
        assert tpl["id"] and isinstance(tpl["id"], str)
        assert tpl["name"] and isinstance(tpl["name"], str)
        assert tpl["description"]
        assert tpl["category"] == "healthcare"
        assert tpl["is_official"] is True
        assert tpl["is_active"] is True

    def test_ids_unique_and_complete(self):
        ids = [CLINICAL_SUMMARISER["id"], DRUG_INTERACTION_CHECKER["id"]]
        assert len(set(ids)) == 2
        assert set(ids) == set(HEALTHCARE_TEMPLATE_IDS)

    @pytest.mark.parametrize(
        "tpl",
        [CLINICAL_SUMMARISER, DRUG_INTERACTION_CHECKER],
        ids=["summariser", "drug-interaction"],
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
        [CLINICAL_SUMMARISER, DRUG_INTERACTION_CHECKER],
        ids=["summariser", "drug-interaction"],
    )
    def test_role_and_task_fields(self, tpl):
        crew = tpl["config"]["crewai_config"]
        for role in crew["roles"]:
            assert role.get("role") and role.get("goal")
        for task in crew["tasks"]:
            assert task.get("description") and task.get("expected_output")

    def test_domain_specific_content(self):
        """Each template mentions its own subject in the role/task text."""
        summariser_text = str(CLINICAL_SUMMARISER)
        assert "clinical" in summariser_text.lower()
        drug_text = str(DRUG_INTERACTION_CHECKER)
        assert "drug" in drug_text.lower()
        assert "interaction" in drug_text.lower()

    @pytest.mark.parametrize(
        "tpl",
        [CLINICAL_SUMMARISER, DRUG_INTERACTION_CHECKER],
        ids=["summariser", "drug-interaction"],
    )
    def test_phi_masking_and_synthetic_data_required(self, tpl):
        """Hard rules: synthetic data only; identifiers masked before LLM."""
        text = str(tpl["config"]).lower()
        assert "synthetic" in text
        assert "phi" in text or "identifiers" in text


# -----------------------------------------------------------------------
# Seeding
# -----------------------------------------------------------------------


class TestSeedHealthcareTemplates:
    """seed_healthcare_templates registers the built-ins into a library."""

    def test_seeds_two_templates(self):
        lib = AgentForgeAgentLibrary()
        seeded = seed_healthcare_templates(lib)
        assert sorted(seeded) == sorted(HEALTHCARE_TEMPLATE_IDS)
        templates = lib.list_templates()
        assert len(templates) == 2
        assert all(t.is_official for t in templates)
        assert all(t.category == "healthcare" for t in templates)

    def test_seeding_is_idempotent(self):
        lib = AgentForgeAgentLibrary()
        seed_healthcare_templates(lib)
        # Second call must not raise and must not duplicate.
        seed_healthcare_templates(lib)
        assert len(lib.list_templates()) == 2

    def test_seeded_template_config_is_usable(self):
        lib = AgentForgeAgentLibrary()
        seed_healthcare_templates(lib)
        tpl = lib.get_template(DRUG_INTERACTION_CHECKER["id"])
        config = lib.get_template_config(tpl.id)
        assert config["llm_params"]
        assert config["tools"] == DRUG_INTERACTION_CHECKER["config"]["tools"]
        assert config["crewai_config"]["roles"]
        assert config["crewai_config"]["tasks"]

    def test_build_agent_config_from_template_with_custom(self):
        lib = AgentForgeAgentLibrary()
        seed_healthcare_templates(lib)
        config = lib.build_agent_config(
            CLINICAL_SUMMARISER["id"], {"llm_params": {"temperature": 0.1}}
        )
        assert config["llm_params"]["temperature"] == 0.1
        assert config["crewai_config"]["roles"]

    def test_healthcare_and_finance_coexist(self):
        lib = AgentForgeAgentLibrary()
        from app.templates.finance import seed_finance_templates

        seed_finance_templates(lib)
        seed_healthcare_templates(lib)
        assert len(lib.list_templates()) == 5
        assert len(lib.list_templates(category="healthcare")) == 2
        assert len(lib.list_templates(category="finance")) == 3


# -----------------------------------------------------------------------
# REST exposure via the global registry
# -----------------------------------------------------------------------


class TestHealthcareTemplatesAPI:
    """The global library exposes the seeded healthcare templates."""

    def test_global_library_contains_healthcare_templates(self):
        from app.main import seed_builtin_templates

        seed_builtin_templates()
        for tpl_id in HEALTHCARE_TEMPLATE_IDS:
            assert global_library.has(tpl_id)

    @pytest.mark.anyio
    async def test_list_library_shows_healthcare_templates(
        self, client, token_a
    ):
        from app.main import seed_builtin_templates

        seed_builtin_templates()
        resp = await client.get(
            "/api/library/?category=healthcare&is_official=true",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 200
        data = resp.json()
        ids = {t["id"] for t in data["templates"]}
        assert set(HEALTHCARE_TEMPLATE_IDS) <= ids

    @pytest.mark.anyio
    async def test_get_healthcare_template_detail(self, client, token_a):
        from app.main import seed_builtin_templates

        seed_builtin_templates()
        resp = await client.get(
            f"/api/library/{CLINICAL_SUMMARISER['id']}/",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 200
        tpl = resp.json()
        assert tpl["name"] == CLINICAL_SUMMARISER["name"]
        assert tpl["is_official"] is True
        assert tpl["config"]["crewai_config"]["roles"]