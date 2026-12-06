"""
AgentForge — Healthcare Skills (P6-3)

Three domain skills for the healthcare domain:

- ``clinical_summarization``  — structured summary of clinical notes.
- ``drug_interaction_check``  — drug-drug and drug-allergy safety check.
- ``diagnostic_assist``       — differential diagnoses from symptoms and
  vitals, with red flags, urgency and recommended investigations.

Each skill is deterministic and offline (no network, no LLM call): it
parses the JSON input an agent hands it and returns a structured dict.
The agent's CrewAI crew reasons over that structured output with the LLM.

Skills are registered into the global ``tool_registry`` by
:func:`register_healthcare_skills` so :class:`AgentExecutor` can resolve
them by name from ``AgentConfig.tools``.

Hard rules honoured here:
- No API keys, no network calls in skill code.
- PHI hard rule: the base class masks patient identifiers before
  execution (``BaseSkill._run``), and these skills additionally scrub
  identifiers from their own output so structured results stay PHI-safe
  for downstream OpenAI calls. Synthetic patient data only.
- ``diagnostic_assist`` output always carries a "not a diagnosis"
  disclaimer: the skill supports the clinician's reasoning, it never
  replaces it.
"""

from __future__ import annotations

import logging
from typing import Any

from app.services.phi_masking import PHIMasker
from .base_skill import BaseSkill

logger = logging.getLogger("agentforge.skills.healthcare")

#: Canonical expected clinical-note sections (lower-case).
NOTE_SECTIONS = (
    "presenting complaint",
    "history",
    "examination",
    "diagnosis",
    "medications",
    "plan",
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _as_list(value: Any) -> list[Any]:
    """Return *value* as a list (empty list for None/invalid)."""
    if isinstance(value, list):
        return value
    return []


def _as_float(value: Any, default: float | None = None) -> float | None:
    """Best-effort float conversion."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _scrub_phi(value: Any) -> Any:
    """Remove any patient identifiers from a result value.

    Defence in depth: ``BaseSkill._run`` masks the *input*, this scrubs
    the *output* so no structured result ever carries a name, phone
    number or Aadhaar number to the OpenAI call.
    """
    masker = PHIMasker()
    if isinstance(value, str):
        return masker.mask(value).masked_text
    if isinstance(value, dict):
        return {k: _scrub_phi(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub_phi(v) for v in value]
    return value


# ---------------------------------------------------------------------------
# clinical_summarization
# ---------------------------------------------------------------------------


class ClinicalSummarizationSkill(BaseSkill):
    """Condenses clinical notes into a structured, PHI-safe summary
    grouped by note section (presenting complaint, diagnosis, plan...)."""

    name: str = "clinical_summarization"
    description: str = (
        "Summarises clinical notes into structured sections (presenting "
        "complaint, diagnosis, medications, plan) and flags missing "
        "sections. Input: JSON with 'notes' (list of {section, text} or a "
        "plain string) and optional 'encounter_type'."
    )
    domain: str = "healthcare"
    tags: list[str] = ["healthcare", "clinical", "summarization"]

    def execute(self, input_data: Any) -> dict[str, Any]:
        data = self._to_dict(input_data)

        sections: dict[str, list[str]] = {}
        notes = data.get("notes")
        if isinstance(notes, list):
            for note in notes:
                if isinstance(note, dict):
                    section = str(
                        note.get("section", "other")
                    ).strip().lower()
                    text = str(note.get("text", "")).strip()
                elif isinstance(note, str):
                    section = "other"
                    text = note.strip()
                else:
                    continue
                if not text:
                    continue
                sections.setdefault(section, []).append(text)
        elif isinstance(notes, str) and notes.strip():
            # Plain-text notes: treat the whole note as a general entry.
            sections["other"] = [notes.strip()]

        if not sections:
            return {
                "skill": self.name,
                "error": "No clinical notes provided; input must contain a "
                "'notes' list of {section, text} entries or a notes string.",
            }

        missing = [
            s for s in NOTE_SECTIONS if s not in sections
        ]

        summary = {
            section: " ".join(texts) for section, texts in sections.items()
        }

        result = {
            "skill": self.name,
            "encounter_type": str(data.get("encounter_type", "not specified")),
            "sections_found": len(sections),
            "summary": summary,
            "missing_sections": missing,
            "word_count": sum(len(text.split()) for texts in sections.values() for text in texts),
        }
        return _scrub_phi(result)


# ---------------------------------------------------------------------------
# drug_interaction_check
# ---------------------------------------------------------------------------

#: Known drug-drug interactions (canonical lower-case name pairs).
#: Each entry: (drug_a, drug_b, severity, mechanism, recommendation).
KNOWN_INTERACTIONS: list[tuple[str, str, str, str, str]] = [
    (
        "warfarin",
        "aspirin",
        "major",
        "Additive anticoagulant/antiplatelet effect raises bleeding risk.",
        "Avoid concurrent use unless cardiology-directed; monitor INR and "
        "signs of bleeding.",
    ),
    (
        "warfarin",
        "ibuprofen",
        "major",
        "NSAID plus anticoagulant markedly increases GI bleeding risk.",
        "Use paracetamol instead of the NSAID; if unavoidable, add GI "
        "protection and monitor closely.",
    ),
    (
        "warfarin",
        "amoxicillin",
        "moderate",
        "Antibiotics can alter gut flora and potentiate warfarin.",
        "Monitor INR after starting or stopping the antibiotic.",
    ),
    (
        "methotrexate",
        "ibuprofen",
        "major",
        "NSAIDs reduce renal clearance of methotrexate (toxicity risk).",
        "Prefer alternative analgesia; monitor methotrexate levels.",
    ),
    (
        "simvastatin",
        "amiodarone",
        "major",
        "CYP3A4 inhibition raises statin levels (myopathy risk).",
        "Cap simvastatin at 20mg daily or switch statin.",
    ),
    (
        "lisinopril",
        "potassium",
        "moderate",
        "ACE inhibitor plus potassium raises hyperkalaemia risk.",
        "Monitor serum potassium and renal function.",
    ),
    (
        "lithium",
        "ibuprofen",
        "major",
        "NSAIDs reduce lithium clearance (toxicity risk).",
        "Avoid NSAIDs; monitor lithium levels if unavoidable.",
    ),
]

#: Generic same-class warnings: class -> member names.
DRUG_CLASSES: dict[str, tuple[str, ...]] = {
    "nsaid": ("ibuprofen", "naproxen", "diclofenac", "aspirin", "celecoxib"),
    "ssri": ("fluoxetine", "sertraline", "paroxetine", "escitalopram"),
}


class DrugInteractionCheckSkill(BaseSkill):
    """Checks a medication list for drug-drug interactions, duplicate
    therapy classes and drug-allergy conflicts (rule-based, offline)."""

    name: str = "drug_interaction_check"
    description: str = (
        "Checks a medication list for drug-drug interactions, duplicate "
        "drug classes and allergy conflicts. Input: JSON with 'medications' "
        "(list of {name, dose?, frequency?}) and optional 'allergies' "
        "(list of names). Returns flagged interactions with severity and "
        "recommendations."
    )
    domain: str = "healthcare"
    tags: list[str] = ["healthcare", "pharmacology", "safety"]

    def execute(self, input_data: Any) -> dict[str, Any]:
        data = self._to_dict(input_data)
        entries = _as_list(data.get("medications"))

        names: list[str] = []
        for entry in entries:
            if isinstance(entry, dict):
                name = str(entry.get("name", "")).strip().lower()
            elif isinstance(entry, str):
                name = entry.strip().lower()
            else:
                continue
            if name and name not in names:
                names.append(name)

        if not names:
            return {
                "skill": self.name,
                "error": "No medications provided; input must contain a "
                "'medications' list of {name, ...} entries.",
            }

        name_set = set(names)
        interactions: list[dict[str, Any]] = []

        # Known pairwise interactions (order-insensitive).
        for drug_a, drug_b, severity, mechanism, recommendation in KNOWN_INTERACTIONS:
            if drug_a in name_set and drug_b in name_set:
                interactions.append(
                    {
                        "drugs": [drug_a, drug_b],
                        "severity": severity,
                        "mechanism": mechanism,
                        "recommendation": recommendation,
                    }
                )

        # Duplicate therapy-class warnings (same class, different drugs).
        for drug_class, members in DRUG_CLASSES.items():
            present = [m for m in members if m in name_set]
            if len(present) > 1:
                interactions.append(
                    {
                        "drugs": present,
                        "severity": "moderate",
                        "mechanism": f"Duplicate therapy: multiple "
                        f"{drug_class} agents together.",
                        "recommendation": f"Use a single {drug_class} agent "
                        "unless specialist-directed.",
                    }
                )

        # Allergy conflicts.
        allergies = [
            str(a).strip().lower() for a in _as_list(data.get("allergies"))
        ]
        allergy_conflicts = [
            {"drug": name, "allergy": name}
            for name in names
            if name in allergies
        ]

        severity_rank = {"major": 0, "moderate": 1, "minor": 2}
        interactions.sort(key=lambda i: severity_rank.get(i["severity"], 9))

        has_interactions = bool(interactions)
        summary_bits = [f"{len(names)} medications checked"]
        if has_interactions:
            summary_bits.append(
                f"{len(interactions)} interaction(s) flagged "
                f"(highest severity: {interactions[0]['severity']})"
            )
        if allergy_conflicts:
            summary_bits.append(
                f"{len(allergy_conflicts)} allergy conflict(s)"
            )
        if not has_interactions and not allergy_conflicts:
            summary_bits.append("no interactions detected")

        result = {
            "skill": self.name,
            "medication_count": len(names),
            "medications": names,
            "has_interactions": has_interactions,
            "interactions": interactions,
            "has_allergy_conflicts": bool(allergy_conflicts),
            "allergy_conflicts": allergy_conflicts,
            "summary": "; ".join(summary_bits) + ".",
            "disclaimer": (
                "Rule-based check over a built-in interaction list; not a "
                "substitute for a clinical pharmacist review or a full "
                "interaction database."
            ),
        }
        return _scrub_phi(result)


# ---------------------------------------------------------------------------
# diagnostic_assist
# ---------------------------------------------------------------------------

#: Symptom keyword -> candidate conditions with a base confidence.
#: Entries: (condition, keyword, base_confidence, investigations).
_SYMPTOM_RULES: list[tuple[str, tuple[str, ...], float, list[str]]] = [
    (
        "acute coronary syndrome",
        ("chest pain", "chest tightness", "diaphoresis", "shortness of breath"),
        0.5,
        ["ECG", "troponin", "chest X-ray"],
    ),
    (
        "pneumonia",
        ("cough", "fever", "shortness of breath", "chest pain"),
        0.4,
        ["chest X-ray", "CBC", "CRP", "pulse oximetry"],
    ),
    (
        "asthma exacerbation",
        ("wheeze", "wheez", "shortness of breath", "cough"),
        0.35,
        ["peak flow", "pulse oximetry", "chest X-ray"],
    ),
    (
        "urinary tract infection",
        ("burning micturition", "dysuria", "flank pain", "fever"),
        0.4,
        ["urinalysis", "urine culture", "CBC"],
    ),
    (
        "sepsis",
        ("fever", "hypotension", "tachycardia", "confusion"),
        0.35,
        ["blood cultures", "lactate", "CBC", "renal panel"],
    ),
    (
        "migraine",
        ("headache", "nausea", "light sensitivity", "aura"),
        0.4,
        ["neurological exam"],
    ),
    (
        "upper respiratory tract infection",
        ("runny nose", "sore throat", "cough", "mild headache"),
        0.45,
        ["clinical observation"],
    ),
]

#: Vital thresholds that raise red flags / urgency:
#: (name, warn_below, warn_above).
_VITAL_FLAGS: list[tuple[str, float | None, float | None]] = [
    ("oxygen saturation (SpO2)", None, 94.0),   # low is bad: below warn? see code
    ("heart rate", None, 120.0),
    ("systolic blood pressure", 90.0, 180.0),
    ("temperature (C)", None, 38.5),
]

_EMERGENCY_VITALS: dict[str, tuple[float | None, float | None]] = {
    "oxygen_saturation": (None, 90.0),
    "heart_rate": (40.0, 130.0),
    "blood_pressure_systolic": (80.0, 200.0),
}


class DiagnosticAssistSkill(BaseSkill):
    """Suggests a differential diagnosis list from symptoms and vitals,
    with red flags, an urgency level and recommended investigations.

    Deterministic, offline, keyword-based. The output always carries a
    disclaimer: it supports clinical reasoning, it is not a diagnosis.
    """

    name: str = "diagnostic_assist"
    description: str = (
        "Assists diagnosis: given symptoms and vitals, returns ranked "
        "differential diagnoses with confidence, red flags, urgency "
        "(routine/urgent/emergency) and recommended investigations. "
        "Input: JSON with 'symptoms' (list of strings), optional 'vitals' "
        "(heart_rate, blood_pressure_systolic, temperature_c, "
        "oxygen_saturation) and optional 'patient' (age, sex)."
    )
    domain: str = "healthcare"
    tags: list[str] = ["healthcare", "diagnosis", "triage"]

    def execute(self, input_data: Any) -> dict[str, Any]:
        data = self._to_dict(input_data)
        symptoms = [
            str(s).strip().lower()
            for s in _as_list(data.get("symptoms"))
            if isinstance(s, str) and s.strip()
        ]
        if not symptoms:
            return {
                "skill": self.name,
                "error": "No symptoms provided; input must contain a "
                "'symptoms' list of strings.",
            }

        vitals = data.get("vitals") if isinstance(data.get("vitals"), dict) else {}

        # Score each candidate condition by matched symptom keywords.
        scores: dict[str, dict[str, Any]] = {}
        investigations: list[str] = []
        for condition, keywords, base, invs in _SYMPTOM_RULES:
            matched = [k for k in keywords if any(k in s for s in symptoms)]
            if not matched:
                continue
            score = base + 0.1 * (len(matched) - 1)
            scores[condition] = {
                "condition": condition,
                "matched_symptoms": matched,
                "score": min(score, 0.95),
                "investigations": invs,
            }
            for inv in invs:
                if inv not in investigations:
                    investigations.append(inv)

        if not scores:
            # No keyword rule matched: surface a non-specific option.
            scores["undifferentiated symptom presentation"] = {
                "condition": "undifferentiated symptom presentation",
                "matched_symptoms": symptoms,
                "score": 0.2,
                "investigations": ["clinical history and examination"],
            }
            investigations = ["clinical history and examination"]

        # Red flags from vitals.
        red_flags: list[str] = []
        emergency = False
        spo2 = _as_float(vitals.get("oxygen_saturation"))
        if spo2 is not None and spo2 < 94.0:
            red_flags.append(
                f"Hypoxia: SpO2 {spo2:.0f}% (target >= 94%)."
            )
            if spo2 < 90.0:
                emergency = True
        hr = _as_float(vitals.get("heart_rate"))
        if hr is not None and hr > 120.0:
            red_flags.append(f"Tachycardia: heart rate {hr:.0f} bpm.")
            if hr > 130.0:
                emergency = True
        sbp = _as_float(vitals.get("blood_pressure_systolic"))
        if sbp is not None and (sbp < 90.0 or sbp > 180.0):
            red_flags.append(
                f"Abnormal systolic BP: {sbp:.0f} mmHg (safe range 90-180)."
            )
            if sbp < 80.0 or sbp > 200.0:
                emergency = True
        temp = _as_float(vitals.get("temperature_c"))
        if temp is not None and temp > 38.5:
            red_flags.append(f"Fever: temperature {temp:.1f} C.")

        # Urgency: emergency if a vital is critical or the top condition
        # is a time-critical one; urgent if red flags without vitals
        # critical; otherwise routine.
        time_critical = {"acute coronary syndrome", "sepsis"}
        top_condition = max(scores.values(), key=lambda c: c["score"])
        if emergency or top_condition["condition"] in time_critical:
            urgency = "emergency"
        elif red_flags:
            urgency = "urgent"
        else:
            urgency = "routine"

        differential = [
            {
                "condition": c["condition"],
                "confidence": round(c["score"], 2),
                "supporting_findings": c["matched_symptoms"],
            }
            for c in sorted(
                scores.values(), key=lambda c: c["score"], reverse=True
            )
        ]

        result = {
            "skill": self.name,
            "symptoms": symptoms,
            "patient": {
                "age": vitals.get("age") if "age" in vitals else data.get("patient", {}).get("age")
                if isinstance(data.get("patient"), dict) else None,
                "sex": data.get("patient", {}).get("sex")
                if isinstance(data.get("patient"), dict) else None,
            },
            "differential_diagnoses": differential,
            "red_flags": red_flags,
            "urgency": urgency,
            "recommended_investigations": investigations,
            "disclaimer": (
                "Decision-support only: this is not a diagnosis. All "
                "differentials must be confirmed by a qualified clinician."
            ),
        }
        return _scrub_phi(result)


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

HEALTHCARE_SKILLS: list[type[BaseSkill]] = [
    ClinicalSummarizationSkill,
    DrugInteractionCheckSkill,
    DiagnosticAssistSkill,
]
"""All built-in healthcare skill classes (P6-3)."""

HEALTHCARE_SKILL_NAMES: list[str] = [
    cls.model_fields["name"].default for cls in HEALTHCARE_SKILLS
]
"""Registered names of the built-in healthcare skills."""


def register_healthcare_skills() -> list[str]:
    """Register the healthcare skills into the global registries.

    Registers into the versioned skill registry (P6-5, ``skill_registry``)
    and mirrors into the plain ``tool_registry``. Idempotent: both registries
    treat re-registering the same class as a no-op, so this is safe to call
    on every application start.

    Returns:
        The registered skill names.
    """
    from app.skills.registry import skill_registry

    for skill_cls in HEALTHCARE_SKILLS:
        skill_registry.register(skill_cls)
    skill_registry.sync_to_tool_registry()
    logger.info(
        "Registered %d healthcare skills: %s",
        len(HEALTHCARE_SKILLS),
        HEALTHCARE_SKILL_NAMES,
    )
    return list(HEALTHCARE_SKILL_NAMES)