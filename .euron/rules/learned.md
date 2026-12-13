<!-- Written by Euron Code after each task. It is rewritten automatically: put your own rules in
     another file in .euron/rules/. -->

# Learned in this project

- Tests: `python -m pytest 2>&1 | Select-Object -Last 3` works here (passed 22x, last 2026-12-14). Use it to verify changes.
- Tests: `python -m pytest 2>&1 | Select-Object -Last 2` works here (passed 13x, last 2026-12-13). Use it to verify changes.
- Tests: `python -m pytest "tests/test_general_skills.py::TestDocumentQASkill::test_answer_with_evidence" -q 2>&1 | Select-String…` has failed 2x and never passed; check why before relying on it.
- Tests: `python -m pytest tests/test_admin_users.py -v 2>&1 | tail -25` has failed 2x and never passed; check why before relying on it.
- Lint / type check: `python -m pip install "ruff==0.8.6" 2>&1 | Select-Object -Last 3; python -m ruff --version` works here (passed 1x, last 2026-12-14). Use it to verify changes.
- Lint / type check: `python -m ruff --version; python -c "import ruff, pathlib; print(pathlib.Path(ruff.__file__).parent)" 2>$null; Get-Comm…` works here (passed 1x, last 2026-12-14). Use it to verify changes.
