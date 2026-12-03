# Phase 3 — Interview Q&A

> All Phase 3 questions and answers. Covers the agent execution engine: AgentExecutor, OpenAIClient, LangChain tool scaffolding, and Pydantic schemas for agent execution.

---

## General & Architecture

**Q: What was built in Phase 3?**

A: Four subtasks that form the complete agent execution engine:
1. **P3-1** — `AgentExecutor` service layer wrapping CrewAI: abstract `BaseAgentExecutor`, production `AgentExecutor`, `FakeAgentExecutor` (test fallback via patched litellm), and `MockAgentExecutor` (canned output).
2. **P3-2** — Pydantic schemas: `AgentRunRequest`, `AgentRunResponse`, `AgentRunStatus`, and `AgentConfigSchema`. These define the data contract between API routes and the executor.
3. **P3-3** — Tool scaffolding: `AgentForgeBaseTool` (extends `langchain.tools.BaseTool` with domain/tags/logging) and `ToolRegistry` (singleton that registers, looks up, and resolves tools by name).
4. **P3-4** — `OpenAIClient` service: single global key from secrets, `get_llm()` to create `ChatOpenAI`, `is_configured()` for safe checks, and `sanitize_llm_params()` to block per-agent key injection.

**Q: Why four subtasks instead of one big "execution engine"?**

A: Each is independently testable:
- P3-1 defines the orchestration interface without needing LLM or tool code.
- P3-2 defines the data contract before any API routes exist (Phase 4).
- P3-3 creates a tool system testable without CrewAI.
- P3-4 introduces the only external network dependency last, so everything else works offline.

**Q: Does Phase 3 add any new Docker services?**

A: No. All components run inside the existing `api` container. The only new network path is outbound HTTPS from `api` to `api.openai.com:443`.

**Q: How do tests avoid hitting the real OpenAI API?**

A: Three layers:
1. `FakeAgentExecutor` patches `litellm.completion` to return canned results.
2. `MockAgentExecutor` uses pre-configured CrewAI mocks that never make network calls.
3. `OpenAIClient` tests use `sk-test-fake` as the key and mock `ChatOpenAI` at the import level.

No test ever reaches OpenAI's servers.

---

## P3-1 · AgentExecutor

**Q: What is the AgentExecutor and what problem does it solve?**

A: `AgentExecutor` wraps CrewAI behind our own interface. It solves three problems:
1. **Framework isolation** — if we swap CrewAI later, only the executor changes.
2. **Test isolation** — we can use `FakeAgentExecutor` or `MockAgentExecutor` without importing CrewAI.
3. **Consistent error handling** — all exceptions are caught and returned as `AgentRunResponse(status="failed", error="...")`.

**Q: Why can't you instantiate BaseAgentExecutor directly?**

A: It's an ABC with an abstract `run()` method. Python raises `TypeError` on direct instantiation. It defines the interface all executor implementations must follow.

**Q: What does `run()` take and return?**

A: It takes `input_text: str` and an optional `config: dict`. It returns `AgentRunResponse` with `output` (str or None), `status` ("completed" or "failed"), and `error` (str or None).

**Q: How does the lazy CrewAI import work?**

A: `_import_crewai_components()` is called at the start of `AgentExecutor.run()`, not at module import time. It does:
```python
from crewai import Crew, Agent as CrewAgent, Task as CrewTask
return Crew, CrewAgent, CrewTask
```
This means uvicorn starts without loading CrewAI's heavy dependency graph, and tests can patch this single function to skip the import entirely.

**Q: What happens if CrewAI is not installed?**

A: The import raises `ImportError`. `FakeAgentExecutor` catches `ImportError` and `ModuleNotFoundError` and falls back to patching `litellm.completion`, so tests work without the real framework.

**Q: Why is there a FakeAgentExecutor instead of just mocking in tests?**

A: `FakeAgentExecutor` is a production-quality fallback that simulates LLM calls by patching `litellm.completion`. It can be used in tests, demo/staging environments, or as a development fallback when the OpenAI API is down. It returns a fixed output string, making the system work end-to-end without any external dependency.

**Q: What is MockAgentExecutor and how does it differ from FakeAgentExecutor?**

A: `MockAgentExecutor` uses pre-configured CrewAI mocks for full control over what `kickoff()` returns — including injecting errors. `FakeAgentExecutor` is more "realistic" (patches litellm); `MockAgentExecutor` is more "controlled" (injects specific outputs).

**Q: How does `load_config()` work?**

A: It merges user-provided `llm_params`, `tools`, and `crewai_config` into sensible defaults:
- `llm_params`: `{"model": "gpt-4o", "temperature": 0.7, "max_tokens": 1024}`
- `tools`: `[]`
- `crewai_config`: `{"process": "sequential", "roles": [], "tasks": []}`

**Q: What validation happens before execution?**

A: `run()` checks four things and raises `ValueError` on failure:
1. `input_text` is not empty after stripping whitespace.
2. `config["crewai_config"]` is present.
3. `config["crewai_config"]["roles"]` is a non-empty list.
4. `config["crewai_config"]["tasks"]` is a non-empty list.

**Q: What is the execution flow inside `AgentExecutor.run()`?**

A: The executor:
1. Calls `OpenAIClient().get_llm()` to get a `ChatOpenAI` instance.
2. Resolves tools from `tool_registry.resolve_tool_names(config["tools"])`.
3. Loops over `crewai_config["roles"]` to create CrewAI `Agent` instances.
4. Loops over `crewai_config["tasks"]` to create CrewAI `Task` instances.
5. Creates a `Crew` with agents, tasks, and `process="sequential"`.
6. Calls `crew.kickoff(inputs={input_text})`.
7. Returns the result wrapped in `AgentRunResponse`.

Any exception is caught and returned as `AgentRunResponse(status="failed", error=str(e))`.

**Q: What does "process: sequential" mean in CrewAI?**

A: Agents execute their tasks one after another, passing context from one to the next. Simpler and more predictable than "hierarchical" mode (where a manager agent delegates).

**Q: Why catch exceptions in `run()` and return failed status instead of re-raising?**

A: This makes the executor safe to call from async background tasks (Phase 4). By wrapping errors in `AgentRunResponse(status="failed")`, the error is stored in the DB and visible to the user instead of being lost.

**Q: How does the executor handle a missing OpenAI API key?**

A: `AgentExecutor.__init__()` checks `OpenAIClient().is_configured()` and logs a warning if it returns `False`. At runtime, `get_llm()` raises `ValueError` if the key is missing — but `run()` catches this and returns `status="failed"`. The executor fails gracefully rather than crashing the server.

---

## P3-2 · Agent Execution Schemas

**Q: What are Pydantic schemas and why do we use them here?**

A: Pydantic schemas define data validation rules. We use them to enforce a strict contract for what data enters and leaves the agent execution system. They validate input, auto-generate OpenAPI/Swagger docs, and ensure type safety.

**Q: What does `AgentRunRequest` validate?**

A: One field: `input: str` with `min_length=1`. Any empty string fails validation and FastAPI returns 400 (remapped from 422).

**Q: What fields does `AgentRunResponse` contain?**

A: Three fields:
- `output` (str or None) — result text from the agent
- `status` (Literal["completed", "failed"]) — outcome
- `error` (str or None) — error message

**Q: What is `AgentRunStatus` and how does it differ from `AgentRunResponse`?**

A: `AgentRunStatus` is for **asynchronous** agent runs. It includes `id`, `agent_id`, `status` ("running", "completed", or "failed"), `input`, `output`, `error`, and `created_at`. The extra "running" status is needed to track long-running background tasks that the client polls.

**Q: What does `AgentConfigSchema` provide?**

A: The schema for agent configuration. All fields use `default_factory` so none are required:
- `llm_params` — defaults to `{"model": "gpt-4o", "temperature": 0.7, "max_tokens": 1024}`
- `tools` — defaults to `[]`
- `crewai_config` — defaults to `{"process": "sequential", "roles": [], "tasks": []}`

**Q: Why use `default_factory` instead of `default={}`?**

A: `default_factory` creates a new dict/list per instance. With `default={}`, all instances would share the same mutable dict, causing cross-agent config pollution.

**Q: How does FastAPI map 422 to 400?**

A: `http_exception_handler` in `app/middleware.py` catches `HTTPException(status_code=422)` and re-raises as `HTTPException(status_code=400)`. This matches the LLD requirement that validation errors return 400.

**Q: Why are schemas in `app/schemas/agent_executor.py` rather than one big schemas file?**

A: We group schemas by consumer. Auth schemas (P2) are in `auth.py`; executor schemas (P3) are in `agent_executor.py`. This makes it easy to find all schemas for a feature in one place.

---

## P3-3 · LangChain Tool Scaffolding

**Q: What is a tool in AgentForge?**

A: A tool is a callable piece of functionality an agent can use during execution — like looking up stock prices or querying medical databases. Tools extend `AgentForgeBaseTool`, which extends `langchain.tools.BaseTool`.

**Q: Why extend `BaseTool` instead of using plain Python functions?**

A: `BaseTool` provides a standard interface (`name`, `description`, `run()`, `_run()`) that LangChain and CrewAI expect. It also enables automatic JSON schema generation for the LLM and built-in logging hooks.

**Q: What does `AgentForgeBaseTool` add beyond `BaseTool`?**

A: Three additions:
- `domain: str` — which domain the tool belongs to ("finance", "healthcare", "general")
- `tags: list[str]` — keywords for categorisation and search
- `_log_tool_call()` — logs tool name, domain, tags, input, and result for audit

**Q: What is the difference between `run()` and `_run()` in a tool?**

A: `run()` is the public interface that handles logging, error handling, and result processing. `_run()` is the implementation that does the actual work. By overriding `_run()`, we keep logging and error handling in the base class.

**Q: What is `ToolRegistry` and how does it work?**

A: `ToolRegistry` is a singleton service that stores, retrieves, and resolves tools by name. It uses a `_store` dict mapping tool names to classes. Key methods:
- `register(tool_cls)` — adds a tool class to the store
- `get(name)` — looks up and instantiates a tool by name
- `list_tools()` — returns all registered tool names
- `resolve_tool_names(names)` — takes a list of names, returns instantiated tool objects

**Q: Why is `ToolRegistry` a singleton?**

A: One global `tool_registry` instance is created at module level. All parts of the application share it, and tools registered during startup are available everywhere. Same pattern as `auth_manager` from Phase 2.

**Q: What happens if a tool name doesn't exist in the registry?**

A: `resolve_tool_names()` logs a warning and skips the missing tool rather than raising an error. This means a misconfigured agent still runs — just without that tool.

**Q: What is the tool lifecycle?**

A:
1. **Define** — developer creates a class extending `AgentForgeBaseTool`.
2. **Register** — the class is added via `tool_registry.register(MyTool)`.
3. **Resolve** — `AgentExecutor.run()` calls `tool_registry.resolve_tool_names(config["tools"])`.
4. **Use** — CrewAI passes tool instances to the agent.
5. **Execute** — the LLM decides which tool to call; `_run()` executes.
6. **Log** — `_log_tool_call()` records the tool usage for audit.

**Q: How are tools categorised by domain?**

A: Each tool has a `domain` field. When building an agent for a specific domain, the config specifies which domain's tools to include, ensuring a finance agent doesn't access healthcare tools.

---

## P3-4 · OpenAI API Client

**Q: What is `OpenAIClient` and why is it a separate service?**

A: It's a singleton that manages the OpenAI API key and creates `ChatOpenAI` instances. It's separate because:
1. **Key management** — resolution logic (env var → settings → os.environ) is isolated.
2. **Sanitisation** — it strips per-agent key injection attempts.
3. **Reusability** — other services can reuse the same client.
4. **Testability** — key resolution can be tested independently.

**Q: How does `OpenAIClient` resolve the API key?**

A: Two sources, tried in order:
1. `settings.OPENAI_API_KEY` — from pydantic-settings (reads `.env`).
2. `os.environ.get("OPENAI_API_KEY")` — direct environment variable fallback.

If neither is set, it raises `ValueError`. The resolved key is cached after first success.

**Q: Why is the key cached?**

A: `_resolve_key()` sets `_key_checked = True` and caches the key in `_api_key`. Subsequent calls return the cached key immediately without re-reading the environment. This avoids repeated lookups and ensures the same key is used throughout the application lifetime.

**Q: What is `is_configured()` and why is it important?**

A: It checks whether a valid API key is available without raising an exception. Returns `True` if resolvable, `False` otherwise. `AgentExecutor` uses it to log a warning at init time if the key is missing, allowing the executor to be instantiated in test/demo environments.

**Q: What is `sanitize_llm_params()` and why do we need it?**

A: It takes a dict of LLM parameters and removes fields that could override the API key:
- `api_key`
- `openai_api_key`
- `openai_api_base`

This prevents a user from passing a custom API key through the agent config.

**Q: What is the defence-in-depth strategy for API key security?**

A: Two layers:
1. **`sanitize_llm_params()`** — strips key-related fields before `get_llm()` is called.
2. **`get_llm()`** — pops `api_key` from `extra_kwargs` if somehow still present. The `ChatOpenAI` instance is always created with the global key.

Even if a bug exists in the sanitisation layer, the second layer still protects the key.

**Q: Why doesn't the system store per-agent API keys?**

A: Three reasons:
1. **Security** — a single key is easier to rotate and audit.
2. **Cost control** — all usage goes through one key, so we can set budget limits.
3. **Simplicity** — the key is managed in one place (environment variable), not the database.

**Q: How is the API key kept out of the codebase?**

A: It's read from `OPENAI_API_KEY` environment variable, set in `.env` which is in `.gitignore`. `.env.example` has a placeholder (`sk-your-key-here`) as documentation.

**Q: What happens if the API key is invalid or expired?**

A: OpenAI returns HTTP 401. This propagates through CrewAI to `AgentExecutor.run()`, which catches it and returns `AgentRunResponse(status="failed", error="...")`.

**Q: Why use `ChatOpenAI` from langchain instead of OpenAI's native SDK?**

A: `ChatOpenAI` provides abstraction (same interface for different providers), CrewAI integration, and built-in streaming/caching/token counting.

**Q: What parameters does `get_llm()` accept?**

A: Three optional parameters with defaults:
- `model` — defaults to `"gpt-4o"`
- `temperature` — defaults to `0.7`
- `max_tokens` — defaults to `1024`

These match the defaults in `AgentConfigSchema`.

**Q: Why does `sanitize_llm_params()` also remove `openai_api_base`?**

A: If someone sets a custom `openai_api_base`, they can redirect API calls to a malicious server that logs our global API key. Removing it ensures all calls go to `api.openai.com` only.

**Q: Why does `sanitize_llm_params()` create a copy instead of modifying in place?**

A: To avoid mutating the caller's data. Creating a copy keeps the original dict intact for other code that may still need those keys.

---

## Cross-Cutting & Architectural

**Q: How do the four Phase 3 components work together?**

A: The data flow:
1. Client sends request with agent config (tools, LLM params, crewai config).
2. `AgentConfigSchema` validates the config.
3. `AgentExecutor.load_config()` merges user config with defaults.
4. `OpenAIClient.sanitize_llm_params()` strips any per-agent key attempts.
5. `OpenAIClient.get_llm()` creates `ChatOpenAI` with the global key.
6. `ToolRegistry.resolve_tool_names()` gets tool instances.
7. `AgentExecutor.run()` builds CrewAI agents/tasks and calls `crew.kickoff()`.
8. Result is wrapped in `AgentRunResponse` and returned.

**Q: How is the system tested?**

A: Each component has its own test file:
- `test_agent_executor.py` — 24 tests (happy path, edge cases, error handling, mocking)
- `test_openai_client.py` — 14 tests (key resolution, sanitisation, LLM creation)
- `test_tools.py` — 17+ tests (registration, lookup, domain filtering, missing tools)

Tests use `mock.patch` for CrewAI/ChatOpenAI, `monkeypatch` for env vars, and `caplog` for verifying log output. No network calls.

**Q: How does the system scale for 100+ concurrent agent runs?**

A: The executor is stateless — each `run()` creates fresh CrewAI objects and discards them. `OpenAIClient` is thread-safe (key is read-only after caching). `ToolRegistry` is read-only after startup. For higher throughput, Phase 10 adds Celery/Redis for async queue-based execution.

**Q: What are the security boundaries?**

A: Three gates:
1. **Auth** (Phase 2) — JWT validation and RBAC.
2. **Validation** (P3-2) — Pydantic schemas reject malformed data.
3. **Key security** (P3-4) — sanitisation strips per-agent keys; global key only.

**Q: How would you switch from OpenAI to another LLM provider?**

A: Three changes in `OpenAIClient`:
1. `_resolve_key()` checks a different env var (e.g. `ANTHROPIC_API_KEY`).
2. `get_llm()` creates a different langchain model (e.g. `ChatAnthropic`).
3. Default model name changes (e.g. `"claude-3-sonnet"`).

The rest of the system (executor, tools, schemas) stays the same because langchain provides a unified interface.

**Q: What is the inheritance hierarchy of executor classes?**

A:
```
ABC (abstract base)
 └── BaseAgentExecutor (abstract run())
       ├── AgentExecutor (real CrewAI)
       ├── FakeAgentExecutor (patches litellm)
       └── MockAgentExecutor (pre-configured CrewAI mock)
```

**Q: How would you add a new tool to the system?**

A: Three steps:
1. Create a class extending `AgentForgeBaseTool` and implement `_run()`.
2. Register with `tool_registry.register(MyNewTool)`.
3. Reference by name in agent config: `"tools": ["my_new_tool"]`.

No changes to executor or OpenAI client needed.
