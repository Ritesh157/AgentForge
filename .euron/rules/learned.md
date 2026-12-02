<!-- Written by Euron Code after each task. It is rewritten automatically: put your own rules in
     another file in .euron/rules/. -->

# Learned in this project

- Tests: `python -m pytest -v 2>&1` works here (passed 7x, last 2026-12-02). Use it to verify changes.
- Tests: `python -m pytest -v 2>&1 | tail -35` works here (passed 4x, last 2026-12-02). Use it to verify changes.
- Tests: `python -m pytest tests/test_agent_executor.py::TestFakeAgentExecutor -v 2>&1` has failed 4x and never passed; check why before relying on it.
- Tests: `python -m pytest tests/test_agent_executor.py::TestFakeAgentExecutor::test_fake_handles_crewai_error -v 2>&1` has failed 2x and never passed; check why before relying on it.

## Security (from .euron/security/assessment.md)
- This code base has had: hard-coded password or secret (SEC004). Move the value to an environment variable or secret manager; never commit real credentials. Do not add more; fix the existing ones when you touch those files.
