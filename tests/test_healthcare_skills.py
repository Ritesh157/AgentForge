"""
Tests for the healthcare domain skills (P6-3).

Covers:
- Each skill's structured output: clinical_summarization,
  drug_interaction_check, diagnostic_assist.
- Edge cases: empty input, invalid input, missing data.
- PHI safety: the base class masks identifiers before execution, and
  the skills themselves never echo patient identifiers back.
- register_healthcare_skills(): idempotent registration into the
  global tool registry and resolution by name.
"""

import json

import pytest

from app.skills.healthcare import (
    HEALTHCARE_SKILL_NAMES,
    HEALTHCARE_SKILLS,
    ClinicalSummarizationSkill,
    DiagnosticAssistSkill,
    DrugInteractionCheckSkill,
    register_healthcare_skills,
)
from app.tools.registry import tool_registry


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def clinical_input():
    return {
        "notes": [
            {
                "section": "presenting complaint",
                "text": "Persistent cough for three weeks, low-grade fever.",
            },
            {
                "section": "diagnosis",
                "text": "Community-acquired pneumonia, right lower lobe.",
            },
            {
                "section": "medications",
                "text": "Amoxicillin 500mg TDS, paracetamol as needed.",
            },
            {
                "section": "plan",
                "text": "Complete 7-day antibiotic course, follow-up in 2 weeks.",
            },
        ],
        "encounter_type": "outpatient",
    }


@pytest.fixture
def drug_input():
    return {
        "medications": [
            {"name": "warfarin", "dose": "5mg", "frequency": "once daily"},
            {"name": "aspirin", "dose": "75mg", "frequency": "once daily"},
            {"name": "amoxicillin", "dose": "500mg", "frequency": "TDS"},
        ]
    }


@pytest.fixture
def diagnostic_input():
    return {
        "symptoms": ["chest pain", "shortness of breath", "diaphoresis"],
        "vitals": {
            "heart_rate": 118,
            "blood_pressure_systolic": 150,
            "temperature_c": 37.1,
            "oxygen_saturation": 91,
        },
        "patient": {
            "age": 58,
            "sex": "male",
        },
    }


# ---------------------------------------------------------------------------
# clinical_summarization
# ---------------------------------------------------------------------------


class TestClinicalSummarizationSkill:
    def test_structured_summary_sections(self, clinical_input):
        result = ClinicalSummarizationSkill().execute(clinical_input)
        assert result["skill"] == "clinical_summarization"
        assert "presenting complaint" in result["summary"]
        assert "cough" in result["summary"]["presenting complaint"].lower()

    def test_section_count_and_types(self, clinical_input):
        result = ClinicalSummarizationSkill().execute(clinical_input)
        assert result["sections_found"] == 4
        assert result["encounter_type"] == "outpatient"

    def test_missing_sections_flagged(self):
        result = ClinicalSummarizationSkill().execute(
            {
                "notes": [
                    {"section": "diagnosis", "text": "Type 2 diabetes mellitus."}
                ]
            }
        )
        assert "plan" in result["missing_sections"]
        assert "diagnosis" not in result["missing_sections"]

    def test_no_notes_returns_error(self):
        result = ClinicalSummarizationSkill().execute({})
        assert "error" in result

    def test_empty_input_returns_error(self):
        result = ClinicalSummarizationSkill().execute("")
        assert "error" in result

    def test_non_string_non_dict_notes_skipped(self):
        result = ClinicalSummarizationSkill().execute({"notes": [42, None]})
        assert "error" in result

    def test_phi_identifiers_not_echoed(self):
        result = ClinicalSummarizationSkill().execute(
            {
                "notes": [
                    {
                        "section": "diagnosis",
                        "text": "Patient priya sharma, phone 9876543210, "
                        "Aadhaar 1234 5678 9012 diagnosed with asthma.",
                    }
                ]
            }
        )
        dumped = json.dumps(result)
        assert "priya sharma" not in dumped
        assert "9876543210" not in dumped

    def test_string_notes_parsed_as_plain_text(self):
        result = ClinicalSummarizationSkill().execute(
            {"notes": "Patient presents with fever and headache."}
        )
        assert result["sections_found"] >= 1
        assert "summary" in result


# ---------------------------------------------------------------------------
# drug_interaction_check
# ---------------------------------------------------------------------------


class TestDrugInteractionCheckSkill:
    def test_known_interaction_flagged(self, drug_input):
        result = DrugInteractionCheckSkill().execute(drug_input)
        assert result["skill"] == "drug_interaction_check"
        pairs = [
            (i["drugs"][0], i["drugs"][1]) for i in result["interactions"]
        ]
        flat = [
            frozenset(p) for p in pairs
        ]
        assert frozenset({"warfarin", "aspirin"}) in flat
        assert result["has_interactions"] is True

    def test_interaction_severity_reported(self, drug_input):
        result = DrugInteractionCheckSkill().execute(drug_input)
        interaction = next(
            i
            for i in result["interactions"]
            if "warfarin" in i["drugs"] and "aspirin" in i["drugs"]
        )
        assert interaction["severity"] in ("major", "moderate", "minor")
        assert interaction["recommendation"]

    def test_no_interactions_for_safe_list(self):
        result = DrugInteractionCheckSkill().execute(
            {
                "medications": [
                    {"name": "amoxicillin", "dose": "500mg"},
                    {"name": "paracetamol", "dose": "500mg"},
                ]
            }
        )
        assert result["has_interactions"] is False
        assert result["interactions"] == []

    def test_duplicate_class_interaction_flagged(self):
        result = DrugInteractionCheckSkill().execute(
            {
                "medications": [
                    {"name": "ibuprofen"},
                    {"name": "naproxen"},
                ]
            }
        )
        assert result["has_interactions"] is True

    def test_allergy_conflict_flagged(self):
        result = DrugInteractionCheckSkill().execute(
            {
                "medications": [{"name": "penicillin"}],
                "allergies": ["penicillin"],
            }
        )
        assert result["has_allergy_conflicts"] is True
        assert result["allergy_conflicts"]

    def test_missing_medications_returns_error(self):
        result = DrugInteractionCheckSkill().execute({})
        assert "error" in result

    def test_empty_medications_list_returns_error(self):
        result = DrugInteractionCheckSkill().execute({"medications": []})
        assert "error" in result

    def test_non_dict_medication_entries_skipped(self):
        result = DrugInteractionCheckSkill().execute(
            {"medications": ["warfarin", None, {"name": "aspirin"}]}
        )
        # String entries are accepted by name; None skipped.
        assert result["medication_count"] == 2

    def test_names_matched_case_insensitively(self):
        result = DrugInteractionCheckSkill().execute(
            {"medications": [{"name": "Warfarin"}, {"name": "ASPIRIN"}]}
        )
        assert result["has_interactions"] is True


# ---------------------------------------------------------------------------
# diagnostic_assist
# ---------------------------------------------------------------------------


class TestDiagnosticAssistSkill:
    def test_differential_diagnoses_with_confidence(self, diagnostic_input):
        result = DiagnosticAssistSkill().execute(diagnostic_input)
        assert result["skill"] == "diagnostic_assist"
        diagnoses = result["differential_diagnoses"]
        assert len(diagnoses) >= 1
        top = diagnoses[0]
        assert top["condition"]
        assert 0 <= top["confidence"] <= 1
        assert top["supporting_findings"]

    def test_red_flags_from_vitals(self, diagnostic_input):
        result = DiagnosticAssistSkill().execute(diagnostic_input)
        flags = " ".join(result["red_flags"]).lower()
        assert "oxygen" in flags or "spo2" in flags or "hypox" in flags

    def test_urgency_reported(self, diagnostic_input):
        result = DiagnosticAssistSkill().execute(diagnostic_input)
        assert result["urgency"] in ("routine", "urgent", "emergency")
        assert result["urgency"] == "emergency"

    def test_low_risk_symptoms_routine_urgency(self):
        result = DiagnosticAssistSkill().execute(
            {
                "symptoms": ["mild headache", "runny nose"],
                "vitals": {
                    "heart_rate": 72,
                    "blood_pressure_systolic": 118,
                    "temperature_c": 36.8,
                    "oxygen_saturation": 99,
                },
            }
        )
        assert result["urgency"] == "routine"

    def test_recommended_investigations_present(self, diagnostic_input):
        result = DiagnosticAssistSkill().execute(diagnostic_input)
        assert result["recommended_investigations"]

    def test_disclaimer_always_present(self, diagnostic_input):
        result = DiagnosticAssistSkill().execute(diagnostic_input)
        assert "disclaimer" in result
        assert "not a diagnosis" in result["disclaimer"].lower()

    def test_no_symptoms_returns_error(self):
        result = DiagnosticAssistSkill().execute({})
        assert "error" in result

    def test_empty_input_returns_error(self):
        result = DiagnosticAssistSkill().execute("")
        assert "error" in result

    def test_symptoms_without_vitals_still_works(self):
        result = DiagnosticAssistSkill().execute(
            {"symptoms": ["chest pain"]}
        )
        assert result["differential_diagnoses"]
        assert result["red_flags"] == []

    def test_non_string_symptoms_skipped(self):
        result = DiagnosticAssistSkill().execute({"symptoms": [None, 5]})
        assert "error" in result


# ---------------------------------------------------------------------------
# PHI safety through the LangChain entry point
# ---------------------------------------------------------------------------


class TestHealthcareSkillPhiSafety:
    def test_run_masks_phi_in_string_input(self):
        tool = DrugInteractionCheckSkill()
        payload = json.dumps(
            {
                "medications": [
                    {
                        "name": "warfarin",
                        "dose": "5mg",
                        "patient_name": "priya sharma",
                        "phone": "9876543210",
                    },
                    {"name": "aspirin", "dose": "75mg"},
                ]
            }
        )
        output = tool.run(payload)
        assert "priya sharma" not in output
        assert "9876543210" not in output
        parsed = json.loads(output)
        assert parsed["has_interactions"] is True


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


class TestHealthcareSkillRegistration:
    def test_all_three_names_registered_globally(self):
        register_healthcare_skills()
        for name in (
            "clinical_summarization",
            "drug_interaction_check",
            "diagnostic_assist",
        ):
            assert tool_registry.has(name), name

    def test_names_match_skill_classes(self):
        assert sorted(HEALTHCARE_SKILL_NAMES) == sorted(
            cls.model_fields["name"].default for cls in HEALTHCARE_SKILLS
        )

    def test_register_twice_is_idempotent(self):
        register_healthcare_skills()
        register_healthcare_skills()  # no exception

    def test_resolve_from_registry_gives_working_skill(self):
        register_healthcare_skills()
        skills = tool_registry.resolve_tool_names(["drug_interaction_check"])
        assert len(skills) == 1
        output = skills[0].run(
            {"medications": [{"name": "warfarin"}, {"name": "aspirin"}]}
        )
        assert json.loads(output)["has_interactions"] is True

    def test_domain_is_healthcare(self):
        for cls in HEALTHCARE_SKILLS:
            assert cls().domain == "healthcare"

    def test_app_startup_registers_healthcare_skills(self):
        """lifespan startup (register_builtin_skills) registers the skills."""
        from app.main import register_builtin_skills

        register_builtin_skills()
        assert tool_registry.has("clinical_summarization")
        assert tool_registry.has("drug_interaction_check")
        assert tool_registry.has("diagnostic_assist")