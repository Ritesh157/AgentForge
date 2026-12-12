# AgentForge — Phase 8 Infra Design Evolution

> **Phase 8 — Audit Trail, Reliability & Compliance**
>
> Traces the infrastructure evolution **per sub-task**: from the fully wired
> Phase 7 topology (three containers, three-tier chain browser → ui → api →
> db/OpenAI) to the final Phase 8 topology where the same three containers
> gained a **trust layer inside the api container** — an audit writer, a
> hardened run worker with a timeout, two orchestrator probes, and a
> compliance module with its own tables.
>
> Companion docs:
> - `internal/design_evolution/Phase8_Project_System_Design_Evolution.md` —
>   what each component does (application view).
> - `internal/Infra_design_evolution/Phase7_Infra_design_evolution.md` —
>   the starting topology this phase builds on.

---

## Phase 8 — Audit Trail, Reliability & Compliance

| Sub-task | Component | Infra Impact |
|---|---|---|
| P8-1 | AuditLog recording | New `audit_logs` table (7th table); audit writes ride existing api→db connections — no new container/port/volume |
| P8-2 | AgentLog hardening | New env var `RUN_TIMEOUT_SECONDS` (default 300) on the api container; background task gains a thread pool and a last-resort DB session — same process |
| P8-3 | Health & readiness probes | New route `/ready` on the existing published port `8000`; the api container now answers **two** orchestrator probes (`/health`, `/ready`) |
| P8-4 | DPDP compliance | Two new config vars (`DATA_RETENTION_DAYS`, `DPDP_BREACH_EMAIL`), consent columns on `users`, new `breach_reports` table (8th table), new `/compliance` router — all inside the api container |

**The headline:** Phase 8 adds **zero containers, zero published ports, zero
volumes**. Every change is *in-process* inside the existing `agentforge-api`
container — new tables, new routes on the port that already exists, new env
vars on the service that already owns secrets. The topology diagram of
Phase 5/6/7 is still literally correct; what changed is what the api
container *does* with the connections it already has: it now writes an audit
row after every action, guarantees every run record ends, answers a
readiness probe that names failing dependencies, and enforces legal
retention/deletion duties.

---

## Starting Point — Topology at End of Phase 7

Three containers on the Compose default bridge network; the UI is the live
service consumer; the API is the only container with database access and the
only one with egress.

```mermaid
graph TB
    Browser["Browser (user)"]

    subgraph Host ["Published ports"]
        P8501["localhost:8501 → ui"]
        P8000["localhost:8000 → api (dev / probes)"]
        P5432["localhost:5432 → db (dev only)"]
    end

    subgraph Net ["Docker Compose default bridge network"]
        subgraph UIC ["agentforge-ui — streamlit :8501"]
            Pages["pages: auth, builder,\nlibrary, mgmt, profile/admin"]
            Client["APIClient — one funnel\nAPI_BASE_URL=http://api:8000"]
        end
        subgraph APIC ["agentforge-api — uvicorn :8000"]
            Routers["routers · JWT · RBAC\n202-async runs"]
            Exec["AgentExecutor + PHIMasker\n+ 11 skills"]
            Health["GET /health\n(hard-coded 200 —\nproves nothing)"]
        end
        subgraph DBC ["agentforge-db — postgres :5432"]
            Tables["6 tables — no audit trail,\nno breach records"]
            Vol["pgdata volume"]
        end
    end

    OpenAI["OpenAI API (HTTPS :443)\nmasked text only — ONLY egress"]

    Browser --> P8501 --> Pages --> Client
    Client -->|"REST + Bearer (Docker DNS)"| Routers
    Browser -.->|"dev only"| P8000
    Routers --> Tables
    Exec --> OpenAI
    Tables --> Vol
    P5432 -.-> Tables
    Health -.->|"never checks db"| Routers

    style UIC fill:#d4edda
    style APIC fill:#e2e3f5
    style Health fill:#f8d7da
    style Tables fill:#fff3cd
```

**Key facts inherited:**

- `docker-compose.yml` is unchanged since Phase 5: `postgres` (16-alpine,
  `pgdata` volume), `api` (built from the single `Dockerfile`, `env_file:
  .env`, `depends_on: postgres`, `DATABASE_URL` pointing at the Docker DNS
  name `postgres`), `ui` (same image, overridden `command:` for Streamlit,
  `depends_on: api`).
- Ordering guarantees: `api` starts after `postgres`, `ui` after `api`.
- The API container already owns **every secret** (`SECRET_KEY`,
  `OPENAI_API_KEY`, DB password); the UI holds one URL and the user's
  per-session JWT.
- One egress path: api → OpenAI over HTTPS, masked text only (Phase 6).

**What Phase 8 must add — all inside the api container:**

| Gap | Fixed by |
|---|---|
| No record of human actions | `audit_logs` table + `record_audit()` funnel (P8-1) |
| Runs can end stuck at `running` | thread timeout + last-resort write (P8-2) |
| `/health` proves nothing | `/ready` probe with per-check report (P8-3) |
| No consent / retention / breach machinery | consent columns, purge, `breach_reports` (P8-4) |

---

### 8.1 — After P8-1 · The Audit Trail on Existing Connections

**What changed infrastructurally**

- **New table, same database** — `audit_logs` becomes the 7th table in the
  existing `agentforge-db` container, on the existing `pgdata` volume. No
  migration service, no sidecar: dev mode auto-creates it at startup,
  production uses the Alembic migration path already in place.
- **New in-process writer** — `app/services/audit.py` (`record_audit()`)
  runs *inside* the api container. Audit writes use **the same SQLAlchemy
  session as the request that triggered them** — no second connection
  pool, no new network hop.
- **Call-site wiring** — `auth_router` and `agents_router` call
  `record_audit()` after every mutating action succeeds. Because the hook
  lives in the router, *every* client (UI, Postman, future apps) is audited
  identically — the trail cannot be bypassed by choosing a different door.

**Key infra decisions**

1. **Zero topology cost** — auditing piggybacks on the request's existing
   db connection; the compose file is untouched.
2. **Same connection, same transaction semantics** — the audit row commits
   with the request's own session; fail-open behaviour (log, never raise)
   keeps a record-write glitch from breaking the user's request.
3. **Audit at the edge, not the model** — recording in the router means one
   funnel (`record_audit`) covers all actions, and the PHI rule (masked
   input only in `details`) is enforced at the one place that has the
   masked text in hand.

```mermaid
graph TB
    subgraph APIC ["agentforge-api container — uvicorn :8000 (unchanged topology)"]
        AuthR["auth_router"]
        AgentsR["agents_router"]
        AuditFn["services/audit.py\nrecord_audit()\n(fail-open)"]
    end

    subgraph DBC ["agentforge-db container (same network)"]
        AuditT["audit_logs ★ NEW\ntable #7"]
        OtherT["users · agents · agent_configs ·\nagent_logs · agent_templates ·\naudit-adjacent tables"]
        Vol["pgdata volume (same)"]
    end

    AuthR -->|"same request session"| AuditFn
    AgentsR -->|"same request session\nrun: masked input only"| AuditFn
    AuditFn -->|"existing SQLAlchemy connection\n— no new pool, no new hop"| AuditT
    OtherT --> Vol
    AuditT --> Vol

    style AuditFn fill:#cce5ff
    style AuditT fill:#d4edda
```

---

### 8.2 — After P8-2 · The Hardened Run Worker (One New Env Var, Zero New Containers)

**What changed infrastructurally**

- **New config var on the api container** — `RUN_TIMEOUT_SECONDS` (default
  **300** seconds) in `app/config.py`, settable through the existing
  `.env` / `environment:` channel. It is the *only* new knob Phase 8's
  reliability work needs — no worker container, no queue, no scheduler.
- **In-process concurrency shape changes** — the background run task
  (already a FastAPI background task inside the uvicorn process since
  Phase 4) now spawns a **one-worker `ThreadPoolExecutor` per run** and
  waits on `future.result(timeout=...)`. A hung agent no longer occupies a
  task forever; the wait is bounded and the row is marked `timeout`.
- **Last-resort DB session** — on an outer crash, the task opens a
  **second, short-lived SQLAlchemy session** against the same
  `DATABASE_URL` (Docker DNS `postgres:5432`) purely to force the log row
  to `failed`. Same container, same network path — just a fresh connection
  when the first one is untrustworthy.
- **Table grows, topology doesn't** — `agent_logs.status` gains the value
  `timeout`; the schema comment documents the guarantee. No new table.

**Key infra decisions**

1. **Thread timeout instead of a queue** — Celery/Redis would add two
   containers and a broker; the project rule is "move to a queue only if
   load requires it". A thread pool gives the same *bounded wait* with zero
   topology delta.
2. **Per-run isolation** — each background run gets its own executor and,
   when needed, its own session; one bad run cannot corrupt the state of
   the next.
3. **Config, not code** — the timeout is an env var, so operators can tune
   it per environment without rebuilding the image (twelve-factor).

```mermaid
graph TB
    subgraph APIC ["agentforge-api container — uvicorn :8000"]
        RunEP["POST /api/agents/{id}/run\n→ 202 + background task"]
        subgraph BgTask ["_execute_agent() — hardened (same process)"]
            Pool["ThreadPoolExecutor\nmax_workers=1"]
            Wait["future.result(\ntimeout=RUN_TIMEOUT_SECONDS ★ NEW env var, default 300s)"]
            Rescue["last-resort: fresh DB session\n→ force row 'failed'"]
        end
    end

    subgraph DBC ["agentforge-db container"]
        Row["agent_logs row\ncreated BEFORE execution\nstatus ∈ completed·failed·timeout"]
    end

    RunEP --> Pool --> Wait
    Wait -->|"in time / hung"| Row
    Rescue -.->|"new short-lived connection\n(Docker DNS postgres:5432)"| Row

    style Pool fill:#cce5ff
    style Row fill:#d4edda
```

---

### 8.3 — After P8-3 · Two Probes, One Already-Published Port

**What changed infrastructurally**

- **New route on an existing port** — `GET /ready` joins `GET /health` on
  the api container's port `8000`, which is **already published**
  (`"8000:8000"`). The orchestrator gets its second probe for free: no new
  port mapping, no new service, no proxy.
- **The readiness probe creates a real dependency check** — `_check_database()`
  opens a connection through the existing SQLAlchemy engine to
  `postgresql+psycopg2://...@postgres:5432/agentforge` (Docker DNS name
  `postgres`, resolved on the compose network) and runs `SELECT 1`. This is
  the platform's first *live* test of the api→db network path — earlier
  probes never touched it.
- **Liveness stays dependency-free on purpose** — `/health` still returns
  `200 OK` unconditionally. Infrastructurally this matters: if the db has a
  blip, the orchestrator's liveness failure would *restart* the api
  container — killing a healthy process over someone else's outage. The
  two-probe split is a topology-safety rule, not just API hygiene.

**Key infra decisions**

1. **Probe placement** — both probes live on the api container because that
   is the only container with dependencies worth checking (db, and future
   ones). The `ui` container needs no probes: if Streamlit dies, restarting
   it harms nobody's data.
2. **503 as a machine-readable signal** — `/ready` returns 200/503 with a
   per-check body (`{"database": "ok" | "unavailable"}`), so any orchestrator
   (docker healthcheck, Kubernetes readiness probe, or a load balancer) can
   act without parsing application logic.
3. **No new ports for monitoring** — future Prometheus/metrics endpoints
   would ride the same `8000` listener; the published-ports list stays at
   three.

```mermaid
graph TB
    Orch["Docker healthcheck / Kubernetes\n(liveness + readiness — future)"]

    subgraph APIC ["agentforge-api container — port 8000 (already published)"]
        Live["GET /health\nliveness: 'process awake?'\nnever touches db\n(200 while up)"]
        Ready["GET /ready ★ NEW\nreadiness: 'dependencies usable?'\n_check_database(): SELECT 1\n200 ready · 503 not_ready\n+ per-check report"]
    end

    subgraph DBC ["agentforge-db container"]
        PG["postgres :5432\n(Docker DNS name 'postgres')"]
    end

    Orch -->|"liveness — restart decision"| Live
    Orch -->|"readiness — traffic decision"| Ready
    Ready -->|"live TCP check over compose network"| PG

    style Ready fill:#cce5ff
    style Live fill:#d4edda
```

---

### 8.4 — After P8-4 · Compliance Inside the Same Container (Two New Config Vars)

**What changed infrastructurally**

- **Two new config vars on the api container** — `DATA_RETENTION_DAYS`
  (default **365**) and `DPDP_BREACH_EMAIL` (the DPO notification address,
  empty by default) in `app/config.py`, delivered through the existing
  `env_file: .env` channel. `.env.example` documents both. Still **zero new
  containers** — no cron sidecar, no scheduler service.
- **Retention is an on-demand authenticated operation, not a daemon** —
  `POST /compliance/retention-purge` runs `purge_expired_data()` on the
  api container's existing db session. Deliberate design: a purge is a
  *deliberate, auditable act* (explicit `retention_days`, auth required),
  not an invisible background sweeper. When scheduled execution is wanted
  (Phase 9+ / production), it can hang off the same router with no topology
  change.
- **New router on the existing port** — `/compliance` (breach create/list/
  detail/close + retention purge) joins the existing FastAPI app on `:8000`,
  behind the same JWT dependency as every other router. No new service, no
  new auth surface.
- **Schema growth, same database** — `users` gains `consent` +
  `consent_given_at` columns; `breach_reports` becomes table #8 on the same
  `pgdata` volume. Dev mode auto-creates; production uses Alembic.
- **Egress story unchanged** — breach *notification* to the DPO address is
  scaffolding only (`DPDP_BREACH_EMAIL`); when wired, it would be the
  api container's second egress destination — noted here so the future
  change is deliberate, not accidental.

**Key infra decisions**

1. **Compliance rides the API, not a sidecar** — keeping the purge and
   breach lifecycle as authenticated endpoints means one audit funnel
   (P8-1's `record_audit`) and one auth path (P4's JWT) cover them; a
   sidecar would duplicate both.
2. **Destructive operations are explicit** — the purge takes its window as
   a validated request field and returns a deleted count; nothing about
   deletion is implicit or scheduled by default.
3. **Counts, never content** — `breach_reports` stores counts and data
   types only, so the compliance table adds no new PHI surface to the
   database the UI logs already avoid.

```mermaid
graph TB
    User["User / Admin (via ui or API)"]

    subgraph APIC ["agentforge-api container — :8000"]
        CompR["compliance_router ★ NEW\n/compliance (JWT required)\npurge · breaches CRUD"]
        UsersR["users_router\nconsent grant/withdraw"]
        AuditFn["record_audit()\n(P8-1 funnel)"]
        Dpdp["services/dpdp.py\npurge_expired_data()\nreport_breach()\n(72h deadline baked in)"]
        Cfg["config: DATA_RETENTION_DAYS ★\nDPDP_BREACH_EMAIL ★\n(via existing env_file: .env)"]
    end

    subgraph DBC ["agentforge-db container — same pgdata volume"]
        UsersT["users\n+ consent ★\n+ consent_given_at ★"]
        LogsT["agent_logs\n(purged past retention)"]
        BreachT["breach_reports ★ NEW\ntable #8 — counts only,\nnever PHI"]
    end

    DPO["DPO mailbox (DPDP_BREACH_EMAIL)\n— wired later; future 2nd egress"]

    User -->|"HTTP + Bearer (existing hop)"| CompR
    User --> UsersR
    CompR --> Dpdp
    UsersR --> AuditFn
    CompR -.-> AuditFn
    Dpdp --> LogsT
    Dpdp --> BreachT
    UsersR --> UsersT
    Dpdp -.->|"scaffolding today"| DPO

    style CompR fill:#cce5ff
    style BreachT fill:#d4edda
    style DPO fill:#fff3cd
```
---

## Final Design — End of Phase 8

The three-tier chain is unchanged; the **trust layer lives entirely inside
the api container**. The compose stack still has three containers, three
published ports, one volume and one egress path — but the api container now
answers two probes, writes an audit row per action, guarantees honest run
endings, and serves the compliance lifecycle.

```mermaid
graph TB
    Browser["Browser (user)"]
    Orch["Docker / K8s probes\n(future orchestration)"]

    subgraph Host ["Published ports — unchanged since Phase 5"]
        P8501["localhost:8501 → ui"]
        P8000["localhost:8000 → api\n(/health ★ /ready ★ probes join here)"]
        P5432["localhost:5432 → db (dev only)"]
    end

    subgraph Net ["Docker Compose default bridge network"]
        subgraph UIC ["agentforge-ui — streamlit :8501 (unchanged)"]
            Client["APIClient — one funnel\nAPI_BASE_URL=http://api:8000"]
        end
        subgraph APIC ["agentforge-api — uvicorn :8000"]
            Routers["auth · users (+consent) ·\nagents · library · compliance ★\nJWT · RBAC · 400-mapped"]
            Probes["GET /health (liveness)\nGET /ready (readiness) ★\nper-check dependency report"]
            subgraph Trust ["Trust layer ★ P8 — in-process"]
                Audit["record_audit()\nfail-open · PHI-free"]
                Hardened["hardened run worker\nthread timeout\nRUN_TIMEOUT_SECONDS ★"]
                Dpdp["dpdp service\n72h deadline · retention purge"]
            end
            Exec["AgentExecutor + PHIMasker\n+ 11 skills"]
        end
        subgraph DBC ["agentforge-db — postgres :5432"]
            Tables["8 tables:\nusers(+consent) · agents ·\nagent_configs · agent_logs ·\naudit_logs ★ · agent_templates ·\nbreach_reports ★"]
            Vol["pgdata volume (unchanged)"]
        end
    end

    OpenAI["OpenAI API (HTTPS :443)\nmasked text only — ONLY egress (unchanged)"]

    Browser --> P8501 --> Client
    Client -->|"REST + Bearer (Docker DNS)"| Routers
    Orch --> Probes
    Probes -->|"SELECT 1"| Tables
    Routers --> Audit --> Tables
    Routers --> Hardened --> Tables
    Routers --> Dpdp --> Tables
    Routers --> Exec
    Exec --> OpenAI
    Tables --> Vol
    P8000 -.->|"dev only"| Routers
    P5432 -.-> Tables

    style Trust fill:#cce5ff
    style Probes fill:#cce5ff
    style Tables fill:#d4edda
    style UIC fill:#d4edda
```

**ASCII topology (end of Phase 8):**

```
┌────────────────────────────────────────────────────────────────┐
│  Docker Compose default bridge network (unchanged since P5)     │
│                                                                 │
│  ┌────────────────────┐  ┌───────────────────┐  ┌────────────┐  │
│  │ agentforge-ui      │  │ agentforge-api    │  │ agentforge │  │
│  │ :8501 (Streamlit)  │─►│ :8000 (uvicorn)   │◄►│ -db :5432  │  │
│  │                    │  │                   │  │            │  │
│  │ pages: auth,       │  │ routers+RBAC      │  │ 8 tables:  │  │
│  │ builder, library,  │  │ 202+bg runs       │  │ users(+con │  │
│  │ mgmt, profile,     │  │ Executor+PHI shield│ │ sent★)     │  │
│  │ admin              │  │                   │  │ agents,    │  │
│  │ APIClient (1 funnel│  │ ★ P8 trust layer  │  │ configs,   │  │
│  │ → http://api:8000) │  │ (in-process):     │  │ agent_logs,│  │
│  │ session: JWT only  │  │ audit writer      │  │ audit ★,   │  │
│  │                    │  │ run timeout       │  │ templates, │  │
│  │ no secrets,        │  │ (RUN_TIMEOUT ★)   │  │ breach ★   │  │
│  │ no probes needed   │  │ probes: /health   │  │            │  │
│  │                    │  │ + /ready ★        │  │ pgdata vol │  │
│  └────────────────────┘  │ compliance router │  └────────────┘  │
│                          └──────┬────────────┘                  │
│  ★ = new/changed in Phase 8    │ HTTPS :443 — ONLY egress       │
│  (in-process only; no new      ▼                                │
│   containers, ports, or       ┌────────────────────────────┐    │
│   volumes — 3 new env vars:   │ OpenAI API — masked text   │    │
│   RUN_TIMEOUT_SECONDS,        └────────────────────────────┘    │
│   DATA_RETENTION_DAYS,                                          │
│   DPDP_BREACH_EMAIL)                                            │
└────────────────────────────────────────────────────────────────┘
```

**Key wiring facts:**

- **Zero topology deltas** — no compose service, container, port, volume or
  healthcheck directive was added. Phase 8's entire trust layer is code
  inside the `agentforge-api` container.
- **Three new env vars, one existing channel** — `RUN_TIMEOUT_SECONDS`,
  `DATA_RETENTION_DAYS`, `DPDP_BREACH_EMAIL` ride the api service's
  existing `env_file: .env`; documented in `.env.example`; all have safe
  defaults, so an absent `.env` still boots.
- **The db now holds 8 tables** — `audit_logs` and `breach_reports` joined
  the existing six on the same `pgdata` volume; `users` gained two consent
  columns. Dev auto-creates; production goes through the existing Alembic
  path.
- **Two probes on one already-published port** — `/health` (liveness,
  dependency-free by design) and `/ready` (readiness, live `SELECT 1` over
  the compose network, per-check failure report). The orchestrator's
  restart-vs-hold-back decisions are now decoupled.
- **The run path is bounded** — background runs wait at most
  `RUN_TIMEOUT_SECONDS` in a one-worker thread; the row's terminal state is
  written on the request's session or, in the last-resort case, a fresh
  short-lived one to the same Docker DNS target.
- **Egress is still exactly one path** — api → OpenAI (masked text). The
  DPO notification (`DPDP_BREACH_EMAIL`) is deliberately unwired scaffolding
  so that when it is enabled, it is a *documented* second egress, not a
  surprise.
- **The UI container is untouched and needs no probes** — it holds no
  secrets and no state worth protecting; its failure harms nobody's data,
  so monitoring effort stays where the dependencies are.

---

## What Phase 8 Enables (Infrastructure View)

```
Browser → ui :8501 → (Docker DNS) → api :8000 → postgres / OpenAI
              unchanged                  ★ P8: audit · timeout ·
                                          /ready · compliance
Orchestrator → api :8000 → /health (liveness) + /ready (readiness)   ★ P8-3
```

The infrastructure story of Phase 8 is *capability without topology*: the
network shape built in Phase 5 was already right, and Phase 8 added an
entire trust layer — accountability, bounded execution, observability and
legal compliance — as **code inside the existing api container**, paying
only three new environment variables and two new tables. This is the
twelve-factor payoff: scale the api horizontally later and every guarantee
(audit, terminal run states, probes, purge) travels with the image; swap the
queue for Celery/Redis when load requires (the documented next step) and
only the run worker's internals change — the containers, ports, volumes and
trust boundaries all stay exactly as drawn here. Phase 9 can now smoke-test
the full browser → ui → api → db flow, both probes under failure, and the
compliance lifecycle against this exact topology.