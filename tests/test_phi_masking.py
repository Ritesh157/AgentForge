"""
Tests for the PHI masking pipeline (P6-1).

Covers:
- PHIMasker.mask(): identifiers replaced by tokens, mapping recorded
- PHIMasker.restore(): tokens mapped back to originals
- Round-trip: mask → restore returns the original text
- AgentExecutor.run(): input masked before the LLM call, output restored
- run_agent endpoint: AgentLog row stores masked input (identifiers out of logs)
- P9-4: no raw identifier ever reaches the mocked OpenAI boundary
  (litellm.completion payload, AgentLog row, audit details)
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


# -----------------------------------------------------------------------
# P9-4 — no raw identifiers reach the OpenAI mock
# -----------------------------------------------------------------------


_RAW_PII = [
    "Aarav",
    "Sharma",
    "aarav.sharma@example.com",
    "9876543210",
    "1234 5678 9012",
    "ABCDE1234F",
    "PT-99887",
]


def _assert_no_raw_pii(payload) -> None:
    """Assert that none of the raw identifiers appear anywhere in *payload*
    (string, dict, list — checked recursively)."""
    if isinstance(payload, str):
        for identifier in _RAW_PII:
            assert identifier not in payload, (
                f"raw identifier {identifier!r} leaked into LLM payload"
            )
    elif isinstance(payload, dict):
        for value in payload.values():
            _assert_no_raw_pii(value)
    elif isinstance(payload, (list, tuple)):
        for value in payload:
            _assert_no_raw_pii(value)


class TestNoRawIdentifiersReachOpenAIMock:
    """P9-4: confirm no raw identifiers reach the OpenAI mock.

    The OpenAI boundary is patched at the lowest testable point: the real
    AgentExecutor runs, but ``litellm.completion`` (what the OpenAI SDK
    ultimately calls) is mocked and every prompt it receives is inspected.
    """

    PHI_INPUT = (
        "Summarise patient Aarav Sharma: aarav.sharma@example.com, "
        "9876543210, Aadhaar 1234 5678 9012, PAN ABCDE1234F, MRN: PT-99887."
    )

    def _config(self):
        # The task description includes {input} so the agent's input text
        # actually flows into the CrewAI prompt (and therefore into the
        # captured litellm.completion payloads) — otherwise the check that
        # no raw identifiers reach the LLM would be vacuous.
        return {
            "llm_params": {"model": "gpt-4o"},
            "tools": [],
            "crewai_config": {
                "roles": [{"role": "Reviewer", "goal": "Summarise"}],
                "tasks": [{"description": "Summarise this note: {input}"}],
            },
        }

    def _run_capturing_llm_payload(self, input_text, mock_output="Final Answer: done"):
        """Run AgentExecutor with litellm.completion mocked; return captured
        JSON payloads (one per LLM call) and the run response."""
        from app.services.agent_executor import AgentExecutor

        captured_payloads: list[dict] = []

        def _fake_completion(**kwargs):
            captured_payloads.append(kwargs)
            content = mock_output
            from litellm.types.utils import Choices, Message, ModelResponse

            msg = Message(content=content, role="assistant")
            choice = Choices(message=msg, finish_reason="stop", index=0)
            return ModelResponse(
                id="phi-test-id",
                choices=[choice],
                created=0,
                model="fake-model",
                object="chat.completion",
                usage=None,
            )

        with patch(
            "app.services.openai_client.OpenAIClient"
        ) as MockClient, patch("litellm.completion", side_effect=_fake_completion):
            MockClient.return_value.sanitize_llm_params.side_effect = (
                lambda p: p
            )
            response = AgentExecutor().run(input_text=input_text, config=self._config())

        return captured_payloads, response

    def test_llm_prompt_contains_no_raw_identifiers(self):
        """Every prompt sent to the OpenAI mock is masked."""
        captured, response = self._run_capturing_llm_payload(self.PHI_INPUT)
        assert response.status == "completed"
        assert captured, "the OpenAI mock was never called"
        for payload in captured:
            _assert_no_raw_pii(payload)

    def test_llm_prompt_carries_no_raw_input(self):
        """The raw user text never reaches the LLM — neither raw nor partial."""
        captured, _ = self._run_capturing_llm_payload(self.PHI_INPUT)
        prompts = [
            str(message.get("content", ""))
            for payload in captured
            for message in payload.get("messages", [])
        ]
        assert prompts, "no prompt messages captured"
        # No prompt carries any fragment of the raw identifiers.
        for prompt in prompts:
            for fragment in ("Aarav", "aarav", "9876543210", "ABCDE", "PT-99887"):
                assert fragment not in prompt

    def test_output_tokens_restored_no_raw_token_in_final_output(self):
        """Model output echoing tokens is restored before returning."""
        _, response = self._run_capturing_llm_payload(
            self.PHI_INPUT,
            mock_output="Final Answer: [[NAME_1]] and [[AADHAAR_1]] reviewed.",
        )
        assert "Aarav Sharma" in response.output
        assert "1234 5678 9012" in response.output
        assert "[[" not in response.output


class TestAuditLogPHIMasking:
    """P9-4: the audit trail (P8-1) must also stay free of raw identifiers."""

    @pytest.fixture
    async def run_with_phi(self, client, token_a, test_db_path):
        """Create + run an agent with PHI; return (run_id, masked input)."""
        resp = await client.post(
            "/api/agents/",
            json={"name": "PHI audit agent"},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        agent_id = resp.json()["id"]
        resp = await client.post(
            f"/api/agents/{agent_id}/run",
            json={"input": "Review Aarav Sharma, aarav.sharma@example.com, 9876543210"},
            headers={"Authorization": f"Bearer {token_a}"},
        )
        data = resp.json()
        return data["id"], data["input"]

    @pytest.mark.anyio
    async def test_audit_details_store_masked_input_only(self, run_with_phi, test_db_path):
        """audit_logs.details contains the masked input, never the raw text."""
        import json

        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker

        from app.models.audit_log import AuditLog

        run_id, masked_input = run_with_phi

        engine = create_engine(f"sqlite:///{test_db_path}", connect_args={"check_same_thread": False})
        db = sessionmaker(bind=engine)()
        try:
            audits = (
                db.query(AuditLog)
                .filter(AuditLog.action == "agent.run")
                .all()
            )
            assert audits, "no agent.run audit rows recorded"
            matching = [
                audit
                for audit in audits
                if run_id in (audit.details or "")
            ]
            assert matching, "no audit row for this run"
            for audit in matching:
                _assert_no_raw_pii(audit.details)
                # And the masked input really is what got recorded.
                details = json.loads(audit.details)
                assert details["input"] == masked_input
        finally:
            db.close()
            engine.dispose()

    @pytest.mark.anyio
    async def test_agent_log_row_free_of_raw_phi(self, run_with_phi, test_db_path):
        """The AgentLog row (and its output once filled) stays identifier-free."""
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker

        from app.models.agent_log import AgentLog

        run_id, _ = run_with_phi

        engine = create_engine(f"sqlite:///{test_db_path}", connect_args={"check_same_thread": False})
        db = sessionmaker(bind=engine)()
        try:
            log_row = db.query(AgentLog).filter(AgentLog.id == run_id).first()
            assert log_row is not None
            _assert_no_raw_pii(log_row.input)
            # The output may be NULL if the background task has not finished;
            # whatever it holds must not be raw PHI either.
            if log_row.output:
                _assert_no_raw_pii(log_row.output)
        finally:
            db.close()
            engine.dispose()