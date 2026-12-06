"""
Tests for the finance domain skills (P6-2).

Covers:
- Each skill's structured output: portfolio_analysis, risk_assessment,
  financial_reporting, market_research.
- BaseSkill behaviour: JSON/dict/raw input parsing, empty input, PHI
  masking of input, JSON-string serialisation.
- register_finance_skills(): idempotent registration into the global
  tool registry and resolution by AgentExecutor-style name lookup.
"""

import json

import pytest

from app.skills.finance import (
    FINANCE_SKILL_NAMES,
    FINANCE_SKILLS,
    FinancialReportingSkill,
    MarketResearchSkill,
    PortfolioAnalysisSkill,
    RiskAssessmentSkill,
    register_finance_skills,
)
from app.tools.registry import ToolRegistry, tool_registry


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def portfolio_input():
    return {
        "holdings": [
            {"name": "INFY", "asset_class": "equity", "value": 60},
            {"name": "TSLA", "asset_class": "equity", "value": 20},
            {"name": "GILT2031", "asset_class": "bond", "value": 20},
        ],
        "portfolio_return_pct": 12.0,
        "benchmark_return_pct": 9.0,
    }


@pytest.fixture
def risk_input():
    return {
        "exposures": [
            {
                "type": "market",
                "description": "Large-cap equity beta",
                "amount": 50000,
                "pct_of_portfolio": 50,
            },
            {
                "type": "credit",
                "description": "Single corporate bond issuer",
                "amount": 12000,
                "pct_of_portfolio": 12,
            },
            {
                "type": "liquidity",
                "description": "Small-cap position",
                "amount": 3000,
                "pct_of_portfolio": 3,
            },
        ]
    }


@pytest.fixture
def reporting_input():
    return {
        "entity": "Acme Ltd",
        "period": "Q3 2026",
        "line_items": [
            {"label": "Revenue", "amount": 1_000_000},
            {"label": "Operating cost", "amount": -600_000},
            {"label": "Marketing", "amount": ""},
        ],
        "notes": "Costs up on marketing push.",
    }


@pytest.fixture
def market_input():
    return {
        "date": "2026-12-06",
        "indices": [
            {"name": "NIFTY50", "change_pct": 1.4},
            {"name": "SENSEX", "change_pct": 1.1},
            {"name": "NASDAQ", "change_pct": -0.4},
        ],
        "sectors": [
            {"name": "IT", "trend": "up", "note": "Strong earnings"},
            {"name": "Banking", "trend": "flat", "note": ""},
        ],
    }


# ---------------------------------------------------------------------------
# portfolio_analysis
# ---------------------------------------------------------------------------


class TestPortfolioAnalysisSkill:
    def test_allocation_and_totals(self, portfolio_input):
        result = PortfolioAnalysisSkill().execute(portfolio_input)
        assert result["total_value"] == 100.0
        weights = {h["name"]: h["weight_pct"] for h in result["allocation"]}
        assert weights == {"INFY": 60.0, "TSLA": 20.0, "GILT2031": 20.0}

    def test_allocation_by_asset_class(self, portfolio_input):
        result = PortfolioAnalysisSkill().execute(portfolio_input)
        assert result["allocation_by_asset_class"] == {
            "equity": 80.0,
            "bond": 20.0,
        }

    def test_concentration_warning_and_largest_holding(self, portfolio_input):
        result = PortfolioAnalysisSkill().execute(portfolio_input)
        assert result["largest_holding"] == {"name": "INFY", "weight_pct": 60.0}
        assert len(result["concentration_warnings"]) == 1
        assert "INFY" in result["concentration_warnings"][0]

    def test_no_concentration_warning_below_threshold(self):
        tool = PortfolioAnalysisSkill()
        result = tool.execute(
            {
                "holdings": [
                    {"name": "A", "asset_class": "equity", "value": 20},
                    {"name": "B", "asset_class": "equity", "value": 20},
                    {"name": "C", "asset_class": "equity", "value": 20},
                    {"name": "D", "asset_class": "bond", "value": 20},
                    {"name": "E", "asset_class": "bond", "value": 20},
                ]
            }
        )
        assert result["concentration_warnings"] == []

    def test_benchmark_performance(self, portfolio_input):
        result = PortfolioAnalysisSkill().execute(portfolio_input)
        assert result["performance"]["alpha_pct"] == 3.0
        assert result["performance"]["verdict"] == "outperformed"

    def test_performance_underperformed(self):
        result = PortfolioAnalysisSkill().execute(
            {
                "holdings": [{"name": "A", "asset_class": "equity", "value": 100}],
                "portfolio_return_pct": 2.0,
                "benchmark_return_pct": 5.0,
            }
        )
        assert result["performance"]["verdict"] == "underperformed"

    def test_missing_holdings_returns_error(self):
        result = PortfolioAnalysisSkill().execute({})
        assert "error" in result

    def test_zero_value_holdings_returns_error(self):
        result = PortfolioAnalysisSkill().execute(
            {"holdings": [{"name": "A", "asset_class": "equity", "value": 0}]}
        )
        assert "error" in result

    def test_weights_accepted_as_fallback(self):
        result = PortfolioAnalysisSkill().execute(
            {
                "holdings": [
                    {"name": "A", "asset_class": "equity", "weight": 70},
                    {"name": "B", "asset_class": "bond", "weight": 30},
                ]
            }
        )
        assert result["total_value"] == 100.0
        assert result["largest_holding"]["name"] == "A"

    def test_diversification_score_even_vs_single(self):
        even = PortfolioAnalysisSkill().execute(
            {
                "holdings": [
                    {"name": f"H{i}", "asset_class": "equity", "value": 25}
                    for i in range(4)
                ]
            }
        )
        single = PortfolioAnalysisSkill().execute(
            {"holdings": [{"name": "X", "asset_class": "equity", "value": 100}]}
        )
        assert even["diversification_score"] > single["diversification_score"]


# ---------------------------------------------------------------------------
# risk_assessment
# ---------------------------------------------------------------------------


class TestRiskAssessmentSkill:
    def test_severity_ratings(self, risk_input):
        result = RiskAssessmentSkill().execute(risk_input)
        severities = {r["type"]: r["severity"] for r in result["risks"]}
        assert severities == {
            "market": "high",
            "credit": "medium",
            "liquidity": "low",
        }

    def test_overall_severity_and_counts(self, risk_input):
        result = RiskAssessmentSkill().execute(risk_input)
        summary = result["summary"]
        assert summary["overall_severity"] == "high"
        assert summary["by_severity"] == {"high": 1, "medium": 1, "low": 1}
        assert summary["total_risks"] == 3

    def test_mitigations_present(self, risk_input):
        result = RiskAssessmentSkill().execute(risk_input)
        for risk in result["risks"]:
            assert risk["mitigation"], risk["type"]

    def test_unknown_risk_type(self):
        result = RiskAssessmentSkill().execute(
            {"exposures": [{"type": "weather", "pct_of_portfolio": 5}]}
        )
        assert result["risks"][0]["type"] == "unknown"
        assert result["risks"][0]["mitigation"] is None

    def test_missing_exposures_returns_error(self):
        result = RiskAssessmentSkill().execute({"foo": 1})
        assert "error" in result

    def test_boundary_thresholds(self):
        tool = RiskAssessmentSkill()
        result = tool.execute(
            {
                "exposures": [
                    {"type": "market", "pct_of_portfolio": 20},  # high edge
                    {"type": "credit", "pct_of_portfolio": 10},  # medium edge
                    {"type": "liquidity", "pct_of_portfolio": 9.9},
                ]
            }
        )
        severities = [r["severity"] for r in result["risks"]]
        assert severities == ["high", "medium", "low"]


# ---------------------------------------------------------------------------
# financial_reporting
# ---------------------------------------------------------------------------


class TestFinancialReportingSkill:
    def test_totals_exclude_missing_amounts(self, reporting_input):
        result = FinancialReportingSkill().execute(reporting_input)
        assert result["totals"]["total"] == 400_000.0
        assert result["totals"]["line_item_count"] == 2

    def test_data_gaps_reported_not_invented(self, reporting_input):
        result = FinancialReportingSkill().execute(reporting_input)
        assert result["data_gaps"]["missing_amounts"] == ["Marketing"]
        assert "not invented" in result["data_gaps"]["note"]

    def test_sections_and_metadata(self, reporting_input):
        result = FinancialReportingSkill().execute(reporting_input)
        assert result["entity"] == "Acme Ltd"
        assert result["period"] == "Q3 2026"
        assert "Acme Ltd" in result["sections"]["executive_summary"]
        assert len(result["sections"]["findings"]) == 2
        assert result["sections"]["conclusions"] == "Costs up on marketing push."

    def test_default_conclusions_when_no_notes(self):
        result = FinancialReportingSkill().execute(
            {"line_items": [{"label": "Revenue", "amount": 10}]}
        )
        assert "no analyst notes" in result["sections"]["conclusions"]
        assert "data_gaps" not in result

    def test_missing_line_items_returns_error(self):
        result = FinancialReportingSkill().execute({})
        assert "error" in result

    def test_largest_item_by_magnitude(self):
        result = FinancialReportingSkill().execute(
            {
                "line_items": [
                    {"label": "Revenue", "amount": 100},
                    {"label": "Cost", "amount": -900},
                ]
            }
        )
        assert result["totals"]["largest_item"]["label"] == "Cost"


# ---------------------------------------------------------------------------
# market_research
# ---------------------------------------------------------------------------


class TestMarketResearchSkill:
    def test_indices_and_sentiment(self, market_input):
        result = MarketResearchSkill().execute(market_input)
        assert result["sentiment"]["advances"] == 2
        assert result["sentiment"]["declines"] == 1
        assert result["sentiment"]["overall"] == "positive"

    def test_notable_movers_threshold(self, market_input):
        result = MarketResearchSkill().execute(market_input)
        movers = [i["name"] for i in result["notable_movers"]]
        assert movers == ["NIFTY50", "SENSEX"]  # NASDAQ -0.4 below threshold

    def test_sentiment_negative_and_neutral(self):
        tool = MarketResearchSkill()
        neg = tool.execute(
            {"indices": [{"name": "X", "change_pct": -2.0}]}
        )
        assert neg["sentiment"]["overall"] == "negative"
        flat = tool.execute(
            {"indices": [{"name": "X", "change_pct": 0.0}]}
        )
        assert flat["sentiment"]["overall"] == "neutral"

    def test_sectors_passed_through(self, market_input):
        result = MarketResearchSkill().execute(market_input)
        assert result["sector_trends"][0] == {
            "name": "IT",
            "trend": "up",
            "note": "Strong earnings",
        }

    def test_no_data_returns_error(self):
        result = MarketResearchSkill().execute({"date": "2026-12-06"})
        assert "error" in result


# ---------------------------------------------------------------------------
# BaseSkill behaviour (via a finance skill's LangChain entry point)
# ---------------------------------------------------------------------------


class TestSkillBaseBehaviour:
    def test_run_with_json_string(self, portfolio_input):
        tool = PortfolioAnalysisSkill()
        output = tool.run(json.dumps(portfolio_input))
        parsed = json.loads(output)
        assert parsed["total_value"] == 100.0

    def test_run_with_dict_input(self, portfolio_input):
        output = PortfolioAnalysisSkill().run(portfolio_input)
        assert json.loads(output)["total_value"] == 100.0

    def test_run_masks_phi_in_string_input(self):
        tool = PortfolioAnalysisSkill()
        payload = json.dumps(
            {
                "holdings": [
                    {
                        "name": "INFY",
                        "asset_class": "equity",
                        "value": 100,
                        "owner": "priya sharma",
                        "phone": "9876543210",
                    }
                ]
            }
        )
        output = tool.run(payload)
        parsed = json.loads(output)
        # The skill executed and returned structured output...
        assert parsed["total_value"] == 100.0
        # ...and the raw PHI never appears in the tool output.
        assert "priya sharma" not in output
        assert "9876543210" not in output

    def test_non_json_string_wrapped_as_raw_input(self):
        result = PortfolioAnalysisSkill().execute("not json at all")
        assert "error" in result  # raw_input has no holdings

    def test_empty_input_returns_error(self):
        result = PortfolioAnalysisSkill().execute("")
        assert "error" in result


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


class TestFinanceSkillRegistration:
    def test_all_four_names_registered_globally(self):
        register_finance_skills()
        for name in (
            "portfolio_analysis",
            "risk_assessment",
            "financial_reporting",
            "market_research",
        ):
            assert tool_registry.has(name), name

    def test_names_match_skill_classes(self):
        assert sorted(FINANCE_SKILL_NAMES) == sorted(
            cls.model_fields["name"].default for cls in FINANCE_SKILLS
        )

    def test_register_twice_is_idempotent(self):
        register_finance_skills()
        register_finance_skills()  # no exception

    def test_resolve_from_registry_gives_working_skill(self):
        register_finance_skills()
        skills = tool_registry.resolve_tool_names(["risk_assessment"])
        assert len(skills) == 1
        output = skills[0].run(
            {"exposures": [{"type": "market", "pct_of_portfolio": 25}]}
        )
        assert json.loads(output)["summary"]["overall_severity"] == "high"

    def test_executor_style_config_resolves(self):
        """AgentExecutor resolves config['tools'] via the registry."""
        register_finance_skills()
        registry = ToolRegistry()
        for cls in FINANCE_SKILLS:
            registry.register(cls)
        resolved = registry.resolve_tool_names(
            ["portfolio_analysis", "unknown_skill"]
        )
        assert len(resolved) == 1
        assert resolved[0].name == "portfolio_analysis"

    def test_app_startup_registers_finance_skills(self):
        """lifespan startup (register_builtin_skills) registers the skills."""
        from app.main import register_builtin_skills

        register_builtin_skills()
        assert tool_registry.has("portfolio_analysis")