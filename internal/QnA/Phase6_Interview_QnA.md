# Phase 6 — Interview Q&A

> Interview questions and answers for **Phase 6 — Domain Skills & Privacy Shield** (P6-1 PHI masking, P6-2 finance skills, P6-3 healthcare skills, P6-4 general skills, P6-5 skill versioning).

---

## General & Architecture

**Q1. What was the goal of Phase 6?**
Two things: give agents *real abilities* and *protect patient privacy*. Phase 3 built the executor engine but it had no tools registered — agents could talk but not *do*. Phase 6 built the skill library (11 skills across finance, healthcare and general tiers) and the PHI masking pipeline that guarantees patient identities never reach the OpenAI API — a hard requirement under India's DPDP Act.

**Q2. Why is masking *before* the OpenAI call the right design, instead of filtering responses or prompting the AI?**
Because you cannot leak what was never sent. Masking is a mandatory step inside the executor's run path — the raw text physically never leaves the process. Prompting the AI to "ignore patient details" relies on model behaviour, which can be jailbroken or simply wrong; post-hoc filtering assumes the model didn't already see (and memorise/log) the identity. Masking makes the safe path the *only* path.

**Q3. What is a "skill" in AgentForge, technically?**
A Python class extending `BaseSkill`, which extends LangChain's `BaseTool`. The base class adds a `domain` field, tags, a `skill_version`, and structured logging. Each skill takes structured JSON input and returns a structured dict output. They register into a global registry by name, and `AgentExecutor` resolves them from `AgentConfig.tools` at run time.

**Q4. Why structured input/output instead of free text?**
Reliability and auditability. A skill like `risk_assessment` receiving `{exposures: [...]}` and returning `{rating: "high", reasons: [...]}` gives deterministic, testable behaviour. The LLM's job is then only what it's genuinely good at — explaining and deciding — not arithmetic, which calculators and code do better.

**Q5. Why do skills run in-process rather than as separate microservices?**
Deployment simplicity and a stronger privacy guarantee. Skills and the masker are library code, not services — no extra containers, ports, queues or network rules. Because the masker sits in the same call graph as the executor, no network path can bypass it; there is nothing to firewall. We'd revisit this only if skills needed independent scaling or heavy isolation (e.g. untrusted code).

**Q6. How does Phase 6 relate to the earlier phases?**
It reuses Phase 3's extension points: the executor already resolved tool names from `AgentConfig.tools`, and Phase 3's `tool_registry` stayed in place as a backward-compatible mirror. No router, schema or compose changes were needed — Phase 6 extended the system rather than replacing it.

**Q7. What is the DPDP Act and why does it drive this phase?**
India's Digital Personal Data Protection Act (2025) governs processing of personal data, including health data, with duties like consent, retention limits and 72-hour breach reporting. Most duties start in May 2027, but the project's rule is stricter: synthetic patient data only until privacy review, and identifiers masked before any OpenAI call. Phase 6 builds that compliance into the machine.

---

## P6-1 · PHI Masking Pipeline

**Q8. What identifiers does the masker detect?**
Names, dates of birth, street addresses, phone numbers, email addresses, medical record numbers (MRN), Aadhaar-style numbers and PAN-style tax numbers — each detected with typed patterns.

**Q9. How does masking work mechanically?**
`mask(text)` scans the text, replaces each detected identifier with a typed token — `[[NAME_1]]`, `[[PHONE_1]]` — and returns a mapping table from token to real value. `restore(text, mapping)` swaps tokens back. Typed tokens keep the *shape* of the sentence, so the AI can still reason about "a person called X phoned on Y" without knowing who X is.

**Q10. Where is the mapping table stored, and why?**
Only in process memory, for the duration of one run. It is never written to the database, never sent over any port, and never printed in logs. That way there is no persisted artefact to steal, leak or subpoena from our stores — the re-identification key simply evaporates when the run ends.

**Q11. Why regex-based detection instead of an NLP service or an LLM?**
Determinism, latency and privacy. Regex runs offline in microseconds with no network call and no new data egress — using an external NLP service to *find* patient identities would itself be an egress. An LLM-based masker would be slower, costlier and non-deterministic, which is wrong for a compliance control. Deterministic patterns are also fully testable.

**Q12. What are the limitations of regex masking, and how do you mitigate them?**
It can miss unusual formats or nicknames, and may over-match. Mitigations: the project rule of synthetic data until privacy review; structured-field masking (healthcare skills take typed fields, not prose, so identifiers are caught structurally); masking is a first layer, not the only one; and the pattern set is centralised so it can be extended in one place.

**Q13. What happens if the AI's answer contains a token the masker didn't create?**
`restore` only replaces tokens present in that run's mapping — unknown tokens are left untouched, so a hallucinated `[[NAME_9]]` can never accidentally insert real data.

**Q14. Is masking applied to logs too?**
Yes — the standing rule is identifiers stay out of logs. Run logs record input/output after masking in the executor path, and the mapping is never logged, so even log aggregation can't reconstruct identities.

---

## P6-2 · Finance Skills

**Q15. What are the four finance skills and what does each do?**
`portfolio_analysis` — analyses a holdings list and reports allocation and performance. `risk_assessment` — takes exposures and produces a risk rating with reasons. `financial_reporting` — turns raw numbers into a structured summary. `market_research` — organises market data into a comparable snapshot.

**Q16. Show me the design of one skill.**
All skills extend `BaseSkill` (itself a LangChain `BaseTool`). The class declares `name`, `description`, `domain="finance"`, `tags`, `skill_version`, and implements `execute(input_data) -> dict`. It validates its input, does deterministic computation (totals, percentages, rating rules), and returns a structured dict. Example: `risk_assessment` receives `{exposures: [...]}` and returns `{rating, reasons, concentration_score}`.

**Q17. How are the finance skills registered and made available to agents?**
`register_finance_skills()` is called during the FastAPI lifespan startup; it registers each class into the global registry. Idempotent — re-registering the same class is a no-op, so restarts are safe. At run time the executor reads `AgentConfig.tools` and resolves names/versions to fresh instances.

**Q18. Why a per-domain module (`finance.py`, `healthcare.py`, `general.py`)?**
Separation of concerns and independent evolution. A finance rule change touches only `finance.py`; a new domain is one new file plus one register call. The shared `BaseSkill` contract keeps them interchangeable.

---

## P6-3 · Healthcare Skills

**Q19. What are the three healthcare skills?**
`clinical_summarization` — condenses a long patient record into a short structured summary. `drug_interaction_check` — flags known harmful drug combinations from a medicine list. `diagnostic_assist` — suggests possible causes from symptoms/findings.

**Q20. Are these skills making medical decisions?**
No — they are decision *support*. They return suggestions, flags and summaries for a qualified clinician; the human stays the decision maker. That framing matters both clinically and legally, and it's why outputs are structured evidence, not verdicts.

**Q21. How do healthcare skills work with PHI masking?**
They're designed to accept structured fields (medicine lists, age, symptoms) rather than raw prose. The masker handles structured fields too, so identifiers are masked structurally — even before free-text analysis. Privacy and skills compose without extra wiring.

**Q22. What stops a drug-interaction check from being wrong?**
It's rule-based over a known interaction set — deterministic and auditable — and the output explicitly marks itself as support for a clinician. The design intent: never miss the obvious clash, and never let the tool's output be the sole basis for a decision.

---

## P6-4 · General Skills

**Q23. What are the four general skills?**
`document_qa` — answers questions about a document. `data_extraction` — pulls key facts from messy text. `report_generation` — assembles information into a formatted report. `web_search` — looks up information from the web.

**Q24. Why a "general" tier at all — why not put document QA in each domain?**
They're domain-independent; duplicating them per domain would mean three copies drifting apart. The three-tier split mirrors real teams: department specialists (finance, healthcare) plus shared office tools (general) that every agent can use.

**Q25. Doesn't `web_search` break the privacy story?**
No — because the skills operate on data the crew hands them, which is already masked. The privacy gate is at the executor boundary: anything leaving toward an external service has passed through the masker first. A general skill can't see identities because it never receives them.

---

## P6-5 · Skill Versioning

**Q26. What problem does skill versioning solve?**
Silent behaviour drift. Without versions, improving `risk_assessment` would instantly change every agent using it — including agents a compliance team approved last quarter. With pins, an agent records the exact skill version it uses; improvements ship as new versions, and existing agents keep their behaviour until deliberately upgraded.

**Q27. What does a "pin" look like?**
An entry in `AgentConfig.tools`: `"risk_assessment"` (bare — resolves to the registered version), `"risk_assessment@1.0.0"` (exact semver), or `"risk_assessment@1"` (major — picks the highest registered version in major 1).

**Q28. How does the registry store versions?**
`SkillRegistry` maps `name → {version → class}`, so multiple versions of one skill coexist. Each skill class carries its own `skill_version` field (default `1.0.0`); registering the same name+version is idempotent, but a *different class* at the same name+version raises an error — the catalogue can't conflict with itself.

**Q29. Where does validation happen, and what happens on failure?**
At the API boundary. Agent create/update passes `config.tools` through `SkillRegistry.validate()`: unknown skill, unregistered version or malformed pin returns **HTTP 400 immediately** — bad configurations never reach the database. Bare names are normalised to explicit pins (`"risk_assessment"` → `"risk_assessment@1.0.0"`) at save time, so what was approved is exactly what's stored.

**Q30. Why is run-time resolution *lenient* while save-time validation is *strict*?**
Different failure costs. At save time a bad pin can and should be rejected — the user is there to fix it. At run time, one stray unresolvable pin should degrade a single agent (skip the tool, log a warning), not crash the platform or block all runs. Strict in, forgiving out.

**Q31. Where is the version stored — database or code?**
On the skill class, in code. The version travels with the implementation, so the catalogue can never drift from what's actually shipped. The *pins* live in the database (`AgentConfig.tools`), recording which version each agent uses.

**Q32. What does `sync_to_tool_registry()` do?**
It mirrors every registered skill class into the Phase 3 `tool_registry` as well. That keeps the old extension point working — nothing downstream broke — while the new versioned registry becomes the source of truth.

**Q33. What happens if you register the same skill name at two different versions?**
That's allowed and expected — it's the point. Both versions coexist; pins select between them. What's *not* allowed is two different classes claiming the same name at the same version — that raises a `ValueError` at registration.

---

## Test Coverage

**Q34. How is Phase 6 tested?**
Every piece: PHI mask/restore round-trips (including unknown tokens and structured fields), each of the 11 skills (valid input, invalid input, boundary values), pin parsing (`parse_tool_pin` — exact, major, bare, malformed), registry behaviour (idempotent register, version conflicts, fork isolation), API-level 400s for unknown skills/wrong versions/malformed pins, pin normalisation on create and update, and executor resolution of pinned tools with a mocked CrewAI.

**Q35. How do you test without calling OpenAI?**
The executor path is tested with fakes: `FakeAgentExecutor` / monkeypatched CrewAI components and a stubbed `OpenAIClient.get_llm`. Skill tests are pure function calls. The whole suite (475 tests) runs offline and deterministically — a project hard rule: no network in tests.

**Q36. Why did existing CRUD tests break when you added validation?**
They used placeholder tool names (`"calculator"`, `"tool-a"`) that were never real skills. Under P6-5 those are correctly rejected with 400, so the tests were updated to use real skills (`document_qa`) — plus a new test asserting the 400 for unknown tools. Also, ASGITransport doesn't run the app lifespan, so API tests now register built-in skills explicitly.

---

## Schema & Data Details

**Q37. What changed in the data model?**
Nothing at the database level — `AgentConfig.tools` was always a JSON list. What changed is its *semantics*: entries are now validated pins (`name` or `name@version`), normalised on save. No migration was needed.

**Q38. What are the error codes for skill issues?**
400 Bad Request for any invalid tool pin (unknown skill, unregistered version, malformed entry) — consistent with the project convention that invalid configuration is a 400. 404/403 for ownership issues are unchanged.

**Q39. Can an agent reference a skill from another domain?**
Yes. The registry doesn't care about domains — `domain` is metadata for humans and templates. A healthcare agent may legitimately use `document_qa` or even a finance skill; validation only checks the skill exists at the pinned version.

---

## Design Trade-offs & Follow-ups

**Q40. Why regex masking instead of a proper NER model?**
Determinism, zero egress, microseconds of latency, and full testability. A trained NER model would catch subtler identifiers but introduces a model dependency into a compliance control — and training/running it on Indian patient data raises its own DPDP questions. The regex set is centralised so it can be extended, and structured-field masking covers the healthcare path. Revisit with the privacy review.

**Q41. What are the known limitations?**
Regex can't catch unusual name formats or contextual references; version pins don't prevent a *major* upgrade someone makes deliberately (by design — that's a governed change, but it is a change); `web_search` results depend on an external service that could change behaviour; and the interaction set behind `drug_interaction_check` needs clinical curation.

**Q42. What would you do next with more time?**
Persist a skill-version history so audits can show exactly which versions ran when; add a `GET /api/skills/` catalogue endpoint so the UI can browse available skills and versions; move agent runs to a queue (Celery/Redis) once load requires it; and wire the DPDP retention/deletion hooks (Phase 8) against the masking audit trail.

**Q43. If you had to redo Phase 6, what would you change?**
Ship the versioned registry from P6-1 instead of P6-5 — bare-name registration was fine short-term but forced a second registry layer and a mirror. Also, start the API pin-validation earlier: the CRUD tests only learned about real skills at the very end of the phase.