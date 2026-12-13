# AgentForge — Phase 9 Infra Design Evolution

> **Phase 9 — Testing & Quality Assurance**
>
> Traces the infrastructure evolution **per sub-task**: from the fully wired
> Phase 8 topology (three containers, three-tier chain browser → ui → api →
> db/OpenAI, one volume, one egress path) to the final Phase 9 topology
> where a **parallel verification plane** was added *beside* the runtime —
> an in-process test harness that never leaves the developer machine, a
> temp-file SQLite engine standing in for PostgreSQL in 851 tests, and one
> integration suite that borrows a real PostgreSQL server on demand. The
> runtime topology itself is **untouched**: same three containers, same
> ports, same volume, same single egress.
>
> Companion docs:
> - `internal/design_evolution/Phase9_Project_System_Design_Evolution.md` —
>   what each test component does (application view).
> - `internal/Infra_design_evolution/Phase8_Infra_design_evolution.md` —
>   the starting topology this phase builds on.

---

## Phase 9 — Testing & Quality Assurance

| Sub-task | Component | Infra Impact |
|---|---|---|
| P9-1 | Unit tests | New **test toolchain** in the dev environment (pytest, pytest-asyncio, pytest-mock, pytest-cov); `tests/conftest.py` harness with a **temp-file SQLite** engine injected via `dependency_overrides` — no container, no port |
| P9-2 | Integration tests | New **on-demand PostgreSQL**: `TEST_POSTGRES_URL` env var pointing at the existing compose `postgres` service, or a private server started by `pytest-postgresql`; dedicated `agentforge_integration` database — created and dropped per run |
| P9-3 | API tests | **Zero new infrastructure** — the real FastAPI app is driven in-process over `httpx.ASGITransport`; no server process, no published port, no network hop |
| P9-4 | PHI masking tests | New **test double at the egress boundary** — a listening stand-in replaces the OpenAI client inside the api code path; the only-egress rule is now exercised (and provable) offline |
| P9-5 | Streamlit smoke tests | New **mocked REST endpoint** — `httpx.MockTransport` replaces the `API_BASE_URL=http://api:8000` hop; the real UI code runs with the ui→api network path simulated in-process |

**The headline:** Phase 9 adds **zero containers, zero published ports, zero
volumes to the runtime stack**. The three-tier chain built in Phase 5 is
still literally correct; what Phase 9 adds is a **second, parallel plane** —
the test plane — that wires the *same components* together with designed
stand-ins (fake LLM, temp database, in-process ASGI transport, mocked REST)
so the whole system can be exercised thousands of times without a server,
a database, an API key, or a network. Two things *do* grow outside the
runtime: the dev toolchain (five test packages in `requirements.txt`) and
one conditional infra dependency — the integration suite's real-PostgreSQL
requirement, which **degrades to a documented skip** rather than a failure
when no server is available.

---

## Starting Point — Topology at End of Phase 8

Three containers on the Compose default bridge network; the runtime is fully
wired, monitored and accountable — but **nothing in the topology verifies
any of it**. Correctness is proved by humans clicking through the browser.

```mermaid
graph TB
    Browser["Browser (user)"]

    subgraph Net ["Docker Compose default bridge network — unchanged since Phase 5"]
        subgraph UIC ["agentforge-ui — streamlit :8501"]
            Client["APIClient — one funnel\nAPI_BASE_URL=http://api:8000"]
        end
        subgraph APIC ["agentforge-api — uvicorn :8000"]
            Routers["routers · JWT · RBAC\n202-async runs"]
            Trust["trust layer (P8)\naudit · timeout · probes · compliance"]
            Exec["AgentExecutor + PHIMasker + skills"]
        end
        subgraph DBC ["agentforge-db — postgres :5432"]
            Tables["8 tables · pgdata volume"]
        end
    end

    OpenAI["OpenAI API (HTTPS :443)\nmasked text only — ONLY egress"]

    Verify["Verification: NONE ★ GAP\n(no test plane — correctness\n= manual browser clicks;\nno way to run the system\nwithout a server + real key)"]

    Browser --> Client --> Routers
    Routers --> Trust --> Tables
    Routers --> Exec --> OpenAI
    Verify -.->|"nothing verifies\nany of this"| Routers

    style UIC fill:#d4edda
    style APIC fill:#e2e3f5
    style DBC fill:#d4edda
    style Verify fill:#f8d7da
```

**Key facts inherited:**

- `docker-compose.yml` is unchanged since Phase 5: `postgres` (16-alpine,
  `pgdata` volume), `api` (single `Dockerfile`, `env_file: .env`,
  `DATABASE_URL` at the Docker DNS name `postgres`), `ui` (same image,
  Streamlit `command:`, `depends_on: api`).
- The runtime has exactly **two external dependencies** worth standing in
  for: PostgreSQL (api→db, via Docker DNS) and OpenAI (api→egress, HTTPS).
  Everything else — routers, auth, executor, skills, UI helpers — is our own
  code, which means every stand-in Phase 9 needs replaces a *dependency*,
  never a component under test.
- `requirements.txt` at end of Phase 8 had **no test packages at all** —
  the toolchain itself was infra Phase 9 had to build.

**What Phase 9 must add — all beside the runtime, never inside it:**

| Gap | Fixed by |
|---|---|
| No automated way to exercise any component | pytest toolchain + `conftest.py` harness (P9-1) |
| No proof the tiers actually fit together on the real engine | on-demand real PostgreSQL (P9-2) |
| No proof the HTTP contract holds under abuse | in-process ASGI transport (P9-3) |
| No proof the egress boundary never leaks PHI | listening stand-in at the OpenAI seam (P9-4) |
| No proof the ui→api hop delivers golden paths | mocked REST at the `API_BASE_URL` seam (P9-5) |

---
### 9.1 — After P9-1 · The Test Toolchain and the In-Process Harness

**What changed infrastructurally**

- **Five new packages in the dev toolchain** — `requirements.txt` gains the
  testing stack: `pytest==8.3.4`, `pytest-asyncio==0.25.0` (async tests
  against the async app), `pytest-mock==3.14.1`, `pytest-cov==6.0.0`
  (coverage reporting) and `pytest-postgresql==6.1.1` (reserved for P9-2).
  This is the phase's only *supply-chain* change — and it lands in the
  existing dependency channel, so CI installs it like everything else.
- **`tests/conftest.py` — the harness that becomes shared infrastructure**:
  - Forces `APP_ENV=development` and a **test-only `SECRET_KEY`** at import
    time, so no test run can ever read a production secret from `.env`.
  - Stands up a **temp-file SQLite database** per test session
    (`tempfile.mkstemp`, cleaned up after) — a *file*, deliberately not
    `:memory:`, because every new connection to an in-memory database is a
    new empty one, and the background-run tests open connections from a
    second thread.
  - Injects it into the **real FastAPI app** through the framework's own
    dependency-injection seam: `app.dependency_overrides[get_db]`. The app
    under test is production code — routers, middleware, JWT, error
    handlers — with only its database swapped.
- **The in-process HTTP path** — tests talk to the app through
  `httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test")`.
  Infrastructurally this is significant: an entire request cycle — TCP-less
  ASGI call, middleware, routing, auth, database, JSON response — executes
  **inside the pytest process**. No uvicorn, no port binding, no Docker
  network. The test plane needs *zero* of the runtime's wiring.

**Key infra decisions**

1. **One harness, every test** — all ~37 test files import the same fixtures
   (`transport`, `client`, `user_a`/`user_b`, `token_a`/`token_b`); the test
   environment is defined once in one place and cannot drift per file.
2. **Fresh database per test** — each test creates its schema and drops the
   temp file after; tests are isolated by construction and can run in any
   order, in parallel later, without coordination.
3. **Override the seam, keep the stack** — `get_db` is the single injection
   point Phase 2 designed; P9-1 proves its value by using it as *the*
   database swap. No monkey-patching of modules, no import tricks — the
   designed seam does the work.

```mermaid
graph TB
    subgraph DevMachine ["Developer / CI machine — the test plane (NEW)"]
        PyTest["pytest process\n(+ async, mock, cov plugins)"]
        Conf["tests/conftest.py ★\ntest-only SECRET_KEY ·\nfresh temp-file SQLite per test ·\nfixtures: client, user_a/b, tokens"]
        ASGI["httpx AsyncClient +\nASGITransport\n(in-process — no port, no TCP)"]
    end

    subgraph AppInProcess [The REAL FastAPI app — inside the same process]
        Stack["routers · middleware ·\nJWT · RBAC · 422→400 handler\n(production code, unmodified)"]
        Swap["dependency_overrides[get_db]\n→ test engine only"]
    end

    TestDB["temp-file SQLite ★\n(never :memory: — threads\nneed shared visibility)"]
    RuntimeDB["compose postgres (NOT used here)"]
    RuntimeAPI["agentforge-api container (NOT used here)"]

    PyTest --> Conf --> ASGI --> Stack
    Stack --> Swap --> TestDB
    Swap -.->|"bypassed entirely"| RuntimeDB
    ASGI -.->|"no server needed"| RuntimeAPI

    style Conf fill:#cce5ff
    style TestDB fill:#fff3cd
    style RuntimeDB fill:#f8d7da
    style RuntimeAPI fill:#f8d7da
```

---

### 9.2 — After P9-2 · Real PostgreSQL on Demand (Borrowing the Compose Service)

**What changed infrastructurally**

- **One new env var — `TEST_POSTGRES_URL`** — the integration suite's
  connection string, read at import time. It points at a **real PostgreSQL
  server**, supplied in one of two ways:
  1. **Reuse the existing stack** — `docker-compose up -d postgres` starts
     the *same* `agentforge-db` container the runtime uses; the suite points
     `TEST_POSTGRES_URL` at it (e.g. `postgresql+psycopg2://…@localhost:5432/postgres`).
     The compose file itself is untouched — the test plane simply becomes a
     *client* of an already-published port (`localhost:5432`, dev-only).
  2. **Or a private server** — the `pytest-postgresql` plugin can
     `initdb` into a temp directory and start its own server, when binaries
     are available (uncommon on Windows — hence path 1 is the documented
     default).
- **A dedicated database, created and dropped per run** — the suite creates
  `agentforge_integration` before the module and **drops it afterwards**, so
  it never touches the runtime's `agentforge` database and leaves nothing
  behind. The runtime's data and the test's data share a *server*, never a
  *database*.
- **Graceful degradation by design** — no `TEST_POSTGRES_URL` and no
  PostgreSQL binaries → the module **skips with actionable instructions**
  (the exact env-var line to set) and the other 851 tests still run on
  SQLite. The suite never hard-fails because an optional server is absent —
  the same honesty Phase 8 built into its probes.

**Key infra decisions**

1. **Borrow, don't clone** — the integration tier reuses the compose
   `postgres` image rather than defining a second db service; one database
   technology in the project, tested on the production engine.
2. **Server shared, database isolated** — `agentforge_integration` is a
   scratch namespace on the shared server: realistic (same engine, same
   driver, same network stack as production) without any risk to runtime
   data.
3. **Skip, never fail** — an unavailable optional dependency is a *reported
   condition*, not a red suite; the skip message doubles as runbook
   instructions.

```mermaid
graph TB
    subgraph TestPlane2 ["Test plane — pytest process"]
        Integ["test_integration_flow.py ★\nTestFullCreateRunLogFlow:\nregister → create → deploy →\nrun → poll → verify rows"]
        Skip["no server available?\n→ module SKIPS with\nrunbook instructions\n(other 851 tests still run)"]
    end

    Env["TEST_POSTGRES_URL ★ NEW env var"]

    subgraph Host ["Developer machine / CI"]
        subgraph Compose ["docker-compose (untouched file)"]
            PG2["agentforge-db — postgres :5432\nlocalhost:5432 already published\n(dev-only, since Phase 5)"]
        end
        Scratch["agentforge_integration DB ★\ncreated before module ·\ndropped after — scratch namespace"]
        Alt["or: pytest-postgresql private server\n(initdb temp dir — when binaries exist)"]
    end

    Runtime["agentforge DB (runtime data)\nNEVER touched by tests"]

    Env --> Integ
    Integ -->|"same engine + driver\nas production"| PG2 --> Scratch
    Scratch -.->|"isolated namespace"| Runtime
    Alt -.-> Integ
    Skip -.-> Env

    style Integ fill:#cce5ff
    style Scratch fill:#fff3cd
    style Runtime fill:#f8d7da
```
---

### 9.3 — After P9-3 · API Tests: Zero New Infrastructure (In-Process ASGI)

**What changed infrastructurally**

- **Nothing at all — and that is the design.** P9-3 reuses the P9-1 harness
  exactly: the real FastAPI app driven in-process over `ASGITransport`. No
  uvicorn process is started, no port is bound, no Docker container is
  consulted, and the `localhost:8000` published port plays no part. An
  entire API contract sweep — every endpoint, every RBAC drill, every error
  code — runs as ordinary function calls inside pytest.
- **Why this is an infrastructure decision, not a shortcut** — binding real
  ports in tests would make the suite slow (process startup), fragile
  (port collisions, firewall prompts on Windows), and environment-dependent
  (a busy CI box flakes). `ASGITransport` is the ASGI standard's own
  in-process transport: middleware, routing and dependencies all execute
  exactly as under uvicorn, minus the socket.
- **The trade-off, stated honestly** — in-process testing does not exercise
  the *network* layer (uvicorn's HTTP parsing, TLS, the Docker DNS hop).
  That residual gap is deliberately left to two things: the integration
  suite (P9-2, which runs the full journey against the real engine) and
  Phase 10's deployment smoke checks against the live compose stack. The
  test plane covers logic; the runtime topology covers transport.

**Key infra decisions**

1. **No test ever binds a port** — the published-ports list stays at three;
   a test suite that needed ports would have to fight the dev stack for
   them.
2. **The error contract is asserted at the app boundary** — 400/401/403/404/
   503 responses are checked on the ASGI response objects, so the LLM's
   error table is enforced without any server in the loop.
3. **Residual gaps are assigned, not ignored** — network-layer behaviour is
   explicitly delegated to P9-2 and Phase 10, so nothing falls between the
   two planes silently.

```mermaid
graph TB
    subgraph TestPlane3 ["Test plane — pytest process (P9-3)"]
        Suites["API suites ★\ntest_api_endpoints + per-router files\nhappy paths · RBAC drills ·\n400/401/403/404/503 contract"]
        Harness3["P9-1 harness reused as-is\n(ASGITransport · temp SQLite ·\nfixtures) — zero new infra"]
    end

    App3["Real FastAPI app — in-process\n(middleware · routing · JWT ·\nerror handlers — all execute)"]

    subgraph NotInvolved ["Never involved in P9-3"]
        Ports["published ports\n(8000/8501/5432)"]
        Containers["compose containers"]
        Net2["any TCP / DNS hop"]
    end

    Residual["Residual network-layer gap →\ndeliberately assigned to:\nP9-2 (real engine journey) +\nPhase 10 (live-stack smoke)"]

    Suites --> Harness3 --> App3
    Harness3 -.->|"no ports bound,\nno containers consulted"| NotInvolved
    Suites -.-> Residual

    style Suites fill:#cce5ff
    style NotInvolved fill:#f8d7da
    style Residual fill:#fff3cd
```

---

### 9.4 — After P9-4 · The Listening Stand-In at the Egress Boundary

**What changed infrastructurally**

- **A test double wired into the one egress path** — the runtime's single
  external hop (api → OpenAI, HTTPS :443) is replaced, *inside the test
  process*, by a **listening stand-in**: the OpenAI client boundary is
  patched so every payload the executor would send is captured into an
  in-memory recorder instead of leaving the machine. The wire-tap suite then
  interrogates the recorder for planted identifiers.
- **The seam already existed** — `app/services/openai_client.py` resolves
  the key from environment and is the single funnel to the LLM (a Phase 3
  design decision: CrewAI sits behind our own service layer "so the
  framework can be swapped and tests can use a fake LLM"). P9-4 is the
  first *infrastructural* payoff of that rule: because egress has exactly
  one door, one patch watches the entire boundary.
- **Zero egress during tests — by construction** — no `OPENAI_API_KEY` is
  needed, no cost is incurred, and no patient-shaped data can escape to a
  third party *even by a bug in the test setup*, because the only path
  outward is the recorder. The "synthetic data only, mask before OpenAI"
  hard rule is enforced by topology, not discipline.

**Key infra decisions**

1. **One door, one watcher** — masking the *payloads* is only half the
   guarantee; the audit-log suite (same sub-task) taps the *second* outward
   path (writes to `audit_logs`) — both outward paths are now observed.
2. **The stand-in fails the build, not the vendor** — a leak shows up as a
   red test naming the identifier class, never as a compliance incident
   after the fact.
3. **Test doubles live at designed seams** — no patching of random modules;
   the two taps sit exactly where the architecture already funnels traffic
   (LLM client, DB session), so refactors elsewhere cannot silently disarm
   the wire-tap.

```mermaid
graph TB
    subgraph TestPlane4 ["Test plane — pytest process (P9-4)"]
        TapSuites["PHI suites ★\nwire-tap + audit-record checks\n(planted identifiers: names, patient IDs)"]
        Recorder["Listening stand-in at the LLM boundary ★\nrecords EVERY payload the executor\nwould send outward"]
        AuditTap["audit_logs rows inspected\n(second outward path —\nrecords about runs, masked only)"]
    end

    subgraph ApiCode ["Real api code path — in-process"]
        Exec4["AgentExecutor\nmask → crew → restore"]
        Mask4["PHIMasker (Phase 6)"]
        ClientFunnel["openai_client.py — the ONE door\nto the LLM (Phase 3 seam)"]
    end

    OpenAI4["Real OpenAI API\nNEVER reached during tests:\nno key, no cost, no escape route"]

    TapSuites -->|"asserts on"| Recorder
    TapSuites --> AuditTap
    Exec4 --> Mask4 --> ClientFunnel -->|"patched in tests"| Recorder
    ClientFunnel -.->|"bypassed"| OpenAI4

    style Recorder fill:#fff3cd
    style OpenAI4 fill:#f8d7da
    style TapSuites fill:#cce5ff
```

---

### 9.5 — After P9-5 · Mocked REST at the ui→api Hop

**What changed infrastructurally**

- **The ui→api network hop gets a test double** — at runtime, the UI
  container reaches the API through Docker DNS
  (`API_BASE_URL=http://api:8000`). In the test plane, that hop is replaced
  by **`httpx.MockTransport`**: the real `ui/api_client.py` `APIClient`
  (the UI's one funnel) runs unmodified, but its HTTP calls are answered by
  canned, deterministic responses — no Streamlit server, no api container,
  no Docker network.
- **Per-test transports, order-independent** — each smoke test installs its
  own mock handler (register, builder, run-and-poll, profile, admin,
  logout…), so tests never share mutable fake state and run in any order —
  the same isolation rule P9-1 applied to databases, applied to the REST
  boundary.
- **The architecture rule becomes executable** — `TestAPIClientNeverTouches-
  Database` asserts the Phase 5 hard rule (*Streamlit talks REST only —
  never the database or CrewAI*) against the UI client's import graph. The
  topology rule the compose network enforces in production (the ui container
  has no DB credentials) is now also enforced inside pytest.
- **Runtime topology untouched** — the compose file still routes
  browser → ui → api → db exactly as drawn in Phase 8; the smoke plane
  simulates only the *middle hop*, deterministically.

**Key infra decisions**

1. **Mock the hop, not the app** — tests drive the real UI helper code
   (every decision it makes: what to send, what to show, what error to
   display); only the transport beneath it is canned.
2. **The funnel makes one mock sufficient** — because `APIClient` is the
   UI's *single* REST funnel (one base URL, one error-mapping table),
   mocking the transport captures 100% of the UI's network behaviour; there
   is no second path that could escape the mock.
3. **Golden paths get end-to-end coverage at the seam** — register → build
   → deploy → run → poll journeys are asserted as *sequences of REST
   calls with expected bodies*, so a UI change that breaks the contract
   with the API fails here before any browser is involved.

```mermaid
graph TB
    subgraph TestPlane5 ["Test plane — pytest process (P9-5)"]
        Smoke["UI smoke suites ★\nregister · builder · run+poll ·\nprofile · admin · logout · library"]
        AIClient["real ui/api_client.py APIClient\n(the UI's ONE REST funnel —\nunmodified production code)"]
        MockT["httpx.MockTransport ★\nper-test canned handlers —\ndeterministic, order-free"]
        RuleTest["TestAPIClientNeverTouchesDatabase ★\n(architecture rule as executable test)"]
    end

    subgraph Runtime5 ["Runtime topology — UNCHANGED, not involved in tests"]
        UIc["agentforge-ui :8501"]
        APId["agentforge-api :8000\n(Docker DNS hop)"]
    end

    Smoke --> AIClient --> MockT
    RuleTest --> AIClient
    AIClient -.->|"hop simulated,\nnever traversed"| UIc -.-> APId

    style MockT fill:#fff3cd
    style AIClient fill:#d4edda
    style Smoke fill:#cce5ff
```
---

## Final Design — End of Phase 9

Two planes now exist. The **runtime plane** is byte-for-byte the Phase 8
topology — three containers, three published ports, one volume, one egress.
The **test plane** is new: a parallel wiring of the same components through
designed seams, runnable on any machine with Python, needing no container,
no port, no key and no network.

```mermaid
graph TB
    subgraph Runtime ["RUNTIME PLANE — unchanged since Phase 5/8"]
        Browser["Browser (user)"]
        subgraph Net ["Compose bridge network"]
            UIC["agentforge-ui :8501\nAPIClient → http://api:8000"]
            APIC["agentforge-api :8000\nrouters · trust layer ·\nExecutor + PHI shield"]
            DBC["agentforge-db :5432\n8 tables · pgdata volume"]
        end
        OpenAI["OpenAI API — ONLY egress\n(masked text)"]
        Browser --> UIC --> APIC --> DBC
        APIC --> OpenAI
    end

    subgraph TestPlane ["TEST PLANE ★ NEW (Phase 9) — same components, designed seams"]
        Harness["conftest.py harness\nfresh temp SQLite · in-process\nASGI client · 2 identities"]
        Seams["designed stand-ins:\nfake LLM (executor seam) ·\nMockTransport (ui→api hop) ·\nASGITransport (no ports) ·\nTEST_POSTGRES_URL (borrowed db)"]
        Suites["852 tests:\nunit · integration (real PG) ·\nAPI contract · PHI wire-tap ·\nUI smoke"]
        Harness --> Seams --> Suites
    end

    Toolchain["dev toolchain ★\npytest + async + mock + cov +\npytest-postgresql (requirements.txt)"]
    Gate["Phase 10 gate:\ndeployment only when suite green\n(852 passed · 1 skipped)"]

    Toolchain --> TestPlane
    Suites ==>|"all green"| Gate
    Gate -.->|"deploys and smokes\nthe runtime plane"| Runtime

    style TestPlane fill:#cce5ff
    style Runtime fill:#d4edda
    style Toolchain fill:#fff3cd
    style Gate fill:#d4edda
```

**ASCII topology (end of Phase 9):**

```
┌───────────────────────────────────────────────────────────────────┐
│  RUNTIME PLANE — Docker Compose (untouched since Phase 5)          │
│                                                                   │
│  ┌──────────────┐   ┌──────────────────────┐   ┌───────────────┐  │
│  │ ui :8501     │──►│ api :8000            │──►│ db :5432      │  │
│  │ (Streamlit)  │   │ (uvicorn + trust     │   │ (postgres 16, │  │
│  │              │   │  layer + executor)   │   │  pgdata vol)  │  │
│  └──────────────┘   └──────────┬───────────┘   └───────────────┘  │
│                                │ HTTPS :443 — only egress         │
│                                ▼                                  │
│                          OpenAI API (masked text)                 │
├───────────────────────────────────────────────────────────────────┤
│  TEST PLANE ★ NEW (Phase 9) — runs beside the runtime, on any     │
│  machine with Python; no containers, ports, keys, or network      │
│                                                                   │
│  pytest ── conftest.py harness (fresh temp SQLite per test)       │
│    ├── unit + API suites ──► real FastAPI app, in-process         │
│    │                       (ASGITransport — no port bound)        │
│    ├── integration suite ──► REAL PostgreSQL via TEST_POSTGRES_URL│
│    │                       (borrows compose postgres or a private │
│    │                        server; scratch DB created + dropped) │
│    ├── PHI suites ─────────► listening stand-in at the LLM seam   │
│    │                       (real OpenAI never reached)            │
│    └── UI smoke suites ───► real APIClient + MockTransport        │
│                            (ui→api hop simulated in-process)      │
│                                                                   │
│  ★ = new in Phase 9 (toolchain + test plane only —                │
│      zero changes to the runtime stack)                           │
└───────────────────────────────────────────────────────────────────┘
```

**Key wiring facts:**

- **Zero runtime topology deltas** — no compose service, container, port,
  volume or healthcheck directive was added or changed. The three-tier
  chain browser → ui → api → db/OpenAI is exactly as Phase 5 drew it.
- **One new env var, one new dependency channel** — `TEST_POSTGRES_URL`
  (test-only) joins the existing config surface; the five pytest packages
  ride the existing `requirements.txt`. Production runtime config is
  untouched.
- **Every stand-in sits at a seam the architecture already designed** —
  `get_db` dependency override (Phase 2), the openai_client funnel (Phase
  3), the APIClient single funnel (Phase 5/7). Phase 9 added no new seams;
  it *used* the ones that were built for swapability.
- **Database policy is explicit** — SQLite temp files for the 851 fast
  tests, a scratch `agentforge_integration` database on a borrowed real
  PostgreSQL for the journey test, and the runtime `agentforge` database
  never touched. Server shared, namespaces isolated.
- **Egress during tests is impossible by construction** — the only outward
  path (the LLM client) is the recorded stand-in; no `OPENAI_API_KEY` is
  needed and no synthetic-or-real data can leave the machine.
- **One honest residual gap, assigned** — in-process tests do not exercise
  uvicorn/TCP/Docker DNS; that layer is covered by the P9-2 real-engine
  journey and Phase 10's live-stack smoke checks, not left unattended.

---

## What Phase 9 Enables (Infrastructure View)

```
Runtime (unchanged):  Browser → ui :8501 → api :8000 → postgres / OpenAI

Test plane ★ NEW:     pytest (one command, any machine, offline)
                        ├─ 851 tests: in-process app + temp SQLite
                        ├─ 1 journey:  borrowed real PostgreSQL
                        └─ gate ────────► Phase 10 deployment
```

The infrastructure story of Phase 9 is *a second plane without touching the
first*: the runtime topology built in Phase 5 was already right, and Phase 9
added a complete verification topology **beside** it — paying only five dev
packages and one test-only env var. This is the twelve-factor payoff again:
because every stand-in sits at a designed seam, the test plane scales with
the system (new endpoints get new contract tests, new skills get new unit
tests) without any new infrastructure; and when Phase 10 deploys to AWS or
Azure, the runtime plane it ships is the exact topology drawn above — with
the suite that certified it traveling alongside as the acceptance gate.