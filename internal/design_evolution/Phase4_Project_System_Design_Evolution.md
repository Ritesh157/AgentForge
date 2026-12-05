# AgentForge — Phase 4 System Design Evolution

> **Phase 4 — Agent Lifecycle APIs (CRUD, Deploy, Run, Logs, Admin)**
>
> Documents how the system design evolved **through each sub-task** of Phase 4.
> Start from the Phase 3 engine room (executor, schemas, tools, OpenAI client)
> and add the complete user-facing API layer one capability at a time, reaching
> the final production-ready design at the end of Phase 4.

---

## Phase 4 — Agent Lifecycle APIs

| Sub-task | Component | Responsibility |
|---|---|---|
| P4-1 | Agent CRUD Router | Create, list, view, update, delete agents |
| P4-2 | Deploy Agent | Mark agents as deployed and ready for production |
| P4-3 | Run Agent (Async) | Execute agents in the background with logging |
| P4-4 | Run Status & Logs | Check execution status, retrieve history |
| P4-5 | Admin User List + 422→400 | Admin-only user enumeration; standardised error codes |

---

## Starting Point — Design at End of Phase 3

Before Phase 4, the system has a working engine but no user-facing agent APIs:

```mermaid
graph TB
    Client["Client\n(Browser / Postman)"]

    subgraph API [FastAPI Backend]
        Health["GET /health"]
        Root["GET /"]
        AuthRouter["auth_router (/auth)"]
        UsersRouter["users_router (/users)"]
    end

    subgraph AuthLayer["AuthManager"]
        Hash["bcrypt"]
        JWT["JWT tokens"]
        RBAC["require_role / require_admin"]
    end

    subgraph ExecutorService ["AgentExecutor Service"]
        Base["BaseAgentExecutor (abstract)"]
        Real["AgentExecutor (CrewAI)"]
        Fake["FakeAgentExecutor"]
        Mock["MockAgentExecutor"]
    end

    subgraph Tools ["LangChain Tools"]
        BaseTool["AgentForgeBaseTool (abstract)"]
        Registry["ToolRegistry"]
    end

    subgraph OpenAIClient ["OpenAI Client"]
        ClientCls["OpenAIClient"]
        RateLimit["Rate limiter + circuit breaker"]
    end

    subgraph Schemas ["Pydantic Schemas"]
        RunReq["AgentRunRequest"]
        RunResp["AgentRunResponse"]
        RunStatus["AgentRunStatus"]
        ConfigSchema["AgentConfigSchema"]
        AuthSchemas["Register / Login / Profile"]
    end

    subgraph Models ["SQLAlchemy Models"]
        User["User"]
        Agent["Agent"]
        AgentConfig["AgentConfig"]
        AgentLog["AgentLog"]
        AgentTemplate["AgentTemplate"]
        AuditLog["AuditLog"]
    end

    subgraph DB [PostgreSQL]
        DB_Tables["All tables"]
    end

    Client --> Health
    Client --> AuthRouter
    Client --> UsersRouter
    AuthRouter --> AuthLayer
    UsersRouter --> RBAC
    RBAC --> Models
    Models --> DB

    ExecutorService --> OpenAIClient
    ExecutorService --> Tools
    ExecutorService --> Schemas
    ExecutorService --> Models
```

**What's missing:** Users have accounts and the engine exists, but there is **no way for a user to create, manage, or run an agent** through the API. Phase 4 builds that bridge.

---

### 4.1 — Initial Design (Before P4-1)

At the very start of Phase 4, the agent model and config exist in the database, but nothing can create or manipulate them through HTTP. The gap is clear:

```mermaid
graph LR
    User["Authenticated User"]
    Gap["? — No API to create agents"]
    DB_Agent["Agent table (empty / templates only)"]

    User -->|"How do I create an agent?"| Gap
    Gap --> DB_Agent
```

Phase 1-3 built the planks (models, auth, executor). Phase 4 builds the bridge between the user and the engine.

---

### 4.2 — After P4-1 · Agent CRUD (Create, Read, Update, Delete)

**What was built:**

A complete set of REST endpoints for agent lifecycle management. Users can create agents (from config or from templates), list their own, view details, update settings, and delete.

**What changed**

- **`app/routers/agents.py`** — **created** (agents_router with 5 endpoints)
- **`app/schemas/agent.py`** — **created** (AgentCreate, AgentUpdate, AgentResponse schemas)
- **`app/routers/__init__.py`** — updated to export `agents_router`
- **`app/main.py`** — registers `agents_router` at `/api/agents`
- **`tests/test_agents_crud.py`** — **created** with 14+ CRUD tests

**Mermaid — Design After P4-1**

```mermaid
graph TB
    Client["Client (Authenticated User)"]

    subgraph API [FastAPI Backend]
        AuthRouter["auth_router (/auth)"]
        UsersRouter["users_router (/users)"]
        AgentsRouter["agents_router (/api/agents)"]

        subgraph AgentsCRUD ["Agent CRUD Endpoints"]
            Create["POST /api/agents/\n{agent_create}"]
            ListAll["GET /api/agents/\n→ AgentResponse[]"]
            GetById["GET /api/agents/{id}/\n→ AgentResponse"]
            Update["PUT /api/agents/{id}/\n{agent_update}"]
            Delete["DELETE /api/agents/{id}/\n→ 204 No Content"]
        end

        subgraph Schemas ["Agent Schemas"]
            AgentCreate["AgentCreate\nname, description, domain,\nconfig (AgentConfigSchema),\ntemplate_id?"]
            AgentUpdate["AgentUpdate\nname?, description?,\ndomain?, config?"]
            AgentResp["AgentResponse\nid, name, description,\ndomain, status, owner_id,\nconfig, created_at, updated_at"]
        end

        subgraph AuthManager["AuthManager"]
            RequireUser["require_role('user', token)"]
        end
    end

    subgraph Models ["SQLAlchemy Models"]
        AgentModel["Agent (id, name, owner_id,\ndescription, domain, status)"]
        AgentConfigModel["AgentConfig (agent_id,\nllm_params, tools, crewai_config)"]
        AgentTemplateModel["AgentTemplate (name, description,\nconfig, domain)"]
    end

    subgraph DB [PostgreSQL]
        AgentTable["Agent table"]
        ConfigTable["AgentConfig table"]
        TemplateTable["AgentTemplate table"]
    end

    Client -->|"Bearer token"| RequireUser
    RequireUser -->|"✅ logged in"| Create
    RequireUser -->|"✅ logged in"| ListAll
    RequireUser -->|"✅ logged in"| GetById
    RequireUser -->|"✅ logged in"| Update
    RequireUser -->|"✅ logged in"| Delete

    Create -->|"validate"| AgentCreate
    Create -->|"INSERT"| AgentModel
    Create -->|"INSERT"| AgentConfigModel
    Create -->|"clone template?"| AgentTemplateModel

    ListAll -->|"SELECT WHERE owner_id"| AgentModel
    ListAll -->|"JOIN config"| AgentConfigModel

    GetById -->|"SELECT BY id + owner"| AgentModel
    GetById -->|"JOIN config"| AgentConfigModel

    Update -->|"validate"| AgentUpdate
    Update -->|"UPDATE"| AgentModel
    Update -->|"UPSERT config"| AgentConfigModel

    Delete -->|"DELETE"| AgentModel
    Delete -->|"CASCADE DELETE"| AgentConfigModel

    AgentModel --> AgentTable
    AgentConfigModel --> ConfigTable
    AgentTemplateModel --> TemplateTable

    AgentsRouter --> Create
    AgentsRouter --> ListAll
    AgentsRouter --> GetById
    AgentsRouter --> Update
    AgentsRouter --> Delete
```

**Key design decisions:**

| Decision | Rationale |
|---|---|
| Ownership enforced on every write | Users can only modify/delete their own agents. `_check_ownership()` raises 403 if not owner. |
| Agents start as `draft` | An agent is not runnable until explicitly deployed (P4-2). |
| `template_id` is optional | Agents can be created from scratch or cloned from a template. Config is merged via `AgentExecutor.load_config()`. |
| AgentConfig created in same transaction | `session.flush()` ensures the agent and its config are atomic — you never get an agent without a config. |
| List returns only your agents | `filter_by(owner_id=current_user.id)` — users never see each other's agents. |
| Config is a nested object in the response | `AgentResponse.config` contains the full `AgentConfigSchema` — callers get everything in one call. |

**Schema details:**

| Schema | Purpose | Key Fields |
|---|---|---|
| `AgentCreate` | POST body for creating | `name` (2-100 chars), `description`, `config`, optional `domain` and `template_id` |
| `AgentUpdate` | PUT body for updating | All fields optional — partial updates supported |
| `AgentResponse` | GET/POST response | Full agent with nested config |

**Error responses (P4-1):**

| Scenario | HTTP Status |
|---|---|
| Not logged in | 401 Unauthorized |
| Agent not found | 404 Not Found |
| Not the owner (update/delete) | 403 Forbidden |
| Invalid input (bad name, bad config) | 400 Bad Request (remapped from 422) |
| Database error | 500 Internal Server Error |

**Test file:** `tests/test_agents_crud.py` — 14+ tests covering create, list, get, update, delete, ownership checks, and edge cases.

---

### 4.3 — After P4-2 · Deploy Agent

**What was built:**

A single endpoint that transitions an agent from `draft` to `deployed` status. This is the "go-live" button — after deployment, the agent is ready to accept real work through the run API.

**What changed**

- **`app/routers/agents.py`** — added `deploy_agent()` endpoint
- **`app/schemas/agent_executor.py`** — `AgentResponse` already contains `status` field (reused)
- **`tests/test_agents_deploy.py`** — **created** with 10 deployment tests

**Mermaid — Design After P4-2 (Deploy Flow)**

```mermaid
graph TB
    Client["Client (Agent Owner)"]

    subgraph API [FastAPI]
        DeployEndpoint["POST /api/agents/{id}/deploy"]

        subgraph DeployLogic ["Deploy Logic"]
            CheckOwner["_check_ownership()"]
            CheckStatus["status == 'draft'?"]
            MarkDeployed["agent.status = 'deployed'"]
            Commit["db.commit()"]
        end

        subgraph AuthManager["AuthManager"]
            RequireUser["require_role('user', token)"]
        end
    end

    subgraph DB [PostgreSQL]
        AgentTable["Agent table"]
    end

    subgraph States ["Agent Status States"]
        Draft["draft\n(not runnable)"]
        Deployed["deployed\n(ready to run)"]
    end

    Client -->|"POST /api/agents/{id}/deploy\nBearer token"| RequireUser
    RequireUser -->|"✅ logged in"| DeployEndpoint
    DeployEndpoint --> CheckOwner
    CheckOwner -->|"✅ owner"| CheckStatus
    CheckOwner -->|"❌ not owner"| Err403["403 Forbidden"]

    CheckStatus -->|"✅ is draft"| MarkDeployed
    CheckStatus -->|"❌ already deployed"| Err400["400 Already Deployed"]

    MarkDeployed --> Commit
    Commit -->|"status → deployed"| Draft
    Draft --> Commit
    Commit --> Deployed

    DeployEndpoint -->|"GET /api/agents/{id}/\n→ status: deployed"| Client

    style Draft fill:#fff3cd
    style Deployed fill:#d4edda
    style Err403 fill:#f8d7da
    style Err400 fill:#f8d7da
```

**Key design decisions:**

| Decision | Rationale |
|---|---|
| Only `draft → deployed` | Prevents accidental re-deployment. If you need to change a deployed agent, update it while it's deployed — no second deploy needed. |
| Ownership check | Only the owner (or admin) can deploy. |
| Idempotent-like error | Calling deploy on an already-deployed agent returns 400 with a clear message — not a crash. |
| No config changes after deploy | The config is locked at deploy time (in future: add a version number for immutable deployments). |

**Test file:** `tests/test_agents_deploy.py` — 10 tests (success, not-owner, not-found, already-deployed, draft-check, various config shapes).

---

### 4.4 — After P4-3 · Run Agent (Async Background Execution)

**What was built:**

The core execution pipeline. A user sends input to a deployed agent, the system logs the request, starts the executor in the background, and returns a run ID immediately. The agent runs asynchronously — the user doesn't wait.

**What changed**

- **`app/routers/agents.py`** — added `run_agent()` and `_run_agent_sync()` functions
- **`app/routers/__init__.py`** — exports `run_agent` (already in agents_router)
- **`tests/test_agents_run.py`** — **created** with 10 run execution tests

**Mermaid — Design After P4-3 (Run Flow)**

```mermaid
sequenceDiagram
    participant C as Client
    participant API as FastAPI (run_agent)
    participant Auth as AuthManager
    participant DB as PostgreSQL
    participant Log as AgentLog Model
    participant BG as Background Task
    participant Exec as AgentExecutor
    participant OpenAI as OpenAI Client

    C->>API: POST /api/agents/{id}/run<br/>{input: "Analyze Q3"}
    API->>Auth: require_role('user', token)
    Auth-->>API: current_user (User)
    API->>DB: SELECT agent WHERE id + owner
    DB-->>API: Agent + AgentConfig
    API->>API: check status == 'deployed'
    API->>API: mask sensitive data in input
    API->>DB: INSERT AgentLog<br/>(status='running', input, agent_id)
    DB-->>API: AgentLog row (run_id)
    API-->>C: 202 Accepted<br/>{run_id, status:'running'}
    Note over API: Response returns immediately
    API->>BG: Background task starts
    BG->>Exec: executor.run(input, config)
    Exec->>OpenAI: chat completion call
    OpenAI-->>Exec: AI response
    Exec-->>BG: result dict
    alt Success
        BG->>DB: UPDATE AgentLog<br/>(status='completed', output)
    else Failure
        BG->>DB: UPDATE AgentLog<br/>(status='failed', error)
    end
```

**Key design decisions:**

| Decision | Rationale |
|---|---|
| **Log before execute** | `AgentLog` row is inserted with `status='running'` *before* the executor starts. If the executor crashes, we still have a record. |
| **Background task** | `BackgroundTasks` — the API responds in milliseconds. The actual AI work runs in the background. |
| **Async executor** | `await executor.run(...)` — the executor itself is async. OpenAI client uses async HTTP. |
| **Sensitive data masking** | `mask_sensitive_data(input)` replaces patient names, phone numbers, etc. with `[MASKED]` before the input is logged or sent to OpenAI. |
| **Deployed-only execution** | `agent.status == 'deployed'` check prevents running draft agents. |
| **Ownership check** | Only the owner (or admin) can run an agent. |

**Data flow for input masking:**

```
User Input → mask_sensitive_data() → Safe Input → AgentLog + OpenAI
                     ↓
         [MASKED] replaces: phone numbers, emails,
         SSN/patient IDs, addresses
```

**Test file:** `tests/test_agents_run.py` — 10 tests (success, draft rejection, ownership, invalid input, background task verification).

---

### 4.5 — After P4-4 · Run Status & Logs

**What was built:**

Two endpoints for monitoring and auditing agent runs. Users can check on a specific run's status and retrieve the full history of an agent's executions.

**What changed**

- **`app/routers/agents.py`** — added `get_run_status()` and `list_runs()` endpoints
- **`app/schemas/agent_executor.py`** — `AgentRunStatus` and `AgentRunListResponse` schemas used for responses
- **`tests/test_agents_logs.py`** — **created** with 10 log retrieval tests

**Mermaid — Design After P4-4 (Run Status & Logs)**

```mermaid
graph TB
    Client["Client (Agent Owner)"]

    subgraph API [FastAPI]
        RunStatus["GET /api/agents/{id}/runs/{run_id}"]
        ListRuns["GET /api/agents/{id}/runs/"]

        subgraph AuthManager["AuthManager"]
            RequireUser["require_role('user', token)"]
        end

        subgraph Schemas ["Run Schemas"]
            RunStatusSchema["AgentRunStatus\n{run_id, agent_id, status,\ninput?, output?, error?,\ncreated_at}"]
            RunListSchema["AgentRunListResponse\n{runs: AgentRunStatus[], total}"]
        end
    end

    subgraph DB [PostgreSQL]
        AgentLogTable["AgentLog table\n(id, agent_id, timestamp,\ninput, output, status)"]
    end

    subgraph Statuses ["Agent Run Statuses"]
        Running["running\n(in progress)"]
        Completed["completed\n(success)"]
        Failed["failed\n(error recorded)"]
    end

    Client -->|"GET /api/agents/{id}/runs/{run_id}"| RequireUser
    RequireUser -->|"✅ logged in"| RunStatus
    RunStatus -->|"SELECT BY run_id + agent_id"| AgentLogTable
    AgentLogTable -->|"ownership verified"| RunStatusSchema
    RunStatusSchema --> Client

    Client -->|"GET /api/agents/{id}/runs/"| RunStatus
    RunStatus -->|"SELECT WHERE agent_id + owner"| ListRuns
    ListRuns -->|"ownership verified"| RunListSchema
    RunListSchema --> Client

    AgentLogTable --> Running
    AgentLogTable --> Completed
    AgentLogTable --> Failed

    style Running fill:#fff3cd
    style Completed fill:#d4edda
    style Failed fill:#f8d7da
```

**Key design decisions:**

| Decision | Rationale |
|---|---|
| Ownership on both endpoints | You can only see runs of agents you own. Admins can see everything. |
| `list_runs` returns all statuses | Running, completed, and failed runs are all included — the admin or user gets the full picture. |
| `total` count in list response | Enables pagination in the UI without counting in JavaScript. |
| `AgentRunStatus` is a single schema for both endpoints | The list uses it as a list item; the single-run endpoint returns it directly. |

**Error responses (P4-4):**

| Scenario | HTTP Status |
|---|---|
| Not logged in | 401 Unauthorized |
| Not the owner | 403 Forbidden |
| Run not found | 404 Not Found |
| Agent not found | 404 Not Found |

**Test file:** `tests/test_agents_logs.py` — 10 tests (single run retrieval, list, ownership, not-found, all status types).

---

### 4.6 — After P4-5 · Admin User List + Custom 422→400 Handler

**What was built:**

Two capabilities: (a) an admin-only endpoint to list all users, and (b) a global middleware handler that remaps FastAPI's default 422 validation errors to the industry-standard 400 Bad Request.

**What changed**

- **`app/routers/users.py`** — added `list_users()` endpoint
- **`app/schemas/auth.py`** — added `UserListResponse` schema (`users: list[ProfileResponse]`, `total: int`)
- **`app/middleware.py`** — added `ValidationException` handler (422 → 400 remap)
- **`app/main.py`** — registers the 422 handler via `add_exception_handler`
- **`tests/test_admin_users.py`** — **created** with 11 admin user list tests

**Mermaid — Design After P4-5 (Admin List + Error Handling)**

```mermaid
graph TB
    subgraph AdminClient["Admin Client"]
        AdminReq["GET /api/users/"]
    end

    subgraph RegularClient["Regular User Client"]
        UserReq["GET /api/users/"]
    end

    subgraph API [FastAPI Backend]
        subgraph UsersRouter["users_router (/users)"]
            ListUsers["GET /api/users/"]
        end

        subgraph AuthManager["AuthManager"]
            RequireAdmin["require_admin(token)"]
        end

        subgraph Middleware["Global Middleware"]
            ValidationErr["422 ValidationException handler"]
            Remap400["→ returns 400 Bad Request"]
        end
    end

    subgraph DB [PostgreSQL]
        UserTable["User table\n(id, username, email, roles, is_active)"]
    end

    subgraph ResponseSchemas["Response Schemas"]
        UserListResp["UserListResponse\n{users: ProfileResponse[],\ntotal: int}"]
        ProfileResp["ProfileResponse\n{id, username, email,\nroles, is_active, created_at}"]
        Err400["400 Bad Request\n{detail, message}"]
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

**Admin list endpoint details:**

| Property | Value |
|---|---|
| Endpoint | `GET /api/users/` |
| Auth required | `require_admin` — only users with `admin` role |
| Response | `UserListResponse` with `users` list and `total` count |
| User data returned | `id`, `username`, `email`, `roles`, `is_active`, `created_at` (no `password_hash`) |
| Inactive users included | Yes — admins can see all users, even deactivated ones |

**Error handler details (422 → 400):**

| Before (default FastAPI) | After (our handler) |
|---|---|
| 422 Unprocessable Entity | 400 Bad Request |
| `{detail: [...]}` | `{detail: "...", message: "Validation error: ..."}` |
| Confusing for non-FastAPI clients | Standard HTTP semantics |

This handler was already present from Phase 1 and is **confirmed working** as part of P4-5. It affects *all* endpoints — any validation error (bad request body, missing required field) now returns a clean 400.

**Test file:** `tests/test_admin_users.py` — 11 tests (admin list, non-admin 403, auth failures, response shape, empty list).

---

## Final Design — Complete System at End of Phase 4

All five pieces combined, the full system looks like this:

```mermaid
graph TB
    Client["Client\n(Browser / Postman / Streamlit UI)"]

    subgraph API [FastAPI Backend]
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
            ValHandler["422 → 400 handler"]
        end
    end

    subgraph ExecutorService ["AgentExecutor Service"]
        Base["BaseAgentExecutor (abstract)"]
        Real["AgentExecutor (CrewAI)"]
        Fake["FakeAgentExecutor"]
        Mock["MockAgentExecutor"]
    end

    subgraph Tools ["LangChain Tools"]
        BaseTool["AgentForgeBaseTool"]
        Registry["ToolRegistry"]
    end

    subgraph OpenAIClient ["OpenAI Client"]
        ClientCls["OpenAIClient\n(rate limit + circuit breaker)"]
    end

    subgraph Schemas ["Pydantic Schemas"]
        AuthSchemas["Register / Login / Profile"]
        AgentSchemas["AgentCreate / AgentUpdate / AgentResponse"]
        RunSchemas["AgentRunRequest / AgentRunResponse / AgentRunStatus"]
        ConfigSchema["AgentConfigSchema"]
        UserListResp["UserListResponse"]
    end

    subgraph Models ["SQLAlchemy Models"]
        User["User"]
        Agent["Agent (id, name, owner_id,\ndescription, domain, status)"]
        AgentConfig["AgentConfig"]
        AgentLog["AgentLog (run history)"]
        AgentTemplate["AgentTemplate"]
        AuditLog["AuditLog"]
    end

    subgraph DB [PostgreSQL]
        AllTables["All Tables"]
    end

    Client --> Health
    Client --> AuthRouter
    Client --> UsersRouter
    Client --> AgentsRouter

    AuthRouter --> AuthManager
    UsersRouter --> RBAC
    AgentsRouter --> RBAC
    UsersRouter --> ValHandler

    RBAC --> Models

    Create --> AgentSchemas
    Run --> RunSchemas
    Run --> ExecutorService
    ExecutorService --> OpenAIClient
    ExecutorService --> Tools
    ExecutorService --> Models

    Models --> AllTables

    style AgentsRouter fill:#d4edda
    style ExecutorService fill:#cce5ff
    style AuthManager fill:#fff3cd
```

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
| GET | `/api/agents/{id}/` | Required | user | Agent details (own only) |
| PUT | `/api/agents/{id}/` | Required | user | Update agent (own only) |
| DELETE | `/api/agents/{id}/` | Required | user | Delete agent (own only) |
| POST | `/api/agents/{id}/deploy` | Required | user | Deploy agent (own only) |
| POST | `/api/agents/{id}/run` | Required | user | Run agent (own only, async) |
| GET | `/api/agents/{id}/runs/{run_id}` | Required | user | Single run status (own only) |
| GET | `/api/agents/{id}/runs/` | Required | user | Run history (own only) |

---

## Key Architectural Principles (Phase 4)

1. **Strict Ownership** — Every agent endpoint checks that the current user owns the agent. No cross-user access.
2. **Layered Security** — Token validation → Role check → Ownership check → Business logic. Each layer is a separate filter.
3. **Async Execution** — Agent runs don't block the API. Background tasks handle long-running AI work.
4. **Log-First Pattern** — Every run is logged before execution begins. Failed runs are never invisible.
5. **Data Privacy by Default** — Sensitive data is masked before it leaves our system, and password hashes never leave the database.
6. **Error Standardisation** — The 422→400 handler makes our API behave like every other REST API — no FastAPI-specific quirks for the client.

---

## What Phase 4 Enables

Before Phase 4, you could **log in** (Phase 2) and the engine existed (Phase 3), but there was no way to actually use the system. Phase 4 closes the loop:

```
Register → Login → Create Agent → Deploy → Run → Check Result → Review History
   P2      P2        P4-1          P4-2     P4-3      P4-4          P4-4
```

This is the complete user journey. Every step is covered by an API endpoint built in Phase 4.
