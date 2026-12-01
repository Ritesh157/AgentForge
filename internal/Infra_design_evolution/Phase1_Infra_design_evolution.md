# Phase 1 — Infrastructure Design Evolution

> This document traces how the infrastructure evolved during Phase 1: Docker networking, container wiring, environment variable routing, volume mounts, Alembic database path injection, and inter-service communication. Each subtask shows the infra **before** and **after** with mermaid diagrams.

---

## P1-1 · Repo Structure & `.env` Secrets — No Infra Yet

### Infra Before P1-1

No project, no configuration, no secrets management.

```mermaid
graph LR
    subgraph Empty["Empty Folder"]
        style Empty fill:#f9f9f9,stroke:#ccc
    end
```

### Infra After P1-1

The `.env` file becomes the **single source of secrets**, and `.gitignore` ensures it never enters version control. `config.py` reads it at runtime.

```mermaid
graph TB
    env[".env<br>DATABASE_URL<br>SECRET_KEY<br>OPENAI_API_KEY<br>APP_ENV"]
    gitignore[".gitignore<br>excludes .env, *.pem, *.key"]
    config["app/config.py<br>Settings class<br>reads .env via pydantic-settings"]

    env -->|"loaded at startup"| config
    gitignore -.->|"excludes"| env
    style env fill:#f8d7da
    style config fill:#d4edda
```

**Key wiring:**
- `pydantic-settings` `BaseSettings` subclass reads `.env` automatically via `model_config.env_file = ".env"`.
- Every other component imports `settings` from `config.py` — no one reads `.env` directly.

---

## P1-2 · Database Connection & Alembic Path Injection

### Infra Before P1-2

```mermaid
graph TB
    subgraph app
        config["config.py<br>Settings class"]
    end
```

### Infra After P1-2

Two infrastructure concerns appear: **database connectivity** (SQLAlchemy engine → PostgreSQL) and **Alembic path injection** (making `app.models` importable from `alembic/env.py`).

```mermaid
graph TB
    subgraph app
        config["config.py<br>reads .env<br>→ DATABASE_URL"]
        database["database.py<br>engine = create_engine(DATABASE_URL)<br>SessionLocal = sessionmaker(bind=engine)<br>Base = DeclarativeBase"]
    end
    subgraph alembic
        alembic_ini["alembic.ini<br>sqlalchemy.url = placeholder<br>(overridden at runtime)"]
        env["env.py<br>sys.path.insert(project_root)<br>from app.database import Base<br>from app.config import settings<br>config.set_main_option<br>('sqlalchemy.url', settings.DATABASE_URL)"]
    end
    pg[(PostgreSQL<br>agentforge)]

    config -->|"DATABASE_URL"| database
    database -->|"engine connects to"| pg
    env -->|"import app.database"| database
    env -->|"import app.config"| config
    alembic_ini --> env

    style database fill:#d4edda
    style env fill:#cce5ff
    style pg fill:#d1ecf1
```

**Key wiring:**
- `alembic/env.py` does **`sys.path.insert(0, project_root)`** so it can `import app.database` and `import app.config` from a different working directory.
- `config.set_main_option("sqlalchemy.url", settings.DATABASE_URL)` overrides the placeholder in `alembic.ini` with the real URL from `.env`.
- `database.py` creates one global `engine` and one `SessionLocal` factory; `get_db()` is the FastAPI dependency that yields a session and closes it.

---

## P1-3 · Data Models — No Infra Change (Logical Only)

The six ORM models (User, Agent, AgentConfig, AgentLog, AuditLog, AgentTemplate) are imported in `models/__init__.py`, which `alembic/env.py` does `from app.models import *` to discover all tables. No new infrastructure layer.

```mermaid
graph LR
    subgraph Alembic_Discovery
        env["alembic/env.py<br>from app.models import *"] --> models["app/models/__init__.py<br>exports all 6 models"]
        models --> Base["app/database.py<br>Base.metadata"]
    end
    style env fill:#cce5ff
    style models fill:#d4edda
```

---

## P1-4 · Logging & Middleware — Stdout as the Log Pipeline

### Infra Before P1-4

```mermaid
graph LR
    UserReq[HTTP Request] --> App[FastAPI]
```

### Infra After P1-4

Logs flow to **stdout** as JSON — the Docker-native logging target. Middleware adds CORS and error handling.

```mermaid
graph TB
    subgraph Request_Flow
        Client["HTTP Client<br>(browser / curl / Streamlit)"]
        CORS["CORS Middleware<br>allow: localhost:8501"]
        Val["Validation Handler<br>422 → 400"]
        Handler["Route Handler"]
    end

    subgraph Logging_Pipeline
        JsonFmt["JsonFormatter<br>→ JSON line to stdout"]
        Setup["setup_logging()<br>agentforge logger → handler"]
    end

    subgraph Docker_Log_Driver
        stdout["stdout stream<br>→ Docker log collector<br>(json-file / syslog / elk)"]
    end

    Client --> CORS --> Val --> Handler
    Handler -.-> Setup --> JsonFmt --> stdout
    Val -.-> JsonFmt

    style JsonFmt fill:#fff3cd
    style stdout fill:#d1ecf1
```

**Key wiring:**
- `setup_logging()` creates a `StreamHandler(sys.stdout)` with `JsonFormatter` — all logs go to stdout, which Docker captures automatically.
- CORS whitelist allows `http://localhost:8501` and `http://127.0.0.1:8501` (Streamlit's default port).
- Validation errors remapped from 422 → 400 for cleaner client-side handling.

---

## P1-5 · Docker & Docker Compose — Full Multi-Container Infra

### Infra Before P1-5

```mermaid
graph LR
    Local["Local Machine<br>Python venv + PostgreSQL binary<br>Manual startup"]
```

### Infra After P1-5

Three containers on a shared Docker network, with a named volume for persistent data.

### Dockerfile — Build Layers

```mermaid
graph TB
    base["FROM python:3.11-slim"]
    workdir["WORKDIR /app"]
    sys_deps["apt-get install gcc libpq-dev<br>rm -rf /var/lib/apt/lists/*"]
    req_copy["COPY requirements.txt ."]
    pip_install["pip install --no-cache-dir -r requirements.txt"]
    code_copy["COPY . ."]
    expose["EXPOSE 8000"]
    cmd["CMD uvicorn app.main:app<br>--host 0.0.0.0 --port 8000"]

    base --> workdir --> sys_deps --> req_copy --> pip_install --> code_copy --> expose --> cmd
    style sys_deps fill:#fff3cd
    style pip_install fill:#d4edda
    style cmd fill:#cce5ff
```

**Build layer wiring:**
- System deps (`gcc`, `libpq-dev`) needed for `psycopg2` C extensions — cleaned up to keep image lean.
- `requirements.txt` copied and installed in its own layer (cached by Docker until dependencies change).
- All project code copied on top.
- Single `CMD` runs FastAPI; Streamlit uses `docker-compose` command override.

### Docker Compose — Service Network & Wiring

```mermaid
graph TB
    subgraph Docker_Network["agentforge_default<br>(bridge network — auto-created)"]
        subgraph postgres_svc["agentforge-db<br>postgres:16-alpine"]
            pg_container["PostgreSQL 16"]
            pg_port["host: 5432 → container: 5432"]
            pg_data["pgdata volume<br>/var/lib/postgresql/data"]
        end

        subgraph api_svc["agentforge-api<br>python:3.11-slim + app"]
            api_container["FastAPI (uvicorn)"]
            api_port["host: 8000 → container: 8000"]
            api_env[".env file mounted via env_file"]
            api_db_url["DATABASE_URL=<br>postgresql+psycopg2://agentforge:<br>agentforge_dev@postgres:5432/agentforge"]
        end

        subgraph ui_svc["agentforge-ui<br>python:3.11-slim + app"]
            ui_container["Streamlit"]
            ui_port["host: 8501 → container: 8501"]
            ui_cmd["command: streamlit run ui/app.py<br>--server.port 8501<br>--server.headless true"]
        end
    end

    pg_container <--> pg_data
    pg_port <--> pg_container
    api_port <--> api_container
    ui_port <--> ui_container
    api_env --> api_container

    api_db_url -. "depends_on: postgres"| DB_URL uses service name "postgres" .-> postgres_svc
    api_svc -. "depends_on: postgres"| starts after DB .-> postgres_svc
    ui_svc -. "depends_on: api"| starts after API .-> api_svc

    style postgres_svc fill:#d1ecf1
    style api_svc fill:#d4edda
    style ui_svc fill:#cce5ff
    style Docker_Network fill:#f9f9f9,stroke:#333,stroke-width:2px
```

### Docker Compose Networking — How Containers Find Each Other

```mermaid
sequenceDiagram
    participant Browser as Browser / CLI
    participant UI as Streamlit (:8501)
    participant API as FastAPI (:8000)
    participant DB as PostgreSQL (:5432)

    Browser->>UI: HTTP GET / (port 8501)
    UI-->>Browser: HTML page rendered
    Browser->>API: REST call to http://localhost:8000
    API->>DB: SQL via psycopg2 (host=postgres)
    DB-->>API: query results
    API-->>Browser: JSON response

    Note over UI,API: UI also calls API internally<br>via http://api:8000 inside Docker
```

**Key networking facts:**
| Connection | From | To | Protocol | Port | How |
|---|---|---|---|---|---|
| Host → DB | localhost:5432 | postgres container | TCP | 5432 | `ports: "5432:5432"` |
| Host → API | localhost:8000 | api container | TCP | 8000 | `ports: "8000:8000"` |
| Host → UI | localhost:8501 | ui container | TCP | 8501 | `ports: "8501:8501"` |
| API → DB | api container | postgres container | TCP | 5432 | DNS name `postgres` (service name) |
| UI → API | ui container | api container | HTTP | 8000 | DNS name `api` (service name) |

### Environment Variable Routing

```mermaid
graph TB
    env[".env file on host"]
    subgraph api_svc
        env_file["env_file: .env"]
        api_settings["config.py<br>→ settings.DATABASE_URL"]
        api_engine["database.py<br>→ create_engine(DATABASE_URL)"]
    end
    subgraph db_svc
        pg_env["POSTGRES_USER=agentforge<br>POSTGRES_PASSWORD=agentforge_dev<br>POSTGRES_DB=agentforge"]
    end

    env -->|"loaded into container"| env_file
    env_file --> api_settings --> api_engine
    pg_env -.->|"hardcoded in docker-compose.yml"| db_svc

    style env fill:#f8d7da
    style env_file fill:#d4edda
    style pg_env fill:#d1ecf1
```

**Variable routing:**
- `.env` on host → `env_file` directive → all vars in `.env` injected into the API container.
- `config.py` reads `DATABASE_URL` from env → `database.py` uses it to create the engine.
- Docker Compose **also overrides** `DATABASE_URL` explicitly to point at the `postgres` service name (internal DNS) — this is critical because the host `.env` may point at `localhost`, which doesn't work inside Docker.

### Volume Mounts

```mermaid
graph LR
    subgraph Docker_Volumes
        pgdata["pgdata<br>(named volume)"]
    end
    pgdata -->|/var/lib/postgresql/data| postgres["agentforge-db"]
    style pgdata fill:#fff3cd
    style postgres fill:#d1ecf1
```

**Volume wiring:**
- One named volume (`pgdata`) persists PostgreSQL data across container restarts.
- API and UI containers are **stateless** — no volumes needed.
- On `docker-compose down`, the volume survives; on `docker-compose down -v`, it's removed.

---

## Phase 1 — Complete Infrastructure Stack (Final Design)

```mermaid
graph TB
    subgraph Host["Host Machine"]
        env[".env<br>secrets & config"]
        gitignore[".gitignore"]
        dockerfile["Dockerfile"]
        compose["docker-compose.yml"]
    end

    subgraph Docker_Network["Docker Bridge Network"]
        subgraph PG["agentforge-db<br>(postgres:16-alpine)"]
            pg_port["port 5432"]
            pg_env["POSTGRES_USER/D<br>PASSWORD/DB"]
            pg_data["pgdata volume"]
        end

        subgraph API["agentforge-api<br>(python:3.11-slim)"]
            api_port["port 8000"]
            api_env_file["env_file: .env"]
            api_db_url_override["DATABASE_URL=<br>postgresql://...@postgres:5432"]
            uvicorn["uvicorn app.main:app"]
        end

        subgraph UI["agentforge-ui<br>(python:3.11-slim)"]
            ui_port["port 8501"]
            streamlit_cmd["streamlit run ui/app.py<br>--server.headless true"]
        end
    end

    subgraph Outside["External"]
        Browser["Browser / CLI"]
        OpenAI["OpenAI API<br>over internet"]
    end

    Browser --> pg_port
    Browser --> api_port
    Browser --> ui_port
    env --> api_env_file
    api_db_url_override -. "DNS: postgres"| resolves to .-> PG
    uvicorn -->|"SQL via psycopg2"| PG
    streamlit_cmd -->|"REST calls"| API
    uvicorn -->|"HTTP call"| OpenAI

    style PG fill:#d1ecf1
    style API fill:#d4edda
    style UI fill:#cce5ff
    style env fill:#f8d7da
    style Outside fill:#f9f9f9,stroke:#ccc
```

### One-Command Startup Flow

```mermaid
flowchart TD
    A["docker-compose up -d"] --> B["Create network: agentforge_default"]
    B --> C["Start pgdata volume"]
    C --> D["Start agentforge-db<br>postgres:16-alpine on :5432"]
    D --> E{"DB healthy?"}
    E -->|No| D
    E -->|Yes| F["Build & start agentforge-api<br>uvicorn on :8000"]
    F --> G{"API healthy?"}
    G -->|No| F
    G -->|Yes| H["Build & start agentforge-ui<br>streamlit on :8501"]
    H --> I["All 3 services running"]
```

### Summary of Infra Decisions

| Decision | Why |
|---|---|
| Single Dockerfile for API + UI | Both run the same Python code; UI just overrides `command` |
| `env_file` for API secrets | Same `.env` works locally and in Docker |
| `DATABASE_URL` override in Compose | `.env` points to `localhost`; Compose overrides to `postgres` (service DNS) |
| Named volume for DB data | Survives `docker-compose down`; easy backup/restore |
| No Redis / Celery yet | Background tasks use FastAPI `BackgroundTasks`; queue added when load demands it |
| JSON logs to stdout | Docker-native; any log collector can ingest without config |
| CORS whitelist: localhost:8501 | Only Streamlit's default port; tightened in production |
