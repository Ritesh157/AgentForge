"""
AgentForge — Built-in Agent Templates Package

Pre-built, official templates shipped with AgentForge, grouped by
domain. Each module exposes a ``seed_*_templates()`` function that
registers its templates into the agent library (idempotent).
"""

from .finance import (
    FINANCE_TEMPLATE_IDS,
    FINANCE_TEMPLATES,
    PORTFOLIO_ANALYSER,
    RISK_ASSESSOR,
    REPORT_GENERATOR,
    seed_finance_templates,
)
from .healthcare import (
    CLINICAL_SUMMARISER,
    DRUG_INTERACTION_CHECKER,
    HEALTHCARE_TEMPLATE_IDS,
    HEALTHCARE_TEMPLATES,
    seed_healthcare_templates,
)

__all__ = [
    "FINANCE_TEMPLATE_IDS",
    "FINANCE_TEMPLATES",
    "PORTFOLIO_ANALYSER",
    "RISK_ASSESSOR",
    "REPORT_GENERATOR",
    "seed_finance_templates",
    "CLINICAL_SUMMARISER",
    "DRUG_INTERACTION_CHECKER",
    "HEALTHCARE_TEMPLATE_IDS",
    "HEALTHCARE_TEMPLATES",
    "seed_healthcare_templates",
]