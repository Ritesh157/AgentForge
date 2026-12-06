# AgentForge — Phase 5 System Design Evolution

> **Phase 5 — Agent Library & Templates**
>
> Documents how the system design evolved **through each sub-task** of Phase 5.
> Start from the Phase 4 user-facing API layer (agents CRUD, deploy, run, logs)
> and grow a full **template library** — registry, browse APIs, official
> finance & healthcare templates, and import/export — reaching the final
> production-ready design at the end of Phase 5.

---

## Phase 5 — Agent Library & Templates

| Sub-task | Component | Responsibility |
|---|---|---|
| P5-1 | `AgentLibrary` Registry | Thread-safe template store: list, get, register |
| P5-2 | Library API Endpoints | Browse and inspect templates over REST |
| P5-3 | Finance Templates | 3 official finance agent recipes |
| P5-4 | Healthcare Templates | 2 official healthcare agent recipes |
| P5-5 | Import / Export | Portable template sharing (JSON round-trip) |

---

## Starting Point — Design at End of Phase 4

Before Phase 5, users can fully manage agents through the API — but every
agent is configured **from scratch**. The `AgentTemplate` model already exists
(defined in Phase 1) with a `create_agent(template_id, ...)` flow in the LLD,
but nothing populates or exposes templates:

```mermaid
graph TB
    Client["Client\n(Streamlit UI / REST)"]

    subgraph API [FastAPI Backend]
        AuthRouter["auth_router (/auth)"]
        UsersRouter["users_router (/users)"]
        AgentsRouter["agents_router (/api/agents)"]
        Middleware["Middleware\n(422→400, CORS, 500)"]
    end

    subgraph AuthLayer["AuthManager"]
        Hash["bcrypt"]
        JWT["JWT tokens"]
        RBAC["require_user / require_admin"]
    end

    subgraph ExecutorService ["AgentExecutor Service"]
        Base["BaseAgentExecutor (abstract)"]
        Real["AgentExecutor (CrewAI)"]
        Fake["FakeAgentExecutor"]
        Mock["MockAgentExecutor"]
    end

    subgraph Models ["SQLAlchemy Models"]
        User["User"]
        Agent["Agent"]
        AgentConfig["AgentConfig"]
        AgentLog["AgentLog"]
        AgentTemplate["AgentTemplate\n(model exists — unused)"]
        AuditLog["AuditLog"]
    end

    subgraph DB [PostgreSQL]
        AllTables["All Tables"]
    end

    Client --> AuthRouter
    Client --> UsersRouter
    Client --> AgentsRouter
    AgentsRouter --> RBAC
    AgentsRouter --> ExecutorService
    AgentsRouter --> Models
    Models --> AllTables

    style AgentTemplate fill:#f8d7da
```

**What's missing:** The `AgentTemplate` model is a red node — defined but with
no registry, no endpoints, and no content. Users must hand-write every agent
configuration. Phase 5 builds the library that fills this gap.

---

### 5.1 — Initial Design (Before P5-1)

At the start of Phase 5 the gap is explicit: the LLD specifies an
`AgentLibrary` class with `list_templates()` and `get_template()`, but no such
class exists in code.

```mermaid
graph LR
    User["Authenticated User"]
    Gap["? — No template registry"]
    Model["AgentTemplate model\n(inert)"]
    Executor["AgentExecutor\n(load_config available)"]

    User -->|"Give me a ready-made agent config"| Gap
    Gap --> Model
    Executor -.->|"could merge template defaults\nif a registry existed"| Gap
```

**Design goal for P5-1:** an in-process, thread-safe registry service that the
REST layer (P5-2) and the executor config flow can both use — behind its own
service boundary, so the storage backend can change later without touching
callers (same pattern as `AgentExecutor` in Phase 3).

---

### 5.2 — After P5-1 · The AgentLibrary Registry

**What was built**

- **`app/services/agent_library.py`** — **created** with class
  `AgentForgeAgentLibrary` (alias `AgentLibrary`, matching the LLD name):
  - `register(template)` — add or refresh a template; accepts an
    `AgentTemplate` instance or a plain dict. Idempotent for identical data,
    `ValueError` for conflicting id-with-different-data, blank id/name, or a
    non-dict config.
  - `list_templates(category, is_official)` — active templates only, sorted by
    name, case-insensitive category filter.
  - `get_template(template_id)` — returns a **deep copy** so callers can never
    mutate the registry's record.
  - `get_template_config()` / `build_agent_config(template_id, custom)` —
    merge template defaults with user customisations and hand the result to
    the executor's `load_config`.
  - `has(template_id)` — cheap existence check.
- **`app/services/__init__.py`** — exports the new service.

**Key design decisions**

1. **Service boundary** — the library is a service, not a router helper: the
   REST layer calls it, tests can inject a fresh instance, and the storage
   could move to the database alone later.
2. **Thread safety** — all reads and registrations are guarded by a
   `threading.Lock`, because FastAPI handlers and background tasks may touch
   the registry concurrently.
3. **Defensive copies** — `get_template()` deep-copies the config; a buggy
   caller cannot corrupt the catalogue.
4. **Config-only executor** — the library holds a
   `BaseAgentExecutorSubstitute` (a `BaseAgentExecutor` whose `run()` raises)
   purely to reuse `load_config` for default merging. The library *merges*
   configs; it never *runs* agents.
5. **Model reuse** — templates are stored as the existing
   `AgentTemplate` SQLAlchemy model, so in-process registry and future
   DB-backed storage share one record shape.

```mermaid
graph TB
    subgraph Service ["AgentForgeAgentLibrary (NEW)"]
        Lock["threading.Lock\n(thread-safe)"]
        Store["_templates dict\n{ id → AgentTemplate }"]
        Reg["register()"]
        List["list_templates()"]
        Get["get_template()\n(deep copy)"]
        Build["build_agent_config()"]
        Subst["BaseAgentExecutorSubstitute\n(config merge only)"]
    end

    Model["AgentTemplate model\n(now actively used)"]
    Exec["BaseAgentExecutor.load_config"]

    Reg --> Lock --> Store
    List --> Lock
    Get --> Lock
    Get -->|"copy"| Model
    Build --> Get
    Build --> Subst --> Exec
```

---

### 5.3 — After P5-2 · Library REST API (Browse & Inspect)

**What was built**

- **`app/routers/library.py`** — **created** (`library_router`, prefix
  `/api/library`):
  - `GET /api/library/` — list templates; optional `category` and
    `is_official` query filters; sorted by name.
  - `GET /api/library/{template_id}/` — one template by id; 404 for unknown
    or inactive ids.
  - `get_library()` — FastAPI dependency returning the global registry, so
    tests can `dependency_overrides` with a fresh isolated library.
- **`app/schemas/library.py`** — **created**: `TemplateResponse`,
  `TemplateListResponse`.
- **`app/main.py`** — registers `library_router`.

**Key design decisions**

1. **Auth on every door** — both endpoints require `auth_manager.require_user`
   (401 otherwise); the library is not public.
2. **Inactive = invisible** — the registry only exposes active templates, so
   deprecating a template needs no router change.
3. **Dependency injection for tests** — the `get_library()` dependency keeps
   the router testable with a clean registry per test (used by
   `tests/test_library_api.py`).
4. **Thin router** — the router converts model → schema and maps `KeyError`
   to 404; all business rules live in the service.

```mermaid
graph TB
    Client["Authenticated Client"]

    subgraph API [FastAPI Backend]
        LibRouter["library_router /api/library (NEW)"]
        GetList["GET /  (category, is_official filters)"]
        GetOne["GET /{template_id}/  (404 if unknown)"]
        Dep["get_library() dependency\n(test override point)"]
    end

    subgraph Schemas ["Pydantic Schemas"]
        TplResp["TemplateResponse"]
        TplList["TemplateListResponse"]
    end

    subgraph Service ["AgentLibrary Service"]
        List["list_templates()"]
        Get["get_template()"]
    end

    Client --> LibRouter
    LibRouter --> GetList
    LibRouter --> GetOne
    GetList --> Dep
    GetOne --> Dep
    Dep --> List
    Dep --> Get
    List --> TplList
    GetOne --> TplResp
```

---

### 5.4 — After P5-3 · Official Finance Templates

**What was built**

- **`app/templates/` package** — **created** with `finance.py`:
  - `finance-portfolio-analyser` — asset allocation, concentration risk,
    benchmark performance, rebalancing suggestions.
  - `finance-risk-assessor` — financial risk exposure assessment.
  - `finance-report-generator` — structured finance reports.
  - Each template is a plain dict (`id`, `name`, `description`, `category`,
    `config`, `is_official=True`) registered by `seed_finance_templates()`.
- **`app/main.py`** — lifespan calls the seed function on startup; the
  registry's idempotent `register()` makes repeated startups a no-op.

**Key design decisions**

1. **Templates as data, not code** — recipes are dicts the registry accepts,
   so new templates need no registry changes.
2. **Startup seeding, idempotent** — official templates are guaranteed present
   on every boot without duplicate-risk logic.
3. **Hard rules honoured in config** — no API keys in any template (single
   platform-wide key from env); precise low `temperature` for finance work;
   zero healthcare/PHI references in finance recipes.
4. **Official flag** — templates ship with `is_official=True`, enabling the
   "official vs community" distinction the UI and import/export will use.

```mermaid
graph TB
    subgraph Startup ["Application Lifespan"]
        SeedFn["seed_finance_templates()"]
        FinTpl["finance.py\n3 template dicts\n(is_official=True)"]
    end

    subgraph Service ["AgentLibrary (global singleton)"]
        Reg["register() — idempotent"]
        Store["_templates"]
    end

    subgraph API [Library Router]
        ListEP["GET /api/library/?category=finance"]
    end

    SeedFn --> FinTpl --> Reg --> Store
    Store --> ListEP

    style FinTpl fill:#d4edda
```

---

### 5.5 — After P5-4 · Official Healthcare Templates

**What was built**

- **`app/templates/healthcare.py`** — **created**:
  - `healthcare-clinical-summariser` — clinical notes → concise doctor-facing
    summaries.
  - `healthcare-drug-interaction-checker` — dangerous medication interactions.
  - Registered by `seed_healthcare_templates()`, also called from the lifespan
    alongside the finance seed.

**Key design decisions**

1. **Same seeding mechanism** — healthcare templates reuse the exact P5-3
   pattern (dicts + idempotent startup registration), proving the template
   pipeline generalises across domains.
2. **Privacy baked in** — no patient identifiers in template configs; the
   templates are written to plug into the Phase 6 PHI-masking pipeline
   (mask before OpenAI, restore after) without rework. Synthetic data only
   until the privacy review.
3. **Domain separation** — `category` cleanly partitions finance and
   healthcare recipes; filters and future domain skills key off it.

```mermaid
graph TB
    subgraph Startup ["Application Lifespan (updated)"]
        SeedFin["seed_finance_templates()"]
        SeedHealth["seed_healthcare_templates() (NEW)"]
        HealthTpl["healthcare.py\n2 template dicts\n(is_official=True)"]
    end

    subgraph Service ["AgentLibrary (global singleton)"]
        Store["_templates\n5 official templates:\n3 finance + 2 healthcare"]
    end

    subgraph API [Library Router]
        ListEP["GET /api/library/\n?category=healthcare"]
    end

    SeedFin --> Store
    SeedHealth --> HealthTpl --> Store
    Store --> ListEP

    style HealthTpl fill:#d4edda
```

---

### 5.6 — After P5-5 · Import / Export (Template Portability)

**What was built**

- **`app/schemas/library.py`** — **extended**: `TemplateExport` (portable
  payload: id, name, description, category, config, is_official, created_at)
  and `TemplateImportResponse` (201 result: stored template + message).
- **`app/routers/library.py`** — **extended** with two endpoints:
  - `GET /api/library/{template_id}/export` — full JSON payload of an active
    template; 404 for unknown/inactive.
  - `POST /api/library/import` — registers a payload into the library; 201 on
    success, 400 for blank id/name, non-dict config or malformed JSON, 409 for
    id conflicts with different data; identical re-imports are idempotent.
  - Import is logged with the acting user's username (audit trail).

**Key design decisions**

1. **Official flag is not importable** — imported templates are always stored
   with `is_official=False`; only maintainers ship official recipes. This
   blocks spoofing (a user cannot upload a fake "official" template).
2. **Round-trip safety** — the export payload contains everything needed to
   recreate the template exactly, so export → import is a perfect copy.
3. **Never overwrite silently** — conflicting ids get an explicit 409; the
   registry's existing "different data" rule (from P5-1) is reused rather than
   duplicated.
4. **Clear error contract** — validation failures return plain-language 400s
   (the project's 422→400 remap plus explicit checks); malformed JSON is a
   400, never a 500.
5. **Registry untouched** — import/export are router + schema changes only;
   the P5-1 service already had everything needed (register + idempotency).
   The evolution shows the payoff of a good service boundary.

```mermaid
graph TB
    Client["Authenticated Client"]

    subgraph API [Library Router (extended)]
        ExportEP["GET /api/library/{id}/export"]
        ImportEP["POST /api/library/import\n(201 / 400 / 409)"]
        ForceCommunity["is_official forced False\n(no spoofing)"]
        LogImport["logger.info\n(user + template id)"]
    end

    subgraph Schemas ["Pydantic Schemas (extended)"]
        ExportSchema["TemplateExport"]
        ImportResp["TemplateImportResponse"]
    end

    subgraph Service ["AgentLibrary Service (unchanged)"]
        Get["get_template()"]
        Reg["register()\n(idempotent, conflict→ValueError)"]
    end

    Client --> ExportEP --> Get
    Get --> ExportSchema
    Client --> ImportEP --> ForceCommunity
    ImportEP --> Reg
    Reg -->|"ValueError: conflict"| ImportEP
    ImportEP --> LogImport
    ImportEP --> ImportResp

    style ImportEP fill:#d4edda
    style ExportEP fill:#d4edda
```

---

## Final Design — End of Phase 5

The complete system after all five sub-tasks: the Phase 4 platform plus a
full template library wired into agent creation and execution.

```mermaid
graph TB
    Client["Client\n(Streamlit UI / REST)"]

    subgraph API [FastAPI Backend]
        AuthRouter["auth_router (/auth)"]
        UsersRouter["users_router (/users)"]
        AgentsRouter["agents_router (/api/agents)"]
        subgraph LibRouter ["library_router /api/library (NEW)"]
            ListEP["GET /"]
            GetEP["GET /{id}/"]
            ExportEP["GET /{id}/export"]
            ImportEP["POST /import"]
        end
        Middleware["Middleware\n(422→400, CORS, 500)"]
    end

    subgraph AuthLayer["AuthManager"]
        JWT["JWT tokens"]
        RBAC["require_user / require_admin"]
    end

    subgraph Templates ["Built-in Templates (NEW)"]
        Finance["finance.py\nPortfolio Analyser\nRisk Assessor\nReport Generator"]
        Healthcare["healthcare.py\nClinical Summariser\nDrug-Interaction Checker"]
        Seed["lifespan seeding\n(idempotent)"]
    end

    subgraph LibraryService ["AgentLibrary Service (NEW)"]
        Lock["threading.Lock"]
        Store["_templates: id → AgentTemplate"]
        Reg["register()"]
        List["list_templates()"]
        Get["get_template() (deep copy)"]
        Build["build_agent_config()"]
    end

    subgraph ExecutorService ["AgentExecutor Service"]
        Base["BaseAgentExecutor\n+ load_config"]
        Real["AgentExecutor (CrewAI)"]
    end

    subgraph Models ["SQLAlchemy Models"]
        User["User"]
        Agent["Agent"]
        AgentConfig["AgentConfig"]
        AgentLog["AgentLog"]
        AgentTemplate["AgentTemplate\n(fully alive)"]
        AuditLog["AuditLog"]
    end

    subgraph DB [PostgreSQL]
        AllTables["All Tables"]
    end

    Client --> AuthRouter
    Client --> UsersRouter
    Client --> AgentsRouter
    Client --> LibRouter

    AuthRouter --> AuthLayer
    UsersRouter --> RBAC
    AgentsRouter --> RBAC
    LibRouter --> RBAC

    Seed --> Finance
    Seed --> Healthcare
    Finance --> Reg
    Healthcare --> Reg
    ImportEP --> Reg
    ListEP --> List
    GetEP --> Get
    ExportEP --> Get
    Reg --> Lock --> Store
    List --> Store
    Get --> Store

    AgentsRouter --> Build
    Build --> Get
    Build --> Base
    Build --> Real

    Models --> AllTables

    style LibRouter fill:#d4edda
    style LibraryService fill:#d4edda
    style Templates fill:#d4edda
    style AgentTemplate fill:#cce5ff
```

**Endpoint summary at end of Phase 5** (library additions in bold):

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/auth/register`, `/auth/login` | None | Accounts (Phase 2) |
| POST/GET/PUT/DELETE | `/api/agents/...` | Required | Agent lifecycle (Phase 4) |
| GET | `/api/library/` | Required | List templates (filters: category, is_official) |
| GET | `/api/library/{id}/` | Required | Template details |
| **GET** | **`/api/library/{id}/export`** | Required | Export template as JSON |
| **POST** | **`/api/library/import`** | Required | Import template (201/400/409) |

---

## Key Architectural Principles (Phase 5)

1. **Service Boundary** — the library is a service behind the router, exactly
   like the executor in Phase 3; storage and routing can evolve independently.
2. **Thread Safety by Default** — a lock guards every shared registry access;
   concurrent users cannot corrupt the catalogue.
3. **Defensive Copies** — callers receive deep copies; the registry's data is
   immutable from outside.
4. **Idempotency Everywhere** — startup seeding and identical re-imports are
   no-ops; the system converges to the correct state no matter how often an
   operation repeats.
5. **Trust Boundaries** — imported templates can never claim to be official;
   configs never carry secrets; inactive templates are invisible.
6. **Templates as Data** — recipes are plain dicts, so new domains and new
   official templates need no framework changes.
7. **Audit Continuity** — imports are logged with the acting user; the
   governance trail from Phase 4 extends into the library.

---

## What Phase 5 Enables

Before Phase 5, users could **log in** (Phase 2), the engine existed (Phase 3),
and agents could be **created, deployed, and run** (Phase 4) — but only from a
blank configuration. Phase 5 closes the expertise gap:

```
Browse Library → Pick Template → Create Agent → (Import/Export to share)
      P5-2          P5-2           P4-1                P5-5
```

The registry (P5-1) is the foundation; the official finance and healthcare
templates (P5-3, P5-4) populate it; the API (P5-2) and portability (P5-5)
expose it. Phase 6 builds directly on this: domain **skills** plug into the
tool lists inside these templates, and the PHI-masking pipeline protects the
healthcare recipes at runtime.