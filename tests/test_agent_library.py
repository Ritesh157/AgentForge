"""
Tests for the AgentLibrary service (P5-1).

Covers:
- register(): valid templates, validation errors (empty name, bad config,
  non-dict config, empty/whitespace id), idempotent re-registration
- list_templates(): active only, category filter, official filter, sorting,
  empty registry
- get_template(): found, not found (KeyError), inactive hidden
- get_template_config(): merged with executor defaults
- build_agent_config(): merge of template config with custom overrides
- AgentForgeAgentLibrary singleton exported from app.services
"""

import pytest

from app.models.agent_template import AgentTemplate
from app.services.agent_library import AgentForgeAgentLibrary


# -----------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------


def _tpl(
    template_id="tpl-1",
    name="Portfolio Analyser",
    description="Analyses portfolios",
    category="finance",
    config=None,
    is_official=False,
    is_active=True,
):
    return {
        "id": template_id,
        "name": name,
        "description": description,
        "category": category,
        "config": config if config is not None else {"llm_params": {"temperature": 0.3}, "tools": ["calculator"]},
        "is_official": is_official,
        "is_active": is_active,
    }


@pytest.fixture
def library():
    """A fresh, empty registry for each test."""
    return AgentForgeAgentLibrary()


@pytest.fixture
def filled(library):
    """Registry with a few templates pre-registered."""
    library.register(_tpl(template_id="tpl-a", name="Beta Agent", category="general"))
    library.register(_tpl(template_id="tpl-b", name="Alpha Agent", category="finance", is_official=True))
    library.register(_tpl(template_id="tpl-c", name="Gamma Agent", category="healthcare"))
    library.register(_tpl(template_id="tpl-x", name="Hidden Agent", category="finance", is_active=False))
    return library


# -----------------------------------------------------------------------
# register()
# -----------------------------------------------------------------------


class TestRegister:
    def test_register_stores_template(self, library):
        library.register(_tpl())
        assert library.has("tpl-1")
        assert len(library.list_templates()) == 1

    def test_register_returns_the_template(self, library):
        result = library.register(_tpl())
        assert isinstance(result, AgentTemplate)
        assert result.id == "tpl-1"
        assert result.name == "Portfolio Analyser"
        assert result.category == "finance"
        assert result.is_official is False
        assert result.is_active is True

    def test_register_rejects_empty_id(self, library):
        with pytest.raises(ValueError):
            library.register(_tpl(template_id=""))

    def test_register_rejects_whitespace_id(self, library):
        with pytest.raises(ValueError):
            library.register(_tpl(template_id="   "))

    def test_register_rejects_empty_name(self, library):
        with pytest.raises(ValueError):
            library.register(_tpl(name=""))

    def test_register_rejects_non_dict_config(self, library):
        with pytest.raises(ValueError):
            library.register(_tpl(config="not-a-dict"))

    def test_register_rejects_list_config(self, library):
        with pytest.raises(ValueError):
            library.register(_tpl(config=["a", "b"]))

    def test_register_defaults_missing_fields(self, library):
        library.register({"id": "tpl-min", "name": "Minimal"})
        tpl = library.get_template("tpl-min")
        assert tpl.description is None
        assert tpl.category is None
        assert tpl.config == {}
        assert tpl.is_official is False
        assert tpl.is_active is True

    def test_register_is_idempotent_for_identical_re_registration(self, library):
        first = library.register(_tpl())
        second = library.register(_tpl())
        assert first is second
        assert len(library.list_templates()) == 1

    def test_register_same_id_different_name_raises(self, library):
        library.register(_tpl(name="First Name"))
        with pytest.raises(ValueError):
            library.register(_tpl(name="Second Name"))

    def test_register_clears_created_at_after_commit_like_update(self, library):
        """After storing, created_at must be readable without a DB session."""
        library.register(_tpl())
        tpl = library.get_template("tpl-1")
        assert tpl.created_at is not None


# -----------------------------------------------------------------------
# list_templates()
# -----------------------------------------------------------------------


class TestListTemplates:
    def test_empty_registry_returns_empty_list(self, library):
        assert library.list_templates() == []

    def test_returns_all_active_templates_sorted_by_name(self, filled):
        names = [t.name for t in filled.list_templates()]
        assert names == ["Alpha Agent", "Beta Agent", "Gamma Agent"]

    def test_inactive_templates_are_hidden(self, filled):
        ids = [t.id for t in filled.list_templates()]
        assert "tpl-x" not in ids
        assert all(t.is_active for t in filled.list_templates())

    def test_category_filter(self, filled):
        results = filled.list_templates(category="finance")
        assert [t.name for t in results] == ["Alpha Agent"]

    def test_category_filter_is_case_insensitive(self, filled):
        results = filled.list_templates(category="FINANCE")
        assert [t.name for t in results] == ["Alpha Agent"]

    def test_category_filter_no_match(self, filled):
        assert filled.list_templates(category="nonexistent") == []

    def test_official_only_filter(self, filled):
        results = filled.list_templates(is_official=True)
        assert [t.id for t in results] == ["tpl-b"]

    def test_combined_filters(self, filled):
        results = filled.list_templates(category="healthcare", is_official=True)
        assert results == []


# -----------------------------------------------------------------------
# get_template()
# -----------------------------------------------------------------------


class TestGetTemplate:
    def test_found_by_id(self, filled):
        tpl = filled.get_template("tpl-a")
        assert tpl.name == "Beta Agent"
        assert tpl.category == "general"

    def test_missing_raises_key_error(self, filled):
        with pytest.raises(KeyError):
            filled.get_template("no-such-id")

    def test_inactive_template_is_hidden(self, filled):
        with pytest.raises(KeyError):
            filled.get_template("tpl-x")

    def test_returned_config_is_a_copy(self, filled):
        tpl = filled.get_template("tpl-a")
        tpl.config["injected"] = True
        fresh = filled.get_template("tpl-a")
        assert "injected" not in fresh.config


# -----------------------------------------------------------------------
# get_template_config()
# -----------------------------------------------------------------------


class TestGetTemplateConfig:
    def test_returns_merged_executor_defaults(self, filled):
        cfg = filled.get_template_config("tpl-b")
        assert cfg["llm_params"]["temperature"] == 0.3
        assert cfg["llm_params"]["model"] == "gpt-4o"  # default merged in
        assert cfg["tools"] == ["calculator"]
        assert "crewai_config" in cfg

    def test_missing_raises_key_error(self, filled):
        with pytest.raises(KeyError):
            filled.get_template_config("no-such-id")


# -----------------------------------------------------------------------
# build_agent_config()
# -----------------------------------------------------------------------


class TestBuildAgentConfig:
    def test_custom_overrides_template(self, filled):
        cfg = filled.build_agent_config(
            "tpl-b", custom_config={"llm_params": {"temperature": 0.9}}
        )
        assert cfg["llm_params"]["temperature"] == 0.9
        assert cfg["tools"] == ["calculator"]  # from template

    def test_no_custom_config_equals_get_template_config(self, filled):
        assert filled.build_agent_config("tpl-b") == filled.get_template_config("tpl-b")

    def test_missing_raises_key_error(self, filled):
        with pytest.raises(KeyError):
            filled.build_agent_config("no-such-id", custom_config={"tools": ["x"]})

    def test_custom_config_must_be_dict(self, filled):
        with pytest.raises(ValueError):
            filled.build_agent_config("tpl-b", custom_config=["x"])


# -----------------------------------------------------------------------
# Global singleton
# -----------------------------------------------------------------------


class TestSingleton:
    def test_exported_from_app_services(self):
        from app.services import agent_library

        assert isinstance(agent_library, AgentForgeAgentLibrary)

    def test_services_package_exports_it(self):
        from app.services import AgentLibrary

        assert issubclass(AgentLibrary, AgentForgeAgentLibrary)