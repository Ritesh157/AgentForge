<!-- Written by Euron Code after each task. It is rewritten automatically: put your own rules in
     another file in .euron/rules/. -->

# Learned in this project

- Tests: `python -m pytest 2>&1 | Select-Object -Last 3` works here (passed 21x, last 2026-12-14). Use it to verify changes.
- Tests: `python -m pytest 2>&1 | Select-Object -Last 2` works here (passed 13x, last 2026-12-13). Use it to verify changes.
- Tests: `python -m pytest "tests/test_general_skills.py::TestDocumentQASkill::test_answer_with_evidence" -q 2>&1 | Select-String…` has failed 2x and never passed; check why before relying on it.
- Tests: `python -m pytest tests/test_admin_users.py -v 2>&1 | tail -25` has failed 2x and never passed; check why before relying on it.
