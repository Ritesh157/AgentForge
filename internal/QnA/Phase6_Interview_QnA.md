# AgentForge — Interview QnA (Phase 6: Domain Skills & PHI Masking)

> Covers all questions and answers about the work done in Phase 6 — the PHI masking pipeline (P6-1), finance skills (P6-2), healthcare skills (P6-3), general skills (P6-4), and the versioned skill registry (P6-5).

---

## P6-1 · PHI Masking Pipeline

**Q: What is PHI masking and why is it needed?**

A: PHI (Protected Health Information) is anything that identifies a patient — name, phone, email, Aadhaar, ABHA health ID, PAN card number, hospital MRN. The AI model (OpenAI) runs on external servers, so identifiable patient data must never be sent there. The masking pipeline de-identifies the text before the OpenAI call and restores the real values in the output afterwards, so the user sees names again but the outside world never does. It's required by the project's hard rule and aligned with India's DPDP Act 2025.

**Q: How does the mask/restore pipeline work?**

A: Two steps. `PHIMasker.mask(text)` scans the input with an ordered set of regex patterns and replaces every identifier with a typed token — `[[NAME_1]]`, `[[PHONE_1]]`, `[[AADHAAR_1]]` — recording each original in a per-run `mapping` dict. The crew runs on the masked text. `PHIMasker.restore(output, mapping)` then swaps tokens back to originals in the model's answer. The result of `mask()` is a `PHIMaskingResult` holding the masked text and the mapping.

**Q: Why regex instead of an NLP service or an LLM redaction prompt?**

A: Determinism and independence. A masking function must be exactly repeatable, never hallucinate a redaction, and never depend on the network — masking itself cannot be a new privacy or availability risk. Regex gives all three and is trivially unit-testable without any OpenAI key.

**Q: Which entities does the masker detect?**

A: Seven structured identifier types plus free-text names, matched in a fixed order: email, Aadhaar (12-digit), ABHA (16-digit), PAN (5 letters + 4 digits + 1 letter), international phone, Indian 10-digit phone, MRN/patient-id labels, and common Indian given + family names. Order matters: structured patterns run first so a name inside an already-masked span is never double-masked.

**Q: Why are the tokens shaped `[[TYPE_n]]`?**

A: They're engineered to survive the journey: the double-bracket form is vanishingly unlikely in natural text, so it never collides with real content, and it survives CrewAI prompt templating and LLM rephrasing well enough to be restored. The type label and counter make each occurrence unique per run.

**Q: How does the name detection avoid mangling ordinary prose?**

A: It's deliberately conservative: only known Indian given and family name patterns are masked; unknown capitalised words are left alone. Structured identifiers are always caught by their exact formats regardless. The limitation is documented in the module, and the healthcare skills are designed to send structured fields — which are masked with certainty.

**Q: Where does the token-to-original mapping live, and how do you keep it safe?**

A: Only in process memory for the duration of one run — never written to disk, never in the database, never logged. Even the log line reports only the *count* of masked identifiers. The `PHIMaskingResult.__repr__` deliberately prints the token names but never the mapping, so even debug output can't leak PHI.

**Q: What happens if the LLM invents or mangles a token in its output?**

A: `restore()` only substitutes tokens that exist in the mapping; unknown or partial tokens are left as-is. The restore step is therefore a safe no-op on anything unexpected — it can never corrupt the output.

**Q: How is masking enforced so it can't be forgotten?**

A: Defence in depth — three independent layers. Layer 1: `AgentExecutor.run()` masks the agent's input before any OpenAI call. Layer 2: `BaseSkill._run()` masks any skill input (so even finance skills never see patient data). Layer 3: healthcare skills scrub their structured *outputs* via `_scrub_phi()`. Each layer works alone; removing any one still leaves the other two.

**Q: What gets stored in the agent logs?**

A: Only coded text. The `AgentLog` row is written from the run's masked input, so PostgreSQL and its volume are PHI-free at rest, and the Docker log stream carries no identifiers either — only mask counts.

---

## P6-2 · BaseSkill & Finance Skills

**Q: What is `BaseSkill` and how does it relate to the Phase 3 tool scaffolding?**

A: `BaseSkill` is the shared base class for all domain skills, built directly on Phase 3's `AgentForgeBaseTool` LangChain scaffolding. It owns the contract every skill inherits: an abstract `execute()` returning a structured dict, input normalisation (`_to_dict`), and the `_run()` entry point that parses, masks input (Layer 2), logs, executes, and serialises the result to JSON. Because it extends the existing tool base, skills plug into `tool_registry` and the executor with zero framework changes.

**Q: What happens if a skill receives malformed input?**

A: It never crashes the run. `_to_dict()` normalises: dicts pass through, JSON strings are parsed, and anything invalid or non-dict is wrapped as `{"raw_input": ...}` — the skill then reports missing data instead of raising. A bad request degrades gracefully into a "couldn't process this" answer.

**Q: Which finance skills shipped and what do they do?**

A: Four:
- `portfolio_analysis` — asset allocation, concentration metrics, performance vs benchmark.
- `risk_assessment` — market/credit/liquidity exposure with risk ratings.
- `financial_reporting` — structured report sections from raw figures.
- `market_research` — market overview, trends, sentiment.

**Q: Why are the skills deterministic rather than LLM-powered?**

A: Division of labour. The skill *measures* (exact percentages, exact ratings — no rounding drift, no hallucinated numbers); the LLM *reasons and explains* in language. Putting the numeric work in code makes financial results exact and auditable; putting the prose work in the LLM is where its creativity adds value.

**Q: Why don't skills make network calls?**

A: Trust boundary. Skill code holds no API keys and makes no outbound requests — `web_search` even ranks only *already-supplied* results. This keeps the container's egress surface unchanged (still one HTTPS destination, OpenAI) and keeps skills fully testable offline.

**Q: How do skills register themselves?**

A: Each family module exposes a `register_*_skills()` function that registers its classes into the global `tool_registry`. Registration is idempotent — the same class twice is a no-op, mirroring the Phase 5 template seeding pattern.

---

## P6-3 · Healthcare Skills

**Q: Which healthcare skills shipped?**

A: Three:
- `clinical_summarization` — structures a messy clinical note against canonical sections (presenting complaint, history, examination, diagnosis, medications, plan).
- `drug_interaction_check` — drug-drug and drug-allergy safety findings.
- `diagnostic_assist` — differential diagnoses from symptoms and vitals, with red flags, urgency rating, and suggested investigations.

**Q: How do healthcare skills keep results PHI-safe?**

A: Two-sided masking. The base class masks the skill's *input* (Layer 2), and these skills additionally run `_scrub_phi()` over their structured *output* (Layer 3) — a helper that walks every value in the result dict and masks any identifier found. So a structured result can never smuggle a name, phone, or Aadhaar number toward the OpenAI call.

**Q: Why does `diagnostic_assist` include a disclaimer?**

A: Because it supports, never replaces, clinical judgment. The output always carries a "not a diagnosis" note — an intentional guardrail so downstream consumers (and the LLM) treat the output as decision *support*. For a healthcare product facing regulators and clinicians, that boundary is a feature, not boilerplate.

**Q: What data were these skills tested with?**

A: Synthetic patient data only — the project's hard rule until a privacy review approves real data. Fixtures in `tests/test_healthcare_skills.py` are entirely synthetic, so no CI run or developer laptop ever touches real PHI.

**Q: Why canonical note sections?**

A: Predictability downstream. `clinical_summarization` maps notes onto fixed section names, so `drug_interaction_check` and other skills can rely on a known structure instead of guessing where "medications" lives in free text.

---

## P6-4 · General Skills & Executor Wiring

**Q: Which general skills shipped and why do they matter?**

A: Four cross-domain skills usable by any agent: `document_qa` (answer over a supplied document), `data_extraction` (pull structured fields from unstructured text), `report_generation` (formatted Markdown report from sections), `web_search` (rank/filter supplied search results). They prove the skill layer isn't domain-siloed — one agent can combine a healthcare skill with `data_extraction`.

**Q: How was the executor rewired for masking?**

A: `AgentExecutor.run()` now: (1) validates the input, (2) masks it with `PHIMasker` before anything else, (3) builds the CrewAI crew on the masked text, (4) calls OpenAI — which only ever sees coded text, and (5) restores tokens in the output before returning. The caller sees real names; the model, the logs, and the database see only tokens.

**Q: Why is masking inside `run()` the right place?**

A: It's the single chokepoint — the only code path that reaches OpenAI. Every run endpoint inherits protection without knowing about it. That's a privacy boundary enforced by architecture, not by remembering to call a function.

**Q: What happens at application startup?**

A: The FastAPI lifespan hook runs in order: `setup_logging()` → seed builtin templates (Phase 5) → `register_builtin_skills()` (Phase 6, all eleven skills) → then serve. Skills are guaranteed present before the first request, and because registration is idempotent, restarts and multi-worker boots are safe no-ops.

---

## P6-5 · Skill Version Registry

**Q: Why do skills need version numbers?**

A: Stability. If a skill's behaviour changes and every agent silently picks up the new behaviour, production agents can break overnight. Version pinning — the same discipline as pinned package dependencies — means an agent keeps the exact behaviour it was configured with, while new agents can adopt new versions.

**Q: How does the pin syntax work?**

A: Three forms in `AgentConfig.tools`: `"portfolio_analysis"` (bare name — resolves to the current registered version and is normalised to `portfolio_analysis@1.0.0` when stored), `"portfolio_analysis@1.0.0"` (exact semver pin, frozen), and `"portfolio_analysis@1"` (major-version pin — any registered 1.x version resolves, but never a 2.x). Malformed pins raise `SkillVersionMismatch`.

**Q: What does `SkillRegistry` store?**

A: A two-level map: `name → {version → tool class}`. Several versions of the same skill coexist side by side. `resolve(pins)` turns an agent's pin list into live tool instances; `get(name, version)` looks one up. The executor resolves `config["tools"]` through it instead of the flat `tool_registry`.

**Q: What happens if an agent pins a version that doesn't exist?**

A: It fails loudly and degrades safely: `SkillVersionMismatch` is raised for unknown names/versions; the executor logs a warning (JSON → Docker logs) and continues the run *without* that tool rather than running with a wrong one. Registering the same name with a *different* version raises `ValueError` — the registry never silently replaces a skill.

**Q: Where does the version live?**

A: On the skill class itself, as the `skill_version` attribute on `BaseSkill` (default `"1.0.0"`). You bump it whenever the skill's input/output contract changes. Having the version declared by the skill means registry and skill can never disagree.

**Q: Did pinning require a database migration?**

A: No. `agent_config.tools` is already a JSON column, and pins are just strings inside it. The registry is process-local like `tool_registry` and `agent_library`, so P6-5 was pure code — no schema change, no migration.

---

## Test Coverage

**Q: What tests were written for Phase 6?**

A: Five dedicated suites plus executor coverage — 166 new tests:
- `tests/test_phi_masking.py` (18) — mask/restore round-trips, each entity type, token shape, empty/None input, mapping opacity (`repr` shows no values), log-safety.
- `tests/test_finance_skills.py` (38) — all four finance skills: happy paths, structured output shape, malformed inputs, determinism.
- `tests/test_healthcare_skills.py` (34) — three healthcare skills, output PHI scrubbing, the disclaimer, synthetic fixtures.
- `tests/test_general_skills.py` (32) — four general skills across domains.
- `tests/test_skill_versioning.py` (44) — pin parsing (all three forms + malformed), registry register/get/resolve, coexisting versions, `ValueError`/`SkillVersionMismatch` guards, executor resolution end-to-end.

**Q: How are the tests deterministic?**

A: No network, no sleeps, no real OpenAI calls. Masking is regex, so its tests need no mocks; skill tests call `execute()` directly with fixed inputs; versioning tests use fresh registry instances. Everything runs in-process.

**Q: What's the total test count after Phase 6?**

A: 475 tests passing across the whole platform.

---

## Design Trade-offs & Follow-ups

**Q: Why is name detection a fixed word list rather than a proper NER model?**

A: Trade-off accepted deliberately. A word list is deterministic, offline, dependency-free, and testable — an NER model would be a network or model dependency inside the privacy path, which is itself a risk. The gap (unusual names in free text) is documented, and structured fields — the realistic input for healthcare skills — are masked with certainty. Upgrading to NER behind the same `PHIMasker` interface is the natural follow-up.

**Q: Could the mapping be lost mid-run?**

A: The mapping is deliberately ephemeral: one `run()`'s stack frame. If the process dies, the run fails and is recorded as failed (Phase 4 rule) — there is no half-restored answer. Persistence would *create* a PHI-at-rest risk, so the ephemeral choice is also the safe one.

**Q: Why do skills return dicts instead of letting the LLM format everything?**

A: Auditability and exactness. A structured dict is testable (we assert on fields), diffable, and numbers are computed once, precisely. The LLM then explains the facts rather than producing them. It's the same low-temperature reasoning as the Phase 5 finance templates, taken one layer deeper.

**Q: What is the biggest design win of Phase 6?**

A: The privacy chokepoint plus the version pin, together. Masking inside `AgentExecutor.run()` means compliance is structural — no future endpoint can bypass it by accident — and version pinning means the skill library can now evolve at full speed without production risk. Convenience (Phase 5) became credibility.

**Q: What does Phase 7 build on top of this?**

A: The Streamlit frontend: a builder wizard exposing templates and their skill pins, run screens that poll status, and log viewers — all consuming the safe pipeline over REST. The UI never sees raw PHI: responses are already restored per authorised caller, and everything it displays (logs, run history) is coded text from the database.