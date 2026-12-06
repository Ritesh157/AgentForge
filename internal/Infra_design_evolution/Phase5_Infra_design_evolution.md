# Phase 5 — Infrastructure Design Evolution

> This document traces how the infrastructure evolved during Phase 5: the AgentLibrary registry service, the library REST API, built-in finance & healthcare template seeding at startup, and the import/export endpoints. Each subtask shows the infra **before** and **after** with mermaid diagrams covering Docker networking, component wiring, and request routing.

---

## P5-1 · AgentLibrary Registry Service

### Infra Before P5-1

Phase 4 ended with a complete user-facing API platform (agents CRUD, deploy, async run, logs, admin list). Inside the API container, however, agent creation required a hand-written configuration. The `AgentTemplate` table existed in PostgreSQL, but no in-process component read, wrote, or served templates.

```mermaid
graph TB
    subgraph Client["HTTP Client (Browser / Streamlit UI)"]
        User["Authenticated User"]
    end

    subgraph API["FastAPI Backend (Container: api, Port: 8000)"]
        AuthRouter["auth_router (/auth)"]
        UsersRouter["users_router (/users)"]
        AgentsRouter["agents_router (/api/agents)"]
        Middleware["Middleware (422→400, CORS, 500)"]
    end

    subgraph ExecutorService["AgentExecutor Service"]
        Base["BaseAgentExecutor + load_config"]
        Real["AgentExecutor (CrewAI)"]
    end

    subgraph DB["PostgreSQL (Container: agentforge-db, Port: 5432)"]
        UserT["User table"]
        AgentT["Agent table"]
        ConfigT["AgentConfig table"]
        TemplateT["AgentTemplate table (inert — no service touches it)"]
    end

    User -->|"Bearer token"| AuthRouter
    User --> AgentsRouter
    AgentsRouter --> ExecutorService
    ExecutorService --> DB
    TemplateT -.->|"unused"| DB
```

**Key wiring facts before P5-1:**
- The API container is the single application entry point; Streamlit never bypasses it.
- `AgentTemplate` rows could only be inserted by manual SQL or migrations — nothing in the application populated or read them.
- `BaseAgentExecutor.load_config()` could merge a config, but there was no source of default configs to merge *from*.

---

### Infra After P5-1

A new **in-process service layer** component is introduced: `AgentForgeAgentLibrary` in `app/services/agent_library.py`, instantiated as the global singleton `agent_library`. It stores templates as `AgentTemplate` objects in a process-local dictionary guarded by a `threading.Lock`. No new container, no new port, no new network rule — the library is pure application wiring inside the existing API container.

```mermaid
graph TB
    subgraph API["FastAPI Backend (Container: api, Port: 8000)"]
        subgraph ServiceLayer["app/services/ (NEW component)"]
            Lib["AgentForgeAgentLibrary\n(singleton: agent_library)"]
            Lock["threading.Lock"]
            Store["_templates: dict[id → AgentTemplate]\n(process-local memory)"]
            Reg["register() — idempotent"]
            ListT["list_templates() — active only"]
            GetT["get_template() — deep copy"]
            Build["build_agent_config()"]
            Subst["BaseAgentExecutorSubstitute\n(load_config reuse, run() raises)"]
        end
        AgentsRouter["agents_router (/api/agents)"]
        ExecutorService["AgentExecutor Service"]
    end

    Model["AgentTemplate SQLAlchemy model\n(record shape — reused, not persisted yet)"]
    ExecBase["BaseAgentExecutor.load_config()"]

    Reg --> Lock
    Lock --> Store
    ListT --> Lock
    GetT --> Lock
    GetT --> Model
    Build --> GetT
    Build --> Subst --> ExecBase
    AgentsRouter -.->|"P5-2 will wire this"| Lib
```

**Key wiring decisions after P5-1:**

- **Service inside the API container** — the registry lives in the same process as FastAPI. This is deliberate: templates are small, read-heavy, and change rarely, so an in-process cache with a lock beats a network hop.
- **No new Docker surface** — no container, port, volume, or env var is added. Docker networking is unchanged from Phase 4.
- **Singleton + dependency pattern** — `agent_library` is imported directly by routers, and exposed via a `get_library()` dependency (added in P5-2) so tests can swap in an isolated instance with `app.dependency_overrides`.
- **Deep copies at the boundary** — `get_template()` deep-copies configs before returning them, so no caller can mutate registry state. The lock only needs to be held for the dict access, not for caller work.
- **Storage is still in-memory** — the SQLAlchemy model defines the record shape, but nothing writes to PostgreSQL yet. Restarting the API resets the registry to whatever gets re-seeded at startup (which P5-3 and P5-4 make complete).

---

## P5-2 · Library REST API

### Infra Before P5-2

The registry exists in-process but has no HTTP entry point. Clients cannot list or inspect templates.

```mermaid
graph LR
    Client["HTTP Client"] -->|"GET /api/library/?"| Gap["404 — route does not exist"]
    Lib["AgentForgeAgentLibrary\n(in-process, unreachable)"]
    Gap -.-> Lib
```

### Infra After P5-2

`library_router` is created in `app/routers/library.py` with prefix `/api/library` and registered in `app/main.py`. Two read endpoints are wired: `GET /api/library/` (list, with `category` and `is_official` query filters) and `GET /api/library/{template_id}/` (detail, 404 for unknown/inactive). Routing is handled by FastAPI's standard router chain — middleware → CORS → route match → auth dependency → handler.

```mermaid
graph TB
    subgraph Client["HTTP Client"]
        User["Authenticated User (Bearer token)"]
    end

    subgraph API["FastAPI Backend (Container: api, Port: 8000)"]
        subgraph MW["Middleware Stack"]
            CORS["CORSMiddleware\n(localhost:8501 allowed)"]
            Val["422→400 handler"]
        end
        subgraph LibRouter["library_router (/api/library) — NEW"]
            ListEP["GET /api/library/"]
            DetailEP["GET /api/library/{template_id}/"]
        end
        Dep["get_library() dependency\n(test override point)"]
        Auth["auth_manager.require_user\n(JWT validation)"]
        Schemas["TemplateResponse\nTemplateListResponse"]
    end

    subgraph Service["AgentForgeAgentLibrary (singleton)"]
        ListT["list_templates(category, is_official)"]
        GetT["get_template(id)"]
    end

    User -->|"HTTP :8000"| CORS
    CORS --> ListEP
    CORS --> DetailEP
    ListEP --> Auth
    DetailEP --> Auth
    Auth -->|"401 if no/invalid token"| User
    Auth -->|"✅"| Dep
    Dep --> ListT
    Dep --> GetT
    ListEP --> Schemas
    DetailEP --> Schemas
```

**Key routing decisions after P5-2:**

- **Standard FastAPI routing** — no gateway, no reverse proxy. The router mounts at `/api/library` alongside `/auth`, `/users`, and `/api/agents`; FastAPI's radix-tree router matches the path and the dependency chain runs auth first.
- **Auth as a dependency, not middleware** — `require_user` runs per-route via FastAPI's `Depends`, so public routes (`/health`, `/auth/*`) stay open while library routes are protected, with no path-prefix middleware rules to maintain.
- **Dependency injection for the registry** — `get_library()` returns the singleton in production and can be overridden in tests; this keeps the router stateless and testable without touching the container topology.
- **Response shaping at the edge** — the router converts `AgentTemplate` records into Pydantic `TemplateResponse` schemas, so model internals (SQLAlchemy columns) never cross the network boundary.
- **CORS unchanged** — the Streamlit UI origin (`http://localhost:8501`) was already whitelisted in Phase 1's middleware; the new router inherits it automatically because CORS is app-level.

---

## P5-3 · Official Finance Templates

### Infra Before P5-3

The library API serves an empty catalogue. No official templates exist; every template would have to be imported (and import doesn't exist yet — that's P5-5).

```mermaid
graph LR
    subgraph API["FastAPI Backend"]
        LibRouter["library_router"] --> Lib["AgentForgeAgentLibrary"]
    end
    Lib --> Empty["0 templates"]
```

### Infra After P5-3

A new **startup seed pipeline** is added. `app/templates/finance.py` defines three official template dicts (portfolio analyser, risk assessor, report generator) and `seed_finance_templates()`; `app/main.py`'s lifespan hook calls the seed function on every startup, *before* the app starts serving requests. Because `register()` is idempotent, repeated startups are no-ops.

```mermaid
graph TB
    subgraph Container["Container: api (start-up sequence)"]
        subgraph Lifespan["FastAPI lifespan hook — runs BEFORE requests are served"]
            Setup["setup_logging()"]
            SeedFin["seed_finance_templates() — NEW"]
            CreateTables["create_all() (dev mode only)"]
            Serve["Uvicorn starts serving :8000"]
        end
        FinMod["app/templates/finance.py\n3 template dicts\n(is_official=True, category=finance)"]
        Lib["AgentForgeAgentLibrary.register()\n(idempotent — no-op if already present)"]
        LibRouter["library_router /api/library"]
    end

    Env[".env / container environment\nOPENAI_API_KEY, DATABASE_URL, SECRET_KEY"]

    Setup --> SeedFin
    SeedFin --> FinMod --> Lib
    SeedFin --> CreateTables --> Serve
    Env -.->|"injected at container start\n(env_file: .env)"| Container
```

**Key wiring decisions after P5-3:**

- **Seeding happens in the lifespan hook** — templates are guaranteed present before the first request can arrive, so there is no race where a client sees an empty catalogue.
- **Idempotency replaces migration logic** — official templates are code, not DB rows; startup registration makes restarts safe with no Alembic migration or "does it exist?" check needed for this data.
- **Templates as code, not configuration** — the three finance recipes ship inside the image (COPY . . in the Dockerfile), so the API container is self-contained; no config volume or external template store is required.
- **Secrets never enter templates** — configs carry no API keys; `OPENAI_API_KEY` arrives only via the container's `env_file: .env`, keeping the "single platform key" rule intact at the infra level.
- **Docker networking unchanged** — seeding is a pure in-process event; no new ports, volumes, or DNS entries.

---

## P5-4 · Official Healthcare Templates

### Infra After P5-4

`app/templates/healthcare.py` adds two official healthcare templates (clinical summariser, drug-interaction checker) with `seed_healthcare_templates()`, called from the same lifespan hook right after the finance seed. The infra pattern is identical to P5-3 — this subtask proves the seed pipeline generalises across domains with zero plumbing changes.

```mermaid
graph TB
    subgraph Lifespan["FastAPI lifespan hook (Container: api)"]
        SeedFin["seed_finance_templates()"]
        SeedHealth["seed_healthcare_templates() — NEW"]
    end

    FinMod["finance.py\n3 templates"]
    HealthMod["healthcare.py\n2 templates\n(is_official=True, category=healthcare)"]

    subgraph Lib["AgentForgeAgentLibrary (5 official templates)"]
        F1["finance-portfolio-analyser"]
        F2["finance-risk-assessor"]
        F3["finance-report-generator"]
        H1["healthcare-clinical-summariser"]
        H2["healthcare-drug-interaction-checker"]
    end

    SeedFin --> FinMod --> Lib
    SeedHealth --> HealthMod --> Lib

    subgraph Routing["Category-based routing (unchanged infra)"]
        Q1["GET /api/library/?category=finance → 3 results"]
        Q2["GET /api/library/?category=healthcare → 2 results"]
    end
    Lib --> Q1
    Lib --> Q2
```

**Key wiring decisions after P5-4:**

- **Same pipeline, second domain** — healthcare templates reuse the exact seed mechanism; the only new wiring is one function call in the lifespan. This is the extensibility promise: new domains = new module + one seed call.
- **Category as the routing key** — `category` partitions the catalogue at query level (`?category=healthcare`); no separate endpoints, containers, or services per domain.
- **Privacy posture at rest** — healthcare template configs contain no patient identifiers; the container's only external egress path for data remains the API → OpenAI HTTPS call, where Phase 6's PHI masking will sit.

---

## P5-5 · Import / Export Endpoints

### Infra Before P5-5

Templates can be browsed but not shared. Moving a template between environments (or between two AgentForge deployments) requires manual data entry.

```mermaid
graph LR
    subgraph API["FastAPI Backend"]
        LibRouter["library_router\nGET / + GET /{id}/"]
    end
    Share["Template sharing"] -.->|"no mechanism"| Gap["❌ manual re-entry"]
```

### Infra After P5-5

Two write/read endpoints are added to the existing `library_router` — `GET /api/library/{template_id}/export` and `POST /api/library/import` — plus two Pydantic schemas (`TemplateExport`, `TemplateImportResponse`). Import maps registry `ValueError`s onto HTTP statuses (409 for conflicts, 400 for bad payloads) and logs the acting user. Again: no new container, port, or volume.

```mermaid
graph TB
    subgraph Client["HTTP Client (Container: ui or external)"]
        User["Authenticated User"]
    end

    subgraph API["FastAPI Backend (Container: api, Port: 8000)"]
        subgraph LibRouter["library_router /api/library"]
            ExportEP["GET /{template_id}/export\n→ TemplateExport JSON"]
            ImportEP["POST /import\n→ 201 / 400 / 409"]
            ForceOff["is_official forced False\n(spoof guard)"]
            ErrMap["ValueError → HTTP mapping\n'already registered' → 409\nother → 400"]
            Audit["logger.info(user, template_id)\n(JSON to stdout → Docker logs)"]
        end
        Auth["auth_manager.require_user"]
        MW["Middleware (422→400,\nmalformed JSON → 400)"]
    end

    subgraph Service["AgentForgeAgentLibrary"]
        GetT["get_template()"]
        Reg["register()"]
    end

    LogDriver["Docker json-file log driver\n(docker logs agentforge-api)"]
    OpenAI["OpenAI API (external, HTTPS :443)"]

    User -->|"export"| ExportEP
    User -->|"import JSON"| ImportEP
    ExportEP --> Auth
    ImportEP --> Auth
    ExportEP --> GetT
    ImportEP --> ForceOff --> Reg
    ImportEP --> ErrMap
    ImportEP --> Audit --> LogDriver
    MW -.->|"request-level errors"| API
    API -.->|"runs later (Phase 3/6)"| OpenAI
```

**Key wiring decisions after P5-5:**

- **Router-only extension** — import/export required zero changes to the registry service, the Docker topology, or the database. The P5-1 service boundary paid off: `register()`'s idempotency and conflict rules were reused as-is, and the router translates them into the HTTP error contract (201/400/409).
- **Trust boundary encoded in routing** — the payload's `is_official` field is accepted but *discarded*: imported templates are stored community-made. The boundary between "maintainer-shipped" and "user-imported" is enforced in code, not by deployment policy.
- **Audit continuity** — imports log the acting username to stdout in JSON format; the existing Docker logging path (`json-file` driver, `docker logs agentforge-api`) picks it up with no new logging infrastructure.
- **Round-trip transport** — the export payload is plain JSON over the same authenticated HTTP channel as every other endpoint; no file storage, object store, or new protocol is involved. Templates travel through the client, which owns where the file goes.
- **Error standardisation** — malformed JSON and invalid payloads return 400 (via the app-wide 422→400 remap plus explicit checks), keeping the API's error contract uniform across all routers.

---

## Final Infrastructure Design — End of Phase 5

All five subtasks combined. The system topology is unchanged from Phase 4 in container count (3) — Phase 5 added *in-process* components (a service, a router, a seed pipeline, schemas) and two new route families.

```mermaid
graph TB
    subgraph Host["Developer Machine / Server"]
        subgraph Network["Docker Network (bridge, compose default)"]
            subgraph API["Container: api (agentforge-api) — FastAPI :8000"]
                subgraph Routers["Routers"]
                    AuthR["auth_router /auth"]
                    UsersR["users_router /users"]
                    AgentsR["agents_router /api/agents"]
                    subgraph LibR["library_router /api/library (Phase 5)"]
                        L1["GET /"]
                        L2["GET /{id}/"]
                        L3["GET /{id}/export"]
                        L4["POST /import"]
                    end
                end
                subgraph Services["Services"]
                    AuthMgr["AuthManager (JWT, RBAC)"]
                    Lib["AgentForgeAgentLibrary\n(5 official + imported templates)"]
                    Exec["AgentExecutor (CrewAI)"]
                    OpenAIC["OpenAIClient (rate limit + breaker)"]
                end
                subgraph Startup["Lifespan seed pipeline"]
                    SeedF["seed_finance_templates()"]
                    SeedH["seed_healthcare_templates()"]
                end
                MW["Middleware: CORS, 422→400, 500"]
            end

            subgraph DB["Container: agentforge-db — PostgreSQL :5432"]
                Tables["User, Agent, AgentConfig,\nAgentLog, AgentTemplate, AuditLog"]
            end

            subgraph UI["Container: ui (agentforge-ui) — Streamlit :8501"]
                UIApp["ui/app.py — REST client only"]
            end
        end

        subgraph Ports["Published Ports"]
            P8000["localhost:8000 → api"]
            P8501["localhost:8501 → ui"]
            P5432["localhost:5432 → db (dev debugging)"]
        end
    end

    OpenAI["OpenAI API (external HTTPS :443)"]
    EnvFile[".env (env_file — secrets,\nnever in images or templates)"]

    Browser["Browser / Postman"] --> P8000
    Browser --> P8501
    UIApp -->|"http://api:8000\n(Docker DNS, in-network)"| LibR
    LibR --> AuthMgr
    AgentsR --> Exec
    Exec --> OpenAIC -->|"egress"| OpenAI
    Lib --> Tables
    AgentsR --> Tables
    Tables -->|"postgresql+psycopg2://…@postgres:5432\n(Docker DNS)"| DB
    SeedF --> Lib
    SeedH --> Lib
    EnvFile -.-> API

    style LibR fill:#d4edda
    style Lib fill:#d4edda
    style Startup fill:#d4edda
```

**Docker networking at end of Phase 5:**

```
docker-compose.yml defines 3 containers on one bridge network:

┌──────────────────────────────────────────────────────────┐
│  Docker Compose default bridge network                    │
│                                                           │
│  ┌────────────────┐   ┌───────────────┐   ┌────────────┐ │
│  │ api :8000      │   │ agentforge-db │   │ ui :8501   │ │
│  │ (FastAPI)      │◄─►│ :5432         │   │ (Streamlit)│ │
│  │                │   │ (PostgreSQL)  │   │            │ │
│  │ ─────────────  │   │               │   │ ────────── │ │
│  │ auth/users/    │   │ 6 tables incl.│   │ REST only  │ │
│  │ agents routers │   │ agent_templates│  │ to api:8000│ │
│  │ library router │   │               │   │            │ │
│  │ AgentLibrary ★ │   │               │   │            │ │
│  │ Executor       │   │               │   │            │ │
│  │ Seed pipeline★ │   │               │   │            │ │
│  └──────┬─────────┘   └───────────────┘   └────────────┘ │
│         │                                                 │
│         │ HTTPS :443 (egress, leaves Docker network)      │
│         ▼                                                 │
│  ┌────────────────────────────────────────────────────┐   │
│  │  OpenAI API (external — single platform key via    │   │
│  │  .env env_file; never stored in templates/DB)      │   │
│  └────────────────────────────────────────────────────┘   │
│                                                            │
│  ★ = new in Phase 5 (in-process; no network changes)      │
└──────────────────────────────────────────────────────────┘
```

**Key wiring facts:**

- **Phase 5 added no containers, ports, or network rules** — the registry, seed pipeline, library router, and import/export endpoints are all in-process additions inside the existing `api` container.
- **Docker DNS** — containers reach each other by service name (`api`, `postgres`), never by IP; `DATABASE_URL` uses the `postgres` host, the UI uses `http://api:8000`.
- **Single egress path** — the only outbound internet call is API → OpenAI on 443; the library never contacts external services (templates are seeded from code inside the image).
- **Secrets stay out of the catalogue** — `.env` is injected via `env_file` at container start; template configs and exports contain no keys, so exporting a template is always safe.
- **Logs** — router and seed events (including import audits) go to stdout as JSON; Docker's `json-file` driver collects them per container.
- **`agent_templates` table is defined but not yet the registry's backing store** — the registry is in-memory and rebuilt from code seeds each start. Moving it to the DB is a storage swap behind the same service interface (a future phase candidate), which is exactly why the service boundary was drawn in P5-1.

**Endpoint summary at end of Phase 5 (library additions):**

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/api/library/` | Required | List templates (filters: `category`, `is_official`) |
| GET | `/api/library/{id}/` | Required | Template details |
| GET | `/api/library/{id}/export` | Required | Export template as JSON |
| POST | `/api/library/import` | Required | Import template (201 / 400 / 409) |

---

## What Phase 5 Enables (Infrastructure View)

```
Startup seed → Registry in memory → Library API (browse) → Agents use templates → Export/import (share)
     P5-3/4         P5-1               P5-2                   Phase 4 flow            P5-5
```

The infrastructure story of Phase 5 is *additive in-process growth*: three new components (service, router, seed pipeline) wired into the existing FastAPI container without touching Docker topology. The next infra change of note comes in Phase 6, where the PHI-masking pipeline sits on the single egress path (API → OpenAI) that this phase kept clean and singular.