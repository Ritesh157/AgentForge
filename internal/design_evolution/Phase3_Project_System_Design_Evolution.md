# Phase 3 — Agent Orchestration Layer: System Design Evolution

## Context

At the end of Phase 2, the system has a complete auth layer: registration, login, JWT tokens, RBAC, and profile management. Phase 3 builds the **engine room** — the components that actually execute AI agents.

**What Phase 3 adds:**

| Sub-task | Component | Responsibility |
|---|---|---|
| P3-1 | AgentExecutor | Abstract interface + CrewAI integration |
| P3-2 | Agent Config Schemas | Pydantic models for run requests, responses, status, config |
| P3-3 | LangChain Tool Scaffolding | Base tool class + registry for domain-specific skills |
| P3-4 | OpenAI API Client | Single global key from secrets, never per-agent |

---

## Starting Point — Design at End of Phase 2

Before Phase 3, the system has only auth and profile:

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

    subgraph Models ["SQLAlchemy Models"]
        User["User (id, username, email,\npassword_hash, roles, is_active)"]
    end

    subgraph DB [PostgreSQL]
        DB_User["User table"]
    end

    Client --> Health
    Client --> Root
    Client --> AuthRouter
    Client --> UsersRouter
    AuthRouter --> AuthLayer
    UsersRouter --> RBAC
    AuthLayer --> Models
    Models --> DB
```

**What's missing:** No agent execution, no LLM integration, no tools, no way to actually *run* anything. Phase 3 fills that gap.

---

### 3.1 — Initial Design (Before P3-1)

At the very start of Phase 3, we have no orchestration layer at all. The idea is simple: we need something that takes input, talks to an AI, and returns output.

```mermaid
graph LR
    Input["Input text"] --> Executor["?"]
    Executor --> LLM["OpenAI LLM"]
    LLM --> Output["Output text"]
```

The "engine room" is empty. Phase 3 builds it subtask by subtask.

---

### 3.2 — After P3-1 · AgentExecutor (Base class & CrewAI integration)

**What was built:**

The `AgentExecutor` service wraps CrewAI behind an abstract interface so the framework can be swapped later.

**What changed**
- **`app/services/agent_executor.py`** — **created** with four classes:
  - `BaseAgentExecutor` — abstract base class with `run(input_text, config)` contract and `load_config()` helper
  - `AgentExecutor` — production implementation that assembles CrewAI crews
  - `FakeAgentExecutor` — uses real CrewAI but patches the LLM to return canned responses (for integration-style tests without API calls)
  - `MockAgentExecutor` — returns canned output with zero framework overhead (for unit tests)
- **`app/services/__init__.py`** — updated to export `BaseAgentExecutor`, `AgentExecutor`, `FakeAgentExecutor`, `MockAgentExecutor`
- **`tests/test_agent_executor.py`** — **created** with 24 tests covering success, failure, missing config, edge cases, and config loading

**Mermaid — After P3-1**

```mermaid
graph TB
    subgraph ExecutorService ["AgentExecutor Service"]
        Base["BaseAgentExecutor (abstract)"]
        Real["AgentExecutor (CrewAI)"]
        Fake["FakeAgentExecutor (CrewAI + fake LLM)"]
        Mock["MockAgentExecutor (canned output)"]

        Base -.->|extends| Real
        Base -.->|extends| Fake
        Base -.->|extends| Mock
    end

    subgraph CrewAI ["CrewAI Framework"]
        CrewCls["Crew class"]
        AgentCls["Agent class"]
        TaskCls["Task class"]
    end

    Real -->|"lazy import\nvia _import_crewai_components()"| CrewCls
    Real -->|"build agents from roles"| AgentCls
    Real -->|"build tasks from config"| TaskCls

    Fake -->|"patch litellm.completion"| CrewCls
    Fake -->|"_build_fake_llm() (ChatOpenAI w/ fake key)"| AgentCls

    subgraph ConfigFlow ["Config loading"]
        LLMParams["llm_params (temperature, model, max_tokens)"]
        Tools["tools (list of tool names)"]
        CrewAIConfig["crewai_config (roles, tasks, process)"]
    end

    Real -->|"load_config() merges\nuser params with defaults"| LLMParams
    Real -->|"resolve tool names"| Tools
    Real -->|"assemble crew from"| CrewAIConfig
```

**Key design decisions:**

| Decision | Rationale |
|---|---|
| `BaseAgentExecutor` is abstract | Enforces a contract: any executor must implement `run()`. Makes the framework swappable. |
| `_import_crewai_components()` returns a 3-tuple | Lazy import that is patchable in tests. Returns `(Crew, Agent, Task)`. |
| `FakeAgentExecutor` patches `litellm.completion` | Tests real CrewAI wiring without paying for OpenAI calls. |
| `MockAgentExecutor` has zero dependencies | Fastest possible test double — no CrewAI import at all. |
| `load_config()` merges defaults | Provides sensible defaults (gpt-4o, temp 0.7, 2048 max tokens) that user params override. |

**Test file:** `tests/test_agent_executor.py` — 24 tests

---

### 3.3 — After P3-2 · Agent Config Schemas

**What was built:**

Pydantic schemas that define the shape of every request, response, and config that flows through the executor.

**What changed**
- **`app/schemas/agent_executor.py`** — **created** with four Pydantic models:
  - `AgentRunRequest` — request body for `POST /agents/{id}/run` (single `input` field, min_length=1)
  - `AgentRunResponse` — response after a synchronous run (output, status "completed"/"failed", optional error)
  - `AgentRunStatus` — status of an async run (id, agent_id, status, input, output, error, created_at)
  - `AgentConfigSchema` — agent config as consumed by executor (llm_params dict, tools list, crewai_config dict)
- **`app/schemas/__init__.py`** — updated to export `AgentRunRequest`, `AgentRunResponse`, `AgentRunStatus`, `AgentConfigSchema`

**Mermaid — After P3-2 (Schema flow)**

```mermaid
graph TB
    Client["Client\n(Browser / Postman)"]

    subgraph API ["FastAPI"]
        subgraph Schemas ["Pydantic Schemas"]
            RunReq["AgentRunRequest\n{input: str}"]
            RunResp["AgentRunResponse\n{output, status, error?}"]
            RunStatus["AgentRunStatus\n{id, agent_id, status,\ninput, output, error, created_at}"]
            ConfigSchema["AgentConfigSchema\n{llm_params: dict,\ntools: list[Tool],\ncrewai_config: dict}"]
        end
    end

    Client -->|"POST /agents/{id}/run\n{input: '...'"}| RunReq
    RunReq -->|"validated input"| RunResp
    RunResp -->|"returns output"| Client

    Client -->|"GET /agents/{id}/runs/{run_id}"| RunStatus
    RunStatus -->|"returns run state"| Client

    ConfigSchema -.->|"used by"| AgentExec["AgentExecutor.run()"]

    style RunReq fill:#d4edda
    style RunResp fill:#d4edda
    style RunStatus fill:#d4edda
    style ConfigSchema fill:#d4edda
```

**Schema details:**

| Schema | Key fields | Validation |
|---|---|---|
| `AgentRunRequest` | `input` (str, min_length=1) | Rejects empty input |
| `AgentRunResponse` | `output`, `status` (completed/failed), `error?` | Status restricted to two values via regex pattern |
| `AgentRunStatus` | `id`, `agent_id`, `status` (running/completed/failed), `input?`, `output?`, `error?`, `created_at` | Status restricted to three values via regex pattern |
| `AgentConfigSchema` | `llm_params` (dict), `tools` (list[str]), `crewai_config` (dict) | All default to empty dicts/lists via `default_factory` |

**Test coverage:** Schemas are tested implicitly through `AgentExecutor` tests that validate request/response shapes.

---

### 3.4 — After P3-3 · LangChain Tool Scaffolding (Base class & Registry)

**What was built:**

A modular tool system so agents can use domain-specific skills (finance, healthcare, general). Tools are registered in a global phonebook and resolved by name.

**What changed**
- **`app/tools/__init__.py`** — **created** as the package entry (imports and re-exports `AgentForgeBaseTool`, `ToolRegistry`, `tool_registry`)
- **`app/tools/base_tool.py`** — **created** with `AgentForgeBaseTool`:
  - Inherits `langchain.tools.BaseTool`
  - Adds `domain` (str, e.g. "finance", "healthcare") and `tags` (list[str]) metadata
  - Logs every tool call (name, truncated input ≤200 chars)
  - Default `verbose=True` for visibility
- **`app/tools/registry.py`** — **created** with `ToolRegistry` and global `tool_registry` singleton:
  - `register(tool_cls)` — idempotent registration by tool name
  - `get(name, raise_missing=True)` — look up and instantiate
  - `resolve_tool_names(names)` — resolve a list of names, skip unknowns with a warning
  - `list_tools()` — all registered names
  - `filter_by_domain(domain)` / `filter_by_tags(tags)` — discovery helpers
- **`tests/test_tools.py`** — **created** with 17+ tests covering registration, lookup, conflicts, filtering, and the global singleton

**Mermaid — After P3-3**

```mermaid
graph TB
    subgraph ToolSystem ["Tool System"]
        subgraph BaseClass ["AgentForgeBaseTool"]
            Inherits["extends langchain.tools.BaseTool"]
            Domain["domain: str\n(finance, healthcare, general)"]
            Tags["tags: list[str]"]
            Run["_run(query, **kwargs) -> str"]
            Log["_log_tool_call()"]
        end

        subgraph Registry ["ToolRegistry (singleton: tool_registry)"]
            _store["_store: dict[name -> class]"]
            Register["register(cls)"]
            Get["get(name) -> instance"]
            Resolve["resolve_tool_names(names) -> list[instance]"]
            ListTools["list_tools() -> list[str]"]
            FilterDomain["filter_by_domain(d)"]
            FilterTags["filter_by_tags(t)"]
        end

        Register -->|"store[name] = cls"| _store
        Get -->|"cls() from"| _store
        Resolve -->|"get() per name"| _store
    end

    subgraph AgentExec ["AgentExecutor.run()"]
        UseTools["uses tool_registry.resolve_tool_names()"]
    end

    AgentConfig["AgentConfig.tools\n(list of tool names)"] -->|"passed to"| UseTools
    UseTools --> Resolve
    UseTools -->|"assigns tools to"| CrewAgent["CrewAI Agent instances"]

    style BaseClass fill:#cce5ff
    style Registry fill:#cce5ff
    style AgentExec fill:#d4edda
```

**Key design decisions:**

| Decision | Rationale |
|---|---|
| `AgentForgeBaseTool` extends LangChain's `BaseTool` | Reuses LangChain's proven tool interface; no need to reinvent run/async_run. |
| `domain` and `tags` on every tool | Enables filtering by domain (finance vs. healthcare) for future domain-specialisation. |
| Global `tool_registry` singleton | One central directory. `AgentExecutor` doesn't need to know where tools live. |
| `resolve_tool_names()` skips unknowns gracefully | If an agent config references a tool that doesn't exist, it warns rather than crashing. |
| Tool calls are logged | Every call records `name` and `input` (truncated to 200 chars) for audit trails. |

**Test file:** `tests/test_tools.py` — 17+ tests

---

### 3.5 — After P3-4 · OpenAI API Client (Single global key, never per-agent)

**What was built:**

`OpenAIClient` is the security gatekeeper for all OpenAI communication. It reads the key from the single environment variable `OPENAI_API_KEY` and blocks any attempt to pass a per-agent key.

**What changed**
- **`app/services/openai_client.py`** — **created** with `OpenAIClient` singleton:
  - `_resolve_key()` — reads and caches `OPENAI_API_KEY` from settings
  - `get_llm(model, temperature, max_tokens)` — creates a ChatOpenAI instance with the global key
  - `is_configured()` — health check: is the key set?
  - `sanitize_llm_params(params)` — strips `api_key`, `openai_api_key`, `openai_api_base` from any params dict; returns a new (immutable) dict
- **`app/services/__init__.py`** — added `OpenAIClient` to exports and `__all__`
- **`app/services/agent_executor.py`** — `AgentExecutor.run()` now calls `OpenAIClient().get_llm()` instead of creating `ChatOpenAI` directly; `sanitize_llm_params()` is called before building the LLM
- **`tests/test_openai_client.py`** — **created** with 14 tests covering key resolution, missing key, sanitization, per-agent key blocking, defaults, and caching
- **`tests/test_agent_executor.py`** — updated all patches from 4-tuple to 3-tuple (ChatOpenAI removed from `_import_crewai_components`)

**Mermaid — After P3-4**

```mermaid
graph TB
    subgraph OpenAIClientModule ["OpenAIClient (singleton)"]
        _resolve_key["_resolve_key()\nfrom settings.OPENAI_API_KEY"]
        Cache["key cache (first call)"]
        GetLLM["get_llm(model, temperature, max_tokens)\n-> ChatOpenAI instance"]
        IsConfigured["is_configured()\n-> bool"]
        Sanitize["sanitize_llm_params(params)\n-> stripped dict"]
    end

    _resolve_key -->|"read & strip"| Cache
    GetLLM -->|"use cached key"| Cache
    GetLLM -->|"add model, temp, max_tokens"| LLM["ChatOpenAI instance"]

    subgraph AgentExec ["AgentExecutor.run()"]
        SanitizeCall["sanitize_llm_params(config['llm_params'])"]
        GetLLMCall["OpenAIClient().get_llm()"]
        BuildCrew["build CrewAI crew"]
    end

    AgentConfig["Agent config\n{llm_params: {api_key?,\ntemperature?, model?,\nmax_tokens?}}"] --> SanitizeCall
    SanitizeCall -->|"stripped params"| GetLLMCall
    GetLLMCall -->|"uses global key only"| OpenAIClientModule
    GetLLMCall -->|"receives"| LLM
    LLM -->|"assigned to"| BuildCrew

    Env["Environment:\nOPENAI_API_KEY=sk-..."] -->|"env var"| _resolve_key

    style OpenAIClientModule fill:#f8d7da
    style AgentExec fill:#d4edda
    style Env fill:#fff3cd
```

**Security rules enforced:**

| Rule | How |
|---|---|
| Single global key | Read from `OPENAI_API_KEY` env var via `app/config.py` settings |
| No per-agent key | `sanitize_llm_params()` strips `api_key`, `openai_api_key`, `openai_api_base` from any config |
| No per-agent endpoint | `openai_api_base` is also stripped — prevents routing to custom endpoints |
| Key caching | First call to `_resolve_key()` caches the value; subsequent calls reuse it |
| Health check | `is_configured()` lets the system report "OpenAI not configured" gracefully |
| Immutable sanitization | `sanitize_llm_params()` returns a **new** dict; the original is not mutated |

**Test file:** `tests/test_openai_client.py` — 14 tests

---

### 3.6 — Final Design (End of Phase 3)

All four subtasks merged. The system now has a complete agent orchestration layer: an abstract executor backed by CrewAI, a modular tool system, Pydantic schemas for every data contract, and a security-hardened OpenAI client.

**Mermaid — Final Phase 3 Architecture**

```mermaid
graph TB
    Client["Client\n(Browser / Postman)"]

    subgraph API [FastAPI Backend]
        Health["GET /health\n(public)"]
        Root["GET /\n(public)"]
        AuthRouter["auth_router (/auth)"]
        UsersRouter["users_router (/users)"]
    end

    subgraph AuthLayer ["AuthManager"]
        Hash["bcrypt"]
        JWT["JWT tokens"]
        RBAC["require_role / require_admin"]
    end

    subgraph ExecutorLayer ["AgentExecutor Service"]
        BaseExec["BaseAgentExecutor (abstract)"]
        RealExec["AgentExecutor (CrewAI)"]
        FakeExec["FakeAgentExecutor (fake LLM)"]
        MockExec["MockAgentExecutor (canned)"]

        BaseExec -.->|extends| RealExec
        BaseExec -.->|extends| FakeExec
        BaseExec -.->|extends| MockExec
    end

    subgraph OpenAILayer ["OpenAIClient (singleton)"]
        GetLLM["get_llm()"]
        Sanitize["sanitize_llm_params()"]
        IsConfigured["is_configured()"]
    end

    subgraph ToolLayer ["Tool System"]
        BaseTool["AgentForgeBaseTool"]
        ToolReg["ToolRegistry (singleton)"]
    end

    subgraph SchemaLayer ["Agent Schemas"]
        RunReq["AgentRunRequest"]
        RunResp["AgentRunResponse"]
        RunStatus["AgentRunStatus"]
        ConfigSch["AgentConfigSchema"]
    end

    subgraph CrewAIFramework ["CrewAI Framework"]
        CrewCls["Crew"]
        CrewAgent["Agent"]
        CrewTask["Task"]
    end

    subgraph Models ["SQLAlchemy Models"]
        User["User"]
    end

    subgraph DB [PostgreSQL]
        DB_User["User table"]
    end

    Client --> Health
    Client --> Root
    Client --> AuthRouter
    Client --> UsersRouter

    AuthRouter --> AuthLayer
    UsersRouter --> RBAC
    AuthLayer --> Models
    Models --> DB

    RealExec -->|"lazy import"| CrewAIFramework
    RealExec -->|"sanitize params"| Sanitize
    RealExec -->|"get LLM"| GetLLM
    RealExec -->|"resolve tools"| ToolReg
    FakeExec -->|"patch litellm"| CrewAIFramework

    ToolReg -->|"register"| BaseTool
    GetLLM -->|"ChatOpenAI with\nglobal key"| OpenAI["OpenAI API"]

    SchemaLayer -.->|"type contracts"| API

    style ExecutorLayer fill:#d4edda
    style OpenAILayer fill:#f8d7da
    style ToolLayer fill:#cce5ff
    style SchemaLayer fill:#fff3cd
    style CrewAIFramework fill:#e2e3f1
```

**Component summary**

| Component | File | Responsibility |
|---|---|---|
| BaseAgentExecutor | `app/services/agent_executor.py` | Abstract contract: any executor must have `run()` |
| AgentExecutor | `app/services/agent_executor.py` | Production: assembles CrewAI crews from config |
| FakeAgentExecutor | `app/services/agent_executor.py` | Test: real CrewAI + fake LLM via litellm patch |
| MockAgentExecutor | `app/services/agent_executor.py` | Test: canned output, zero dependencies |
| OpenAIClient | `app/services/openai_client.py` | Single global key, sanitize per-agent key attempts |
| AgentForgeBaseTool | `app/tools/base_tool.py` | Base class with domain, tags, logging |
| ToolRegistry | `app/tools/registry.py` | Global phonebook: register, get, resolve, filter |
| AgentRunRequest | `app/schemas/agent_executor.py` | Request schema (input validation) |
| AgentRunResponse | `app/schemas/agent_executor.py` | Response schema (status, output, error) |
| AgentRunStatus | `app/schemas/agent_executor.py` | Async run status schema |
| AgentConfigSchema | `app/schemas/agent_executor.py` | Config schema (llm_params, tools, crewai_config) |

---

### 3.7 — End-to-End Flow Diagram

How a typical agent run flows through the completed Phase 3 system:

```mermaid
sequenceDiagram
    participant C as Client
    participant API as FastAPI
    participant Auth as AuthManager
    participant Exec as AgentExecutor
    participant OAI as OpenAIClient
    participant Tools as ToolRegistry
    participant Crew as CrewAI
    participant LLM as OpenAI API

    C->>API: POST /agents/{id}/run {input: "..."}
    API->>Auth: decode JWT token
    Auth-->>API: user identity
    API->>Exec: run(input, config)

    Exec->>OAI: sanitize_llm_params(config)
    OAI-->>Exec: stripped params (no api_key)

    Exec->>OAI: get_llm(model, temperature, max_tokens)
    OAI->>OAI: _resolve_key() -> global key
    OAI-->>Exec: ChatOpenAI instance

    Exec->>Tools: resolve_tool_names(config.tools)
    Tools-->>Exec: list of tool instances

    Exec->>Crew: build Crew(agents, tasks, process)
    Crew->>Crew: create Agent instances (with LLM + tools)
    Crew->>Crew: create Task instances
    Crew->>Crew: kickoff()

    Crew->>LLM: chat completion (with global key)
    LLM-->>Crew: completion response

    Crew-->>Exec: final output
    Exec->>API: AgentRunResponse(output, status)
    API-->>C: {output: "...", status: "completed"}

    note over C,LLM: If OpenAI_API_KEY is not set,\nOpenAIClient raises RuntimeError

    note over Exec: In tests: MockAgentExecutor or\nFakeAgentExecutor bypass the LLM entirely
```

---

### 3.8 — Test Coverage

| Module | Test file | Tests | Coverage focus |
|---|---|---|---|
| AgentExecutor | `tests/test_agent_executor.py` | 24 | Success, failure, missing config, edge cases, config loading, abstract interface |
| OpenAIClient | `tests/test_openai_client.py` | 14 | Key resolution, missing key, sanitization, per-agent key blocking, defaults, caching |
| AgentForgeBaseTool | `tests/test_tools.py` | 8 | Inheritance, metadata, run, domain/tags, logging |
| ToolRegistry | `tests/test_tools.py` | 10+ | Registration, lookup, conflicts, filtering, resolve, global singleton |

**Total: 136 tests passing** (includes Phase 2 tests). No network calls — everything mocked.

---

## How Phase 3 Connects to Future Phases

| Phase | What it builds | Depends on Phase 3 |
|---|---|---|
| **Phase 4** | REST API endpoints (CRUD, run, deploy) | Uses `AgentExecutor.run()` in the run endpoint; `AgentRunRequest`/`AgentRunResponse` as Pydantic models |
| **Phase 5** | Agent library & templates | Templates specify `llm_params` and `tools` that `AgentConfigSchema` validates |
| **Phase 6** | Domain skills & PHI masking | New tools extend `AgentForgeBaseTool` with domain="finance" or "healthcare" |
| **Phase 7** | Streamlit UI | UI calls Phase 4 API, which calls Phase 3 executor |
| **Phase 8** | Audit & observability | Tool logging (`_log_tool_call()`) feeds the audit trail |
| **Phase 9** | Integration tests | Tests the full chain: UI → API → Executor → CrewAI → OpenAI |
| **Phase 10** | Deployment | Docker packaging of the full stack |

---

## Key Design Decisions

| Decision | Rationale |
|---|---|
| Abstract `BaseAgentExecutor` | Framework is swappable — we could replace CrewAI without rewriting the API or UI |
| Single OpenAI key | Security: no per-agent key injection. Cost: one bill, one spending limit. Compliance: one audit point. |
| `sanitize_llm_params()` before LLM creation | Defense-in-depth: even if a bad config slips through validation, the key is stripped before reaching OpenAI |
| Three executor variants (real, fake, mock) | Full test coverage at every level: integration (fake), unit (mock), and production (real) |
| Lazy CrewAI import via `_import_crewai_components()` | Tests can patch the import and never touch the real framework |
| Global `tool_registry` singleton | One place to register and discover tools; `AgentExecutor` doesn't need to know where tools live |
| Tool `domain` and `tags` fields | Built for future domain specialisation (Phase 6: finance, healthcare) |
| `AgentRunStatus` schema | Ready for async execution (Phase 4) — the run status endpoint returns this shape |
