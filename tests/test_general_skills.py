"""
Tests for the general (cross-domain) skills (P6-4).

Covers:
- Each skill's structured output: document_qa, data_extraction,
  report_generation, web_search.
- Edge cases: missing/empty input, non-JSON input, no-answer / no-result
  cases, sentence-boundary text.
- register_general_skills(): idempotent registration into the global
  tool registry and resolution by name (AgentExecutor style).
"""

import json

import pytest

from app.skills.general import (
    GENERAL_SKILL_NAMES,
    GENERAL_SKILLS,
    DataExtractionSkill,
    DocumentQASkill,
    ReportGenerationSkill,
    WebSearchSkill,
    register_general_skills,
)
from app.tools.registry import ToolRegistry, tool_registry


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def doc_qa_input():
    return {
        "document": (
            "AgentForge release notes 2.0. AgentForge requires Python 3.11 "
            "or later. Deployment uses Docker Compose on a single host."
        ),
        "question": "What does AgentForge require?",
    }


@pytest.fixture
def extraction_input():
    return {
        "text": (
            "Invoice INV-2026-042 from Acme Corp dated 2026-11-30. "
            "Total amount INR 25,500.00 due by 2026-12-15. "
            "Contact: finance@acme.example"
        ),
        "fields": ["vendor", "total_amount", "due_date", "reference_no"],
    }


@pytest.fixture
def report_input():
    return {
        "title": "Q3 2026 Operations Report",
        "sections": [
            {"heading": "Overview", "content": "Stable quarter, 3 releases."},
            {"heading": "Incidents", "content": "One P2 incident resolved in 40 minutes."},
            {"heading": "", "content": "No heading provided."},
        ],
        "author": "ops-team",
    }


@pytest.fixture
def search_input():
    return {
        "query": "DPDP Act 2025 compliance deadlines",
        "results": [
            {
                "title": "DPDP Rules 2025 overview",
                "url": "https://example.gov/dpdp-rules",
                "snippet": "Most duties start 13 May 2027.",
            },
            {
                "title": "Breach reporting explained",
                "url": "https://example.com/breach",
                "snippet": "Breach notification within 72 hours to the Board.",
            },
            {
                "title": "Unrelated recipe blog",
                "url": "not-a-url",
                "snippet": " pancakes ",
            },
        ],
        "max_results": 2,
    }


# ---------------------------------------------------------------------------
# document_qa
# ---------------------------------------------------------------------------


class TestDocumentQASkill:
    def test_answer_with_evidence(self, doc_qa_input):
        result = DocumentQASkill().execute(doc_qa_input)
        assert result["found"] is True
        assert "Python 3.11" in result["answer"]
        assert len(result["evidence"]) >= 1
        assert "Python 3.11" in result["evidence"][0]

    def test_question_echoed(self, doc_qa_input):
        result = DocumentQASkill().execute(doc_qa_input)
        assert result["question"] == doc_qa_input["question"]

    def test_no_match_returns_not_found(self):
        result = DocumentQASkill().execute(
            {"document": "The sky is blue.", "question": "when launch date"}
        )
        assert result["found"] is False
        assert result["evidence"] == []
        assert "not" in result["answer"].lower()

    def test_stopwords_ignored_in_matching(self):
        result = DocumentQASkill().execute(
            {
                "document": "The quarterly revenue grew by 12 percent.",
                "question": "How much did the revenue grow?",
            }
        )
        assert result["found"] is True

    def test_missing_document_or_question_returns_error(self):
        tool = DocumentQASkill()
        assert "error" in tool.execute({"document": "some text"})
        assert "error" in tool.execute({"question": "what?"})
        assert "error" in tool.execute({})

    def test_empty_document_is_error(self):
        result = DocumentQASkill().execute({"document": "   ", "question": "q"})
        assert "error" in result

    def test_raw_text_input(self):
        result = DocumentQASkill().execute("plain text with no question key")
        assert "error" in result


# ---------------------------------------------------------------------------
# data_extraction
# ---------------------------------------------------------------------------


class TestDataExtractionSkill:
    def test_extracts_requested_fields(self, extraction_input):
        result = DataExtractionSkill().execute(extraction_input)
        values = {f["field"]: f["value"] for f in result["extractions"]}
        assert values["vendor"] == "Acme Corp"
        assert values["due_date"] == "2026-12-15"
        assert values["total_amount"] == "25,500.00"
        assert result["counts"]["found"] == 3
        assert result["counts"]["missing"] == 1

    def test_missing_field_reported_not_invented(self, extraction_input):
        result = DataExtractionSkill().execute(extraction_input)
        missing = result["missing_fields"]
        assert "reference_no" in missing

    def test_field_patterns_override(self):
        result = DataExtractionSkill().execute(
            {
                "text": "Ref ABC12345",
                "fields": ["order_id"],
                "patterns": {"order_id": r"ABC\d+"},
            }
        )
        values = {f["field"]: f["value"] for f in result["extractions"]}
        assert values["order_id"] == "ABC12345"

    def test_empty_fields_list_returns_error(self):
        result = DataExtractionSkill().execute({"text": "any", "fields": []})
        assert "error" in result

    def test_missing_text_returns_error(self):
        result = DataExtractionSkill().execute({"fields": ["a"]})
        assert "error" in result

    def test_no_matches_all_missing(self):
        result = DataExtractionSkill().execute(
            {"text": "nothing relevant here", "fields": ["serial_number"]}
        )
        assert result["missing_fields"] == ["serial_number"]
        assert result["counts"]["found"] == 0


# ---------------------------------------------------------------------------
# report_generation
# ---------------------------------------------------------------------------


class TestReportGenerationSkill:
    def test_markdown_report_structure(self, report_input):
        result = ReportGenerationSkill().execute(report_input)
        md = result["report_markdown"]
        assert md.startswith("# Q3 2026 Operations Report")
        assert "## Overview" in md
        assert "One P2 incident" in md
        assert "Author: ops-team" in md

    def test_unheaded_section_labelled(self, report_input):
        result = ReportGenerationSkill().execute(report_input)
        assert "Section 3" in result["report_markdown"]

    def test_stats_computed(self, report_input):
        result = ReportGenerationSkill().execute(report_input)
        assert result["stats"]["section_count"] == 3
        assert result["stats"]["word_count"] > 10

    def test_empty_sections_returns_error(self):
        result = ReportGenerationSkill().execute({"title": "Empty"})
        assert "error" in result

    def test_missing_title_defaults(self):
        result = ReportGenerationSkill().execute(
            {"sections": [{"heading": "A", "content": "Body text."}]}
        )
        assert "Report" in result["title"]
        assert result["report_markdown"]

    def test_sections_must_be_a_list(self):
        result = ReportGenerationSkill().execute({"sections": "not a list"})
        assert "error" in result


# ---------------------------------------------------------------------------
# web_search
# ---------------------------------------------------------------------------


class TestWebSearchSkill:
    def test_results_filtered_and_ranked(self, search_input):
        result = WebSearchSkill().execute(search_input)
        assert result["offline"] is True
        assert len(result["results"]) == 2
        top = result["results"][0]
        assert top["title"] == "DPDP Rules 2025 overview"
        assert top["rank"] == 1

    def test_invalid_url_result_excluded(self, search_input):
        result = WebSearchSkill().execute(search_input)
        urls = [r["url"] for r in result["results"]]
        assert "not-a-url" not in urls

    def test_offline_note_states_no_network(self, search_input):
        result = WebSearchSkill().execute(search_input)
        assert "no network" in result["note"].lower()

    def test_no_results_returns_empty(self):
        result = WebSearchSkill().execute({"query": "x", "results": []})
        assert result["results"] == []
        assert "error" not in result

    def test_missing_query_returns_error(self):
        result = WebSearchSkill().execute({"results": []})
        assert "error" in result

    def test_missing_results_key_returns_error(self):
        result = WebSearchSkill().execute({"query": "anything"})
        assert "error" in result

    def test_raw_string_input_is_query(self):
        result = WebSearchSkill().execute("just a query string")
        assert result["query"] == "just a query string"
        assert result["results"] == []


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


class TestGeneralSkillRegistration:
    def test_all_four_names_registered_globally(self):
        register_general_skills()
        for name in (
            "document_qa",
            "data_extraction",
            "report_generation",
            "web_search",
        ):
            assert tool_registry.has(name), name

    def test_names_match_skill_classes(self):
        assert sorted(GENERAL_SKILL_NAMES) == sorted(
            cls.model_fields["name"].default for cls in GENERAL_SKILLS
        )

    def test_register_twice_is_idempotent(self):
        register_general_skills()
        register_general_skills()  # no exception

    def test_resolve_from_registry_gives_working_skill(self):
        register_general_skills()
        skills = tool_registry.resolve_tool_names(["document_qa"])
        assert len(skills) == 1
        output = skills[0].run(
            {"document": "Python 3.11 required.", "question": "python?"}
        )
        assert json.loads(output)["found"] is True

    def test_executor_style_config_resolves(self):
        """AgentExecutor resolves config['tools'] via the registry."""
        register_general_skills()
        registry = ToolRegistry()
        for cls in GENERAL_SKILLS:
            registry.register(cls)
        resolved = registry.resolve_tool_names(
            ["report_generation", "unknown_skill"]
        )
        assert len(resolved) == 1
        assert resolved[0].name == "report_generation"

    def test_app_startup_registers_general_skills(self):
        """lifespan startup (register_builtin_skills) registers the skills."""
        from app.main import register_builtin_skills

        register_builtin_skills()
        assert tool_registry.has("document_qa")