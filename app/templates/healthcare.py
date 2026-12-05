"""
AgentForge — Built-in Healthcare Agent Templates (P5-4)

Pre-built, official agent templates shipped with AgentForge for the
healthcare domain:

- ``healthcare-clinical-summariser``   — summarises clinical notes and
  patient encounters into structured summaries.
- ``healthcare-drug-interaction-checker`` — flags potential interactions
  between prescribed medications.

Templates are plain dicts with the keys accepted by
:meth:`app.services.agent_library.AgentForgeAgentLibrary.register`
(``id``, ``name``, ``description``, ``category``, ``config``,
``is_official``, ``is_active``). They are registered into the global
library on application startup via ``seed_healthcare_templates()``
(called from ``seed_builtin_templates()`` in ``app/main.py``) and are
safe to register repeatedly — re-registering identical data is a
no-op in the library.

Config shape follows :meth:`app.services.agent_executor.BaseAgentExecutor.load_config`:
``llm_params`` (model / temperature / max_tokens), ``tools`` (list of
registered tool names — unknown names are skipped at run time with a
warning), and ``crewai_config`` (sequential crew with roles and tasks).

Hard rules honoured here:
- No API keys anywhere in template configs (single global key from env).
- Synthetic patient data only until a privacy review approves real data.
- Patient identifiers (PHI) must be masked before any OpenAI call; the
  crew task prompts instruct the crew to work only on masked, de-
  identified text.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.services.agent_library import AgentForgeAgentLibrary

logger = logging.getLogger("agentforge.templates.healthcare")


# ---------------------------------------------------------------------------
# Template definitions
# ---------------------------------------------------------------------------

CLINICAL_SUMMARISER: dict = {
    "id": "healthcare-clinical-summariser",
    "name": "Clinical Summariser",
    "description": (
        "Summarises clinical notes and patient encounters into structured "
        "summaries (presenting complaint, findings, medications, plan). "
        "Works only on synthetic, de-identified text with PHI masked."
    ),
    "category": "healthcare",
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
                    "role": "Clinical Summariser",
                    "goal": (
                        "Produce a structured clinical summary from the "
                        "provided synthetic, de-identified encounter notes"
                    ),
                    "backstory": (
                        "You are a clinical informatics specialist who "
                        "condenses long clinical notes into accurate, "
                        "structured summaries. You work exclusively with "
                        "synthetic, de-identified data and never attempt to "
                        "re-identify patients."
                    ),
                },
                {
                    "role": "Clinical Safety Reviewer",
                    "goal": (
                        "Verify the summary is faithful to the source notes, "
                        "complete, and contains no unmasked PHI or invented "
                        "clinical facts"
                    ),
                    "backstory": (
                        "You are a careful clinical safety reviewer checking "
                        "summaries for factual drift, missing sections and "
                        "residual patient identifiers before they are used "
                        "in downstream workflows."
                    ),
                },
            ],
            "tasks": [
                {
                    "description": (
                        "Summarise the provided synthetic, de-identified "
                        "clinical notes into: presenting complaint, key "
                        "findings, current medications, and care plan. Use "
                        "only the supplied text; if information is missing, "
                        "state that explicitly instead of inventing "
                        "clinical facts. The input is expected to have "
                        "patient identifiers (PHI) already masked."
                    ),
                    "expected_output": (
                        "A structured clinical summary with sections for "
                        "complaint, findings, medications and plan."
                    ),
                },
                {
                    "description": (
                        "Review the summary against the source notes: check "
                        "every claim is supported, flag any residual patient "
                        "identifiers or PHI that must be masked before any "
                        "external LLM call, and correct any invented "
                        "clinical facts."
                    ),
                    "expected_output": (
                        "A finalised, PHI-safe clinical summary or a list of "
                        "corrections to apply."
                    ),
                },
            ],
        },
    },
    "is_official": True,
    "is_active": True,
}

DRUG_INTERACTION_CHECKER: dict = {
    "id": "healthcare-drug-interaction-checker",
    "name": "Drug-Interaction Checker",
    "description": (
        "Checks a medication list for potential drug-drug interactions and "
        "flags them with severity and suggested review. Operates on "
        "synthetic, de-identified data only."
    ),
    "category": "healthcare",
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
                    "role": "Clinical Pharmacologist",
                    "goal": (
                        "Identify potential drug-drug interactions between "
                        "the medications in the provided (synthetic, "
                        "de-identified) medication list"
                    ),
                    "backstory": (
                        "You are a clinical pharmacologist with deep knowledge "
                        "of drug metabolism, cytochrome P450 pathways and "
                        "known drug-drug interactions. You reason only from "
                        "the supplied synthetic data."
                    ),
                },
                {
                    "role": "Pharmacy Safety Officer",
                    "goal": (
                        "Rate each identified interaction by severity and "
                        "recommend clinical review steps"
                    ),
                    "backstory": (
                        "You are a pharmacy safety officer who triages "
                        "potential interactions, assigns severity ratings and "
                        "decides which require prescriber review."
                    ),
                },
            ],
            "tasks": [
                {
                    "description": (
                        "From the provided synthetic, de-identified "
                        "medication list, identify all potential drug-drug "
                        "interactions: name each interacting pair, the "
                        "suspected mechanism and the supporting evidence. "
                        "The input has patient identifiers (PHI) masked; do "
                        "not request or infer identifiers. If no interaction "
                        "is known, say so explicitly."
                    ),
                    "expected_output": (
                        "A list of potential drug-drug interactions with "
                        "pairs, mechanisms and evidence."
                    ),
                },
                {
                    "description": (
                        "Rate each identified interaction by severity "
                        "(low / medium / high), note any monitoring or dose "
                        "adjustment that should be considered, and state "
                        "which findings require prescriber review."
                    ),
                    "expected_output": (
                        "A severity-rated interaction report with review "
                        "recommendations for high and medium severity "
                        "findings."
                    ),
                },
            ],
        },
    },
    "is_official": True,
    "is_active": True,
}


HEALTHCARE_TEMPLATES: list[dict] = [CLINICAL_SUMMARISER, DRUG_INTERACTION_CHECKER]
"""All built-in healthcare templates."""

HEALTHCARE_TEMPLATE_IDS: list[str] = [t["id"] for t in HEALTHCARE_TEMPLATES]
"""Ids of all built-in healthcare templates."""


# ---------------------------------------------------------------------------
# Seeding
# ---------------------------------------------------------------------------


def seed_healthcare_templates(library: "AgentForgeAgentLibrary | None" = None) -> list[str]:
    """Register the built-in healthcare templates into a library.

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

    for template in HEALTHCARE_TEMPLATES:
        library.register(template)
    logger.info(
        "Seeded %d healthcare templates: %s",
        len(HEALTHCARE_TEMPLATES),
        HEALTHCARE_TEMPLATE_IDS,
    )
    return list(HEALTHCARE_TEMPLATE_IDS)