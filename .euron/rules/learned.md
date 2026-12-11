<!-- Written by Euron Code after each task. It is rewritten automatically: put your own rules in
     another file in .euron/rules/. -->

# Learned in this project

- Tests: `python -m pytest 2>&1 | Select-Object -Last 3` works here (passed 10x, last 2026-12-08). Use it to verify changes.
- Tests: `python -m pytest 2>&1 | Select-Object -Last 5` works here (passed 10x, last 2026-12-12). Use it to verify changes.
- Tests: `python -m pytest "tests/test_general_skills.py::TestDocumentQASkill::test_answer_with_evidence" -q 2>&1 | Select-String…` has failed 2x and never passed; check why before relying on it.
- Tests: `python -m pytest tests/test_admin_users.py -v 2>&1 | tail -25` has failed 2x and never passed; check why before relying on it.

## Security (from .euron/security/assessment.md)
- This code base has had: hard-coded password or secret (SEC004). Move the value to an environment variable or secret manager; never commit real credentials. Do not add more; fix the existing ones when you touch those files.
