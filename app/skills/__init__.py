"""
AgentForge — Domain Skills (Phase 6)

Skills are domain-specific capabilities (finance, healthcare, general)
that agents can use. Each skill is a subclass of :class:`BaseSkill`,
which extends the LangChain tool scaffolding so skills resolve through
the same ``tool_registry`` the :class:`AgentExecutor` uses.

P6-2 ships the finance skills: ``portfolio_analysis``,
``risk_assessment``, ``financial_reporting`` and ``market_research``.

Usage:
    from app.skills import register_finance_skills

    register_finance_skills()          # idempotent; safe on every startup

Later phases add ``app.skills.healthcare`` and ``app.skills.general``
with their own ``register_*_skills()`` functions.
"""

from .base_skill import BaseSkill
from .finance import (
    FINANCE_SKILL_NAMES,
    FINANCE_SKILLS,
    FinancialReportingSkill,
    MarketResearchSkill,
    PortfolioAnalysisSkill,
    RiskAssessmentSkill,
    register_finance_skills,
)

__all__ = [
    "BaseSkill",
    "FINANCE_SKILLS",
    "FINANCE_SKILL_NAMES",
    "FinancialReportingSkill",
    "MarketResearchSkill",
    "PortfolioAnalysisSkill",
    "RiskAssessmentSkill",
    "register_finance_skills",
]