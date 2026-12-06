"""
Tests for the PHI masking pipeline (P6-1).

Covers:
- PHIMasker.mask(): identifiers replaced by tokens, mapping recorded
- PHIMasker.restore(): tokens mapped back to originals
- Round-trip: mask → restore returns the original text
- AgentExecutor.run(): input masked before the LLM call, output restored
- run_agent endpoint: AgentLog row stores masked input (identifiers out of logs)
"""

import re
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest


# -----------------------------------------------------------------------
# PHIMasker — mask()
# -----------------------------------------------------------------------


class TestPHIMaskMask:
    def test_masks_email(self):
        from app.services.phi_masking import PHIMasker

        result = PHIMasker().mask("Contact priya.sharma@example.com for details.")
        assert "priya.sharma@example.com" not in result.masked_text
        assert "[[EMAIL_1]]" in result.masked_text
        assert result.mapping["[[EMAIL_1]]"] == "priya.sharma@example.com"

    def test_masks_aadhaar(self):
        from app.services.phi_masking import PHIMasker

        result = PHIMasker().mask("Aadhaar: 1234 5678 9012")
        assert "1234 5678 9012" not in result.masked_text
        assert "[[AADHAAR_1]]" in result.masked_text

    def test_masks_indian_phone(self):
        from app.services.phi_masking import PHIMasker

        result = PHIMasker().mask("Call 9876543210 or +91 98765 43210")
        assert "9876543210" not in result.masked_text
        assert any(t.startswith("[[PHONE_") for t in result.mapping)

    def test_masks_pan(self):
        from app.services.phi_masking import PHIMasker

        result = PHIMasker().mask("PAN ABCDE1234F on file.")
        assert "ABCDE1234F" not in result.masked_text
        assert "[[PAN_1]]" in result.masked_text

    def test_masks_mrn(self):
        from app.services.phi_masking import PHIMasker

        result = PHIMasker().mask("MRN: PT-99887 assigned to the ward.")
        assert "PT-99887" not in result.masked_text
        assert "[[MRN_1]]" in result.masked_text

    def test_masks_names(self):
        from app.services.phi_masking import PHIMasker

        result = PHIMasker().mask("Patient Aarav Sharma admitted yesterday.")
        assert "Aarav Sharma" not in result.masked_text
        assert any(t.startswith("[[NAME_") for t in result.mapping)
        assert result.mapping["[[NAME_1]]"] == "Aarav Sharma"

    def test_masks_multiple_identifiers(self):
        from app.services.phi_masking import PHIMasker

        text = "Vijay Verma (vijay@example.com, 9876543211) — Aadhaar 2345 6789 0123"
        result = PHIMasker().mask(text)
        assert len(result.mapping) >= 4
        for original in result.mapping.values():
            assert original not in result.masked_text

    def test_no_phi_untouched(self):
        from app.services.phi_masking import PHIMasker

        text = "The quarterly market report looks bullish."
        result = PHIMasker().mask(text)
        assert result.masked_text == text
        assert result.mapping == {}

    def test_empty_text(self):
        from app.services.phi_masking import PHIMasker

        result = PHIMasker().mask("")
        assert result.masked_text == ""
        assert result.mapping == {}

    def test_repr_does_not_leak_mapping(self):
        from app.services.phi_masking import PHIMasker

        result = PHIMasker().mask("Vijay Verma vijay@example.com")
        assert "vijay@example.com" not in repr(result)
        assert "Vijay Verma" not in repr(result)


# -----------------------------------------------------------------------
# PHIMasker — restore()
# -----------------------------------------------------------------------


class TestPHIMaskRestore:
    def test_restore_round_trip(self):
        from app.services.phi_masking import PHIMasker

        masker = PHIMasker()
        text = "Patient Aarav Sharma (aarav.sharma@example.com, 9876543210) needs review."
        masked = masker.mask(text)
        restored = masker.restore(masked.masked_text, masked.mapping)
        assert restored == text

    def test_restore_handles_rephrased_output(self):
        from app.services.phi_masking import PHIMasker

        masker = PHIMasker()
        masked = masker.mask("Vijay Verma at vijay@example.com")
        # Model echoes the token in a sentence of its own
        output = "The patient [[NAME_1]] can be reached at [[EMAIL_1]]."
        restored = masker.restore(output, masked.mapping)
        assert restored == "The patient Vijay Verma can be reached at vijay@example.com."

    def test_restore_unknown_token_left_as_is(self):
        from app.services.phi_masking import PHIMasker

        masker = PHIMasker()
        masked = masker.mask("Vijay Verma")
        output = "Unknown [[EMAIL_99]] and known [[NAME_1]]."
        restored = masker.restore(output, masked.mapping)
        assert "[[EMAIL_99]]" in restored  # invented token left alone
        assert "Vijay Verma" in restored

    def test_restore_empty_mapping(self):
        from app.services.phi_masking import PHIMasker

        masker = PHIMasker()
        assert masker.restore("plain text", {}) == "plain text"
        assert masker.restore("", {"[[NAME_1]]": "Vijay Verma"}) == ""


# -----------------------------------------------------------------------
# AgentExecutor — masking wired into the run
# -----------------------------------------------------------------------


class TestExecutorPHIMasking:
    @pytest.fixture
    def executor(self):
        from app.services.agent_executor import AgentExecutor

        return AgentExecutor()

    def _run_with_mocks(self, executor, input_text, crew_output):
        """Run executor with mocked CrewAI; return (response, kickoff_inputs)."""
        mock_crew_output = MagicMock()
        mock_crew_output.raw = crew_output
        mock_crew_instance = MagicMock()
        mock_crew_instance.kickoff.return_value = mock_crew_output

        with (
            patch(
                "app.services.agent_executor._import_crewai_components",
                return_value=(MagicMock(), MagicMock(), MagicMock()),
            ),
            patch("app.services.openai_client.OpenAIClient") as MockClient,
        ):
            mock_client_instance = MagicMock()
            MockClient.return_value = mock_client_instance
            mock_client_instance.get_llm.return_value = MagicMock()
            mock_client_instance.sanitize_llm_params.side_effect = lambda p: p

            # Patch the CrewAI components used inside run(): the Crew class
            # returns our mock crew instance; Agent/Task classes are dummies.
            with patch(
                "app.services.agent_executor._import_crewai_components",
                return_value=(
                    MagicMock(return_value=mock_crew_instance),
                    MagicMock(),
                    MagicMock(),
                ),
            ):
                config = {
                    "llm_params": {},
                    "tools": [],
                    "crewai_config": {
                        "roles": [{"role": "Reviewer", "goal": "Summarise"}],
                        "tasks": [{"description": "Summarise the note"}],
                    },
                }
                response = executor.run(input_text=input_text, config=config)

        kickoff_inputs = mock_crew_instance.kickoff.call_args.kwargs["inputs"]
        return response, kickoff_inputs

    def test_input_masked_before_llm_call(self, executor):
        """crew.kickoff receives the MASKED input, never the identifiers."""
        text = "Summarise note for Aarav Sharma, aarav@example.com, 9876543210."
        _, kickoff_inputs = self._run_with_mocks(executor, text, "Final Answer: ok")
        sent = kickoff_inputs["input"]
        assert "Aarav Sharma" not in sent
        assert "aarav@example.com" not in sent
        assert "9876543210" not in sent
        assert "[[" in sent  # masked tokens present

    def test_output_restored_after_llm_call(self, executor):
        """Tokens echoed by the model are restored to the original values."""
        text = "Note for Aarav Sharma at aarav@example.com"
        response, _ = self._run_with_mocks(
            executor,
            text,
            "Final Answer: Patient [[NAME_1]] (aarav) — see [[EMAIL_1]].",
        )
        assert response.status == "completed"
        assert "Aarav Sharma" in response.output
        assert "[[NAME_1]]" not in response.output


# -----------------------------------------------------------------------
# run_agent endpoint — masked input stored in the log
# -----------------------------------------------------------------------


class TestRunEndpointPHIMasking:
    @pytest.mark.anyio
    async def test_log_stores_masked_input(self, client, token_a):
        resp = await client.post(
            "/api/agents/",
            json={"name": "PHI agent"},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        agent_id = resp.json()["id"]

        phi_input = "Summarise Aarav Sharma's chart, email aarav.sharma@example.com"
        resp = await client.post(
            f"/api/agents/{agent_id}/run",
            json={"input": phi_input},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 202
        data = resp.json()
        # The 202 response must not echo the identifiers
        assert "Aarav Sharma" not in data["input"]
        assert "aarav.sharma@example.com" not in data["input"]
        assert "[[" in data["input"]

    @pytest.mark.anyio
    async def test_log_row_input_is_masked(self, client, token_a):
        resp = await client.post(
            "/api/agents/",
            json={"name": "PHI agent 2"},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        agent_id = resp.json()["id"]

        phi_input = "Call 9876543210, patient Meena Reddy"
        resp = await client.post(
            f"/api/agents/{agent_id}/run",
            json={"input": phi_input},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 202

        run_id = resp.json()["id"]
        resp = await client.get(
            f"/api/agents/{agent_id}/runs/{run_id}/",
            headers={"Authorization": f"Bearer {token_a}"},
        )
        assert resp.status_code == 200
        assert "9876543210" not in resp.json()["input"]
        assert "Meena" not in resp.json()["input"]