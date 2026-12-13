# AgentForge — Interview QnA (Phase 9: Testing & Quality Assurance)

> Covers all questions and answers about the work done in Phase 9 — the test harness and unit tests (P9-1), the integration tests on real PostgreSQL (P9-2), the API and security tests (P9-3), the PHI masking wire-tap tests (P9-4), and the Streamlit smoke tests (P9-5). Final result: **37 test files, 852 passed, 1 skipped, fully offline**.

---

## P9-0 · The Test Harness (foundation before P9-1)

**Q: What is the test harness and why was it built first?**

A: It's the shared infrastructure every test runs on — `tests/conftest.py`. It forces a development environment at import time (including a **test-only secret key**, so no test can ever read a production secret), creates a **fresh temporary database for every test**, injects it into the *real* FastAPI app, and provides ready-made fixtures: an in-process HTTP client plus two complete user identities (`user_a`/`user_b` with valid tokens). It was built first because every later suite reuses it — the test environment is defined **once**, so it can't drift between test files.

**Q: Why a temp *file* SQLite database instead of an in-memory one?**

A: Because of threading. Agent runs execute in a background thread (Phase 4/8 design), and every new connection to an in-memory database is a brand-new empty database — the background thread would see no data. A temp *file* is shared across connections and threads, and it's deleted after each test. It's a small detail that prevents a whole class of mysterious, order-dependent test failures.

**Q: How do tests talk to the app without starting a server?**

A: Through FastAPI's own dependency-injection and ASGI seams. The database is swapped with `app.dependency_overrides[get_db]`, and HTTP requests go through `httpx.AsyncClient` with an `ASGITransport` — an in-process transport defined by the ASGI standard. The full request cycle (middleware, routing, JWT auth, database, JSON response) executes inside the pytest process. No uvicorn, no port binding, no Docker, no network.

**Q: What does "swap the dependency, keep the app" mean?**

A: Only the database is replaced. Routers, middleware, authentication, schemas and error handling all run exactly as in production. We're testing the real machine with a fake fuel tank — not a toy model of it. That's why a test failure genuinely means *our code* changed behaviour.

---

## P9-1 · Unit Tests (Models, AuthManager, AgentExecutor)

**Q: What is a unit test, in this project's terms?**

A: Examining one small piece of the system in complete isolation — one model, one class, one function family — against a spec, with every external dependency replaced by a stand-in. The test layout mirrors the design layout: `test_auth_manager.py` failing means *authentication* broke, not the API. You immediately know where to look.

**Q: What units were covered?**

A: The core three first — all seven **models** (defaults, relationships, JSON columns, cascade rules, ~37 checks), the **AuthManager** (password hashing, access/refresh tokens, `get_current_user`, `authenticate`, ~20 checks), and the **AgentExecutor family** (the `BaseAgentExecutor` contract, config loading, and both stand-in executors, ~40 checks). Then the units built in earlier phases that had never had exams of their own: tools, skill versioning, the OpenAI client, RBAC guards, the audit service, the run-hardening logic, the DPDP helpers, and all domain skills and templates.

**Q: Why do unit tests use a fake LLM instead of the real OpenAI API?**

A: Three reasons. **Cost** — real calls cost money, thousands of times a day is wasteful. **Dependability** — the real service might be down, slow, or answer differently each time; a test must never fail because the internet blinked. **Predictability** — with a scripted stand-in we know *exactly* what the engine should do, so a failure unambiguously means our code regressed. This was designed in from Phase 3: CrewAI sits behind our own service layer specifically "so tests can use a fake LLM".

**Q: Where do the fake executors live — in the tests or the product?**

A: In the **product code** — `FakeAgentExecutor` and `MockAgentExecutor` are importable classes behind the same interface as the real `AgentExecutor`. That means demos, dev mode and tests all use the identical seam. Testability was designed in, not retrofitted — there's no monkey-patching of random modules.

**Q: Give an example of a unit test that encodes a business rule.**

A: `TestOpenAIClientNoPerAgentKey` asserts the hard architectural decision from the PRD review: one platform OpenAI key from the environment, never a per-agent key, never returned from the API. The decision can never be silently reversed — the suite fails.

**Q: How do you unit-test failure paths, not just happy paths?**

A: They're first-class tests. Bad input, missing config, wrong role, expired token, executor setup errors — each has its own test demanding the *exact* expected behaviour. A system's trustworthiness is proven on its worst days, and the unit suite covers those days systematically.

---

## P9-2 · Integration Tests (Real PostgreSQL, Full Journey)

**Q: What is the integration test and what journey does it walk?**

A: `TestFullCreateRunLogFlow` — the entire product story a customer tells: **register → login → create an agent (with a real `crewai_config`) → deploy → run → poll the run status until it reaches a terminal state → verify the records**. It proves the parts don't just work individually — they *fit together* as one machine.

**Q: Why use a real PostgreSQL database in tests?**

A: Because some correctness is *physical*, not logical. Only a real PostgreSQL proves the schema, the psycopg2 driver, the JSON columns round-trip, the transactions commit, and the Docker-DNS-style connection string actually works. A pretend database can pass tests that a real one would fail. So the integration tier runs against the production engine — the compose `postgres` service via `TEST_POSTGRES_URL`, or a private server started by the `pytest-postgresql` plugin.

**Q: The database is real — but is the AI real too?**

A: No — and that's deliberate. The rule is **"real stage, stand-in actor"**: real database (physical correctness), fake LLM patched at the framework boundary (`crewai` and `ChatOpenAI` replaced). Variability in the AI is noise, not signal; variability in the database is exactly what we want to eliminate by testing the real thing. Best of both worlds.

**Q: How are tests kept from polluting real data?**

A: The suite creates a dedicated scratch database — `agentforge_integration` — on the shared server, **before the module runs, and drops it afterwards**. Server shared, namespace isolated. The runtime `agentforge` database is never touched.

**Q: What happens on a machine without PostgreSQL?**

A: The module **skips with actionable instructions** — the exact `TEST_POSTGRES_URL` line to set, or "run `docker-compose up -d postgres` first" — and the other 851 tests still run on SQLite. An unavailable optional dependency is a reported condition, never a red suite. That's the one skipped test in the final count: documented, not hidden.

**Q: What exactly is verified after the journey completes?**

A: The rows **as they landed in PostgreSQL** — the `AgentLog` (masked input, terminal status), the `AuditLog` (who did what, when), and the `User` row. JSON columns round-tripped, timestamps recorded, statuses honest. Not "the API said 200" — the data the system actually wrote.

---

## P9-3 · API Tests (Every Endpoint, RBAC, Error Codes)

**Q: What do the API tests cover?**

A: Every REST endpoint, twice over. First, the **contract sweep**: health probes, register/login, agents CRUD, deploy, run, runs/logs, library including import/export, users, profile, compliance — each with happy path and failure path. Then **deliberate abuse**: wrong token, missing token, wrong role, wrong owner, malformed input — each demanding the exact rejection code.

**Q: Why is testing the "wrong person doing the wrong thing" so important?**

A: Because that's what attackers and bugs actually do. A system that serves authorized users correctly but accepts an off-duty employee into the manager's office has no security. Our tests send user B's token to user A's agent — read, update, delete, run — and assert **403** every time; `TestCrossAgentSeparation` proves cross-user isolation directly. A bouncer that only works against nobody is no bouncer.

**Q: What error codes are asserted, and why does the exact code matter?**

A: The full LLD table: **401** bad/missing token, **403** wrong owner or wrong role, **404** not found, **400** invalid input (via the 422→400 remap the LLD requires), **503** LLM failure. The exact code matters because clients are machines: the UI's error mapping and any future integration branch on these codes. An endpoint that starts returning a raw 500 or a stack trace fails the suite.

**Q: How do API tests run without a server or ports?**

A: In-process over `ASGITransport` — the same harness as the unit tests. No port is ever bound, so tests can't collide with the dev stack's published ports or with each other, and there's no process-startup cost. The trade-off, stated honestly: in-process tests don't exercise uvicorn's TCP layer. That residual gap is deliberately assigned — the P9-2 journey and Phase 10's live-stack smoke checks cover transport, not left unattended.

**Q: Do the tests share state between each other?**

A: No. Every test starts from a fresh database and its own fixtures; tokens are created per test through the real register/login endpoints. Tests run in any order, and the suite is parallel-friendly by construction.

---

## P9-4 · PHI Masking Tests (The Wire-Tap)

**Q: What problem do the PHI masking tests solve?**

A: Phase 6 built the privacy shield — patient identifiers are masked before any OpenAI call and restored afterwards. But a shield that's *claimed* is worth nothing to a hospital compliance officer. Phase 9's question was: *"How do you KNOW no raw patient identifier ever reaches the AI company's servers?"* These tests turn the claim into evidence.

**Q: What is the wire-tap test, exactly?**

A: `TestNoRawIdentifiersReachOpenAIMock`. The OpenAI boundary is replaced by a **listening stand-in that records every payload it is ever asked to process**. Real flows then run — through the executor, through the run endpoint — with deliberately planted identifiers (names, patient IDs). Afterwards the test interrogates everything the stand-in recorded: if a single raw identifier appears anywhere, the test fails. It's the courier company that doesn't just publish a "sealed envelopes" policy — it opens every outgoing envelope for a month and counts.

**Q: Why plant identifiers instead of using generic text?**

A: Because a passing test must mean *"we looked everywhere it could hide and found nothing raw"*. Generic text proves nothing — of course "hello world" contains no patient ID. The inputs deliberately contain **every identifier class the masker knows about**, so the test exercises the full hiding contract, not a lucky sample.

**Q: Which layers of the guarantee are tested?**

A: Three. The **mechanics** — mask hides everything it should, restore returns the originals exactly. The **paths** — masking is applied on the real execution paths (executor and run endpoint), not just as a pure function. And the **records** — `TestAuditLogPHIMasking` proves the *record about* a run (Phase 8's audit trail) also stores only masked content. Two outward paths — payload to OpenAI, rows to the database — both proven leak-free.

**Q: What makes this guarantee structural rather than disciplinary?**

A: The stand-in isn't a monitoring tool that watches and alerts — it's the **only path outward** in the test environment. No `OPENAI_API_KEY` exists, no network egress is possible, so even a bug in the test setup can't leak data to a third party. The hard rule "synthetic data only, mask before OpenAI" is enforced by topology, not by anyone's care.

**Q: Isn't testing the masker function enough?**

A: No — and this is the key testing philosophy of the suite. Asserting "the code calls mask()" proves intention. Asserting "the stand-in at the exit was never *sent* a raw identifier" proves the **outcome** — which is the only thing a regulator or compliance officer accepts. Test the boundary, not the intention.

---

## P9-5 · Streamlit Smoke Tests (Golden-Path UI Journeys)

**Q: What are the smoke tests and what do they cover?**

A: Quick, high-level walk-throughs of the main paths a real user takes — the industry's "smoke test" (if it smokes, stop; if it boots, proceed). Eight golden-path journeys: register-and-login, the builder wizard (templates → configure → create → deploy), run-and-poll, profile update, the admin user list, logout clearing state, library browse/import/export, and agent search.

**Q: Testing a website usually needs a browser. How did you avoid that?**

A: By testing the UI's **brain, not its pixels**. The Streamlit pages are thin shells over pure helper functions; the smoke tests drive the real `ui/api_client.py` code — every decision it makes: what to send, what to show, what error to display — against an `httpx.MockTransport` with canned, deterministic responses. No browser, no Streamlit server, no live API; each journey runs in milliseconds and asserts the exact sequence of REST calls and the rendered outcomes.

**Q: Why is mocking the REST hop legitimate? Aren't you just testing your mock?**

A: No — the mock replaces only the *transport*, and only because the UI has a **single funnel**: `APIClient` is the one place the entire UI touches the network (one base URL, one error-mapping table). Mocking that transport captures 100% of the UI's network behaviour; there's no second path that could escape it. The production code under test — every validation, every payload builder, every display decision — runs unmodified.

**Q: How do the UI tests enforce the architecture?**

A: `TestAPIClientNeverTouchesDatabase` — the Phase 5 hard rule (*Streamlit talks REST only, never PostgreSQL or CrewAI directly*) is asserted against the UI client's import graph as an executable test. The rule the compose network enforces in production (the ui container holds no DB credentials) is now also enforced inside pytest. An architecture rule that can be violated silently is an architecture rule that will be.

**Q: Are the error messages tested too?**

A: Yes — the error-mapping table is part of the contract. The UI must translate backend codes (400/401/403/404/503) into human messages a doctor or analyst can act on; that translation is asserted, so a new endpoint can't ship with a raw "403" displayed to a user.

**Q: Why "smoke" tests rather than exhaustive UI tests?**

A: Scope discipline. The smoke tests prove the **golden paths** work end-to-end through the real UI code; the per-page suites (`test_ui_builder.py`, `test_ui_management.py`, etc.) then cover the detailed behaviours — wizard steps, validation rules, polling logic, display helpers. Together: a few journeys prove the system works as a whole; many small tests prove each decision is right.

---

## Test Infrastructure & Process

**Q: What are the rules that make the suite trustworthy?**

A: Four. **Never touch the internet** — no real AI, no network; everything external has a stand-in, so tests are fast, free, and never fail from an outage. **Deterministic** — same input, same output, every run; a test that randomly fails is worse than no test, because it trains people to ignore alarms. **Regression tests with every bug fix** — the system permanently remembers every mistake it has ever made and refuses to repeat any. **Shared, fresh setup** — one fixture kit, a fresh database per test, no contamination.

**Q: What does "852 passed, 1 skipped" mean — and what's the skip?**

A: 852 tests pass, fully offline, in minutes. The one skip is the integration module's *prerequisite check* on machines without a PostgreSQL server available — it skips with runbook instructions rather than failing the suite, and on a machine with the compose stack up, that same journey runs for real. We report the skip openly in interviews and documentation: documented, not hidden.

**Q: How long does the whole suite take, and why is that a feature?**

A: Minutes — because nothing waits on a network, a server boot, or a wall clock. That speed is *why* the suite can be the gate: run on every change, in CI, before every merge. A suite that takes an hour gets run weekly; one that takes minutes gets run a hundred times a day.

**Q: How do you know the tests themselves are any good?**

A: Three signals. They were written against *design contracts* (the LLD's error table, the hard rules, the guarantees), not against current behaviour — so they can catch bugs, not just codify them. Every bug fix in the project ships with a test that fails without the fix — each such test has demonstrably caught something. And the suite found nothing to fix at the end, while every earlier phase's fixes have permanent guards.

---

## Design Trade-offs & Follow-ups

**Q: Why SQLite for 851 tests but PostgreSQL for one journey? Isn't that inconsistent?**

A: It's a deliberate division of labour. The 851 fast tests verify *logic* — routing, auth, masking, validation — where any SQL engine suffices and speed matters (fresh database per test is only cheap on SQLite). The one journey test verifies *physical* compatibility — driver, JSON columns, transactions, threading — where only the production engine gives an honest answer. One database technology per concern; both are the real thing for their job.

**Q: What do the in-process tests NOT cover?**

A: The network transport layer — uvicorn's HTTP parsing, TLS, the Docker DNS hop between containers. We assign that gap explicitly: the P9-2 journey exercises the real database connection, and Phase 10's deployment smoke checks will walk the live browser → ui → api → db chain against the actual compose stack. Nothing falls between the planes silently.

**Q: Could tests give false confidence?**

A: Any test suite can, in principle — that's why we chose tests at *boundaries* (what left the machine, what landed in the database, what the user saw) rather than internal mock-heavy tests that merely re-assert the implementation. A wire-tap that records actual payloads can't be fooled by a refactor; a test that mocks your own code can.

**Q: What did Phase 9 deliberately NOT build?**

A: Browser-level UI automation (Selenium/Playwright) — the pure-helper approach covers the UI's decisions deterministically; a browser layer is a Phase 10/deployment-time concern. Load testing — the platform targets 100+ concurrent users, which deserves a dedicated run. Contract testing against external consumers, and mutation testing — both are documented follow-ups, none is an oversight. And no test touches production systems or real patient data — the synthetic-data rule holds in the test environment too.

**Q: What's the biggest design win of Phase 9?**

A: A second plane without touching the first. The entire verification layer — harness, fake LLM, wire-tap, mocked REST, real-database journey — ships as code *beside* the runtime, with zero new containers, ports or volumes, five dev packages, and one test-only environment variable. Every guarantee from Phases 3–8 now has a permanent, automatic exam — and the exam re-runs on every future change, forever.

**Q: How does Phase 9 connect to what came before — and to Phase 10?**

A: It's the proof layer *for* the whole platform: it tests Phase 2's middleware and error remap, Phase 3's executor seam, Phase 4's API contract, Phase 6's PHI shield, Phase 7's UI funnel, and Phase 8's audit, hardening and compliance — that's why its files mirror earlier phases' modules one-to-one. And it is Phase 10's gate: deployment begins only when the suite is green, and the suite travels with the image — the runtime that ships is the exact topology the tests certified.