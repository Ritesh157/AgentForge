# Phase 1 — Project System Design Evolution

> This document traces how the AgentForge architecture evolved during Phase 1, from an empty folder to a working, containerised foundation. Each subtask shows the design **before** and the design **after** completion, so you can see exactly what changed and why.

---

## P1-1 · Repo Structure, Python Packaging, `.env` / Secrets Setup

### Design Before P1-1

An empty project folder — no structure, no entry point, no configuration.

```mermaid
graph LR
    subgraph AgentForge
        style AgentForge fill:#f9f9f9,stroke:#ccc,stroke-width:1px
    end
```

### Design After P1-1

The project is split into two clear packages (`app/` for the backend, `ui/` for the frontend), with a `.env` file for secrets and a `.gitignore` to keep them safe. Configuration is centralised in `app/config.py` using `pydantic-settings` — every component reads from the same single source.

```mermaid
graph TB
    subgraph AgentForge
        env[.env<br>secrets & settings]
        gitignore[.gitignore]
        subgraph app
            init_app[__init__.py]
            config[config.py<br>Settings class]
        end
        subgraph ui
            init_ui[__init__.py]
            app_ui[app.py<br>Streamlit scaffold]
        end
        env --> config
    end
    style config fill:#d4edda
    style env fill:#f8d7da
```

**What changed:**
- Created `app/` and `ui/` as proper Python packages with `__init__.py`.
- `config.py` loads `DATABASE_URL`, `SECRET_KEY`, `OPENAI_API_KEY`, `APP_ENV` from `.env`.
- `.gitignore` excludes `.env`, `__pycache__`, logs — secrets never reach version control.

---

## P1-2 · PostgreSQL Setup, SQLAlchemy Base, Alembic Init

### Design Before P1-2

```mermaid
graph TB
    subgraph app
        config[config.py<br>Settings class]
    end
```

### Design After P1-2

A database connection layer is added. `database.py` creates the SQLAlchemy engine and session factory from `config.DATABASE_URL`. Alembic is initialised with `alembic.ini` and `env.py` that imports both `Base` and all models — enabling schema migrations in production and auto-creation in development.

```mermaid
graph TB
    subgraph app
        config[config.py<br>Settings class]
        database[database.py<br>engine, SessionLocal, Base]
    end
    subgraph alembic
        alembic_ini[alembic.ini]
        env[env.py<br>imports Base + models]
    end
    pg[(PostgreSQL<br>agentforge)]
    config --> database
    database --> pg
    env --> database
    alembic_ini --> env
```

**What changed:**
- `database.py` — engine + session factory, reads `DATABASE_URL` from config.
- `alembic/` — migration framework; `env.py` patches `sys.path`, imports `Base` and all models, overrides `sqlalchemy.url` from `.env`.
- Dev mode: `Base.metadata.create_all(bind=engine)` on startup. Production: `alembic upgrade head`.

---

## P1-3 · Core Data Models — User, Agent, AgentConfig, AgentLog, AuditLog, AgentTemplate

### Design Before P1-3

```mermaid
erDiagram
    %% empty - no tables yet
```

### Design After P1-3

Six tables with full relationships. This is the complete data backbone of the system.

```mermaid
erDiagram
    User ||--o{ Agent : owns
    Agent ||--|| AgentConfig : has
    Agent ||--o{ AgentLog : produces
    User ||--o{ AuditLog : performs

    User {
        string id PK
        string username UK
        string email UK
        string password_hash
        array roles
        bool is_active
        datetime created_at
    }

    Agent {
        string id PK
        string name
        text description
        string owner_id FK
        string domain
        string status
        datetime created_at
    }

    AgentConfig {
        string id PK
        string agent_id FK UK
        jsonb llm_params
        jsonb tools
        jsonb crewai_config
    }

    AgentLog {
        string id PK
        string agent_id FK
        datetime timestamp
        text input
        text output
        string status
    }

    AuditLog {
        string id PK
        string user_id FK
        datetime timestamp
        string action
        text details
    }

    AgentTemplate {
        string id PK
        string name
        text description
        string category
        jsonb config
        bool is_official
        bool is_active
        datetime created_at
    }
```

**What changed:**
- `models/__init__.py` — imports all six models so Alembic's autogenerate discovers every table.
- `User` — RBAC via PostgreSQL `ARRAY` of roles; cascading delete to agents and audit logs.
- `Agent` — `domain` and `status` columns (deviations from LLD) for filtering and lifecycle tracking.
- `AgentConfig` — JSONB for `llm_params`, `tools`, `crewai_config` — flexible per-agent tuning.
- `AgentLog` — rows written **before** execution (status=`running`), updated after — failed runs are never lost.
- `AuditLog` — separate from AgentLog; tracks user actions for compliance (DPDP Act).
- `AgentTemplate` — library of reusable, cloneable agent starters; `is_official` distinguishes shipped vs user-contributed.

---

## P1-4 · Settings Management, JSON Structured Logging, Global Error-Handling Middleware

### Design Before P1-4

```mermaid
graph LR
    UserReq[HTTP Request] --> App[FastAPI App]
    App --> Response[Response]
```

### Design After P1-4

Every request now passes through a middleware layer that standardises error responses, enables CORS for the Streamlit UI, and logs everything as structured JSON.

```mermaid
graph TB
    UserReq[HTTP Request] --> CORS[CORS Check<br>allow localhost:8501]
    CORS --> Validation{Validation Error?}
    Validation -->|Yes| Err400[400 Bad Request<br>structured JSON]
    Validation -->|No| HTTPErr{HTTP Exception?}
    HTTPErr -->|Yes| ErrStd[Standardised<br>error response]
    HTTPErr -->|No| Handler[Route Handler]
    Handler --> Crash{Unhandled Exception?}
    Crash -->|Yes| Err500[500 Internal Server Error<br>logged with stack trace]
    Crash -->|No| Response[200 OK response]

    subgraph Logging
        JsonFmt[JsonFormatter<br>level, ts, logger, msg, exc]
        setup[setup_logging<br>agentforge logger → stdout]
    end

    Err400 -.-> JsonFmt
    Err500 -.-> JsonFmt
    ErrStd -.-> JsonFmt
    style JsonFmt fill:#fff3cd
    style Err400 fill:#f8d7da
    style Err500 fill:#f8d7da
```

**What changed:**
- `logging_config.py` — `JsonFormatter` emits single-line JSON with `level`, `ts`, `logger`, `msg`, `exc` (for exceptions). `setup_logging()` configures the `agentforge` logger and silences noisy third-party loggers (uvicorn, sqlalchemy.engine).
- `middleware.py` — three exception handlers:
  - `RequestValidationError` → 400 (remaps FastAPI's default 422).
  - `StarletteHTTPException` → standardised `{"detail": ...}` JSON.
  - `Exception` → 500 with full stack trace in logs, safe message to client.
- CORS allows `http://localhost:8501` (Streamlit) with credentials.

---

## P1-5 · Docker Base Images and Docker Compose for Local Dev

### Design Before P1-5

```mermaid
graph LR
    subgraph Local
        Python[Python venv]
        PGBin[PostgreSQL binary]
    end
```

### Design After P1-5

Three containers start with one command. The Dockerfile builds a lean Python 3.11 image; docker-compose wires PostgreSQL, the FastAPI backend, and the Streamlit frontend together.

```mermaid
graph TB
    subgraph Docker
        subgraph postgres["agentforge-db<br>(postgres:16-alpine)"]
            pgdata[(pgdata volume<br>persistent data)]
        end
        subgraph api["agentforge-api<br>(python:3.11-slim + app)"]
            port8000["port 8000"]
            env_file[".env"]
        end
        subgraph ui["agentforge-ui<br>(python:3.11-slim + app)"]
            port8501["port 8501<br>streamlit run ui/app.py"]
        end
    end

    pgdata --> postgres
    api --> port8000
    ui --> port8501
    api -. depends_on .-> postgres
    ui -. depends_on .-> api
    env_file --> api
    api -->|"DATABASE_URL=<br>postgresql://agentforge:***@postgres:5432/agentforge"| postgres
    ui -->|"REST calls to http://api:8000"| api

    style postgres fill:#d1ecf1
    style api fill:#d4edda
    style ui fill:#cce5ff
```

**What changed:**
- `Dockerfile` — FROM `python:3.11-slim`, installs `gcc`/`libpq-dev` for `psycopg2`, copies `requirements.txt` (pip install), copies all code, exposes port 8000, runs `uvicorn app.main:app`.
- `docker-compose.yml` — three services:
  - **postgres** — `postgres:16-alpine`, persistent volume, exposes 5432.
  - **api** — builds from Dockerfile, reads `.env`, connects to postgres by service name.
  - **ui** — builds from same Dockerfile, runs `streamlit run ui/app.py`, exposes 8501, depends on api.
- Run `docker-compose up -d` → all three services start and wire up automatically.

---

## Phase 1 — Complete System Architecture (Final Design)

This is the full picture after all five subtasks:

```mermaid
graph TB
    subgraph Client
        Browser[Browser]
    end

    subgraph Docker
        subgraph UI_Container["Streamlit UI :8501"]
            ui_app[ui/app.py<br>Frontend entry]
        end

        subgraph API_Container["FastAPI Backend :8000"]
            main[app/main.py<br>entry + lifespan]
            mw[middleware.py<br>CORS, error handlers]
            config[config.py<br>pydantic-settings]
            logging[logging_config.py<br>JSON structured logs]
            database[database.py<br>engine, get_db]
            models[models/<br>User, Agent, AgentConfig,<br>AgentLog, AuditLog, AgentTemplate]
        end

        subgraph DB_Container["PostgreSQL :5432"]
            pg[(agentforge db<br>6 tables)]
            pgdata[(pgdata volume)]
        end
    end

    Browser -->|"REST"| UI_Container
    Browser -->|"REST"| API_Container
    ui_app -->|"REST calls"| API_Container
    main --> mw
    main --> config
    main --> logging
    main --> database
    database --> pg
    models --> database
    pgdata --> pg
    config -->|"reads .env"| ENV[.env<br>secrets]

    style UI_Container fill:#cce5ff
    style API_Container fill:#d4edda
    style DB_Container fill:#d1ecf1
    style ENV fill:#f8d7da
```

### How It Works End to End

1. **Startup:** `docker-compose up` starts PostgreSQL, then FastAPI (which auto-creates tables in dev mode), then Streamlit.
2. **Request:** A browser hits the Streamlit UI or the FastAPI API directly.
3. **Middleware:** Every request passes CORS checks and error handling before reaching any route.
4. **Config:** All settings come from `.env` through `config.py`.
5. **Database:** Routes use `get_db()` to get a session, read/write data through the six models, and the session closes automatically.
6. **Logging:** Every event is a structured JSON line to stdout, ready for log collectors.
7. **Secrets:** `.env` is git-ignored; `SECRET_KEY`, `DATABASE_URL`, `OPENAI_API_KEY` never leave the container.

---

## What Phase 1 Unlocks

| Phase | Depends on Phase 1 |
|---|---|
| **Phase 2** — Auth & RBAC | User model, config (SECRET_KEY), middleware, database |
| **Phase 3** — Agent Orchestration | Agent model, AgentConfig, database |
| **Phase 4** — REST API | All models, middleware, database, logging |
| **Phase 5** — Agent Library | AgentTemplate, database |
| **Phase 6** — Domain Skills | AgentConfig (tools JSONB), AgentLog |
| **Phase 7** — Streamlit UI | UI entry point, CORS middleware |
| **Phase 8** — Audit & Compliance | AuditLog, AgentLog, structured logging |
| **Phase 9** — Testing | All of the above (pytest already installed) |
| **Phase 10** — Deployment | Docker, Alembic, config |

**Phase 1 is the foundation everything else builds on.** Every future feature writes to these six tables, reads from the same config, logs in the same format, and runs inside the same Docker stack.