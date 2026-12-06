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
P6-4 adds the general skills: ``document_qa``, ``data_extraction``,
``report_generation`` and ``web_search``.
P6-5 adds skill versioning: agents pin to ``name`` or ``name@version``
in ``AgentConfig.tools``; :data:`skill_registry` resolves the pins.

Usage:
    from app.skills import (
        register_finance_skills,
        register_healthcare_skills,
        register_general_skills,
    )

    register_finance_skills()          # idempotent; safe on every startup
    register_healthcare_skills()
    register_general_skills()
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
from .general import (
    GENERAL_SKILL_NAMES,
    GENERAL_SKILLS,
    DataExtractionSkill,
    DocumentQASkill,
    ReportGenerationSkill,
    WebSearchSkill,
    register_general_skills,
)
from .registry import (
    DEFAULT_SKILL_VERSION,
    SkillRegistry,
    SkillVersionMismatch,
    parse_tool_pin,
    skill_registry,
)

__all__ = [
    "BaseSkill",
    "DataExtractionSkill",
    "DocumentQASkill",
    "FINANCE_SKILLS",
    "FINANCE_SKILL_NAMES",
    "ClinicalSummarizationSkill",
    "DiagnosticAssistSkill",
    "DrugInteractionCheckSkill",
    "FinancialReportingSkill",
    "GENERAL_SKILLS",
    "GENERAL_SKILL_NAMES",
    "HEALTHCARE_SKILLS",
    "HEALTHCARE_SKILL_NAMES",
    "MarketResearchSkill",
    "PortfolioAnalysisSkill",
    "ReportGenerationSkill",
    "RiskAssessmentSkill",
    "WebSearchSkill",
    "register_finance_skills",
    "register_general_skills",
    "register_healthcare_skills",
    "DEFAULT_SKILL_VERSION",
    "SkillRegistry",
    "SkillVersionMismatch",
    "parse_tool_pin",
    "skill_registry",
]