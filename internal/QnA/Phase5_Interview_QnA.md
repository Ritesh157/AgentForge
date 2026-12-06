# Phase 5 — Interview Q&A

> All Phase 5 questions and answers. Covers the AgentLibrary registry, the library REST API, official finance and healthcare templates, startup seeding, and the import/export endpoints.

---

## General & Architecture

**Q: What was built in Phase 5?**

A: Five subtasks that build the Agent Library:
1. **P5-1** — `AgentForgeAgentLibrary` registry service: thread-safe, in-process template store with `register()`, `list_templates()`, `get_template()`, and `build_agent_config()`.
2. **P5-2** — Library REST API: `GET /api/library/` (list with filters) and `GET /api/library/{id}/` (details), both auth-required.
3. **P5-3** — Three official finance templates (portfolio analyser, risk assessor, report generator), seeded at startup.
4. **P5-4** — Two official healthcare templates (clinical summariser, drug-interaction checker), same seeding pipeline.
5. **P5-5** — Import/export: `GET /api/library/{id}/export` and `POST /api/library/import` for portable template sharing.

**Q: What problem does Phase 5 solve that Phase 4 didn't?**

A: Phase 4 let users create agents — but every agent had to be configured from scratch: model settings, tools, workflow. Phase 5 adds ready-made **templates** so users start from expert-configured recipes instead of a blank form. It's the difference between buying ingredients and buying a meal kit.

**Q: What is a template in this system?**

A: A pre-configured agent recipe stored as an `AgentTemplate` record: an id, name, description, category (finance/healthcare/general), and a `config` JSON blob holding `llm_params`, `tools`, and `crewai_config`. It never executes anything — it's data the executor reads when an agent is created from it.

**Q: Where does the registry store templates?**

A: Currently in-process — a dictionary inside the `AgentForgeAgentLibrary` singleton (`_templates: dict[id → AgentTemplate]`). The `AgentTemplate` SQLAlchemy model defines the record shape, and the `agent_templates` DB table exists, but the registry is not yet DB-backed. That was a deliberate choice: templates are small, read-heavy, and rebuilt from code seeds on every startup, so an in-process store is fast and simple. The service boundary means the storage can be swapped to the database later without any router changes.

**Q: Does Phase 5 add any new Docker services, ports, or network rules?**

A: No. The registry, seed pipeline, router, and schemas are all in-process additions inside the existing `api` container. Docker topology is identical to Phase 4: three containers (api, postgres, ui) on one bridge network.

**Q: Why is the library a *service* and not logic inside the router?**

A: Same reason the executor is a service: separation of boundaries. The router handles HTTP (auth, status codes, schemas); the service holds business rules (idempotency, conflict detection, filtering, thread safety). This lets tests inject a fresh registry per test via `app.dependency_overrides`, and lets storage move to the database later without touching any endpoint.

**Q: What is the end-to-end user journey at the end of Phase 5?**

A: `Login → Browse library → Inspect a template → Create agent from it → Deploy → Run (Phases 2–4 flow)`. Plus sharing: `Export a template as JSON → send it → Import it elsewhere`. Every step is an API endpoint.

---

## P5-1 · AgentLibrary Registry

**Q: What methods does the AgentLibrary service expose?**

A:
| Method | Purpose |
|---|---|
| `register(template)` | Add or refresh a template (instance or plain dict); idempotent |
| `list_templates(category, is_official)` | Active templates only, sorted by name, with filters |
| `get_template(template_id)` | One template by id, returned as a deep copy; `KeyError` if missing |
| `get_template_config(template_id)` | Just the config dict |
| `build_agent_config(template_id, custom_config)` | Merge template defaults with user customisations, hand to `load_config` |
| `has(template_id)` | Cheap existence check |

**Q: How is the registry made thread-safe?**

A: A `threading.Lock` guards every access to the shared `_templates` dict — reads and registrations both take the lock. FastAPI handlers and background tasks may touch the registry concurrently, so unsynchronised dict mutation could corrupt state. The lock is held only for the dict operation; heavy work happens outside it.

**Q: Why does `get_template()` return a deep copy?**

A: Defensive copying. If a caller mutated the returned object (buggy or malicious), the registry's record would be corrupted for everyone. Deep-copying the config at the boundary makes the registry's data effectively immutable from outside — like a museum lending a replica instead of the original.

**Q: What happens when you register the same template twice?**

A: Identical data is a no-op (idempotent) — safe for startup seeding and re-imports. Same id with *different* data raises `ValueError("already registered with different data")` — the registry never silently overwrites a template. Blank id or name also raises `ValueError`, as does a non-dict config.

**Q: What is `BaseAgentExecutorSubstitute`?**

A: A tiny concrete subclass of `BaseAgentExecutor` whose `run()` raises `NotImplementedError`. It exists only so the library can reuse `BaseAgentExecutor.load_config()` for default-merging. The library merges configs; it never runs agents — execution stays the executor service's job (Phase 3).

**Q: How does `build_agent_config()` merge template and user config?**

A: Three-way merge: `llm_params` and `crewai_config` are merged dict-by-dict (user keys win over template defaults), `tools` takes the user's list entirely if provided, otherwise falls back to the template's list. The merged result is passed to the executor's `load_config`, so template application is one uniform code path.

---

## P5-2 · Library REST API

**Q: What endpoints does the library router provide?**

A: At P5-2, two:

| Method | Path | Description |
|---|---|---|
| GET | `/api/library/` | List templates; filters `category` and `is_official` |
| GET | `/api/library/{template_id}/` | One template's details; 404 if unknown/inactive |

(P5-5 later adds export and import on the same router.)

**Q: Why does every library endpoint require authentication?**

A: The library is part of the authenticated API surface — like every other door built in Phase 2, requests carry a Bearer JWT and `auth_manager.require_user` validates it; otherwise 401. There are no anonymous browsing rules.

**Q: How are inactive templates handled?**

A: They're invisible. `list_templates()` and `get_template()` only ever return active templates, so deprecating a template requires no router or client change — the registry simply stops exposing it.

**Q: How do the list filters work?**

A: `?category=finance` filters case-insensitively on the category field; `?is_official=true` keeps only official templates. Filters compose — `?category=healthcare&is_official=true` returns official healthcare templates only.

**Q: How is the router tested without polluting the global registry?**

A: The router depends on `get_library()`, which returns the global singleton. Tests override that dependency with `app.dependency_overrides[get_library] = lambda: fresh_library`, so each test gets an isolated registry. In production the dependency just returns the singleton — no wiring difference.

**Q: What are the Pydantic response schemas?**

A: `TemplateResponse` (id, name, description, category, config, is_official, created_at as ISO string) and `TemplateListResponse` (templates list + total count). The router converts `AgentTemplate` records into these schemas, so ORM internals never cross the network boundary.

---

## P5-3 · Finance Templates

**Q: Which finance templates ship with the platform?**

A: Three official templates:
- `finance-portfolio-analyser` — asset allocation, concentration risk, benchmark performance, rebalancing suggestions.
- `finance-risk-assessor` — financial risk exposure assessment.
- `finance-report-generator` — structured finance reports.

**Q: How do templates get into the library at startup?**

A: The FastAPI lifespan hook calls `seed_finance_templates()` before the app starts serving requests. The function registers the template dicts into the global registry. Because `register()` is idempotent, repeated startups are no-ops — no "check if it exists first" logic needed.

**Q: Why is seeding done in the lifespan hook rather than lazily on first request?**

A: Determinism. Seeding in the lifespan guarantees the catalogue is complete before the first client request arrives — no race where a user briefly sees an empty library. It also mirrors how migrations run at deploy time: infrastructure data ready before traffic.

**Q: What's in a finance template's config?**

A: The standard config shape: `llm_params` (model like gpt-4o, a low `temperature` of 0.2 for precision, `max_tokens`), `tools` (list of registered tool names), and `crewai_config` (sequential crew with roles and tasks). No secrets — API keys never appear in any config.

**Q: Why is temperature low for finance templates?**

A: Financial analysis must be precise, consistent, and reproducible — not creative. A low temperature (0.2) makes the model's output deterministic enough for regulated work. Healthcare templates follow the same reasoning.

**Q: Are templates safe to export if configs could contain secrets?**

A: They're designed so the question is moot: the project's hard rule is a single platform-wide OpenAI key from the environment, never stored per-agent or in templates. An exported template therefore can never leak credentials — the rule is enforced at design time, not just by convention.

---

## P5-4 · Healthcare Templates

**Q: Which healthcare templates ship with the platform?**

A: Two official templates:
- `healthcare-clinical-summariser` — clinical notes → concise doctor-facing summaries.
- `healthcare-drug-interaction-checker` — checks medications for dangerous interactions.

**Q: Did healthcare templates require new infrastructure?**

A: No — they reuse the exact P5-3 pipeline: a module of template dicts plus one seed call in the lifespan. New domain = new module + one line. That's the extensibility proof: no framework or plumbing changes.

**Q: How do healthcare templates respect patient privacy?**

A: Template configs contain no patient identifiers and no real data — the whole platform is restricted to synthetic patient data until the privacy review completes. The templates are written to plug into Phase 6's PHI-masking pipeline (mask identifiers before the OpenAI call, restore after) without rework, and patient identifiers are kept out of logs.

**Q: How does the system keep finance and healthcare domains separate?**

A: The `category` field. It partitions the catalogue at query level (`?category=healthcare`), so no separate endpoints or services per domain. Domain-specific *skills* (Phase 6) will key off the same field.

---

## P5-5 · Import / Export

**Q: What do the import/export endpoints do?**

A:
| Method | Path | Behaviour |
|---|---|---|
| GET | `/api/library/{id}/export` | Returns the template as a portable JSON payload (`TemplateExport`); 404 if unknown/inactive |
| POST | `/api/library/import` | Registers a payload into the library; 201 success, 400 bad payload, 409 id conflict |

**Q: Why is import/export valuable for a business?**

A: Portability. One team's expert configuration — say a tuned clinical summariser — can be exported as a JSON file and imported by any other AgentForge deployment in seconds. Knowledge spreads without rebuilding, and templates can be backed up or version-controlled outside the platform.

**Q: Can an imported template claim to be official?**

A: No. The endpoint accepts the `is_official` field but discards it — imported templates are always stored with `is_official=False`. Only maintainers ship official templates. This blocks spoofing: nobody can upload a fake template wearing an official badge.

**Q: What happens if you import a template whose id already exists?**

A: Depends on content. Identical data → no-op, 201 (idempotent — safe to re-import). Different data → 409 Conflict with a clear message. The local version is never silently overwritten; the registry's P5-1 conflict rule (`ValueError`) is translated to HTTP 409 by the router.

**Q: What error cases does import handle, and with what codes?**

A: Blank or missing `id`/`name` → 400. Non-dict `config` → 400 (Pydantic validation, remapped from 422 by the app-wide handler). Malformed JSON body → 400. Conflict → 409. Missing/invalid token → 401. Everything returns plain-language details, never a 500.

**Q: Is export → import a perfect round-trip?**

A: Yes — by design and by test. The export payload contains every field needed to recreate the template (id, name, description, category, config), so importing an export recreates it exactly. `tests/test_library_import_export.py` explicitly asserts the round-trip: export from one registry, import into a fresh one, compare fields.

**Q: How are imports audited?**

A: Every successful import logs the acting user's username and the template id (`logger.info`) in JSON format — the audit trail from Phase 4 extends into the library. Logs flow to Docker's log driver like all application logs.

**Q: Did import/export require changes to the registry service?**

A: None. It was a router + schema change only. The P5-1 service already had `register()`, idempotency, and conflict detection — the router translated them into the HTTP contract. That's the payoff of drawing the service boundary correctly: the new feature cost two endpoints and two Pydantic models.

---

## Test Coverage

**Q: What tests were written for Phase 5?**

A: Three test files:
- `tests/test_agent_library.py` — the registry itself: register (valid, dict, idempotent, conflict, blank fields), list (filters, sorting, active-only), get (copy semantics, KeyError), config merging.
- `tests/test_library_api.py` — the REST layer: list/detail responses, query filters, 404 for unknown ids, 401 unauthenticated, response shape.
- `tests/test_library_import_export.py` — 16 tests: export payload fields, JSON content-type, 404/401, export→import round-trip, import 201 (full and minimal payloads), 409 conflict, idempotent re-import, 400 cases (missing id, blank id, missing name, non-dict config, malformed JSON), unauthenticated import.

**Q: How are the tests deterministic?**

A: No network, no sleeps, no real OpenAI calls — registry tests use fresh `AgentForgeAgentLibrary` instances; API tests use `httpx.AsyncClient` over the ASGI app with a temporary file-based SQLite database and overridden auth. Everything is mocked or in-process.

**Q: What's the total test count after Phase 5?**

A: 308 tests passing across the whole platform (16 of them new in P5-5).

---

## Schema Details

**Q: What Pydantic schemas were added in Phase 5?**

A: In `app/schemas/library.py`:
- `TemplateResponse` — public template representation (P5-2).
- `TemplateListResponse` — templates + total (P5-2).
- `TemplateExport` — portable payload for export/import: id, name, description, category, config, is_official (default False), created_at (P5-5).
- `TemplateImportResponse` — 201 result: the stored `TemplateResponse` plus a human-readable message (P5-5).

**Q: Why does `TemplateExport` include `created_at` but import ignores it?**

A: Export wants a complete record for archival and re-import fidelity — the timestamp is informational. On import, the registry assigns a fresh `created_at` at registration; the imported timestamp is metadata about the *source* template, not the new record.

**Q: Why is `config` a plain dict rather than a typed model?**

A: Configs vary by domain — `llm_params`, `tools`, and `crewai_config` evolve independently (Phase 6 adds skills to tool lists). A free-form dict with validation at the boundaries (non-dict rejected at import) keeps templates extensible without schema migrations for every config change.

---

## Design Trade-offs & Follow-ups

**Q: Why in-memory storage instead of writing templates to PostgreSQL?**

A: Trade-off accepted deliberately. Official templates are code — seeded at startup, rebuilt on every boot, so DB persistence adds little. In-memory is faster and simpler. The DB-backed registry (persisting user-imported templates across restarts) is the natural next step: because the registry is a service, it's a storage swap behind the same interface, not a redesign.

**Q: If two API replicas run, will their libraries match?**

A: Not automatically — each replica seeds its own in-memory copy from the same code, so *official* templates are always identical, but user *imports* would be per-replica until imports are persisted to the DB. This is another reason DB-backed registry persistence is the flagged follow-up.

**Q: What is the biggest design win of Phase 5?**

A: The service boundary. Import/export shipped with zero changes to the registry because P5-1 drew the line correctly: HTTP concerns in the router, business rules in the service, data contract in Pydantic schemas. Three layers, each changing independently.

**Q: What does Phase 6 build on top of this?**

A: Domain skills plug into the `tools` lists inside these templates (finance analysis tools, clinical summarisation, drug-interaction checking), and the PHI-masking pipeline sits on the platform's single egress path (API → OpenAI), protecting the healthcare templates at runtime.