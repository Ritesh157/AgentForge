"""
AgentForge — Domain Skills (Phase 6)

Skills are domain-specific capabilities (finance, healthcare, general)
that agents can use. Each skill is a subclass of :class:`BaseSkill`,
which extends the LangChain tool scaffolding so skills resolve through
the same ``tool_registry`` the :class:`AgentExecutor` uses.

P6-2 ships the finance skills: ``portfolio_analysis``,
``risk_assessment``, ``financial_reporting`` and ``market_research``.
P6-3 adds the healthcare skills: ``clinical_summarization``,
``drug_interaction_check`` and ``diagnostic_assist``.

Usage:
    from app.skills import register_finance_skills, register_healthcare_skills

    register_finance_skills()          # idempotent; safe on every startup
    register_healthcare_skills()

Later phases add ``app.skills.general`` with its own
``register_*_skills()`` function.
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
from .healthcare import (
    HEALTHCARE_SKILL_NAMES,
    HEALTHCARE_SKILLS,
    ClinicalSummarizationSkill,
    DiagnosticAssistSkill,
    DrugInteractionCheckSkill,
    register_healthcare_skills,
)

__all__ = [
    "BaseSkill",
    "FINANCE_SKILLS",
    "FINANCE_SKILL_NAMES",
    "ClinicalSummarizationSkill",
    "DiagnosticAssistSkill",
    "DrugInteractionCheckSkill",
    "FinancialReportingSkill",
    "HEALTHCARE_SKILLS",
    "HEALTHCARE_SKILL_NAMES",
    "MarketResearchSkill",
    "PortfolioAnalysisSkill",
    "RiskAssessmentSkill",
    "register_finance_skills",
    "register_healthcare_skills",
]