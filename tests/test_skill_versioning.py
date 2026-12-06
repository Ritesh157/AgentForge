"""
Tests for skill versioning (P6-5).

Covers:
- BaseSkill.skill_version: class default "1.0.0" plus per-skill override.
- app.skills.registry (skill_registry): register/get/list/validate/resolve
  of version pins in AgentConfig.tools form ("name", "name@version",
  "name@major"); malformed pins raise; unknown names/tools are skipped.
- Versioned pins resolve to the exact class registered for that version.
- Agent CRUD: tools with version pins are validated and normalised
  ("name" -> "name@skill_version"); unknown skill -> 400; malformed
  entry -> 400.
- AgentExecutor resolves version pins from config["tools"].
"""

import pytest

from app.schemas.agent import CreateAgent, UpdateAgent
from app.skills import (
    FINANCE_SKILLS,
    GENERAL_SKILLS,
    HEALTHCARE_SKILLS,
    BaseSkill,
    SkillRegistry,
    SkillVersionMismatch,
    parse_tool_pin,
    skill_registry,
)
from app.skills.finance import PortfolioAnalysisSkill, register_finance_skills
from app.skills.general import register_general_skills
from app.skills.healthcare import register_healthcare_skills


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


class _VersionedSkillA(BaseSkill):
    name: str = "versioned_a"
    description: str = "Test skill version 1"
    skill_version: str = "1.0.0"

    def execute(self, input_data):
        return {"version": "1"}


class _VersionedSkillB(BaseSkill):
    name: str = "versioned_b"
    description: str = "Test skill version 2"
    skill_version: str = "2.1.0"

    def execute(self, input_data):
        return {"version": "2"}


def _make_versioned_skill_a_dup() -> type:
    """A distinct class reusing the name ``versioned_a`` at the SAME version."""

    class _VersionedSkillADup(BaseSkill):
        name: str = "versioned_a"
        description: str = "Duplicate name and version"
        skill_version: str = "1.0.0"

        def execute(self, input_data):
            return {}

    return _VersionedSkillADup


def skill_version_of(cls) -> str:
    """Read a skill class's declared version from its pydantic fields."""
    return cls.__pydantic_fields__["skill_version"].default


@pytest.fixture(autouse=True)
def _register_builtin_skills():
    """Built-in skills are registered for the whole module."""
    register_finance_skills()
    register_healthcare_skills()
    register_general_skills()


@pytest.fixture
def clean_skill_registry():
    """A SkillRegistry containing only the two test skills.

    Built by filtering a snapshot of the global registry, so test order
    cannot leak built-in skills into it.
    """
    snapshot = skill_registry.fork()
    registry = SkillRegistry()
    registry._skills = {
        name: dict(versions)
        for name, versions in snapshot._skills.items()
        if name in ("versioned_a", "versioned_b")
    }
    registry.register(_VersionedSkillA)
    registry.register(_VersionedSkillB)
    return registry


# ---------------------------------------------------------------------------
# parse_tool_pin
# ---------------------------------------------------------------------------


class TestParseToolPin:
    def test_bare_name_gets_default_version(self):
        assert parse_tool_pin("portfolio_analysis") == (
            "portfolio_analysis",
            "1.0.0",
        )

    def test_full_version_pin(self):
        assert parse_tool_pin("risk_assessment@1.2.3") == (
            "risk_assessment",
            "1.2.3",
        )

    def test_major_only_pin(self):
        assert parse_tool_pin("document_qa@2") == ("document_qa", "2")

    @pytest.mark.parametrize(
        "bad_pin",
        [
            "",
            "   ",
            "@1.0.0",
            "skill@",
            "bad skill",
            "skill@1..0",
            "skill@abc",
            123,
            None,
        ],
    )
    def test_malformed_pin_raises(self, bad_pin):
        with pytest.raises(SkillVersionMismatch):
            parse_tool_pin(bad_pin)


# ---------------------------------------------------------------------------
# BaseSkill.skill_version
# ---------------------------------------------------------------------------


class TestBaseSkillVersion:
    def test_default_version_is_1_0_0(self):
        assert skill_version_of(_VersionedSkillA) == "1.0.0"

    def test_class_can_override_version(self):
        assert skill_version_of(_VersionedSkillB) == "2.1.0"

    def test_builtin_skills_have_a_version(self):
        for cls in FINANCE_SKILLS + HEALTHCARE_SKILLS + GENERAL_SKILLS:
            version = skill_version_of(cls)
            assert isinstance(version, str)
            assert version


# ---------------------------------------------------------------------------
# SkillRegistry
# ---------------------------------------------------------------------------


class TestSkillRegistry:
    def test_get_returns_instance_for_matching_version(self, clean_skill_registry):
        tool = clean_skill_registry.get("versioned_a", "1.0.0")
        assert tool.name == "versioned_a"

    def test_get_with_major_pin(self, clean_skill_registry):
        tool = clean_skill_registry.get("versioned_b", "2")
        assert tool.name == "versioned_b"

    def test_get_default_version_resolves(self, clean_skill_registry):
        tool = clean_skill_registry.get("versioned_a")
        assert tool.name == "versioned_a"

    def test_get_unknown_skill_raises(self, clean_skill_registry):
        with pytest.raises(SkillVersionMismatch):
            clean_skill_registry.get("no_such_skill", "1.0.0")

    def test_get_wrong_version_raises(self, clean_skill_registry):
        with pytest.raises(SkillVersionMismatch):
            clean_skill_registry.get("versioned_a", "9.9.9")

    def test_get_wrong_major_raises(self, clean_skill_registry):
        with pytest.raises(SkillVersionMismatch):
            clean_skill_registry.get("versioned_a", "7")

    def test_list_versions(self, clean_skill_registry):
        assert clean_skill_registry.list_versions("versioned_a") == ["1.0.0"]

    def test_list_skill_names(self, clean_skill_registry):
        assert clean_skill_registry.list_skill_names() == [
            "versioned_a",
            "versioned_b",
        ]

    def test_register_same_name_same_version_is_idempotent(self):
        registry = SkillRegistry()
        registry.register(_VersionedSkillA)
        registry.register(_VersionedSkillA)  # no exception

    def test_register_same_name_different_version_is_allowed(self):
        """P6-5: several versions of one skill name can coexist."""
        registry = SkillRegistry()
        registry.register(_VersionedSkillA)  # versioned_a@1.0.0

        class _VersionedSkillA2(BaseSkill):
            name: str = "versioned_a"
            description: str = "Same name, version 2"
            skill_version: str = "2.0.0"

            def execute(self, input_data):
                return {"version": "2"}

        registry.register(_VersionedSkillA2)
        assert registry.list_versions("versioned_a") == ["1.0.0", "2.0.0"]

    def test_register_same_name_same_version_conflicts(self):
        registry = SkillRegistry()
        registry.register(_VersionedSkillA)
        dup_cls = _make_versioned_skill_a_dup()
        assert dup_cls is not _VersionedSkillA
        with pytest.raises(ValueError):
            registry.register(dup_cls)

    def test_validate_ok_for_known_pins(self, clean_skill_registry):
        clean_skill_registry.validate(["versioned_a", "versioned_b@2.1.0"])

    def test_validate_rejects_unknown_skill(self, clean_skill_registry):
        """Unknown skills are rejected at CRUD time (validate is strict)."""
        with pytest.raises(SkillVersionMismatch):
            clean_skill_registry.validate(["no_such_skill"])

    def test_validate_rejects_empty_string(self, clean_skill_registry):
        with pytest.raises(SkillVersionMismatch):
            clean_skill_registry.validate([""])

    def test_validate_rejects_unknown_version(self, clean_skill_registry):
        with pytest.raises(SkillVersionMismatch):
            clean_skill_registry.validate(["versioned_a@9.9.9"])

    def test_resolve_skips_unknown_with_warning(self, clean_skill_registry):
        tools = clean_skill_registry.resolve(
            ["versioned_a", "not_registered", "versioned_b@3"]
        )
        # unknown name and wrong major are skipped, not fatal
        assert [t.name for t in tools] == ["versioned_a"]

    def test_resolve_empty_list(self, clean_skill_registry):
        assert clean_skill_registry.resolve([]) == []


class TestBuiltinRegistry:
    def test_builtins_registered(self):
        assert "portfolio_analysis" in skill_registry.list_skill_names()
        assert "clinical_summarization" in skill_registry.list_skill_names()
        assert "document_qa" in skill_registry.list_skill_names()

    def test_builtin_pin_resolves(self):
        tools = skill_registry.resolve(["portfolio_analysis@1.0.0"])
        assert len(tools) == 1
        assert type(tools[0]) is PortfolioAnalysisSkill

    def test_builtin_wrong_version_raises(self):
        with pytest.raises(SkillVersionMismatch):
            skill_registry.get("portfolio_analysis", "99.0.0")


# ---------------------------------------------------------------------------
# Schema acceptance (pydantic accepts pins as plain strings)
# ---------------------------------------------------------------------------


class TestSchemaAcceptsPins:
    def test_create_agent_schema_accepts_version_pins(self):
        body = CreateAgent(
            name="Pinned Agent",
            config={"tools": ["portfolio_analysis@1.0.0", "risk_assessment"]},
        )
        assert body.config.tools == ["portfolio_analysis@1.0.0", "risk_assessment"]

    def test_update_agent_schema_accepts_pins(self):
        body = UpdateAgent(config={"tools": ["document_qa@2"]})
        assert body.config.tools == ["document_qa@2"]


# ---------------------------------------------------------------------------
# Agent CRUD endpoints
# ---------------------------------------------------------------------------


class TestAgentToolsValidation:
    @pytest.mark.anyio
    async def test_create_agent_with_pinned_tools(self, client, token_a):
        payload = {
            "name": "Pinned Finance Agent",
            "config": {
                "tools": ["portfolio_analysis@1.0.0", "risk_assessment"],
                "crewai_config": {"process": "sequential"},
            },
        }
        resp = await client.post(
            "/api/agents/", json=payload, headers={"Authorization": f"Bearer {token_a}"}
        )
        assert resp.status_code == 201
        tools = resp.json()["config"]["tools"]
        assert "portfolio_analysis@1.0.0" in tools
        # bare name is normalised to an explicit pin at its registered version
        assert "risk_assessment" not in tools
        assert any(t.startswith("risk_assessment@") for t in tools)

    @pytest.mark.anyio
    async def test_create_agent_unknown_skill_rejected_400(self, client, token_a):
        payload = {
            "name": "Bad Skill Agent",
            "config": {"tools": ["not_a_real_skill"]},
        }
        resp = await client.post(
            "/api/agents/", json=payload, headers={"Authorization": f"Bearer {token_a}"}
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_create_agent_wrong_skill_version_rejected_400(self, client, token_a):
        payload = {
            "name": "Wrong Version Agent",
            "config": {"tools": ["portfolio_analysis@99.0.0"]},
        }
        resp = await client.post(
            "/api/agents/", json=payload, headers={"Authorization": f"Bearer {token_a}"}
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_create_agent_malformed_tool_rejected_400(self, client, token_a):
        payload = {
            "name": "Malformed Agent",
            "config": {"tools": ["bad skill", "", "skill@abc"]},
        }
        resp = await client.post(
            "/api/agents/", json=payload, headers={"Authorization": f"Bearer {token_a}"}
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_update_agent_tools_validated(self, client, token_a):
        # create first
        create = await client.post(
            "/api/agents/",
            json={"name": "Update Pins Agent"},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        agent_id = create.json()["id"]

        resp = await client.put(
            f"/api/agents/{agent_id}/",
            json={"config": {"tools": ["clinical_summarization@1.0.0"]}},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 200
        tools = resp.json()["config"]["tools"]
        assert tools == ["clinical_summarization@1.0.0"]

    @pytest.mark.anyio
    async def test_update_agent_unknown_skill_rejected_400(self, client, token_a):
        create = await client.post(
            "/api/agents/",
            json={"name": "Update Bad Agent"},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        agent_id = create.json()["id"]

        resp = await client.put(
            f"/api/agents/{agent_id}/",
            json={"config": {"tools": ["ghost_skill@1.0.0"]}},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 400


# ---------------------------------------------------------------------------
# AgentExecutor resolution
# ---------------------------------------------------------------------------


class TestExecutorResolution:
    def test_executor_resolves_pinned_tools(self, monkeypatch):
        """AgentExecutor.run resolves version pins from config['tools']."""
        from app.services import agent_executor as executor_module

        captured: dict = {}

        class _FakeCrew:
            def __init__(self, agents=None, tasks=None, process=None):
                captured["agents"] = agents

            def kickoff(self, inputs=None):
                class _R:
                    raw = "done"

                return _R()

        class _FakeCrewAgent:
            def __init__(self, **kwargs):
                captured.setdefault("tools", []).append(kwargs.get("tools", []))

        class _FakeCrewTask:
            def __init__(self, **kwargs):
                pass

        monkeypatch.setattr(
            executor_module,
            "_import_crewai_components",
            lambda: (_FakeCrew, _FakeCrewAgent, _FakeCrewTask),
        )
        monkeypatch.setattr(
            "app.services.openai_client.OpenAIClient.get_llm",
            lambda self, **kwargs: object(),
        )

        executor = executor_module.AgentExecutor()
        config = executor.load_config(
            llm_params={"model": "gpt-4o"},
            tools=["portfolio_analysis@1.0.0"],
            crewai_config={
                "roles": [{"role": "Analyst", "goal": "Analyse", "backstory": "x"}],
                "tasks": [{"description": "Do it", "expected_output": "text"}],
            },
        )
        result = executor.run("analyse the portfolio", config)
        assert result.status == "completed"
        # the crew agent received the resolved skill instance
        agent_tools = captured["tools"][0]
        assert len(agent_tools) == 1
        assert agent_tools[0].name == "portfolio_analysis"