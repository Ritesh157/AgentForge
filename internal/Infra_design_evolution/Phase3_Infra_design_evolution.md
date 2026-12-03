# Phase 3 — Infra Design Evolution: Agent Orchestration Layer

## Context

At the end of Phase 2, AgentForge has a working FastAPI + PostgreSQL stack with
authentication, RBAC, and profile management. The `docker-compose.yml` runs three
services: `api`, `db`, and `ui` — connected via the `agentforge-net` bridge network.

Phase 3 adds the **execution engine** inside the `api` container. No new Docker
services are introduced yet — the new components (`AgentExecutor`, `OpenAIClient`,
`ToolRegistry`) run as Python code inside the existing API process. The infra
change is **internal wiring** (process-level routing) and a new **outbound**
network path to OpenAI's API.

This document traces how the internal component wiring, request routing, and
external network dependencies evolve across the four Phase 3 subtasks.

---

## Starting Point — Design at End of Phase 2

The docker-compose stack has three services on one bridge network:

```mermaid
graph TB
    subgraph Host ["Host Machine"]
        Client["Browser / Postman"]
    end

    subgraph Docker["Docker Compose\nNetwork: agentforge-net"]
        subgraph API["api\n(uvicorn:8000)"]
            Main["main.py (lifespan)"]
            AuthRouter["auth_router (/auth)"]
            UsersRouter["users_router (/users)"]
            AuthMgr["AuthManager"]
        end

        subgraph DB["db\n(PostgreSQL:5432)"]
            PG["PostgreSQL 16"]
        end

        subgraph UI["ui\n(streamlit:8501)"]
            Streamlit["app.py"]
        end
    end

    Client -->|"http://localhost:8000"| API
    Client -->|"http://localhost:8501"| UI
    UI -->|"http://api:8000"| API
    API -->|"postgresql://db:5432"| PG

    style API fill:#d4edda
    style DB fill:#cce5ff
    style UI fill:#fff3cd
```

**What's missing for Phase 3:**
- No service layer to execute agents
- No connection to any LLM provider
- No tool system
- `docker-compose.yml` has no agent-related services

---

### 3.1 — After P3-1: AgentExecutor Service Layer

**What changed internally**

The `api` container now contains a service layer. The new `AgentExecutor`
components sit between the (future) API routes and the CrewAI framework.
No new Docker services — everything runs in-process.

**Internal component wiring (inside `api` container)**

```mermaid
graph TB
    subgraph API["api container\n(uvicorn:8000)"]
        subgraph Routers["Routers (existing)"]
            AuthRouter["auth_router"]
            UsersRouter["users_router"]
        end

        subgraph Services["Services (new in P3-1)"]
            subgraph Executor["agent_executor.py"]
                BaseExec["BaseAgentExecutor\n(abstract interface)"]
                RealExec["AgentExecutor\n(CrewAI wrapper)"]
                FakeExec["FakeAgentExecutor\n(patched litellm)"]
                MockExec["MockAgentExecutor\n(canned output)"]
            end
        end

        subgraph Schemas["Schema layer"]
            BaseExec -.->|implements| RespSchema["AgentRunResponse\n(output, status, error)"]
        end

        subgraph ExternalLib["External dependency\n(imported at runtime)"]
            CrewAI["CrewAI\n(Crew, Agent, Task)"]
        end

        RealExec -->|lazy import| CrewAI
        FakeExec -->|patch litellm.completion| CrewAI
        BaseExec -.-> RealExec
        BaseExec -.-> FakeExec
        BaseExec -.-> MockExec
    end

    style Executor fill:#d4edda
    style ExternalLib fill:#e2e3f1
```

**Key wiring detail — lazy CrewAI import**

The `_import_crewai_components()` function defers the CrewAI import until
`AgentExecutor.run()` is first called. This gives two benefits:

1. **Fast startup** — uvicorn starts without loading the full CrewAI dependency graph
2. **Test isolation** — tests patch this single function to avoid importing CrewAI at all

```python
def _import_crewai_components():
    from crewai import Crew, Agent as CrewAgent, Task as CrewTask
    return Crew, CrewAgent, CrewTask
```

**Data flow inside `AgentExecutor.run()`**

```mermaid
flowchart TD
    Input["input_text: str\nconfig: dict"] --> Validate["Validate:\n- input not empty\n- crewai_config present\n- roles & tasks present"]
    Validate --> LoadConfig["load_config() merges\nllm_params, tools, crewai_config\nwith defaults"]
    LoadConfig --> ImportCrew["_import_crewai_components()\n→ Crew, Agent, Task"]
    ImportCrew --> BuildLLM["Build ChatOpenAI\nfrom llm_params"]
    ImportCrew --> BuildTools["Resolve tools\nfrom config['tools']"]
    BuildLLM --> BuildAgents["Build CrewAI Agent\nper role definition"]
    BuildTools --> BuildAgents
    BuildAgents --> BuildTasks["Build CrewAI Task\nper task definition"]
    BuildTasks --> BuildCrew["Build Crew\n(process: sequential)"]
    BuildCrew --> Kickoff["crew.kickoff(inputs={input})"]
    Kickoff --> Result{"Result?"}
    Result -->|OK| Success["AgentRunResponse\nstatus='completed'"]
    Result -->|Exception| Fail["AgentRunResponse\nstatus='failed', error=..."]

    style Validate fill:#fff3cd
    style Success fill:#d4edda
    style Fail fill:#f8d7da
```

**Docker impact:** None. All components run inside the existing `api` container.

---

### 3.2 — After P3-2: Agent Config Schemas

**What changed internally**

Pydantic schema classes are added as the **contract layer** between the API
routers (Phase 4) and the executor. They define what data shapes are allowed
to flow through the system.

**Schema wiring in the request/response chain**

```mermaid
graph LR
    subgraph Inbound["Inbound (request)"]
        ClientReq["HTTP POST body\n{input: '...'}"] --> RunReq["AgentRunRequest\nPydantic validation"]
    end

    subgraph Executor["Executor"]
        RunReq -->|"validated input"| RunMethod["AgentExecutor.run()"]
    end

    subgraph Outbound["Outbound (response)"]
        RunMethod -->|"raw result"| RunResp["AgentRunResponse\n{output, status, error}"]
        RunResp --> HTTPResp["HTTP 200 JSON response"]
    end

    subgraph Status["Async status check"]
        RunStatus["AgentRunStatus\n{id, agent_id, status,\ninput, output, error,\ncreated_at}"] --> HTTPStatus["HTTP 200 JSON response"]
    end

    subgraph Config["Configuration"]
        ConfigSchema["AgentConfigSchema\n{llm_params, tools,\ncrewai_config}"]
    end

    ConfigSchema -.->|"used by"| RunMethod

    style RunReq fill:#d4edda
    style RunResp fill:#d4edda
    style RunStatus fill:#d4edda
    style ConfigSchema fill:#fff3cd
```

**How schemas enforce the contract**

| Schema | Validation rule | Fails with |
|---|---|---|
| `AgentRunRequest` | `input` must be non-empty (min_length=1) | 422→400 Bad Request |
| `AgentRunResponse` | `status` must match `completed` or `failed` | Internal assertion error |
| `AgentRunStatus` | `status` must match `running`, `completed`, or `failed` | Internal assertion error |
| `AgentConfigSchema` | All fields have `default_factory` — no required fields | Never fails (graceful defaults) |

Note: FastAPI remaps Pydantic's default 422 to 400 (see `app/middleware.py`
`http_exception_handler`), so validation errors return `400 Bad Request`.

**Docker impact:** None. Schemas are in-memory Python classes.

---

### 3.3 — After P3-3: LangChain Tool Scaffolding

**What changed internally**

Two new modules form a **tool system** inside the `api` container. The
`ToolRegistry` acts as a singleton service that the `AgentExecutor` queries
at runtime.

**Internal component wiring**

```mermaid
graph TB
    subgraph API["api container"]
        subgraph Tools["Tool System (app/tools/)"]
            subgraph BaseTool["base_tool.py"]
                AgentForgeBaseTool["AgentForgeBaseTool\nextends langchain.tools.BaseTool\n+ domain, tags, logging"]
            end

            subgraph Registry["registry.py"]
                ToolRegClass["ToolRegistry class"]
                GlobalReg["tool_registry\n(global singleton)"]
                ToolRegClass -->|"instantiated"| GlobalReg
            end

            subgraph UserTools["User-defined tools\n(future: app/tools/finance/, healthcare/)"]
                FutureTool1["CustomTool1\ndomain='finance'"]
                FutureTool2["CustomTool2\ndomain='healthcare'"]
            end
        end

        subgraph Executor["agent_executor.py"]
            AgentExec["AgentExecutor.run()"]
        end

        GlobalReg -->|"register(FutureTool1)"| FutureTool1
        GlobalReg -->|"register(FutureTool2)"| FutureTool2

        AgentExec -->|"tool_registry.resolve_tool_names(names)"| GlobalReg
        GlobalReg -->|"returns list[AgentForgeBaseTool]"| AgentExec
    end

    style Tools fill:#cce5ff
    style Executor fill:#d4edda
```

**Tool lifecycle in the process**

```mermaid
flowchart TD
    Define["Define tool class\nextending AgentForgeBaseTool"] --> Register["tool_registry.register(MyTool)"]
    Register -->|"stored in _store dict"| Store["_store = {'my_tool': MyTool}"]

    AgentRun["AgentExecutor.run(config)"] -->|"config['tools'] = ['my_tool', 'other']"| Resolve["tool_registry.resolve_tool_names(names)"]
    Resolve -->|"iterate names"| Lookup["For each name:\n  - if in _store: cls()\n  - if not: warn + skip"]
    Lookup -->|"returns [MyTool(), ...]"| Assign["Assign tools to\nCrewAI Agent instances"]

    style Define fill:#e2e3f1
    style Register fill:#d4edda
    style Resolve fill:#fff3cd
    style Assign fill:#d4edda
```

**Important wiring detail — graceful degradation**

If an agent config references a tool name that doesn't exist in the registry,
`resolve_tool_names()` logs a warning and **skips** it rather than raising.
This means a misconfigured agent still runs — just without that tool.

```python
def resolve_tool_names(self, names):
    resolved = []
    for name in names:
        tool = self.get(name, raise_missing=False)  # returns None if missing
        if tool is not None:
            resolved.append(tool)
    return resolved
```

**Docker impact:** None. Tools are in-memory Python classes.

---

### 3.4 — After P3-4: OpenAI API Client (Single Global Key)

**What changed internally AND externally**

This is the **first subtask in Phase 3 that introduces an external network
dependency**. The `OpenAIClient` creates an outbound HTTPS connection from
the `api` container to `api.openai.com`.

**Updated docker-compose network topology**

```mermaid
graph TB
    subgraph Host["Host Machine"]
        Client["Browser / Postman"]
    end

    subgraph Docker["Docker Compose\nNetwork: agentforge-net"]
        subgraph API["api\n(uvicorn:8000)"]
            Main["main.py"]
            AuthRouter["auth_router"]
            UsersRouter["users_router"]

            subgraph NewServices["New in Phase 3"]
                OpenAIClient["OpenAIClient\n(singleton)"]
                AgentExec["AgentExecutor"]
                ToolReg["ToolRegistry"]
            end
        end

        subgraph DB["db\n(PostgreSQL:5432)"]
            PG["PostgreSQL 16"]
        end

        subgraph UI["ui\n(streamlit:8501)"]
            Streamlit["app.py"]
        end
    end

    subgraph External["External Services"]
        OpenAI["api.openai.com:443\n(HTTPS, outbound only)"]
    end

    Client -->|"http://localhost:8000"| API
    Client -->|"http://localhost:8501"| UI
    UI -->|"http://api:8000"| API
    API -->|"postgresql://db:5432"| PG

    OpenAIClient -->|"HTTPS POST\napi.openai.com/v1/chat/completions"| OpenAI

    style NewServices fill:#d4edda
    style OpenAI fill:#f8d7da
```

**Key security point — the only outbound path to OpenAI**

```
api container → OpenAIClient() → ChatOpenAI → api.openai.com:443
```

No other code in the project can reach OpenAI. The `AgentExecutor` gets its
LLM through `OpenAIClient.get_llm()`. The `FakeAgentExecutor` patches
`litellm.completion` and never connects.

**OpenAIClient internal wiring**

```mermaid
graph TB
    subgraph OpenAIClient["OpenAIClient (singleton pattern)"]
        Init["__init__()\napi_key = None\n_key_checked = False"]

        Resolve["_resolve_key()"]
        KeySource1["settings.OPENAI_API_KEY\n(from .env / env var)"]
        KeySource2["os.environ['OPENAI_API_KEY']\n(fallback)"]
        Cache["_api_key (cached after first resolve)"]

        GetLLM["get_llm(model, temperature, max_tokens)"]
        Sanitize["sanitize_llm_params(llm_params)"]
        IsConfigured["is_configured()"]

        Init -->|"first call"| Resolve
        Resolve -->|"try 1"| KeySource1
        Resolve -->|"try 2 (fallback)"| KeySource2
        Resolve -->|"strip & cache"| Cache

        GetLLM -->|"calls _resolve_key()"| Cache
        GetLLM -->|"strips api_key from kwargs"| GetLLM
        GetLLM -->|"creates"| ChatOpenAI["ChatOpenAI\nwith global key"]

        Sanitize -->|"copies dict\nremoves api_key,\nopenai_api_key,\nopenai_api_base"| Sanitized["new dict\n(no key fields)"]

        IsConfigured -->|"try _resolve_key()"| Resolve
        IsConfigured -->|"catch ValueError → False"| Result["returns bool"]
    end

    subgraph Caller["AgentExecutor.run()"]
        Step1["1. OpenAIClient().sanitize_llm_params(llm_params)"]
        Step2["2. OpenAIClient().get_llm(model, temp, max_tokens)"]
    end

    Step1 -->|"pass sanitized params"| Step2
    Step2 --> GetLLM

    style OpenAIClient fill:#f8d7da
    style Caller fill:#d4edda
```

**Key resolution order**

```mermaid
flowchart TD
    Start["_resolve_key() called"] --> Cached{"_key_checked\nalready True?"}
    Cached -->|Yes| Return["return cached _api_key"]
    Cached -->|No| TrySettings["settings.OPENAI_API_KEY"]
    TrySettings --> HasKey{"Key non-empty?"}
    HasKey -->|Yes| Strip["strip whitespace\nset _api_key, _key_checked"]
    HasKey -->|No| TryEnv["os.environ.get('OPENAI_API_KEY', '')"]
    TryEnv --> HasEnv{"Key non-empty?"}
    HasEnv -->|Yes| Strip
    HasEnv -->|No| Fail["log error\nraise ValueError"]
    Strip --> Return2["return _api_key"]

    style Cached fill:#fff3cd
    style Return fill:#d4edda
    style Fail fill:#f8d7da
```

**Per-agent key sanitization (defense-in-depth)**

Two layers of protection prevent a per-agent key from reaching OpenAI:

```mermaid
flowchart LR
    Config["Agent config\n{llm_params: {api_key: 'sk-hacked',\ntemperature: 0.5}}"]

    subgraph Layer1["Layer 1: sanitize_llm_params()\n(beforе get_llm)"]
        Sanitize["Remove api_key, openai_api_key,\nopenai_api_base from dict"]
    end

    subgraph Layer2["Layer 2: get_llm() extra_kwargs check"]
        GetLLM["Pop 'api_key' from extra_kwargs\nif somehow still present"]
    end

    Config -->|"passed to"| Layer1
    Layer1 -->|"sanitized dict"| Layer2
    Layer2 -->|"clean params"| Safe["ChatOpenAI created\nwith global key only"]

    style Layer1 fill:#f8d7da
    style Layer2 fill:#f8d7da
    style Safe fill:#d4edda
```

**New environment variable required**

| Variable | Where used | Required |
|---|---|---|
| `OPENAI_API_KEY` | `OpenAIClient._resolve_key()` → `settings.OPENAI_API_KEY` | Yes (for production) |

The `.env.example` file already includes this variable. In the
`docker-compose.yml`, it is passed to the `api` service via the
`API_OPENAI_API_KEY` env mapping.

**Docker impact:** The `api` container now needs outbound HTTPS access to
`api.openai.com:443`. No port changes, no new containers.

---

### 3.5 — Final Design (End of Phase 3)

All four subtasks merged. The `api` container now has a complete internal
service layer with outbound OpenAI connectivity.

**Complete docker-compose topology**

```mermaid
graph TB
    subgraph Host["Host Machine"]
        Client["Browser / Postman"]
    end

    subgraph Docker["Docker Compose\nNetwork: agentforge-net (bridge)"]
        subgraph API["api\n(uvicorn:8000)\nPorts: 8000:8000"]
            Main["main.py (lifespan)"]

            subgraph Routers["Routers"]
                AuthRouter["auth_router (/auth)"]
                UsersRouter["users_router (/users)"]
            end

            subgraph AuthLayer["AuthManager"]
                JWT["JWT tokens"]
                RBAC["require_role / require_admin"]
            end

            subgraph Services["Services (Phase 3)"]
                OpenAIClient["OpenAIClient\n(global key, sanitization)"]
                AgentExec["AgentExecutor\n(CrewAI wrapper)"]
                FakeExec["FakeAgentExecutor\n(patched litellm)"]
                MockExec["MockAgentExecutor\n(canned output)"]
            end

            subgraph ToolSystem["Tool System"]
                BaseTool["AgentForgeBaseTool"]
                ToolReg["ToolRegistry\n(singleton)"]
            end

            subgraph SchemaLayer["Schemas"]
                RunReq["AgentRunRequest"]
                RunResp["AgentRunResponse"]
                RunStatus["AgentRunStatus"]
                ConfigSchema["AgentConfigSchema"]
            end
        end

        subgraph DB["db\n(PostgreSQL:5432)\nPorts: 5432:5432"]
            PG["PostgreSQL 16"]
        end

        subgraph UI["ui\n(streamlit:8501)\nPorts: 8501:8501"]
            Streamlit["app.py"]
        end
    end

    subgraph External["External Services"]
        OpenAI["api.openai.com:443\n(HTTPS, outbound only)"]
    end

    Client -->|"http://localhost:8000"| API
    Client -->|"http://localhost:8501"| UI
    UI -->|"http://api:8000 (internal)"| API
    API -->|"postgresql://db:5432 (internal)"| PG

    OpenAIClient -->|"HTTPS POST /v1/chat/completions"| OpenAI
    AgentExec -->|"get_llm()"| OpenAIClient
    AgentExec -->|"resolve_tool_names()"| ToolReg
    AgentExec -->|"uses schemas"| SchemaLayer

    style Services fill:#d4edda
    style ToolSystem fill:#cce5ff
    style SchemaLayer fill:#fff3cd
    style External fill:#f8d7da
```

**Internal request routing (inside `api` container)**

```mermaid
graph TB
    subgraph API["api container process"]
        UVICORN["Uvicorn ASGI Server"]

        subgraph Import["Startup (lifespan)"]
            LoadEnv["load .env → settings"]
            CreateEngine["create_engine(DATABASE_URL)"]
            AutoCreateTables["Base.metadata.create_all"]
            SetupMiddleware["setup_middleware"]
            SetupLogging["setup_logging"]
        end

        subgraph Runtime["Request handling"]
            AuthRouter["auth_router"]
            UsersRouter["users_router"]

            subgraph ExecutorPath["Executor path\n(wired in Phase 3, exposed in Phase 4)"]
                OpenAIClient["OpenAIClient (lazy init)"]
                AgentExec["AgentExecutor (lazy CrewAI import)"]
                ToolReg["ToolRegistry (eager singleton)"]
            end
        end

        UVICORN --> Import
        Import --> Runtime
        Runtime --> ExecutorPath
    end

    style Import fill:#fff3cd
    style ExecutorPath fill:#d4edda
```

**Network connections summary**

| Connection | Direction | Protocol | Purpose |
|---|---|---|---|
| Client → `api:8000` | Inbound | HTTP | REST API calls |
| Client → `ui:8501` | Inbound | HTTP | Streamlit UI |
| `ui` → `api:8000` | Internal | HTTP | UI calls API |
| `api` → `db:5432` | Internal | PostgreSQL protocol | Database queries |
| `api` → `api.openai.com:443` | Outbound | HTTPS (TLS 1.2+) | LLM completions |
| Test: `FakeAgentExecutor` → `litellm` | Patched (no network) | Mock | Tests bypass OpenAI |

**Process-to-external dependency matrix**

| Component | External network? | Dependency |
|---|---|---|
| `AuthManager` | No | bcrypt (in-process) |
| `AgentExecutor` (real) | Yes | CrewAI → OpenAI API |
| `AgentExecutor` (fake/mock) | No | Patched / canned |
| `OpenAIClient` | Yes | `api.openai.com:443` |
| `ToolRegistry` | No | In-process singleton |
| `AgentForgeBaseTool` | No | LangChain (in-process) |

---

### 3.6 — How Phase 3 Infra Connects to Future Phases

| Phase | Infra change | New connections |
|---|---|---|
| **Phase 4** | New API routes (`/agents/{id}/run`, `/agents/{id}/runs/{id}`) — wired to existing executor | None (uses existing internal wiring) |
| **Phase 5** | Agent templates added to DB — no infra change | None |
| **Phase 6** | Domain tools (finance, healthcare) registered with `ToolRegistry` | May add new external APIs (stock data, medical APIs) |
| **Phase 7** | Streamlit UI calls Phase 4 routes | `ui` → `api` HTTP (already exists) |
| **Phase 8** | Structured audit logs — may add file volume mount | `api` → host volume (write-only) |
| **Phase 9** | Integration tests run against docker-compose stack | Test runner → docker containers |
| **Phase 10** | Production deployment — possible new services (Redis, Celery worker) | `api` → `redis:6379`, `worker` → `redis:6379` |

**Phase 10 preview — what docker-compose might look like later**

```mermaid
graph TB
    subgraph Future["Future docker-compose (Phase 10)"]
        subgraph API2["api\n(uvicorn:8000)"]
        end
        subgraph Worker["worker\n(Celery worker)"]
        end
        subgraph Redis["redis\n(Redis:6379)"]
        end
        subgraph DB2["db\n(PostgreSQL:5432)"]
        end
        subgraph UI2["ui\n(streamlit:8501)"]
        end
    end

    API2 -->|"celery task"| Redis
    Worker -->|"consume task"| Redis
    Worker -->|"execute agent"| AgentExec2["AgentExecutor"]
    Worker -->|"write logs"| DB2
    API2 -->|"read status"| DB2

    style Future fill:#e2e3f1
    style Worker fill:#d4edda
    style Redis fill:#fff3cd
```

This is **not yet built** — shown here to trace how Phase 3's executor
design enables async execution later (the executor is already stateless
and can run in a Celery worker).

---

### 3.7 — Security Architecture

```mermaid
graph TB
    subgraph ThreatModel["Threat boundaries"]
        subgraph Untrusted["Untrusted zone"]
            Client["Client (browser, Postman, attacker)"]
        end

        subgraph Trusted["Trusted zone (api container)"]
            subgraph Gate1["Gate 1: Auth"]
                JWT["JWT token validation"]
                RBAC["Role-based access control"]
            end

            subgraph Gate2["Gate 2: Input validation"]
                Pydantic["Pydantic schema validation\n(AgentRunRequest, AgentConfigSchema)"]
            end

            subgraph Gate3["Gate 3: Key security"]
                Sanitize["sanitize_llm_params()\nremove per-agent keys"]
                GlobalKey["OpenAIClient\nsingle global key only"]
            end

            subgraph Execution["Execution"]
                AgentExec["AgentExecutor"]
                CrewAI["CrewAI"]
            end
        end

        subgraph External["External service"]
            OpenAI["api.openai.com"]
        end
    end

    Client -->|"HTTP request"| Gate1
    Gate1 -->|"authenticated"| Gate2
    Gate2 -->|"validated"| Gate3
    Gate3 -->|"sanitized"| Execution
    Execution -->|"with global key"| GlobalKey
    GlobalKey -->|"HTTPS"| OpenAI

    style Untrusted fill:#f8d7da
    style Trusted fill:#d4edda
    style Gate1 fill:#fff3cd
    style Gate2 fill:#fff3cd
    style Gate3 fill:#fff3cd
```

**Three security gates:**

| Gate | What it defends | How |
|---|---|---|
| **Gate 1: Auth** | Unauthenticated access | JWT validation, RBAC (from Phase 2) |
| **Gate 2: Validation** | Malformed/bad data | Pydantic schemas reject invalid shapes |
| **Gate 3: Key security** | API key injection | `sanitize_llm_params()` strips keys; `OpenAIClient` uses only global key |

**What Phase 3 ensures:**
- The OpenAI API key is never stored in the database
- The OpenAI API key is never exposed in API responses
- Per-agent key attempts are logged (warning) and silently dropped
- Test code never touches the real API (FakeAgentExecutor / MockAgentExecutor)
- The `.env` file (with real keys) is in `.gitignore`

---

### 3.8 — Test Infrastructure

The test suite runs entirely **outside** docker-compose. It uses an
in-memory SQLite database and mocks the OpenAI connection:

```mermaid
graph TB
    subgraph TestEnv["Test environment\n(python -m pytest)"]
        Pytest["pytest runner"]

        subgraph TestFixtures["conftest.py fixtures"]
            TestDB["test_db (SQLite :memory:)"]
            TestClient["TestClient (FastAPI test client)"]
            PatchCrewAI["patch(_import_crewai_components)"]
            PatchEnv["monkeypatch.setenv('OPENAI_API_KEY', 'sk-test-fake')"]
        end

        subgraph TestFiles["Test modules"]
            TestExec["test_agent_executor.py (24 tests)"]
            TestOAI["test_openai_client.py (14 tests)"]
            TestTools["test_tools.py (17+ tests)"]
            TestAuth["test_auth_endpoints.py"]
            TestRBAC["test_rbac.py"]
            TestProfile["test_profile.py"]
        end

        subgraph Code["Code under test"]
            AgentExec["AgentExecutor"]
            OpenAIClient["OpenAIClient"]
            ToolReg["ToolRegistry"]
            BaseTool["AgentForgeBaseTool"]
        end
    end

    Pytest --> TestFiles
    TestFiles -->|"uses fixtures"| TestFixtures
    TestFiles -->|"tests"| Code
    TestFixtures -->|"in-memory DB"| TestDB
    TestFixtures -->|"mock patches"| Code

    style TestEnv fill:#e2e3f1
    style TestFixtures fill:#fff3cd
    style Code fill:#d4edda
```

**Why tests don't need docker-compose:**
- Database: `sqlite:///:memory:` via `TEST_DATABASE_URL`
- OpenAI: patched with `sk-test-fake` key or `MockAgentExecutor`
- CrewAI: patched via `_import_crewai_components()` mock
- No network calls: everything is mocked or canned
