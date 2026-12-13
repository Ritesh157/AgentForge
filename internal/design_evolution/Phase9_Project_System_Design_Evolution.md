# AgentForge — Phase 9 System Design Evolution

> **Phase 9 — Testing & Quality Assurance**
>
> Documents how the system design evolved **through each sub-task** of Phase 9.
> Start from the Phase 8 platform (a complete, accountable product — but one
> whose correctness rests on manual clicking and demos, with no automated
> proof that it works, keeps working, or keeps patients' data private) and
> grow the **verification layer**: a deterministic test harness, unit tests
> with fake-AI stand-ins, a full journey test on real PostgreSQL, API and
> security drill suites, PHI wire-tap tests, and Streamlit smoke tests —
> reaching the final self-verifying design at the end of Phase 9, where
> every future change must pass 850+ automatic exams before it ships.

---

## Phase 9 — Testing & Quality Assurance

| Sub-task | Component | Responsibility |
|---|---|---|
| P9-1 | Unit tests | Models, `AuthManager`, `AgentExecutor` — each part examined in isolation, with a **fake LLM** stand-in (no network, no cost, fully predictable) |
| P9-2 | Integration tests | Real **PostgreSQL** + fake LLM; the full create → deploy → run → log journey verified as it lands in the database |
| P9-3 | API tests | Every REST endpoint exercised; auth, RBAC and the error-code contract (400/401/403/404/503) proven under abuse |
| P9-4 | PHI masking tests | Wire-tap proof that **no raw patient identifier** ever reaches the OpenAI boundary — not in requests, not in logs |
| P9-5 | Streamlit smoke tests | Golden-path UI journeys (register, build, run, profile, admin, logout) driven through the real UI code against a mocked REST client |

**Result: 37 test files · 852 passed, 1 skipped · suite runs in minutes, fully offline.**

---

## Starting Point — Design at End of Phase 8

Before Phase 9 the platform is complete and **accountable** — but its quality
has never been *proven by a machine*:

- Correctness is verified by humans clicking through the app. Every release
  risks a regression no one notices until a customer does.
- The privacy shield (Phase 6) and trust layer (Phase 8) are **asserted, not
  demonstrated** — there is no test that would fail if a raw patient
  identifier leaked to OpenAI or into an audit row.
- There is no test harness at all: no shared fixtures, no fake LLM, no
  way to run the whole system without the internet, a real OpenAI key, or
  real money.

```mermaid
graph TB
    User["User\n(Streamlit UI — Phase 7)"]

    subgraph API [FastAPI Backend — Phases 2-7]
        AuthRouter["auth_router"]
        UsersRouter["users_router"]
        AgentsRouter["agents_router"]
        LibRouter["library_router"]
        CompRouter["compliance_router"]
    end

    subgraph Trust ["Trust Layer (Phase 8)"]
        AuditSvc["record_audit()"]
        DpdpSvc["dpdp service"]
        Hardened["hardened run task"]
    end

    subgraph Services ["Service Layer (Phases 3-6)"]
        Executor["AgentExecutor\n(PHI mask → crew → restore)"]
        Skills["SkillRegistry + skills"]
    end

    DB["PostgreSQL"]
    OpenAI["OpenAI API\n(sees only masked text —\nasserted, never tested)"]

    Verify["Verification: NONE\n(no tests, no harness,\nno fake LLM —\ncorrectness = manual clicks)"]

    User --> API
    API --> Services
    API --> Trust
    Services --> DB
    Executor --> OpenAI
    Verify -.->|"nothing verifies\nany of this"| API

    style User fill:#d4edda
    style API fill:#d4edda
    style Services fill:#d4edda
    style Verify fill:#f8d7da
```

**What's missing:** the red part. A system this safety-critical — patient
data, banking workflows, a legal compliance layer — had **zero automated
proof** that any of it works. Phase 9 adds exactly that, under three design
rules:

> **1. The system must be testable by construction** — every external
> dependency (LLM, database, clock, network) must have an injection point
> where a stand-in can be plugged in.
> **2. Tests never touch the outside world** — no network, no real OpenAI
> key, no real money; every external dependency has a deterministic
> stand-in.
> **3. The suite is the gate** — Phase 10 (deployment) is only allowed to
> begin when the suite is green, and every future change re-sits every
> exam.

---

### 9.0 — The Test Harness Foundation (before P9-1)

Before any test could be written, the *harness* itself had to be designed.
This is the piece every later sub-task builds on.

**What was built**

- **`tests/conftest.py`** — **created**, the shared setup kit:
  - Forces a development environment (`APP_ENV=development`, a test-only
    `SECRET_KEY`) so no test can ever read a real secret.
  - **`test_db_path` + `transport` fixtures** — a **temp-file SQLite**
    database (a file, never `:memory:` — every new connection to an in-memory
    DB would be a new, empty database) with `Base.metadata.create_all()`,
    injected into the real FastAPI app via `app.dependency_overrides[get_db]`.
    The app under test is the *real* app; only its database is swapped.
  - **`client` fixture** — an `httpx.AsyncClient` over `ASGITransport`: HTTP
    requests are exercised **in-process**, with no server process, no port,
    and no network.
  - **`user_a` / `user_b` / `token_a` / `token_b` fixtures** — two distinct
    identities with valid tokens, ready-made for ownership and RBAC tests.
    Every test starts from a fresh database, so tests can never contaminate
    each other or real data.
- **Fake-AI stand-ins in production code** (not test code):
  - **`app/services/agent_executor.py`** — `FakeAgentExecutor` /
    `MockAgentExecutor`: executor variants that return scripted results
    without importing CrewAI or calling OpenAI.
  - **`app/services/openai_client.py`** already resolves the key from
    environment only — tests patch the client boundary, so the real OpenAI
    library is never contacted.

**Key design decisions**

1. **Swap the dependency, keep the app** — `dependency_overrides` replaces
   only `get_db`. Routers, middleware, auth, schemas and error handling all
   run exactly as in production; we test the real machine with a fake fuel
   tank, not a toy model of it.
2. **One shared fixture kit, no bespoke setup** — every test file reuses the
   same harness, so "what counts as a test environment" is defined once and
   cannot drift between files.
3. **Stand-ins live in the product, not the tests** — fake executors are
   importable production classes (behind the same interface as the real
   one), so demos, dev mode and tests all use the identical seam. This is
   testability *by design*, retrofitted nowhere.

```mermaid
graph TB
    subgraph Harness ["Test Harness — NEW (tests/conftest.py + seams)"]
        Fixtures["fixtures\nfresh temp-file SQLite DB\nper test · auto-created\nuser_a/user_b + tokens"]
        Override["app.dependency_overrides[get_db]\n→ test engine only"]
        FakeLLM["FakeAgentExecutor /\nMockAgentExecutor\n(scripted results —\nno CrewAI, no OpenAI)"]
    end

    subgraph App ["The REAL app (under test)"]
        FastAPI["FastAPI app\nrouters · middleware ·\nauth · schemas —\nall production code"]
        RealDeps["Real dependencies:\nPostgreSQL · OpenAI ·\nnetwork"]
    end

    PyTest["pytest\n(deterministic · offline ·\nminutes for the whole suite)"]

    PyTest --> Fixtures --> Override
    Override -->|"database swapped"| FastAPI
    FastAPI -.->|"never reached"| RealDeps
    FakeLLM -->|"plugged in at\nthe executor seam"| FastAPI

    style Harness fill:#cce5ff
    style RealDeps fill:#f8d7da
    style FastAPI fill:#d4edda
```

---
### 9.1 — After P9-1 · Unit Tests (Every Screw Under the Microscope)

**What was built** — the isolation-level suite, one file per unit of design:

- **`tests/test_models.py`** — every model (`User`, `Agent`, `AgentConfig`,
  `AgentLog`, `AuditLog`, `AgentTemplate`, `BreachReport`): defaults,
  relationships, JSON columns, cascade rules. ~37 checks.
- **`tests/test_auth_manager.py`** — `AuthManager` end to end: password
  hashing (never stored or returned in plain text), access/refresh token
  creation and verification, `get_current_user` resolution, and
  `authenticate` rejecting wrong passwords. ~20 checks.
- **`tests/test_agent_executor.py`** — the executor family itself:
  `BaseAgentExecutor` contract, `AgentExecutor` config loading, and both
  stand-ins (`MockAgentExecutor`, `FakeAgentExecutor`) proving the seam
  works. ~40 checks.
- **Supporting unit files for earlier phases' units** — `test_tools.py`
  (tool base class + registries), `test_skill_versioning.py` (pins,
  registry, resolution), `test_openai_client.py` (key resolution, request
  sanitising, **key reuse, and the no-per-agent-key rule**),
  `test_rbac.py` (role guards), `test_audit_log.py`, `test_agent_log_hardening.py`,
  `test_dpdp_compliance.py`, and the domain-skill files
  (`test_finance_skills.py`, `test_healthcare_skills.py`,
  `test_general_skills.py`) plus template files — the units built in
  Phases 3–8 that had never had exams of their own.

**Key design decisions**

1. **One unit, one file, one responsibility** — the test layout mirrors the
   design layout: a failing test names the design element it broke
   (`test_auth_manager.py` failing means auth, not the API).
2. **The fake LLM is the default, not an exception** — no unit test ever
   patches "hopefully"; the stand-in executor is the designed path. Results
   are scripted, so a test failure always means *our* code changed behaviour
   — never that the internet blinked.
3. **Security units assert the rule, not the example** — e.g.
   `TestOpenAIClientNoPerAgentKey` asserts the hard rule "one platform key
   from env, never a per-agent key", so the decision from the PRD review is
   permanently encoded.

```mermaid
graph TB
    subgraph UnitSuite ["Unit Tests — NEW (P9-1) — isolated, fake LLM"]
        Models["test_models\n7 models: defaults ·\nrelationships · JSON · cascades"]
        Auth["test_auth_manager\nhashing · tokens ·\nauthenticate · get_current_user"]
        Exec["test_agent_executor\nBase contract · config loading ·\nMock + Fake stand-ins"]
        Guard["test_rbac · test_openai_client ·\ntest_audit_log · test_agent_log_hardening ·\ntest_dpdp_compliance · skills/templates · tools"]
    end

    subgraph UnderTest ["Production Units (Phases 2-8)"]
        M["models/"]
        AM["AuthManager"]
        AE["AgentExecutor family"]
        Misc["guards · openai client ·\naudit · dpdp · skills · tools"]
    end

    PyTest2["pytest — offline · scripted results\nfailure = our code changed,\nnever the network"]

    PyTest2 --> Models --> M
    PyTest2 --> Auth --> AM
    PyTest2 --> Exec --> AE
    PyTest2 --> Guard --> Misc

    style UnitSuite fill:#cce5ff
    style UnderTest fill:#d4edda
```

---

### 9.2 — After P9-2 · Integration Tests (The Full Dress Rehearsal on Real PostgreSQL)

**What was built** — **`tests/test_integration_flow.py`**, the end-to-end
journey suite:

- **A real PostgreSQL database** — reached via `TEST_POSTGRES_URL` (the
  docker-compose service) or started privately by the `pytest-postgresql`
  plugin. A dedicated `agentforge_integration` database is **created before
  the module and dropped after it**; the module skips cleanly (with an
  actionable message) when no PostgreSQL is available, so the other 851
  tests still run anywhere.
- **`TestFullCreateRunLogFlow`** walks the entire product journey over real
  HTTP: **register → login → create agent (with real `crewai_config`) →
  deploy → run → poll run status until terminal → verify**.
- **The fake LLM is patched at the framework boundary** — `crewai` and
  `ChatOpenAI` are replaced, so the executor's real code path runs while no
  network call happens.
- **Post-conditions are checked where the data actually landed** — the
  `AgentLog` (masked input, terminal status), the `AuditLog` (who did what),
  and the `User` row are read back **from PostgreSQL** and verified: JSON
  columns round-tripped, timestamps recorded, statuses honest.

**Key design decisions**

1. **Real stage, stand-in actor** — the database is the production engine
   (proving schema, drivers, JSON columns and transactions are genuinely
   compatible); only the LLM is scripted (variability there is noise, not
   signal). This combination is deliberate: maximum realism where correctness
   is physical, total predictability where correctness is logical.
2. **The journey, not the endpoints** — this suite tests the *product
   story* a customer tells ("I create an agent and it runs"), which no
   endpoint-level test can prove: pieces that pass individually can still
   fail to fit together.
3. **Graceful absence** — no PostgreSQL binaries → the module skips with
   instructions, never fails the suite. A test environment dependency must
   degrade honestly, the same principle Phase 8 applied to run records.

```mermaid
graph TB
    subgraph Journey ["TestFullCreateRunLogFlow — NEW (P9-2)"]
        Step1["register + login\n(real HTTP, in-process)"]
        Step2["create agent\n(real crewai_config)"]
        Step3["deploy"]
        Step4["run → poll status\nuntil terminal state"]
        Step5["verify rows AS LANDED:\nagent_logs (masked input, status) ·\naudit_logs (who/what) · users"]
        Step1 --> Step2 --> Step3 --> Step4 --> Step5
    end

    PG["Real PostgreSQL\n(dedicated agentforge_integration DB\ncreated before · dropped after)"]
    FakeCrew["crewai + ChatOpenAI patched\n(fake LLM — no network)"]
    RealExec["Real AgentExecutor code path\n(mask → crew → restore → log)"]

    Step1 & Step4 & Step5 --> PG
    RealExec --> FakeCrew
    Step4 -.-> RealExec

    SkipNote["No PostgreSQL available?\nmodule SKIPS with instructions —\nrest of suite still runs"]
    SkipNote -.-> PG

    style Journey fill:#cce5ff
    style PG fill:#d4edda
    style FakeCrew fill:#fff3cd
```
---

### 9.3 — After P9-3 · API Tests (Every Door, Including the Wrong Ones)

**What was built** — the endpoint-level suite, in-process over
`ASGITransport` (no server, no ports, no network):

- **`tests/test_api_endpoints.py`** — the contract sweep: `TestHealthEndpoints`
  (liveness/readiness shapes), `TestAuthApi` + `TestAuthRequired` (register,
  login, missing-token rejection), `TestRBAC` (admin-only endpoints refuse
  non-admins), `TestAgentsApi`, `TestLibraryApi`, `TestUsersApi`,
  `TestComplianceApi`, and `TestUnknownRoutes` (a wrong path returns a clean
  404 JSON — never a stack trace).
- **Per-router suites** — `test_agents_crud.py`, `test_agents_deploy.py`,
  `test_agents_run.py`, `test_agents_logs.py`, `test_auth_endpoints.py`,
  `test_library_api.py`, `test_library_import_export.py`, `test_admin_users.py`,
  `test_profile.py` — every endpoint exercised for happy path *and* failure
  path.
- **The error-code contract is asserted everywhere**: 401 (bad/missing
  token), 403 (wrong owner or wrong role — `TestListUsersNonAdmin`,
  `TestRunAgentWrongOwner`, `TestListRunsOwnership`), 404 (not found —
  `TestRunAgentNotFound`, `TestGetRunNotFound`), 400 (invalid input via the
  422→400 remap — `TestRunAgentValidation`, `TestRegisterRequestSchema`),
  503 (LLM failure path).
- **Ownership and cross-user separation as first-class tests** —
  `TestCrossAgentSeparation` proves user B can neither read nor run user A's
  agents, using the shared `user_a`/`user_b` fixtures.

**Key design decisions**

1. **Security is tested as a feature, with the right credentials** — the
   suite doesn't just check that authorized users succeed; it *deliberately*
   sends the wrong token, the wrong role and the wrong owner, and demands
   the exact rejection code. A bouncer that only works against nobody is no
   bouncer.
2. **In-process HTTP** — `ASGITransport` drives the real ASGI app, so
   middleware, the 422→400 handler and auth dependencies all execute as in
   production; a test failure can't be blamed on "server setup differences".
3. **The error vocabulary is the spec** — the LLD's error table (400/401/
   403/404/503) is encoded as assertions; any endpoint that starts returning
   a raw 500 or a stack trace fails the suite.

```mermaid
graph TB
    subgraph APISuite ["API Tests — NEW (P9-3) — in-process over ASGITransport"]
        Contract["test_api_endpoints\nhealth · auth · RBAC ·\nagents · library · users ·\ncompliance · unknown routes"]
        PerRouter["per-router suites\ncrud · deploy · run · logs ·\nauth · library · import/export ·\nadmin users · profile"]
        Drills["security drills (deliberate abuse):\n401 bad token · 403 wrong owner/role ·\n404 not found · 400 invalid (422→400) ·\n503 LLM failure · cross-user separation"]
    end

    subgraph App2 [The REAL FastAPI App]
        Routers["all routers + middleware\n+ auth dependencies\n(production code paths)"]
    end

    Codes["Error contract asserted:\n400 · 401 · 403 · 404 · 503\nnever a raw crash"]

    PyTest3["pytest — no server, no ports,\nno network"] --> APISuite
    APISuite --> Routers
    Drills --> Codes

    style APISuite fill:#cce5ff
    style App2 fill:#d4edda
```

---

### 9.4 — After P9-4 · PHI Masking Tests (The Wire-Tap on the Privacy Boundary)

**What was built** — **`tests/test_phi_masking.py`**, the suite that turns
Phase 6's privacy shield from an assertion into evidence:

- **`TestPHIMaskMask` / `TestPHIMaskRestore`** — the mask/restore mechanics
  themselves: every identifier class is hidden, the text stays usable, and
  restore returns the original identifiers exactly.
- **`TestExecutorPHIMasking` / `TestRunEndpointPHIMasking`** — masking is
  applied on the real paths: through the executor and through the run
  endpoint, not just as a pure function.
- **`TestNoRawIdentifiersReachOpenAIMock`** — the wire-tap: the OpenAI
  boundary is replaced by a **listening stand-in that records every payload
  it is ever asked to process**; real flows run with deliberately planted
  identifiers (names, patient IDs), and afterwards the recorded payloads are
  interrogated — if a single raw identifier appears anywhere, the test
  fails.
- **`TestAuditLogPHIMasking`** — the same guarantee one layer over: the
  *record about* a run (Phase 8's audit trail) also stores only masked
  content. The shield is proven at both layers — payloads and records.

**Key design decisions**

1. **Test the boundary, not the intention** — asserting "the code calls
   mask()" proves little; asserting "the stand-in at the OpenAI exit was
   never *sent* a raw identifier" proves the outcome that matters. The
   question a hospital compliance officer asks is the outcome.
2. **Planted evidence, exhaustive recall** — the inputs deliberately contain
   every identifier class the masker knows about, so a passing test means
   "we looked everywhere it could hide and found nothing raw".
3. **Two layers, two guarantees** — payload privacy (nothing raw leaves for
   OpenAI) and record privacy (nothing raw lands in logs/audit). Separate
   suites keep each guarantee independently falsifiable.

```mermaid
graph TB
    subgraph PHISuite ["PHI Masking Tests — NEW (P9-4)"]
        Mechanics["TestPHIMaskMask / TestPHIMaskRestore\n(mechanics: hide everything,\nrestore exactly)"]
        Paths["TestExecutorPHIMasking /\nTestRunEndpointPHIMasking\n(masking on the REAL paths)"]
        Tap["TestNoRawIdentifiersReachOpenAIMock\nTHE WIRE-TAP"]
        Records["TestAuditLogPHIMasking\n(no raw PHI in audit rows)"]
    end

    App3["Real flow with planted identifiers\n(names, patient IDs — deliberate evidence)"]
    Mask["phi_masking.py\nmask → run → restore"]
    Listener["Listening stand-in at the OpenAI boundary\n(records EVERY payload ever sent)"]
    AuditDB["audit_logs row\n(masked content only)"]
    Verdict["Interrogate everything recorded:\nany raw identifier found → FAIL"]

    App3 --> Mask --> Listener
    Tap -->|"asserts on"| Listener --> Verdict
    Paths --> Mask
    Records --> AuditDB
    Mechanics --> Mask

    style PHISuite fill:#cce5ff
    style Listener fill:#fff3cd
    style Verdict fill:#d4edda
```
---

### 9.5 — After P9-5 · Streamlit Smoke Tests (Mystery Shoppers on the Website)

**What was built** — the UI test family, driving the **real UI helper code**
(`ui/api_client.py`, the pure logic behind each Streamlit page) through an
`httpx.MockTransport` — a deterministic stand-in REST server, so no live API,
no browser, no network:

- **`tests/test_ui_scaffold.py`** — the UI's foundation: `APIClient` request
  handling, **error mapping** (backend error codes → friendly UI messages),
  convenience methods, session-state shape, navigation — and the hard rule
  **`TestAPIClientNeverTouchesDatabase`**: the UI talks REST only, never
  PostgreSQL or CrewAI directly (the architecture rule, as an executable
  test).
- **Per-page suites** — `test_ui_auth.py` (login/register/logout/gating),
  `test_ui_builder.py` (the wizard: fetch templates → configure → validate →
  create → deploy, including builder hard rules), `test_ui_management.py`
  (fetch/search agents, run, **poll run status**, view runs),
  `test_ui_library.py` (browse/search/import/export), `test_ui_profile.py`
  (profile read/update, admin user list, display helpers).
- **`tests/test_ui_smoke.py`** — the golden-path journeys end to end:
  register-and-login, builder wizard, run-and-poll, profile update, admin
  flow, logout clearing state, library, agent search. Each test installs its
  own mock transport, so they run in any order.

**Key design decisions**

1. **Test the UI's brain, not its pixels** — Streamlit pages are thin shells
   over pure helper functions; driving the helpers through a mocked REST
   client tests every decision the UI makes (what to send, what to show,
   what error to display) deterministically, in milliseconds, without a
   browser.
2. **The architecture rule becomes a test** — "Streamlit never touches the
   database or CrewAI" is enforced by `TestAPIClientNeverTouchesDatabase`,
   so the system's most sacred boundary cannot be violated silently.
3. **Error mapping is part of the contract** — the UI must translate backend
   codes into human messages; that translation table is asserted, so a new
   endpoint can't ship with a raw `403` shown to a doctor.

```mermaid
graph TB
    subgraph UISuite ["UI Tests — NEW (P9-5) — real UI code, mocked REST"]
        Scaffold["test_ui_scaffold\nAPIClient · error mapping ·\nsession state · navigation ·\nTestAPIClientNeverTouchesDatabase"]
        Pages["per-page suites\nauth · builder · management ·\nlibrary · profile"]
        Smoke["test_ui_smoke — golden paths\nregister → build → deploy → run →\npoll → profile → admin → logout"]
    end

    UICode["Real UI helpers\n(ui/api_client.py + page logic)"]
    MockREST["httpx.MockTransport\n(canned responses — deterministic,\nno live API, no browser, no network)"]
    Backend["(never reached:\nFastAPI · DB · CrewAI)"]

    PyTest4["pytest — runs in any order,\nmilliseconds per journey"] --> UISuite
    UISuite --> UICode --> MockREST
    MockREST -.->|"never contacted"| Backend

    style UISuite fill:#cce5ff
    style MockREST fill:#fff3cd
    style Backend fill:#f8d7da
```

---

## Final Design — End of Phase 9

The complete platform: everything from Phases 2–8, now wrapped in the
**verification layer**. Note what Phase 9 did *not* change about the product:
no runtime behaviour changed at all — Phase 9 made the system *provable*,
not different. The one production change is that the fake-executor seam and
dependency-override points were formalised (they already existed as design
seams from Phase 3).

```mermaid
graph TB
    PyTest5["pytest — one command\n852 passed · 1 skipped · minutes · offline"]

    subgraph Verify ["Verification Layer — NEW (Phase 9)"]
        Harness2["harness: conftest.py\nfresh temp DB per test ·\nin-process ASGI client ·\ntwo identities + tokens"]
        Unit["unit tests\nmodels · auth · executor ·\nguards · skills · tools"]
        Integ["integration test\nfull journey · REAL PostgreSQL ·\nfake LLM at framework boundary"]
        APITests["API tests\nevery endpoint · RBAC drills ·\n400/401/403/404/503 contract"]
        PHITests["PHI wire-tap tests\nno raw identifier ever reaches\nthe OpenAI boundary or audit rows"]
        UITests["UI tests + smoke\nreal UI code · mocked REST ·\nnever-touches-DB rule"]
    end

    subgraph Platform ["The Verified Platform (Phases 2-8)"]
        API2["FastAPI — routers · middleware ·\nauth · error contract"]
        Trust2["Trust layer — audit · hardened runs ·\nprobes · DPDP compliance"]
        Svc["Services — AgentExecutor · skills ·\nlibrary · PHI mask"]
        UI["Streamlit UI\n(REST only)"]
        PG2["PostgreSQL"]
        OAI["OpenAI API"]
    end

    FakeAI2["Fake LLM stand-ins\n(scripted — no network, no cost)"]
    Gate["Phase 10 gate:\ndeployment begins only when\nthe suite is green"]

    PyTest5 --> Verify
    Unit & APITests & PHITests & UITests -->|"test in-process"| API2
    Integ -->|"real DB"| PG2
    Verify -->|"plugs in"| FakeAI2
    FakeAI2 -.->|"replaces"| OAI
    Harness2 -->|"overrides get_db"| API2
    Verify ==>|"all green →"| Gate
    API2 --> Trust2 --> Svc --> PG2
    Svc --> OAI
    UI --> API2

    style Verify fill:#cce5ff
    style Platform fill:#d4edda
    style FakeAI2 fill:#fff3cd
    style Gate fill:#d4edda
```

**What each exam layer guarantees**

| Layer | Guarantees | Proven by |
|---|---|---|
| Individual units | Every model, the auth manager, the executor family and each skill behave exactly to spec — including failure paths | Unit suite (P9-1): ~300 isolated checks, fake LLM |
| The assembled system | Create → deploy → run → log works end-to-end on the **real database engine**, with rows verified as they land | `test_integration_flow.py` (P9-2): real PostgreSQL, fake LLM |
| The API contract | Every endpoint works for the right user and refuses the wrong one with the exact error code — never a crash | API suites (P9-3): RBAC drills, 400/401/403/404/503 asserted |
| Patient privacy | No raw identifier ever reaches the OpenAI boundary **or** the audit records — checked by wire-tap, not by intention | PHI suite (P9-4): listening stand-in + planted evidence |
| The user experience | Golden-path journeys work through the real UI code; the UI never touches DB/CrewAI | UI suite (P9-5): smoke journeys + architecture-rule test |
| Future changes | Every change re-sits every exam; regressions fail the build, not the customer | The suite as Phase 10's gate |

---

## Key Architectural Principles (Phase 9)

1. **Testable by Construction** — every external dependency (LLM, database,
   network) has a designed injection point: fake executors behind the real
   interface, `get_db` as an overridable dependency. Testability was designed
   in from Phase 3, not retrofitted in Phase 9.
2. **Real Stage, Stand-in Actor** — tests use the *real* app, the *real*
   database engine (integration), the *real* UI code — and script only the
   truly external, variable parts (the LLM, the REST responses). Realism
   where correctness is physical; predictability where variability is noise.
3. **Never Touch the Outside World** — no network, no real key, no cost, no
   sleeps: the whole suite runs offline in minutes, identically on every
   machine. A test that can fail because the internet blinked is not a test.
4. **Security Is Tested as a Feature** — deliberate abuse (wrong token,
   wrong role, wrong owner, malformed input) with exact expected codes; a
   system's trustworthiness is proven on its worst days, and its tests are
   its worst days.
5. **Privacy Is Proven at the Boundary** — the PHI guarantee is asserted by
   interrogating what actually left the building (the listening stand-in),
   at both layers (payloads and records). Evidence, not intention.
6. **The Suite Is the Gate** — Phase 10 waits for green; every future change
   re-sits every exam; every bug fix ships with a regression test, so the
   system permanently remembers every mistake it has ever made.