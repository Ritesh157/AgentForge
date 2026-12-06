"""
AgentForge — Finance Skills (P6-2)

Four domain skills for the finance domain:

- ``portfolio_analysis``   — allocation, concentration and performance.
- ``risk_assessment``      — market/credit/liquidity exposure with ratings.
- ``financial_reporting``  — structured report generation from raw data.
- ``market_research``      — market overview, trends and sentiment.

Each skill is deterministic and offline (no network, no LLM call): it
parses the JSON input an agent hands it and returns a structured dict.
The agent's CrewAI crew reasons over that structured output with the LLM.

Skills are registered into the global ``tool_registry`` by
:func:`register_finance_skills` so :class:`AgentExecutor` can resolve
them by name from ``AgentConfig.tools``.

Hard rules honoured here:
- No API keys, no network calls in skill code.
- Finance data only; the base class masks any PHI that slips in.
"""

from __future__ import annotations

import logging
from typing import Any

from .base_skill import BaseSkill

logger = logging.getLogger("agentforge.skills.finance")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _as_list(value: Any) -> list[Any]:
    """Return *value* as a list (empty list for None/invalid)."""
    if isinstance(value, list):
        return value
    return []


def _as_float(value: Any, default: float = 0.0) -> float:
    """Best-effort float conversion."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _round(value: float, digits: int = 2) -> float:
    """Round to *digits*, normalising -0.0 to 0.0."""
    result = round(value, digits)
    return 0.0 if result == 0 else result


# ---------------------------------------------------------------------------
# portfolio_analysis
# ---------------------------------------------------------------------------


class PortfolioAnalysisSkill(BaseSkill):
    """Analyses an investment portfolio: allocation, concentration,
    diversification and performance versus a benchmark."""

    name: str = "portfolio_analysis"
    description: str = (
        "Analyses portfolio data (holdings with asset_class and value or "
        "weight) and returns allocation percentages, concentration risk, "
        "a diversification score and benchmark comparison. Input: JSON "
        "with 'holdings' (list of {name, asset_class, value}), optional "
        "'benchmark_return_pct' and 'portfolio_return_pct'."
    )
    domain: str = "finance"
    tags: list[str] = ["finance", "portfolio", "analysis"]

    #: Holdings above this weight are flagged as concentrated.
    CONCENTRATION_THRESHOLD_PCT: float = 25.0

    def execute(self, input_data: Any) -> dict[str, Any]:
        data = self._to_dict(input_data)
        holdings = _as_list(data.get("holdings"))
        if not holdings:
            return {
                "skill": self.name,
                "error": "No holdings provided; input must contain a "
                "'holdings' list.",
            }

        total = 0.0
        rows: list[dict[str, Any]] = []
        for h in holdings:
            if not isinstance(h, dict):
                continue
            value = _as_float(h.get("value"))
            weight = _as_float(h.get("weight"))
            amount = value if value > 0 else weight
            rows.append(
                {
                    "name": str(h.get("name", "unknown")),
                    "asset_class": str(h.get("asset_class", "unknown")),
                    "value": _round(amount),
                }
            )
            total += amount

        if total <= 0:
            return {
                "skill": self.name,
                "error": "Holdings carry no positive value or weight.",
            }

        by_class: dict[str, float] = {}
        allocation: list[dict[str, Any]] = []
        for row in rows:
            pct = _round(row["value"] / total * 100.0)
            row["weight_pct"] = pct
            allocation.append(row)
            by_class[row["asset_class"]] = _round(
                by_class.get(row["asset_class"], 0.0) + pct, 2
            )

        top = max(allocation, key=lambda r: r["weight_pct"])
        concentration_flags = [
            r for r in allocation
            if r["weight_pct"] > self.CONCENTRATION_THRESHOLD_PCT
        ]
        # Herfindahl-style diversification score: 0 (single holding) to
        # 100 (perfectly even spread across holdings).
        hhi = sum((r["weight_pct"] / 100.0) ** 2 for r in allocation)
        diversification_score = _round((1.0 - hhi) / max(1.0 - 1.0 / len(allocation), 1e-9) * 100.0) if len(allocation) > 1 else 0.0

        result: dict[str, Any] = {
            "skill": self.name,
            "total_value": _round(total),
            "allocation": allocation,
            "allocation_by_asset_class": by_class,
            "largest_holding": {
                "name": top["name"],
                "weight_pct": top["weight_pct"],
            },
            "diversification_score": diversification_score,
            "concentration_warnings": [
                f"{r['name']} is {r['weight_pct']}% of the portfolio "
                f"(threshold {self.CONCENTRATION_THRESHOLD_PCT}%)."
                for r in concentration_flags
            ],
        }

        if "benchmark_return_pct" in data or "portfolio_return_pct" in data:
            port_ret = _as_float(data.get("portfolio_return_pct"))
            bench_ret = _as_float(data.get("benchmark_return_pct"))
            alpha = _round(port_ret - bench_ret)
            result["performance"] = {
                "portfolio_return_pct": _round(port_ret),
                "benchmark_return_pct": _round(bench_ret),
                "alpha_pct": alpha,
                "verdict": "outperformed" if alpha > 0 else (
                    "underperformed" if alpha < 0 else "matched benchmark"
                ),
            }
        return result


# ---------------------------------------------------------------------------
# risk_assessment
# ---------------------------------------------------------------------------


class RiskAssessmentSkill(BaseSkill):
    """Assesses market, credit and liquidity risk exposures from
    financial position data and rates each risk by severity."""

    name: str = "risk_assessment"
    description: str = (
        "Assesses financial risk exposures. Input: JSON with 'exposures' "
        "(list of {type: market|credit|liquidity, description, amount, "
        "pct_of_portfolio}) and optional 'portfolio_value'. Returns risks "
        "rated low/medium/high with mitigations."
    )
    domain: str = "finance"
    tags: list[str] = ["finance", "risk", "assessment"]

    #: pct_of_portfolio thresholds for severity rating.
    HIGH_THRESHOLD_PCT: float = 20.0
    MEDIUM_THRESHOLD_PCT: float = 10.0

    _RISK_TYPES = ("market", "credit", "liquidity")

    _MITIGATIONS = {
        "market": (
            "Hedge directional exposure, diversify across asset classes "
            "and set stop-loss levels."
        ),
        "credit": (
            "Cap counterparty exposure, review credit quality and require "
            "collateral where appropriate."
        ),
        "liquidity": (
            "Maintain a cash buffer, ladder maturities and avoid relying "
            "on thinly traded positions."
        ),
    }

    def execute(self, input_data: Any) -> dict[str, Any]:
        data = self._to_dict(input_data)
        exposures = _as_list(data.get("exposures"))
        if not exposures:
            return {
                "skill": self.name,
                "error": "No exposures provided; input must contain an "
                "'exposures' list.",
            }

        risks: list[dict[str, Any]] = []
        for exp in exposures:
            if not isinstance(exp, dict):
                continue
            risk_type = str(exp.get("type", "unknown")).lower()
            pct = _as_float(exp.get("pct_of_portfolio"))
            if pct >= self.HIGH_THRESHOLD_PCT:
                severity = "high"
            elif pct >= self.MEDIUM_THRESHOLD_PCT:
                severity = "medium"
            else:
                severity = "low"
            risks.append(
                {
                    "type": risk_type if risk_type in self._RISK_TYPES else "unknown",
                    "description": str(exp.get("description", "")),
                    "amount": _round(_as_float(exp.get("amount"))),
                    "pct_of_portfolio": _round(pct),
                    "severity": severity,
                    "mitigation": self._MITIGATIONS.get(risk_type),
                }
            )

        severity_counts = {
            "high": sum(1 for r in risks if r["severity"] == "high"),
            "medium": sum(1 for r in risks if r["severity"] == "medium"),
            "low": sum(1 for r in risks if r["severity"] == "low"),
        }
        if severity_counts["high"] > 0:
            overall = "high"
        elif severity_counts["medium"] > 0:
            overall = "medium"
        else:
            overall = "low"

        return {
            "skill": self.name,
            "risks": risks,
            "summary": {
                "total_risks": len(risks),
                "by_severity": severity_counts,
                "overall_severity": overall,
            },
        }


# ---------------------------------------------------------------------------
# financial_reporting
# ---------------------------------------------------------------------------


class FinancialReportingSkill(BaseSkill):
    """Produces a structured financial report skeleton (executive summary,
    findings, conclusions) with computed totals from raw financial data."""

    name: str = "financial_reporting"
    description: str = (
        "Generates a structured financial report from raw data. Input: "
        "JSON with 'line_items' (list of {label, amount}), optional "
        "'period', 'entity' and 'notes'. Returns report sections with "
        "computed totals; missing figures are reported, never invented."
    )
    domain: str = "finance"
    tags: list[str] = ["finance", "reporting"]

    def execute(self, input_data: Any) -> dict[str, Any]:
        data = self._to_dict(input_data)
        line_items = _as_list(data.get("line_items"))
        if not line_items:
            return {
                "skill": self.name,
                "error": "No line_items provided; input must contain a "
                "'line_items' list of {label, amount}.",
            }

        items: list[dict[str, Any]] = []
        total = 0.0
        missing: list[str] = []
        for li in line_items:
            if not isinstance(li, dict):
                continue
            label = str(li.get("label", "unlabelled"))
            raw_amount = li.get("amount")
            if raw_amount is None or str(raw_amount).strip() == "":
                missing.append(label)
                continue
            amount = _round(_as_float(raw_amount))
            items.append({"label": label, "amount": amount})
            total += amount

        largest = max(items, key=lambda i: abs(i["amount"])) if items else None

        executive_summary = (
            f"Report for {data.get('entity', 'not specified')}, period "
            f"{data.get('period', 'not specified')}: {len(items)} line items "
            f"totalling {_round(total)}."
        )
        result: dict[str, Any] = {
            "skill": self.name,
            "period": str(data.get("period", "not specified")),
            "entity": str(data.get("entity", "not specified")),
            "line_items": items,
            "totals": {
                "total": _round(total),
                "line_item_count": len(items),
                "largest_item": largest,
            },
            "sections": {
                "executive_summary": executive_summary,
                "findings": [
                    f"{i['label']}: {i['amount']}" for i in items
                ],
                "conclusions": str(data.get("notes", "")) or (
                    "See findings above; no analyst notes were supplied."
                ),
            },
        }
        if missing:
            result["data_gaps"] = {
                "missing_amounts": missing,
                "note": "These line items had no amount and were excluded "
                "from totals; figures were not invented.",
            }
        return result


# ---------------------------------------------------------------------------
# market_research
# ---------------------------------------------------------------------------


class MarketResearchSkill(BaseSkill):
    """Summarises market research input: index moves, sector trends and
    sentiment signals, with a neutral synthesis."""

    name: str = "market_research"
    description: str = (
        "Researches market conditions from supplied data. Input: JSON "
        "with 'indices' (list of {name, change_pct}), optional 'sectors' "
        "(list of {name, trend, note}) and 'date'. Returns movers, "
        "sentiment and trend summary. Uses only supplied data."
    )
    domain: str = "finance"
    tags: list[str] = ["finance", "market", "research"]

    #: |change_pct| above this counts as a notable move.
    NOTABLE_MOVE_PCT: float = 1.0

    def execute(self, input_data: Any) -> dict[str, Any]:
        data = self._to_dict(input_data)
        indices = _as_list(data.get("indices"))
        sectors = _as_list(data.get("sectors"))
        if not indices and not sectors:
            return {
                "skill": self.name,
                "error": "No market data provided; input must contain "
                "'indices' and/or 'sectors'.",
            }

        index_rows = [
            {
                "name": str(i.get("name", "unknown")),
                "change_pct": _round(_as_float(i.get("change_pct"))),
            }
            for i in indices
            if isinstance(i, dict)
        ]
        notable = [
            i for i in index_rows
            if abs(i["change_pct"]) >= self.NOTABLE_MOVE_PCT
        ]

        advances = sum(1 for i in index_rows if i["change_pct"] > 0)
        declines = sum(1 for i in index_rows if i["change_pct"] < 0)
        if advances > declines:
            sentiment = "positive"
        elif declines > advances:
            sentiment = "negative"
        else:
            sentiment = "neutral"

        sector_rows = [
            {
                "name": str(s.get("name", "unknown")),
                "trend": str(s.get("trend", "unknown")),
                "note": str(s.get("note", "")),
            }
            for s in sectors
            if isinstance(s, dict)
        ]

        return {
            "skill": self.name,
            "date": str(data.get("date", "not specified")),
            "indices": index_rows,
            "notable_movers": notable,
            "sector_trends": sector_rows,
            "sentiment": {
                "advances": advances,
                "declines": declines,
                "overall": sentiment,
            },
            "summary": (
                f"{len(index_rows)} indices tracked "
                f"({advances} up, {declines} down, overall {sentiment}); "
                f"{len(sector_rows)} sector trends noted."
            ),
        }


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

FINANCE_SKILLS: list[type[BaseSkill]] = [
    PortfolioAnalysisSkill,
    RiskAssessmentSkill,
    FinancialReportingSkill,
    MarketResearchSkill,
]
"""All built-in finance skill classes (P6-2)."""

FINANCE_SKILL_NAMES: list[str] = [
    cls.model_fields["name"].default for cls in FINANCE_SKILLS
]
"""Registered names of the built-in finance skills."""


def register_finance_skills() -> list[str]:
    """Register the finance skills into the global registries.

    Registers into the versioned skill registry (P6-5, ``skill_registry``)
    and mirrors into the plain ``tool_registry``. Idempotent: both registries
    treat re-registering the same class as a no-op, so this is safe to call
    on every application start.

    Returns:
        The registered skill names.
    """
    from app.skills.registry import skill_registry

    for skill_cls in FINANCE_SKILLS:
        skill_registry.register(skill_cls)
    skill_registry.sync_to_tool_registry()
    logger.info(
        "Registered %d finance skills: %s",
        len(FINANCE_SKILLS),
        FINANCE_SKILL_NAMES,
    )
    return list(FINANCE_SKILL_NAMES)
