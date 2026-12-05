"""
AgentForge — Built-in Finance Agent Templates (P5-3)

Pre-built, official agent templates shipped with AgentForge for the
finance domain:

- ``finance-portfolio-analyser`` — analyses portfolios (allocation,
  performance, concentration).
- ``finance-risk-assessor``      — assesses financial risk exposure.
- ``finance-report-generator``   — generates structured finance reports.

Templates are plain dicts with the keys accepted by
:meth:`app.services.agent_library.AgentForgeAgentLibrary.register`
(``id``, ``name``, ``description``, ``category``, ``config``,
``is_official``, ``is_active``). They are registered into the global
library on application startup via ``seed_finance_templates()`` (called
from ``app/main.py`` lifespan) and are safe to register repeatedly —
re-registering identical data is a no-op in the library.

Config shape follows :meth:`app.services.agent_executor.BaseAgentExecutor.load_config`:
``llm_params`` (model / temperature / max_tokens), ``tools`` (list of
registered tool names — unknown names are skipped at run time with a
warning), and ``crewai_config`` (sequential crew with roles and tasks).

Hard rules honoured here:
- No API keys anywhere in template configs (single global key from env).
- No patient data or PHI references — finance templates only.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.services.agent_library import AgentForgeAgentLibrary

logger = logging.getLogger("agentforge.templates.finance")


# ---------------------------------------------------------------------------
# Template definitions
# ---------------------------------------------------------------------------

PORTFOLIO_ANALYSER: dict = {
    "id": "finance-portfolio-analyser",
    "name": "Portfolio Analyser",
    "description": (
        "Analyses an investment portfolio: asset allocation, concentration "
        "risk, performance versus benchmarks and rebalancing suggestions."
    ),
    "category": "finance",
    "config": {
        "llm_params": {
            "model": "gpt-4o",
            "temperature": 0.2,
            "max_tokens": 2048,
        },
        "tools": [],
        "crewai_config": {
            "process": "sequential",
            "roles": [
                {
                    "role": "Portfolio Analyst",
                    "goal": (
                        "Assess the given portfolio for asset allocation, "
                        "diversification and performance"
                    ),
                    "backstory": (
                        "You are a senior portfolio analyst with 15 years of "
                        "experience analysing diversified investment portfolios "
                        "across equities, bonds and other asset classes."
                    ),
                },
                {
                    "role": "Investment Reviewer",
                    "goal": (
                        "Review the analysis for concentration risk and "
                        "suggest rebalancing actions"
                    ),
                    "backstory": (
                        "You are a cautious investment reviewer focused on "
                        "identifying over-concentration and recommending "
                        "prudent rebalancing."
                    ),
                },
            ],
            "tasks": [
                {
                    "description": (
                        "Analyse the provided portfolio data: break down asset "
                        "allocation, compute concentration per holding and "
                        "compare performance against the stated benchmark."
                    ),
                    "expected_output": (
                        "An allocation breakdown with concentration figures "
                        "and a benchmark comparison summary."
                    ),
                },
                {
                    "description": (
                        "Review the analysis, flag concentration and "
                        "diversification risks and propose specific "
                        "rebalancing steps with rationale."
                    ),
                    "expected_output": (
                        "A risk-flagged review with concrete rebalancing "
                        "recommendations."
                    ),
                },
            ],
        },
    },
    "is_official": True,
    "is_active": True,
}

RISK_ASSESSOR: dict = {
    "id": "finance-risk-assessor",
    "name": "Risk Assessor",
    "description": (
        "Assesses financial risk exposure of a portfolio or financial "
        "position: market, credit and liquidity risk with severity ratings."
    ),
    "category": "finance",
    "config": {
        "llm_params": {
            "model": "gpt-4o",
            "temperature": 0.1,
            "max_tokens": 2048,
        },
        "tools": [],
        "crewai_config": {
            "process": "sequential",
            "roles": [
                {
                    "role": "Risk Analyst",
                    "goal": (
                        "Identify and quantify market, credit and liquidity "
                        "risks in the given financial position"
                    ),
                    "backstory": (
                        "You are a risk analyst experienced in identifying "
                        "market, credit and liquidity exposures across "
                        "investment portfolios."
                    ),
                },
                {
                    "role": "Risk Committee Member",
                    "goal": (
                        "Rate the identified risks by severity and recommend "
                        "mitigation measures"
                    ),
                    "backstory": (
                        "You sit on a risk committee that reviews identified "
                        "exposures, assigns severity ratings and approves "
                        "mitigation plans."
                    ),
                },
            ],
            "tasks": [
                {
                    "description": (
                        "Identify all material risk exposures in the provided "
                        "financial position: market risk, credit risk and "
                        "liquidity risk, each with a short justification."
                    ),
                    "expected_output": (
                        "A structured list of identified risks grouped by "
                        "risk type."
                    ),
                },
                {
                    "description": (
                        "Rate each identified risk (low / medium / high) and "
                        "recommend concrete mitigation measures."
                    ),
                    "expected_output": (
                        "A severity-rated risk matrix with mitigation "
                        "recommendations for every high and medium risk."
                    ),
                },
            ],
        },
    },
    "is_official": True,
    "is_active": True,
}

REPORT_GENERATOR: dict = {
    "id": "finance-report-generator",
    "name": "Report Generator",
    "description": (
        "Generates structured financial reports (summaries, statements and "
        "periodic reviews) from raw financial data or analysis inputs."
    ),
    "category": "finance",
    "config": {
        "llm_params": {
            "model": "gpt-4o",
            "temperature": 0.3,
            "max_tokens": 4096,
        },
        "tools": [],
        "crewai_config": {
            "process": "sequential",
            "roles": [
                {
                    "role": "Financial Writer",
                    "goal": (
                        "Draft a clear, well-structured financial report from "
                        "the provided data"
                    ),
                    "backstory": (
                        "You are a financial writer producing accurate, "
                        "neutral reports for enterprise stakeholders."
                    ),
                },
                {
                    "role": "Report Editor",
                    "goal": (
                        "Fact-check, format and finalise the report for "
                        "consistency and clarity"
                    ),
                    "backstory": (
                        "You are a meticulous report editor ensuring figures "
                        "are consistent, sections complete and formatting "
                        "uniform."
                    ),
                },
            ],
            "tasks": [
                {
                    "description": (
                        "Draft the financial report from the provided input: "
                        "executive summary, detailed findings and conclusions. "
                        "Use only the data supplied; state when data is "
                        "missing instead of inventing figures."
                    ),
                    "expected_output": (
                        "A complete draft report with summary, findings and "
                        "conclusions sections."
                    ),
                },
                {
                    "description": (
                        "Review the draft for numerical consistency, missing "
                        "sections and clarity, then produce the final report."
                    ),
                    "expected_output": (
                        "The finalised report, ready for distribution."
                    ),
                },
            ],
        },
    },
    "is_official": True,
    "is_active": True,
}


FINANCE_TEMPLATES: list[dict] = [PORTFOLIO_ANALYSER, RISK_ASSESSOR, REPORT_GENERATOR]
"""All built-in finance templates."""

FINANCE_TEMPLATE_IDS: list[str] = [t["id"] for t in FINANCE_TEMPLATES]
"""Ids of all built-in finance templates."""


# ---------------------------------------------------------------------------
# Seeding
# ---------------------------------------------------------------------------


def seed_finance_templates(library: "AgentForgeAgentLibrary | None" = None) -> list[str]:
    """Register the built-in finance templates into a library.

    Re-registering identical template data is a no-op, so this is safe
    to call on every application start.

    Args:
        library: the registry to seed; defaults to the global
            :data:`app.services.agent_library.agent_library` singleton.

    Returns:
        The ids of the registered templates.
    """
    if library is None:
        from app.services.agent_library import agent_library

        library = agent_library

    for template in FINANCE_TEMPLATES:
        library.register(template)
    logger.info(
        "Seeded %d finance templates: %s", len(FINANCE_TEMPLATES), FINANCE_TEMPLATE_IDS
    )
    return list(FINANCE_TEMPLATE_IDS)