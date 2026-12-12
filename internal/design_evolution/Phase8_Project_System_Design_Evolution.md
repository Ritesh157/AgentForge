# AgentForge — Phase 8 System Design Evolution

> **Phase 8 — Audit Trail, Reliability & Compliance**
>
> Documents how the system design evolved **through each sub-task** of Phase 8.
> Start from the Phase 7 platform (a complete, usable product — but one that
> keeps no record of *who did what*, can leave runs stuck at "running", cannot
> report its own health, and has no legal privacy machinery) and grow the
> **trust layer**: a permanent audit trail, hard-guaranteed run records,
> liveness/readiness probes, and DPDP Act 2025 compliance (consent, retention
> purge, 72-hour breach reporting) — reaching the final accountable design at
> the end of Phase 8.

---

## Phase 8 — Audit Trail, Reliability & Compliance

| Sub-task | Component | Responsibility |
|---|---|---|
| P8-1 | AuditLog recording | Every user action (login, register, agent create/update/delete/deploy/run) written to a permanent `AuditLog` — who, what, when |
| P8-2 | AgentLog hardening | Every run is guaranteed to end in a terminal status — `completed`, `failed` or `timeout`; never stuck at `running` |
| P8-3 | Health & readiness probes | `/health` = liveness (process awake); `/ready` = readiness (dependencies usable, with per-check report) |
| P8-4 | DPDP Act 2025 compliance | Consent on User, retention purge, BreachReport model with baked-in 72-hour deadline |

---

## Starting Point — Design at End of Phase 7

Before Phase 8, the platform is complete and **usable** — but it answers none
of an auditor's questions:

- It logs what *agents* did (`AgentLog`), but not what *people* did.
- A run can end with the process dying mid-execution and the record stuck at
  `running` forever — a phantom job.
- The only health signal is `/health`, a hard-coded `200 OK` that proves
  nothing except that the process exists — even with the database down.
- No consent record, no deletion machinery, no breach-reporting path: India's
  DPDP Act 2025 duties (consent, retention, 72-hour breach reporting) have no
  home in the system.

```mermaid
graph TB
    User["User\n(Streamlit UI — Phase 7)"]

    subgraph API [FastAPI Backend — Phases 2-6]
        AuthRouter["auth_router (/auth)"]
        UsersRouter["users_router (/users)"]
        AgentsRouter["agents_router (/api/agents)"]
        LibRouter["library_router (/api/library)"]
    end

    subgraph Services ["Service Layer (Phases 3-6)"]
        Executor["AgentExecutor\n(+ PHI mask/restore)"]
        SkillReg["SkillRegistry + 11 skills"]
        Lib["AgentLibrary"]
    end

    DB["PostgreSQL\n(users, agents, configs,\nagent_logs — masked only)"]
    OpenAI["OpenAI API\n(sees only masked text)"]

    Health["GET /health\n(hard-coded 200 OK —\nproves nothing)"]

    User --> API
    API --> Services
    Services --> DB
    Executor --> OpenAI
    Health -.-> API

    style User fill:#d4edda
    style API fill:#d4edda
    style Services fill:#d4edda
    style Health fill:#f8d7da
```

**What's missing:** four things the red and dotted parts hint at —
**no record of human actions**, **no guarantee a run ever ends honestly**,
**a fake health signal**, and **no legal privacy machinery**. Phase 8 adds
exactly those four, under two design rules:

> **1. Records are written by the system, automatically — never by the user,
> never through a path the user can turn off.**
> **2. The system must tell the truth even on its worst days** — failed,
> stuck and sick states are recorded and reported, never hidden.

---

### 8.1 — After P8-1 · The Audit Trail

**What was built**

- **`app/services/audit.py`** — **created** with `record_audit(db, user_id,
  action, details)`:
  - Writes one `AuditLog` row (UUID id, user id, dotted action name like
    `agent.create`, JSON details) and commits it.
  - **Fail-open by design**: a failed audit write is *logged* (with full
    traceback) but never raised — the user's action has already succeeded by
    the time we record it, so a record-keeping glitch must not fail the
    request. Rollback is attempted silently.
- **Hooks added to every mutating endpoint** (the audit service is called
  from the routers, not the UI or models):
  - `agents_router` → `agent.create`, `agent.update` (records *which fields
    changed*), `agent.delete`, `agent.deploy`, `agent.run`.
  - `auth_router` → `user.register`, `user.login`.
- **The PHI hard rule, enforced at the call site**: the `agent.run` audit
  entry stores only the **masked input** (`mask_result.masked_text`) — the
  raw text never reaches `details`. The details payload carries ids and
  names, never content or secrets.

**Key design decisions**

1. **Two logs, two questions** — `AgentLog` answers *"what did the agent
   do?"*; `AuditLog` answers *"who authorised it?"*. Keeping them separate
   means neither table's shape is compromised: run history stays rich, the
   audit trail stays a clean, compact record of human actions.
2. **One funnel for auditing** — every endpoint calls the same
   `record_audit()`; there is no second way to write (or skip) an audit
   entry, so the trail cannot develop gaps by convention.
3. **Fail-open, never fail-silent** — refusing a legitimate action because
   the record write glitched would punish the wrong party; but the failure
   is always logged with a traceback, so operators hear about it.

```mermaid
graph TB
    User["User (UI or API)"]

    subgraph API [FastAPI Backend]
        AuthRouter["auth_router\nuser.register · user.login"]
        AgentsRouter["agents_router\ncreate · update · delete ·\ndeploy · run"]
    end

    AuditSvc["services/audit.py\nrecord_audit()\n(fail-open: log, never raise)"]

    subgraph DB [PostgreSQL]
        AuditLog["audit_logs\nNEW\n(who · action · when ·\nJSON details — no PHI)"]
        AgentLog["agent_logs\n(run history)"]
    end

    User --> API
    AuthRouter -->|"after success"| AuditSvc
    AgentsRouter -->|"after success\n(run: masked input only)"| AuditSvc
    AuditSvc --> AuditLog
    AgentsRouter --> AgentLog

    style AuditSvc fill:#cce5ff
    style AuditLog fill:#d4edda
```

---

### 8.2 — After P8-2 · Hardened Run Records (No Phantom Runs)

**What was built**

- **`app/models/agent_log.py`** — **changed**: the status vocabulary gains a
  fourth value — `timeout` — and the model's docstring states the new
  guarantee: *a row is never left stuck at `running`*.
- **`app/config.py`** — **changed**: `RUN_TIMEOUT_SECONDS` setting — the
  maximum lifetime of any run, configurable per environment.
- **`app/routers/agents.py`** — the background execution task
  `_execute_agent()` is **rewritten** with three layers of protection:
  1. **Setup failure caught** — executor import or config loading is wrapped
     in its own `try/except`; a startup error marks the row `failed` with the
     reason, instead of dying silently.
  2. **Thread-based timeout** — the run is submitted to a single-worker
     `ThreadPoolExecutor`; `future.result(timeout=RUN_TIMEOUT_SECONDS)` means
     a hung agent is cut loose and recorded as `timeout`.
  3. **Last-resort write** — if even the outer handler blows up, a *fresh*
     DB session re-queries the row and forces it to `failed`. The guarantee
     is absolute: every run ends in `completed`, `failed` or `timeout`.

**Key design decisions**

1. **Write first, update last** — the row is still created *before*
   execution (Phase 4's rule); hardening makes the *second* write certain,
   so the pre-existing row can never lie.
2. **Thread timeout, not process timeout** — a thread pool gives a bounded
   wait without killing the whole server; `future.cancel()` releases the
   slot and the row records why.
3. **New status, honest vocabulary** — `timeout` is distinct from `failed`
   on purpose: a timeout is a *capacity/health signal* (the agent hangs),
   a failure is a *correctness signal* (the agent erred). Operators treat
   them differently.

```mermaid
graph TB
    Run["POST /api/agents/{id}/run\n(202 accepted)"]

    subgraph BgTask ["Background task _execute_agent() — hardened"]
        Setup["1. Load executor + config\n(setup error → failed)"]
        Timeout["2. Run in 1-worker thread\n(future.result with\nRUN_TIMEOUT_SECONDS)"]
        Rescue["3. Last resort: fresh session\nforces row → failed"]
    end

    subgraph DB [PostgreSQL]
        Row["agent_logs row\n(created BEFORE execution)"]
    end

    Final["Terminal state — guaranteed:\ncompleted ✅ · failed ❌ · timeout ⏱\n(never stuck 'running')"]

    Run --> Row --> Setup --> Timeout
    Timeout -->|"finished in time"| Final
    Timeout -->|"hung"| Final
    Setup -.->|"exception"| Final
    Rescue -.->|"outer crash"| Final

    style BgTask fill:#cce5ff
    style Final fill:#d4edda
```

---

### 8.3 — After P8-3 · Liveness vs Readiness (Two Kinds of Check-Up)

**What was built**

- **`app/main.py`** — **changed**:
  - `GET /health` stays dependency-free: it answers *"is the process
    awake?"* and deliberately **never touches the database** — a dependency
    outage must not trigger the orchestrator to restart a healthy process.
  - `GET /ready` — **new** readiness probe: runs `_check_database()` (a
    trivial `SELECT 1` via SQLAlchemy, `OperationalError` → unavailable) and
    returns **200 `ready`** or **503 `not_ready`** with a **per-check
    report** (`{"database": "ok" | "unavailable"}`), so operators see
    exactly *which* dependency failed.

**Key design decisions**

1. **Two probes, two questions** — liveness: *"should this process be
   restarted?"*; readiness: *"should traffic be sent to it right now?"*.
   Conflating them causes both classic failures: restarting healthy pods
   over someone else's outage, or routing traffic to a pod that cannot work.
2. **Honest about scope** — `/health`'s docstring states the rule in code:
   dependency health lives only in `/ready`. The probes are designed for
   Docker/Kubernetes orchestration from day one.
3. **Per-check reporting** — the readiness body names the failing check, so
   3 a.m. debugging starts with an answer, not a guess.

```mermaid
graph TB
    Orch["Docker / Kubernetes\norchestrator (polls both probes)"]

    subgraph API [FastAPI Backend]
        Live["GET /health\nliveness:\n'is the process awake?'\n(no dependencies touched)"]
        Ready["GET /ready\nreadiness:\nSELECT 1 against PostgreSQL\n200 ready · 503 not_ready\n+ per-check report"]
    end

    DB["PostgreSQL"]

    Orch -->|"alive → keep running\nelse restart"| Live
    Orch -->|"ready → send traffic\nelse hold back"| Ready
    Ready --> DB

    style Live fill:#d4edda
    style Ready fill:#cce5ff
```

---
### 8.4 — After P8-4 · DPDP Act 2025 Compliance (Consent, Retention, 72-Hour Breach Clock)

**What was built**

- **`app/models/user.py`** — **changed**: `consent` (Boolean, default
  `False`) and `consent_given_at` (timestamp) on User. Consent is now a
  first-class field of the record, not a document in a drawer.
- **`app/routers/auth.py`** — **changed**: registration accepts a `consent`
  flag; when granted, the timestamp is recorded and an audit entry
  `user.consent.grant` is written (through P8-1's funnel).
- **`app/routers/users.py`** — **changed**: `PUT /users/me` accepts
  `ConsentUpdate` — the user can grant **or withdraw** consent at any time;
  profile responses expose consent status.
- **`app/models/breach_report.py`** — **created**: `BreachReport` model
  (`breach_reports` table) with `description`, `affected_data_types` (JSON),
  `estimated_records` (a *count* — never identifiers), `status`
  (`open | closed`), `detected_at`, **`report_deadline`** and
  `closed_at`/`resolution`.
- **`app/services/dpdp.py`** — **created** with three pure, tested helpers:
  - `breach_report_deadline(detected_at)` — always `detected_at + 72
    hours`, even for backdated detections (the deadline anchors to the
    original detection time, not to "now").
  - `purge_expired_data(db, retention_days)` — deletes `AgentLog` rows
    strictly older than the cutoff (a row exactly at the boundary is kept);
    returns the deleted count; fail-open on DB errors.
  - `report_breach(...)` — creates the row with the deadline **baked in**.
- **`app/routers/compliance.py`** — **created** (`/compliance`, auth
  required): `POST /retention-purge` (run the purge with an explicit
  retention window), and the breach lifecycle — `POST /breaches` (file),
  `GET /breaches` (list), `GET /breaches/{id}` (detail),
  `POST /breaches/{id}/close` (close with a resolution).
- **`app/config.py`** — **changed**: `DATA_RETENTION_DAYS` (default 365) and
  `DPDP_BREACH_EMAIL` (the DPO notification address, wired later).
- **`app/schemas/compliance.py`** — **created**: request/response schemas
  (`RetentionPurgeRequest/Response`, `BreachReportCreate/Response`,
  `ConsentUpdate`) with validated fields.

**Key design decisions**

1. **Build for the law before the law bites** — most DPDP duties start
   13 May 2027; the machinery exists now because retrofitting consent and
   deletion into a live system is the expensive, dangerous path.
2. **The deadline lives in the data** — `report_deadline` is stored on the
   row at creation time. Compliance is not a person remembering a rule
   under pressure; the countdown is part of the record itself.
3. **A breach report must not itself leak data** — `BreachReport` stores
   counts and data types only, never patient identifiers (same PHI rule as
   everywhere else).
4. **Retention is a deliberate act, not a cron accident** — the purge runs
   via an authenticated endpoint with an explicit `retention_days` argument
   (0 = purge everything), so deletion is auditable and intentional.
5. **Consent is reversible** — withdrawal through the same profile endpoint
   as any other edit; the audit trail records the change.

```mermaid
graph TB
    User["User (UI or API)"]

    subgraph API [FastAPI Backend]
        AuthRouter["auth_router\nregister: consent flag\n(+ user.consent.grant audit)"]
        UsersRouter["users_router\nPUT /users/me: ConsentUpdate\n(grant OR withdraw)"]
        CompRouter["compliance_router /compliance\nNEW — auth required\nretention-purge · breaches CRUD"]
    end

    subgraph Services [NEW: services/dpdp.py]
        Deadline["breach_report_deadline()\ndetected_at + 72h\n(backdated-safe)"]
        Purge["purge_expired_data()\ndeletes AgentLogs\nolder than cutoff"]
        Report["report_breach()\ndeadline baked in"]
    end

    subgraph DB [PostgreSQL]
        UserT["users\n+ consent\n+ consent_given_at"]
        AgentLog["agent_logs\n(purged past retention)"]
        BreachT["breach_reports NEW\ndeadline · status open|closed\ncounts only — never PHI"]
    end

    User --> API
    AuthRouter --> UserT
    UsersRouter --> UserT
    CompRouter --> Purge --> AgentLog
    CompRouter --> Report --> Deadline
    Report --> BreachT

    style CompRouter fill:#cce5ff
    style Services fill:#cce5ff
    style BreachT fill:#d4edda
```

---

## Final Design — End of Phase 8

The complete platform: everything from Phases 2–7 plus the trust layer. Note
what Phase 8 did **not** change: no new frontend screens were needed — the
trust layer works *around* the product, silently, on every request.

```mermaid
graph TB
    User["User\n(Streamlit UI — Phase 7)"]
    Orch["Docker / Kubernetes\n(liveness + readiness probes)"]

    subgraph API [FastAPI Backend — Phases 2-7]
        AuthRouter["auth_router"]
        UsersRouter["users_router\n(consent grant/withdraw)"]
        AgentsRouter["agents_router\n(202-async runs)"]
        LibRouter["library_router"]
        CompRouter["compliance_router NEW\npurge · breach lifecycle"]
        Probes["/health (liveness)\n/ready (readiness) NEW"]
    end

    subgraph Trust ["Trust Layer — NEW (Phase 8)"]
        AuditSvc["record_audit()\nfail-open, PHI-free details"]
        DpdpSvc["dpdp service\n72h deadline · retention purge"]
        Hardened["hardened run task\nsetup-catch · timeout ·\nlast-resort write"]
    end

    subgraph Services ["Service Layer (Phases 3-6)"]
        Executor["AgentExecutor\n(PHI mask → crew → restore)"]
        Skills["SkillRegistry + 11 skills\n(version-pinned)"]
        Lib["AgentLibrary"]
    end

    subgraph DB [PostgreSQL]
        Core["users (+consent) · agents ·\nagent_configs · agent_templates"]
        Logs["agent_logs\n(completed/failed/timeout\nguaranteed)"]
        Audit["audit_logs\n(who did what, when)"]
        Breach["breach_reports\n(72h deadline baked in)"]
    end

    OpenAI["OpenAI API\n(sees only masked text)"]

    User -->|"HTTP + Bearer token only"| API
    Orch --> Probes
    AuthRouter --> AuditSvc
    AgentsRouter --> AuditSvc
    AgentsRouter --> Hardened
    CompRouter --> DpdpSvc
    AuditSvc --> Audit
    Hardened --> Logs
    DpdpSvc --> Logs
    DpdpSvc --> Breach
    API --> Services
    Executor --> Skills
    Executor --> Core
    Executor --> OpenAI

    style Trust fill:#cce5ff
    style Probes fill:#cce5ff
    style Audit fill:#d4edda
    style Breach fill:#d4edda
    style API fill:#e2e3f5
```

**What each layer guarantees**

| Layer | Guarantees | Enforced by |
|---|---|---|
| Human actions | Every create/update/delete/deploy/run/login leaves a permanent trace — ids and names only, never PHI | `record_audit()` — one funnel, called by the routers (P8-1) |
| Agent runs | Every run ends in `completed`, `failed` or `timeout` — never stuck `running` | Setup-catch → thread timeout → last-resort write (P8-2) |
| Platform health | Liveness proves the process; readiness proves dependencies, naming the failing check | `/health` and `/ready` probes (P8-3) |
| Legal duties | Consent per user (reversible), retention purge on demand, 72-hour deadline stored on every breach report | DPDP service + `/compliance` router (P8-4) |
| Privacy (inherited) | Audit details, breach reports and logs store no raw identifiers | PHI mask (Phase 6) + call-site rules (Phase 8) |

---

## Key Architectural Principles (Phase 8)

1. **Records Belong to the System, Not the Actor** — audit entries are
   written by the backend automatically after every action; no user-facing
   path can write, edit or delete them, so the trail cannot be argued with.
2. **The Truth in Failure Is the Product** — timeouts, setup errors and
   crash-of-the-crash-handler all end in recorded terminal states. Trust is
   built on outage days, not demo days.
3. **Liveness ≠ Readiness** — two probes with deliberately different scope;
   neither can trigger the orchestrator's classic mistakes (restarting a
   healthy pod, or boarding traffic into a broken one).
4. **Compliance Lives in the Data Model** — consent is a column, the 72-hour
   deadline is a stored field, retention is a parameterised operation. The
   law is encoded in the schema, not in a policy document.
5. **Fail-Open, Never Fail-Silent** — audit and compliance writes never
   break a legitimate user action, but every failure is logged with full
   context so operators always hear about it.
6. **Privacy Rules Compose** — Phase 6's PHI shield protects the payloads;
   Phase 8's call-site rules (masked input in audit details, counts-only in
   breach reports) protect the *records about* the payloads. The system
   leaks nothing at either layer.

---

## What Phase 8 Enables

Before Phase 8, the platform was complete and usable but **unaccountable** —
it could not answer an auditor, survive its own bad days, or be legally
adopted by a hospital or bank. Phase 8 closed all three gaps:

```
Every action → recorded (P8-1)   Every run → honest ending (P8-2)
System health → self-reported (P8-3)   Legal duties → in the data model (P8-4)
```

```
Engine (P3) → Counters (P4) → Recipes (P5) → Skills + Privacy (P6)
        → Front Door (P7) → Trust Layer (P8)
```

Every phase made the system more capable; Phase 8 made it **answerable** —
which is what turns a capable system into one an enterprise can actually
build its regulated work on.

**What's next:** Phase 9 will smoke-test exactly these end-to-end journeys —
the audit trail on real user flows, guaranteed run endings, the probes under
failure, and the compliance lifecycle — proving the trust layer works, not
just exists.