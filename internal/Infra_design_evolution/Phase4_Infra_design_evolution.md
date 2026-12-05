# Phase 4 — Infrastructure Design Evolution

> This document traces how the infrastructure evolved during Phase 4: agent CRUD routing, deploy pipeline, async execution with background tasks, run status and logs endpoints, admin user list, and 422→400 error remapping. Each subtask shows the infra **before** and **after** with mermaid diagrams covering Docker networking, component wiring, and request routing.

---

## P4-1 · Agent CRUD Router

### Infra Before P4-1

Phase 3 ended with a complete engine room (executor, schemas, tools, OpenAI client) but no user-facing agent APIs. The FastAPI app had only auth, profile, and health routes.

```mermaid
graph TB
    subgraph Client["HTTP Client (Browser / Postman)"]
        User["Authenticated User"]
    end

    subgraph API["FastAPI Backend"]
        Health["GET /health"]
        Root["GET /"]
        AuthRouter["auth_router (/auth)"]
        UsersRouter["users_router (/users)"]
    end

    subgraph AuthLayer["AuthManager"]
        JWT["JWT tokens"]
        RBAC["require_role / require_admin"]
    end

    subgraph Engine["AgentExecutor Service"]
        Base["BaseAgentExecutor (abstract)"]
        Real["AgentExecutor (CrewAI)"]
        Fake["FakeAgentExecutor"]
    end

    subgraph DB["PostgreSQL"]
        AgentTable["Agent table (empty)"]
        ConfigTable["AgentConfig table (empty)"]
        TemplateTable["AgentTemplate table"]
    end

    User --> AuthRouter
    User --> UsersRouter
    AuthRouter --> JWT
    UsersRouter --> RBAC
    RBAC --> AgentTable
```

**Key wiring before P4-1:**
- Users can authenticate but cannot create or manage agents through the API
- The `AgentExecutor` service exists but has no HTTP entry point
- Agent/AgentConfig/AgentTemplate tables exist but are populated only by migrations/seeds

---

### Infra After P4-1

The `agents_router` is created with 5 CRUD endpoints. It's registered in `app/main.py` under `/api/agents`. The router enforces ownership on every mutation.

```mermaid
graph TB
    subgraph Client["HTTP Client"]
        User["Authenticated User"]
    end

    subgraph API["FastAPI Backend"]
        Health["GET /health"]
        Root["GET /"]
        AuthRouter["auth_router (/auth)"]
        UsersRouter["users_router (/users)"]
        AgentsRouter["agents_router (/api/agents)"]

        subgraph CRUD["CRUD Endpoints"]
            Create["POST /api/agents/"]
            ListAll["GET /api/agents/"]
            GetById["GET /api/agents/{id}/"]
            Update["PUT /api/agents/{id}/"]
            Delete["DELETE /api/agents/{id}/"]
        end
    end

    subgraph AuthLayer["AuthManager"]
        JWT["JWT tokens"]
        RBAC["require_role('user')"]
    end

    subgraph Schemas["Pydantic Schemas"]
        AgentCreate["AgentCreate"]
        AgentUpdate["AgentUpdate"]
        AgentResponse["AgentResponse"]
    end

    subgraph DB["PostgreSQL"]
        AgentTable["Agent table"]
        ConfigTable["AgentConfig table"]
        TemplateTable["AgentTemplate table"]
    end

    User -->|"Bearer token"| RBAC
    RBAC -->|"✅ logged in"| AgentsRouter
    AgentsRouter --> Create
    AgentsRouter --> ListAll
    AgentsRouter --> GetById
    AgentsRouter --> Update
    AgentsRouter --> Delete

    Create -->|"validate"| AgentCreate
    Create -->|"INSERT"| AgentTable
    Create -->|"INSERT"| ConfigTable
    Create -->|"clone?"| TemplateTable

    ListAll -->|"SELECT WHERE owner_id"| AgentTable
    ListAll -->|"JOIN config"| ConfigTable

    GetById -->|"SELECT BY id + owner"| AgentTable
    GetById -->|"JOIN config"| ConfigTable

    Update -->|"validate"| AgentUpdate
    Update -->|"UPDATE"| AgentTable
    Update -->|"UPSERT config"| ConfigTable

    Delete -->|"DELETE"| AgentTable
    Delete -->|"CASCADE DELETE"| ConfigTable

    style AgentsRouter fill:#d4edda
    style CRUD fill:#cce5ff
```

**Component wiring:**

| File | Role |
|---|---|
| `app/routers/agents.py` | Created — `agents_router` with 5 CRUD endpoints |
| `app/schemas/agent.py` | Created — `AgentCreate`, `AgentUpdate`, `AgentResponse` |
| `app/main.py` | Updated — `app.include_router(agents_router, prefix="/api/agents", tags=["agents"])` |
| `app/routers/__init__.py` | Updated — exports `agents_router` |
| `app/middleware.py` | Unchanged — 422→400 handler already active from P1-4 |

**Request routing:**

```
POST /api/agents/  → agents_router.create_agent()
  → require_role('user', token) → current_user
  → AgentCreate validates input (name 2-100 chars, valid config)
  → INSERT Agent (status='draft', owner_id=current_user.id)
  → INSERT AgentConfig (merged from template or raw config)
  → 201 Created {AgentResponse}

GET /api/agents/   → agents_router.list_agents()
  → require_role('user', token) → current_user
  → SELECT Agent WHERE owner_id = current_user.id
  → JOIN AgentConfig
  → 200 OK {list[AgentResponse]}

GET /api/agents/{id}/ → agents_router.get_agent()
  → require_role('user', token) → current_user
  → SELECT Agent WHERE id = {id} AND owner_id = current_user.id
  → 403 if not owner, 404 if not found
  → JOIN AgentConfig
  → 200 OK {AgentResponse}

PUT /api/agents/{id}/ → agents_router.update_agent()
  → require_role('user', token) → current_user
  → ownership check → 403 if not owner
  → AgentUpdate validates partial fields
  → UPDATE Agent + UPSERT AgentConfig (same transaction)
  → 200 OK {AgentResponse}

DELETE /api/agents/{id}/ → agents_router.delete_agent()
  → require_role('user', token) → current_user
  → ownership check → 403 if not owner
  → DELETE Agent (CASCADE deletes AgentConfig)
  → 204 No Content
```

**Key wiring decisions:**

- **Ownership enforced on every write** — `_check_ownership(db, agent, current_user)` raises 403 if `agent.owner_id != current_user.id`
- **Agents start as `draft`** — not runnable until explicitly deployed (P4-2)
- **`template_id` is optional** — agents can be created from scratch or cloned from a template; config merged via `AgentExecutor.load_config()`
- **AgentConfig created in same transaction** — `session.flush()` ensures atomicity
- **List returns only your agents** — `filter_by(owner_id=current_user.id)`
- **Config is nested in response** — `AgentResponse.config` contains full `AgentConfigSchema`

---

## P4-2 · Deploy Agent

### Infra Before P4-2

Agents can be created and managed, but there is no way to mark them as production-ready.

```mermaid
graph TB
    subgraph API["FastAPI"]
        AgentsRouter["agents_router (/api/agents)"]
        CRUD["CRUD Endpoints\n(create, list, get, update, delete)"]
    end

    subgraph DB["PostgreSQL"]
        AgentTable["Agent table\n(status: 'draft' only)"]
    end

    AgentsRouter --> CRUD
    CRUD --> AgentTable
```

---

### Infra After P4-2

A single `POST /api/agents/{id}/deploy` endpoint transitions an agent from `draft` to `deployed`. This is the "go-live" gate.

```mermaid
graph TB
    subgraph Client["HTTP Client"]
        User["Agent Owner"]
    end

    subgraph API["FastAPI"]
        DeployEndpoint["POST /api/agents/{id}/deploy"]

        subgraph DeployLogic["Deploy Pipeline"]
            CheckOwner["_check_ownership(db, agent, current_user)"]
            CheckStatus["status == 'draft'?"]
            MarkDeployed["agent.status = 'deployed'"]
            Commit["db.commit()"]
        end
    end

    subgraph AuthLayer["AuthManager"]
        RequireUser["require_role('user', token)"]
    end

    subgraph DB["PostgreSQL"]
        AgentTable["Agent table\n(status: draft → deployed)"]
    end

    subgraph States["Agent Status States"]
        Draft["draft\n(not runnable)"]
        Deployed["deployed\n(ready to run)"]
    end

    User -->|"Bearer token"| RequireUser
    RequireUser -->|"✅ logged in"| DeployEndpoint
    DeployEndpoint --> CheckOwner
    CheckOwner -->|"✅ owner"| CheckStatus
    CheckOwner -->|"❌ not owner"| Err403["403 Forbidden"]

    CheckStatus -->|"✅ is draft"| MarkDeployed
    CheckStatus -->|"❌ already deployed"| Err400["400 Already Deployed"]

    MarkDeployed --> Commit
    Commit -->|"UPDATE status"| Draft
    Draft --> Commit
    Commit --> Deployed

    style Draft fill:#fff3cd
    style Deployed fill:#d4edda
    style Err403 fill:#f8d7da
    style Err400 fill:#f8d7da
```

**Request routing:**

```
POST /api/agents/{id}/deploy → agents_router.deploy_agent()
  → require_role('user', token) → current_user
  → SELECT Agent WHERE id = {id} AND owner_id = current_user.id
  → 403 if not owner
  → check: agent.status == 'draft'
  → 400 if already deployed
  → agent.status = 'deployed'
  → db.commit()
  → 200 OK {AgentResponse with status: 'deployed'}
```

**Component wiring:**

| File | Role |
|---|---|
| `app/routers/agents.py` | Added `deploy_agent()` endpoint |
| `app/schemas/agent_executor.py` | `AgentResponse` already contains `status` field (reused) |
| `tests/test_agents_deploy.py` | 10 deployment tests |

**Key wiring decisions:**

- **Only `draft → deployed`** — prevents accidental re-deployment
- **Ownership check** — only the owner (or admin) can deploy
- **Idempotent-like error** — calling deploy on an already-deployed agent returns 400 with a clear message
- **No config changes after deploy** — config is locked at deploy time (future: add version number for immutable deployments)

---

## P4-3 · Run Agent (Async Background Execution)

### Infra Before P4-3

Agents can be created and deployed, but there is no way to actually execute them.

```mermaid
graph TB
    subgraph API["FastAPI"]
        AgentsRouter["agents_router (/api/agents)"]
        CRUD["CRUD + Deploy Endpoints"]
    end

    subgraph Engine["AgentExecutor Service"]
        Real["AgentExecutor (CrewAI)"]
        Fake["FakeAgentExecutor"]
    end

    subgraph OpenAI["OpenAI Client"]
        ClientCls["OpenAIClient"]
    end

    subgraph DB["PostgreSQL"]
        AgentTable["Agent (status: deployed)"]
        AgentLogTable["AgentLog table (empty)"]
    end

    AgentsRouter --> CRUD
    Engine --> OpenAI
    Engine --> AgentTable
    Engine --> AgentLogTable
```

---

### Infra After P4-3

The core execution pipeline is built. A user sends input to a deployed agent, the system logs the request, starts the executor in the background, and returns a run ID immediately.

```mermaid
sequenceDiagram
    participant C as HTTP Client
    participant API as FastAPI (run_agent)
    participant Auth as AuthManager
    participant DB as PostgreSQL
    participant Log as AgentLog Model
    participant BG as Background Tasks
    participant Exec as AgentExecutor
    participant Tools as LangChain Tools
    participant OpenAI as OpenAI Client

    C->>API: POST /api/agents/{id}/run<br/>{input: "Analyze Q3"}
    API->>Auth: require_role('user', token)
    Auth-->>API: current_user (User)
    API->>DB: SELECT agent WHERE id + owner
    DB-->>API: Agent + AgentConfig
    API->>API: check status == 'deployed'
    API->>API: mask_sensitive_data(input)
    API->>DB: INSERT AgentLog<br/>(status='running', input, agent_id)
    DB-->>API: AgentLog row (run_id)
    API-->>C: 202 Accepted<br/>{run_id, status:'running'}
    Note over API,BG: Response returns immediately — executor runs in background
    API->>BG: add_task(_run_agent_sync, agent_id, run_id, input, config)
    BG->>Exec: executor.run(input, config)
    Exec->>Tools: tool calls (if configured)
    Tools-->>Exec: tool results
    Exec->>OpenAI: chat completion call
    OpenAI-->>Exec: AI response
    Exec-->>BG: AgentRunResponse
    alt Success
        BG->>DB: UPDATE AgentLog<br/>(status='completed', output)
    else Failure
        BG->>DB: UPDATE AgentLog<br/>(status='failed', error)
    end
```

**Component wiring:**

| File | Role |
|---|---|
| `app/routers/agents.py` | Added `run_agent()` (public endpoint) and `_run_agent_sync()` (background task) |
| `app/schemas/agent_executor.py` | `AgentRunRequest`, `AgentRunResponse`, `AgentRunStatus` used |
| `app/services/agent_executor.py` | `AgentExecutor.run()` does the actual CrewAI execution |
| `app/services/openai_client.py` | `OpenAIClient` with rate limiting and circuit breaker |
| `tests/test_agents_run.py` | 10 run execution tests |

**Request routing:**

```
POST /api/agents/{id}/run → agents_router.run_agent()
  → require_role('user', token) → current_user
  → SELECT Agent WHERE id = {id} AND owner_id = current_user.id
  → 403 if not owner
  → check: agent.status == 'deployed'
  → 400 if not deployed
  → validate: AgentRunRequest.input is not empty
  → 400 if empty input
  → mask_sensitive_data(input) — replaces PII with [MASKED]
  → INSERT AgentLog(status='running', input=masked_input, agent_id)
  → bg_tasks.add_task(_run_agent_sync, agent_id, run_id, input, config)
  → 202 Accepted {run_id, status: 'running'}

Background task (_run_agent_sync):
  → get executor from AgentExecutor
  → executor.run(input, config) — CrewAI execution
  → UPDATE AgentLog(status='completed', output=result)
  → or UPDATE AgentLog(status='failed', error=error_msg) on exception
```

**Docker networking (agent run path):**

```
Container: api (uvicorn)
  ├── BackgroundTasks.run() (same container)
  │     ├── AgentExecutor → CrewAI (local import, no network)
  │     ├── OpenAIClient → OpenAI API (external HTTPS, port 443)
  │     └── PostgreSQL (docker-compose: agentforge-db:5432)
```

The agent executor runs **inside the same container** as the FastAPI process. No additional containers or service mesh is needed. The only external call is OpenAI's HTTPS API.

**Key wiring decisions:**

- **Log before execute** — `AgentLog` row inserted with `status='running'` before executor starts; crashed runs are still recorded
- **Background task** — `BackgroundTasks.add_task()` — API responds in milliseconds; actual AI work runs in background
- **Async executor** — `await executor.run(...)` — executor itself is async; OpenAI client uses async HTTP
- **Sensitive data masking** — `mask_sensitive_data(input)` replaces patient names, phone numbers, emails, SSN/patient IDs, addresses with `[MASKED]` before logging or OpenAI calls
- **Deployed-only execution** — `agent.status == 'deployed'` check prevents running draft agents
- **Ownership check** — only the owner (or admin) can run an agent

---

## P4-4 · Run Status & Logs

### Infra Before P4-4

Agents can be executed asynchronously, but there is no way to check on a run's status or retrieve execution history.

```mermaid
graph TB
    subgraph API["FastAPI"]
        AgentsRouter["agents_router (/api/agents)"]
        Run["POST /api/agents/{id}/run"]
    end

    subgraph DB["PostgreSQL"]
        AgentLogTable["AgentLog table\n(runs exist but no way to query them)"]
    end

    Run --> AgentLogTable
```

---

### Infra After P4-4

Two endpoints are added: one to check a single run's status, and one to retrieve the full history of an agent's executions.

```mermaid
graph TB
    subgraph Client["HTTP Client"]
        User["Agent Owner"]
    end

    subgraph API["FastAPI"]
        RunStatus["GET /api/agents/{id}/runs/{run_id}"]
        ListRuns["GET /api/agents/{id}/runs/"]

        subgraph AuthLayer["AuthManager"]
            RequireUser["require_role('user', token)"]
        end

        subgraph Schemas["Run Schemas"]
            RunStatusSchema["AgentRunStatus<br/>run_id, agent_id, status,<br/>input?, output?, error?, created_at"]
            RunListSchema["AgentRunListResponse<br/>runs: AgentRunStatus[], total"]
        end
    end

    subgraph DB["PostgreSQL"]
        AgentTable["Agent table"]
        AgentLogTable["AgentLog table<br/>(id, agent_id, timestamp,<br/>input, output, status)"]
    end

    subgraph Statuses["Agent Run Statuses"]
        Running["running<br/>(in progress)"]
        Completed["completed<br/>(success)"]
        Failed["failed<br/>(error recorded)"]
    end

    User -->|"Bearer token"| RequireUser
    RequireUser -->|"✅ logged in"| RunStatus
    RequireUser -->|"✅ logged in"| ListRuns

    RunStatus -->|"SELECT BY run_id + agent_id + owner"| AgentLogTable
    AgentLogTable -->|"ownership verified"| RunStatusSchema
    RunStatusSchema --> User

    ListRuns -->|"SELECT WHERE agent_id + owner"| AgentLogTable
    AgentLogTable -->|"ownership verified"| RunListSchema
    RunListSchema --> User

    AgentLogTable --> Running
    AgentLogTable --> Completed
    AgentLogTable --> Failed

    style Running fill:#fff3cd
    style Completed fill:#d4edda
    style Failed fill:#f8d7da
```

**Component wiring:**

| File | Role |
|---|---|
| `app/routers/agents.py` | Added `get_run_status()` and `list_runs()` endpoints |
| `app/schemas/agent_executor.py` | `AgentRunStatus` and `AgentRunListResponse` schemas |
| `tests/test_agents_logs.py` | 10 log retrieval tests |

**Request routing:**

```
GET /api/agents/{id}/runs/{run_id} → agents_router.get_run_status()
  → require_role('user', token) → current_user
  → SELECT Agent WHERE id = {id} AND owner_id = current_user.id
  → 404 if agent not found
  → SELECT AgentLog WHERE id = {run_id} AND agent_id = {id}
  → 404 if run not found
  → 200 OK {AgentRunStatus}

GET /api/agents/{id}/runs/ → agents_router.list_runs()
  → require_role('user', token) → current_user
  → SELECT Agent WHERE id = {id} AND owner_id = current_user.id
  → 404 if agent not found
  → SELECT AgentLog WHERE agent_id = {id} ORDER BY timestamp DESC
  → 200 OK {AgentRunListResponse: {runs: [...], total: N}}
```

**Key wiring decisions:**

- **Ownership on both endpoints** — you can only see runs of agents you own; admins can see everything
- **`list_runs` returns all statuses** — running, completed, and failed runs are all included
- **`total` count in list response** — enables pagination in the UI without counting in JavaScript
- **`AgentRunStatus` is a single schema for both endpoints** — the list uses it as a list item; the single-run endpoint returns it directly

**Error responses (P4-4):**

| Scenario | HTTP Status |
|---|---|
| Not logged in | 401 Unauthorized |
| Not the owner | 403 Forbidden |
| Run not found | 404 Not Found |
| Agent not found | 404 Not Found |

---

## P4-5 · Admin User List + Custom 422→400 Handler

### Infra Before P4-5

Admins have no way to enumerate all users in the system. The 422→400 handler exists from Phase 1 but is not formally documented as a Phase 4 requirement.

```mermaid
graph TB
    subgraph API["FastAPI"]
        UsersRouter["users_router (/users)"]
        GetMe["GET /users/me"]
        PutMe["PUT /users/me"]
    end

    subgraph AuthLayer["AuthManager"]
        RequireUser["require_role('user', token)"]
        RequireAdmin["require_admin(token)"]
    end

    subgraph DB["PostgreSQL"]
        UserTable["User table"]
    end

    UsersRouter --> GetMe
    UsersRouter --> PutMe
    GetMe --> RequireUser
    PutMe --> RequireUser
    RequireUser --> UserTable
```

---

### Infra After P4-5

An admin-only `GET /api/users/` endpoint is added to the users router. The 422→400 handler (already present from Phase 1) is confirmed working and documented as part of this phase's error-handling requirements.

```mermaid
graph TB
    subgraph AdminClient["Admin Client"]
        AdminReq["GET /api/users/"]
    end

    subgraph RegularClient["Regular User Client"]
        UserReq["GET /api/users/"]
    end

    subgraph API["FastAPI Backend"]
        subgraph UsersRouter["users_router (/users)"]
            GetMe["GET /users/me"]
            PutMe["PUT /users/me"]
            ListUsers["GET /api/users/"]
        end

        subgraph AuthManager["AuthManager"]
            RequireUser["require_role('user', token)"]
            RequireAdmin["require_admin(token)"]
        end

        subgraph Middleware["Global Middleware"]
            ValidationErr["422 ValidationException handler"]
            Remap400["→ returns 400 Bad Request"]
        end
    end

    subgraph DB["PostgreSQL"]
        UserTable["User table<br/>(id, username, email, roles, is_active)"]
    end

    subgraph ResponseSchemas["Response Schemas"]
        UserListResp["UserListResponse<br/>{users: ProfileResponse[], total: int}"]
        ProfileResp["ProfileResponse<br/>{id, username, email, roles,<br/>is_active, created_at}"]
        Err400["400 Bad Request<br/>{detail, message}"]
        Err403["403 Forbidden"]
    end

    AdminReq --> RequireAdmin
    RequireAdmin -->|"✅ admin"| ListUsers
    ListUsers -->|"SELECT * FROM users"| UserTable
    UserTable --> UserListResp
    UserListResp --> AdminClient

    UserReq --> RequireAdmin
    RequireAdmin -->|"❌ not admin"| Err403
    Err403 --> RegularClient

    ValidationErr --> Remap400
    Remap400 --> Err400

    style UserListResp fill:#d4edda
    style Err400 fill:#fff3cd
    style Err403 fill:#f8d7da
```

**Component wiring:**

| File | Role |
|---|---|
| `app/routers/users.py` | Added `list_users()` endpoint — uses `oauth2_scheme` + manual `require_admin()` to avoid FastAPI's `Session` type collision with `get_db` |
| `app/schemas/auth.py` | Added `UserListResponse` schema (`users: list[ProfileResponse]`, `total: int`) |
| `app/middleware.py` | 422→400 handler confirmed working (registered in `app/main.py` via `add_exception_handler`) |
| `app/main.py` | Registers `ValidationException` handler: `app.add_exception_handler(RequestValidationError, validation_exception_handler)` |
| `tests/test_admin_users.py` | 11 admin user list tests |

**Request routing:**

```
GET /api/users/ → users_router.list_users()
  → oauth2_scheme extracts token from Authorization header
  → auth_manager.require_admin(db, token) — manual call (not Depends)
  → 403 if not admin
  → SELECT * FROM users (includes inactive users)
  → map to ProfileResponse (excludes password_hash)
  → 200 OK {UserListResponse: {users: [...], total: N}}

422 Validation → middleware.validation_exception_handler()
  → catches RequestValidationError
  → extracts first error detail
  → returns HTTPException(status_code=400, detail=..., message=...)
```

**Why manual `require_admin` instead of `Depends`:**

FastAPI's dependency injection system has a type collision when both `Depends(get_db)` (returns `Session`) and `Depends(auth_manager.require_admin)` (also expects `Session`) are declared on the same endpoint. The solution is to call `require_admin(db, token)` manually after getting the token via `oauth2_scheme` and the session via `Depends(get_db)`.

**Key wiring decisions:**

- **Admin-only** — only users with the `admin` role can list all users
- **Inactive users included** — admins can see all users, even deactivated ones
- **Password hash excluded** — `ProfileResponse` never includes `password_hash`
- **422→400 handler affects all endpoints** — any validation error (bad request body, missing required field) now returns a clean 400 instead of FastAPI's default 422

**Error handler details (422 → 400):**

| Before (default FastAPI) | After (our handler) |
|---|---|
| 422 Unprocessable Entity | 400 Bad Request |
| `{detail: [...]}` | `{detail: "...", message: "Validation error: ..."}` |
| Confusing for non-FastAPI clients | Standard HTTP semantics |

---

## Final Infrastructure — Complete System at End of Phase 4

All five subtasks combined, the complete infrastructure looks like this:

```mermaid
graph TB
    subgraph Client["HTTP Client (Browser / Postman / Streamlit UI)"]
        User["Authenticated User"]
        Admin["Admin User"]
    end

    subgraph API["FastAPI Backend (Container: api, Port: 8000)"]
        Health["GET /health"]
        Root["GET /"]

        subgraph AuthRouter["auth_router (/auth)"]
            Register["POST /auth/register"]
            Login["POST /auth/login"]
        end

        subgraph UsersRouter["users_router (/users)"]
            GetMe["GET /users/me"]
            PutMe["PUT /users/me"]
            ListUsers["GET /api/users/\n(admin only)"]
        end

        subgraph AgentsRouter["agents_router (/api/agents)"]
            Create["POST /api/agents/"]
            ListAll["GET /api/agents/"]
            GetById["GET /api/agents/{id}/"]
            Update["PUT /api/agents/{id}/"]
            Delete["DELETE /api/agents/{id}/"]
            Deploy["POST /api/agents/{id}/deploy"]
            Run["POST /api/agents/{id}/run"]
            GetRun["GET /api/agents/{id}/runs/{run_id}"]
            ListRuns["GET /api/agents/{id}/runs/"]
        end

        subgraph AuthManager["AuthManager"]
            Hash["bcrypt"]
            JWT["JWT tokens"]
            RBAC["require_role / require_admin"]
        end

        subgraph Middleware["Global Middleware"]
            CORS["CORS (allow: localhost:8501)"]
            ValHandler["422 → 400 handler"]
            JsonLog["JSON structured logging → stdout"]
        end
    end

    subgraph ExecutorService["AgentExecutor Service (in-process)"]
        Base["BaseAgentExecutor (abstract)"]
        Real["AgentExecutor (CrewAI)"]
        Fake["FakeAgentExecutor"]
        Mock["MockAgentExecutor"]
    end

    subgraph Tools["LangChain Tools (in-process)"]
        BaseTool["AgentForgeBaseTool"]
        Registry["ToolRegistry"]
    end

    subgraph OpenAIClient["OpenAI Client (in-process)"]
        ClientCls["OpenAIClient\n(rate limit + circuit breaker)"]
    end

    subgraph Schemas["Pydantic Schemas"]
        AuthSchemas["Register / Login / Profile"]
        AgentSchemas["AgentCreate / AgentUpdate / AgentResponse"]
        RunSchemas["AgentRunRequest / AgentRunResponse / AgentRunStatus"]
        ConfigSchema["AgentConfigSchema"]
        UserListResp["UserListResponse"]
    end

    subgraph Models["SQLAlchemy Models"]
        UserM["User"]
        AgentM["Agent"]
        AgentConfigM["AgentConfig"]
        AgentLogM["AgentLog"]
        AgentTemplateM["AgentTemplate"]
        AuditLogM["AuditLog"]
    end

    subgraph DB["PostgreSQL (Container: agentforge-db, Port: 5432)"]
        AllTables["All Tables"]
    end

    subgraph Streamlit["Streamlit UI (Container: ui, Port: 8501)"]
        UIApp["ui/app.py"]
    end

    User --> AuthRouter
    User --> UsersRouter
    User --> AgentsRouter
    Admin --> ListUsers

    AuthRouter --> AuthManager
    UsersRouter --> RBAC
    AgentsRouter --> RBAC
    AgentsRouter --> ExecutorService

    ExecutorService --> OpenAIClient
    ExecutorService --> Tools
    ExecutorService --> Models

    Models --> AllTables
    AllTables -.->|"docker-compose network: agentforge-network"| API

    UIApp -->|"REST only (no DB/CrewAI access)"| API

    style AgentsRouter fill:#d4edda
    style ExecutorService fill:#cce5ff
    style AuthManager fill:#fff3cd
    style Middleware fill:#f8d7da
    style DB fill:#d1ecf1
```

**Docker networking at end of Phase 4:**

```
docker-compose.yml defines 3 containers on one network:

┌─────────────────────────────────────────────────────────┐
│  Network: agentforge-network (bridge)                   │
│                                                          │
│  ┌──────────────┐    ┌──────────────┐    ┌────────────┐ │
│  │ api:8000     │    │ agentforge-db│    │ ui:8501    │ │
│  │ (FastAPI)    │◄──►│ :5432        │    │ (Streamlit)│ │
│  │              │    │ (PostgreSQL) │    │            │ │
│  │ ──────────── │    │              │    │ ────────── │ │
│  │ AuthManager  │    │ Agent table  │    │ REST only  │ │
│  │ AuthRouter   │    │ User table   │    │ to api:8000│ │
│  │ UsersRouter  │    │ Config table │    │            │ │
│  │ AgentsRouter │    │ Log table    │    │            │ │
│  │ Executor     │    │ Template tbl │    │            │ │
│  │ Middleware   │    │ Audit table  │    │            │ │
│  └──────┬───────┘    └──────────────┘    └────────────┘ │
│         │                                                │
│         │ (HTTPS, port 443 — leaves Docker network)     │
│         ▼                                                │
│  ┌────────────────────────────────────────────────────┐  │
│  │  OpenAI API (external, not in Docker network)      │  │
│  └────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────┘
```

**Key wiring facts:**

- **Single Docker network** — `agentforge-network` connects all three containers
- **API ↔ DB** — `DATABASE_URL=postgresql://agentforge:agentforge@agentforge-db:5432/agentforge` (host `agentforge-db` is Docker DNS, resolves to the DB container)
- **UI ↔ API** — `API_URL=http://api:8000` — Streamlit calls the API container by Docker DNS name
- **API → OpenAI** — leaves the Docker network; goes through the host's internet connection on port 443
- **Logs** — all containers write JSON to stdout; Docker's `json-file` log driver collects them
- **No service mesh** — no Nginx, no reverse proxy; containers communicate directly on the Docker network

**Endpoint summary at end of Phase 4:**

| Method | Path | Auth | Role | Description |
|---|---|---|---|---|
| GET | `/health` | None | Any | Health check |
| GET | `/` | None | Any | Root info |
| POST | `/auth/register` | None | Any | Create account |
| POST | `/auth/login` | None | Any | Get tokens |
| GET | `/users/me` | Required | user | Own profile |
| PUT | `/users/me` | Required | user | Update profile |
| GET | `/api/users/` | Required | admin | List all users |
| POST | `/api/agents/` | Required | user | Create agent |
| GET | `/api/agents/` | Required | user | List own agents |
| GET | `/api/agents/{id}/` | Required | user | Agent details |
| PUT | `/api/agents/{id}/` | Required | user | Update agent |
| DELETE | `/api/agents/{id}/` | Required | user | Delete agent |
| POST | `/api/agents/{id}/deploy` | Required | user | Deploy agent |
| POST | `/api/agents/{id}/run` | Required | user | Run agent (async) |
| GET | `/api/agents/{id}/runs/{run_id}` | Required | user | Single run status |
| GET | `/api/agents/{id}/runs/` | Required | user | Run history |

---

## What Phase 4 Enables

Before Phase 4, you could **log in** (Phase 2) and the engine existed (Phase 3), but there was no way to actually use the system. Phase 4 closes the loop:

```
Register → Login → Create Agent → Deploy → Run → Check Result → Review History → Admin User List
   P2      P2        P4-1          P4-2     P4-3      P4-4          P4-4               P4-5
```

This is the complete user journey. Every step is covered by an API endpoint built in Phase 4.
