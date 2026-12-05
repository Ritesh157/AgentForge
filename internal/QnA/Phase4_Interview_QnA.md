# Phase 4 — Interview Q&A

> All Phase 4 questions and answers. Covers the agent CRUD router, deploy pipeline, async execution with background tasks, run status and logs, admin user list, and the 422→400 error remap.

---

## General & Architecture

**Q: What was built in Phase 4?**

A: Five subtasks that connect Phase 3's execution engine to user-facing APIs:
1. **P4-1** — Agent CRUD router: create, list, get, update, delete agents. All endpoints enforce ownership.
2. **P4-2** — Deploy endpoint: transitions an agent from `draft` to `deployed`, gating who can execute it.
3. **P4-3** — Run endpoint: executes an agent asynchronously via `BackgroundTasks`. Logs the request before executing. Returns a run ID immediately.
4. **P4-4** — Run status & logs: single-run status check (`GET /api/agents/{id}/runs/{run_id}`) and full history (`GET /api/agents/{id}/runs/`).
5. **P4-5** — Admin user list (`GET /api/users/`) + confirmed 422→400 error handler from Phase 1.

**Q: What problem does Phase 4 solve that Phase 3 didn't?**

A: Phase 3 built the engine room — `AgentExecutor`, `OpenAIClient`, tools, schemas — but there were no HTTP endpoints to use them. Phase 4 wires every component into the API. It's the user-facing layer.

**Q: Why is the agents router mounted at `/api/agents/` instead of `/agents/`?**

A: To separate platform API endpoints from internal routes (like `/users/me` and `/auth/register`). All agent-related endpoints are namespaced under `/api/` so the admin API and user-facing API don't collide.

**Q: How do the routes connect to Phase 3 components?**

A: Through the `AgentExecutor` service. The `run_agent()` endpoint creates an executor, calls `executor.run(input, config)`, and wraps the result in `AgentRunResponse`. The schemas from P3-2 (`AgentRunRequest`, `AgentRunResponse`, `AgentRunStatus`, `AgentConfigSchema`) are the data contract.

**Q: Does Phase 4 add any new Docker services?**

A: No. All components run inside the existing `api` container. Background tasks execute in the same uvicorn process. No Celery or Redis was added.

**Q: What is the end-to-end user journey at the end of Phase 4?**

A: `Register → Login → Create Agent → Deploy → Run → Check Result → Review History → Admin User List`. Every step is covered by an API endpoint built in Phases 2–4.

---

## P4-1 · Agent CRUD Router

**Q: What endpoints does the agents router provide?**

A: Five CRUD endpoints plus deploy, run, status, and history — 9 total:

| Method | Path | Description |
|---|---|---|
| POST | `/api/agents/` | Create agent |
| GET | `/api/agents/` | List own agents |
| GET | `/api/agents/{id}/` | Agent details |
| PUT | `/api/agents/{id}/` | Update agent |
| DELETE | `/api/agents/{id}/` | Delete agent |
| POST | `/api/agents/{id}/deploy` | Deploy agent |
| POST | `/api/agents/{id}/run` | Run agent (async) |
| GET | `/api/agents/{id}/runs/{run_id}` | Single run status |
| GET | `/api/agents/{id}/runs/` | Run history |

**Q: What does the create agent endpoint do?**

A: `POST /api/agents/` with an `AgentCreate` body:
1. Validates the token via `require_role("user", token)` — returns `current_user`.
2. If `template_id` is provided, it looks up the template from `AgentTemplate` and loads its config via `executor.load_config(template.config_dict)`.
3. Merges any user-provided `llm_params`, `tools`, or `crewai_config` into the template config.
4. Creates the `Agent` row with `status="draft"`, `domain` (from `AgentCreate`), `owner_id=current_user.id`, and `created_at=now`.
5. Creates an `AgentConfig` row linked to the agent with the merged config.
6. Flushes the session (so the config saves in the same transaction).
7. Returns `201 Created` with the agent in `AgentResponse` format.

**Q: How does `AgentCreate` validation work?**

A: Three validation rules in the Pydantic schema:
1. **Name length**: 2–100 characters (`min_length=2`, `max_length=100`).
2. **Name alphanumeric**: Only letters, numbers, hyphens, underscores, and spaces (`pattern="^[a-zA-Z0-9_ -]+$"`).
3. **Config merge**: If `template_id` is present, it validates against `AgentTemplate`. If no template, all fields are optional (defaults from `executor.load_config()`).

**Q: What happens when you create an agent from a template?**

A: The template's config is loaded and merged:
```python
template_config = executor.load_config(template.config_dict)
agent_config = dict(template_config)
if llm_params:
    agent_config["llm_params"] = {**template_config.get("llm_params", {}), **llm_params}
if tools:
    agent_config["tools"] = tools
if crewai_config:
    agent_config["crewai_config"] = {**template_config.get("crewai_config", {}), **crewai_config}
```
User overrides take priority over template defaults.

**Q: How does the list agents endpoint work?**

A: `GET /api/agents/` returns all agents owned by the current user:
```python
agents = db.query(Agent).filter(Agent.owner_id == current_user.id).all()
```
It joins each agent with its `AgentConfig` and returns a list of `AgentResponse`.

**Q: How does ownership checking work across all agent endpoints?**

A: Every endpoint that acts on a specific agent calls `_check_ownership(db, agent, current_user)`:
```python
def _check_ownership(db: Session, agent: Agent, current_user: User):
    if agent.owner_id != current_user.id:
        raise HTTPException(status_code=403, detail="You do not own this agent")
```
This is used in `get_agent`, `update_agent`, `delete_agent`, `deploy_agent`, `run_agent`, `list_runs`, and `get_run_status`.

**Q: Why is there a separate `_user_to_response()` helper?**

A: It converts a `User` SQLAlchemy model to `ProfileResponse` format, used by the create/update/get endpoints. This keeps the user→response mapping in one place so it can be reused across endpoints.

**Q: What is the update agent endpoint's behavior?**

A: `PUT /api/agents/{id}/` with an `AgentUpdate` body (partial update — all fields optional):
1. Checks ownership via `_check_ownership()`.
2. Updates any provided fields: `name`, `description`, `status`, `domain`.
3. If config changes are provided (`llm_params`, `tools`, `crewai_config`), it upserts the `AgentConfig` row.
4. Returns `200 OK` with the updated `AgentResponse`.

**Q: How does the delete endpoint handle `AgentConfig`?**

A: SQLAlchemy's cascade delete relationship handles it — when the `Agent` is deleted, the linked `AgentConfig` is automatically deleted.

**Q: What status values can an agent have?**

A: Four statuses:
- `draft` — default for new agents; not runnable
- `deployed` — agent is live and can be executed
- `archived` — agent is retired; cannot be redeployed
- `deleted` — soft delete (if implemented); not currently used

---

## P4-2 · Deploy Agent

**Q: What does the deploy endpoint do?**

A: `POST /api/agents/{id}/deploy` transitions an agent from `draft` to `deployed`:
1. Checks ownership via `_check_ownership()`.
2. Validates that the agent is in `draft` status.
3. Sets `agent.status = "deployed"`.
4. Commits the change.
5. Returns `200 OK` with the updated `AgentResponse`.

**Q: What happens if you try to deploy an already-deployed agent?**

A: Returns `400 Bad Request` with message `"Cannot deploy agent with status 'deployed'"`. Only `draft` agents can be deployed.

**Q: What happens if you try to deploy an archived agent?**

A: Returns `400 Bad Request` with message `"Cannot deploy agent with status 'archived'"`. Archived agents cannot be redeployed.

**Q: Why is there a deploy step instead of just marking agents runnable at creation?**

A: Two reasons:
1. **Intent signal** — the user explicitly decides when the agent is production-ready.
2. **Safety** — prevents accidental execution of agents with incomplete or invalid configuration.

**Q: How does the deploy endpoint handle ownership?**

A: Same as CRUD — `_check_ownership()` ensures only the owner (or admin via `require_admin`) can deploy. Returns `403` if the requester doesn't own the agent.

**Q: What are the error cases for deploy?**

| Scenario | HTTP Status | Detail |
|---|---|---|
| Agent not found | 404 | "Agent not found" |
| Not the owner | 403 | "You do not own this agent" |
| Not logged in | 401 | "Not authenticated" |
| Already deployed | 400 | "Cannot deploy agent with status 'deployed'" |
| Archived | 400 | "Cannot deploy agent with status 'archived'" |

---

## P4-3 · Run Agent (Async Background Execution)

**Q: What is the run endpoint and why is it async?**

A: `POST /api/agents/{id}/run` executes an agent. It's async because LLM calls can take seconds or minutes. The endpoint:
1. Validates auth, ownership, and agent status.
2. Inserts an `AgentLog` row with `status="running"`.
3. Returns `202 Accepted` immediately with `run_id`.
4. Starts the actual execution in a FastAPI `BackgroundTasks` task.

**Q: Why log the AgentLog row before executing?**

A: Two reasons:
1. **Failed runs are recorded** — if the executor crashes, the row remains with `status="running"` or gets updated to `"failed"` with the error.
2. **Immediate response** — the client has a run ID to poll immediately.

**Q: How does the background task work?**

A: `BackgroundTasks.add_task(_run_agent_sync, ...)` schedules a synchronous function to run after the HTTP response is sent. `_run_agent_sync()`:
```python
def _run_agent_sync(agent_id, run_id, input_text, config, llm_params):
    # 1. Create executor
    executor = AgentExecutor()

    # 2. Merge config
    merged = executor.load_config(config)
    merged["llm_params"] = {**merged.get("llm_params", {}), **llm_params}

    # 3. Run
    try:
        result = executor.run(input_text, merged)
        # 4. Update log
        log.status = "completed"
        log.output = result.output
    except Exception as e:
        log.status = "failed"
        log.error = str(e)
    finally:
        db.commit()
```

**Q: What is `_run_agent_sync` and why is it a separate function?**

A: It's the background task that does the actual execution. It's separate because FastAPI's `BackgroundTasks.add_task()` requires a plain function (not an async coroutine, not a bound method of the route handler).

**Q: What happens if the background task fails?**

A: The `AgentLog` row is updated with `status="failed"` and `error` containing the exception message. The user can see this by polling `GET /api/agents/{id}/runs/{run_id}`.

**Q: What is the input masking and why is it done?**

A: Before logging or sending to OpenAI, the input is passed through `mask_sensitive_data()` which replaces:
- Patient names (detected by name-like patterns)
- Phone numbers (digits with hyphens, spaces, parentheses)
- Email addresses
- SSN/patient IDs (X-digit patterns)
- Addresses (street address patterns)

All replaced with `[MASKED]`. This is required for DPDP Act compliance — PII must not leave India or be logged.

**Q: What validation happens before execution?**

A: Four checks, each returning a specific error:
1. Agent not found → `404`
2. Not owner → `403`
3. Not deployed → `400` ("Agent is not deployed. Status: {current_status}")
4. Empty input → caught by `AgentRunRequest.input` validation (min_length=1), remapped to `400` by the 422→400 handler

**Q: What are the run endpoint error cases?**

| Scenario | HTTP Status | Detail |
|---|---|---|
| Not logged in | 401 | "Not authenticated" |
| Not the owner | 403 | "You do not own this agent" |
| Agent not found | 404 | "Agent not found" |
| Not deployed | 400 | "Agent is not deployed. Status: {status}" |
| Empty input | 400 | "Validation error: ..." (from 422→400) |

---

## P4-4 · Run Status & Logs

**Q: What does the run status endpoint return?**

A: `GET /api/agents/{id}/runs/{run_id}` returns a single `AgentRunStatus`:
```json
{
    "id": "run-uuid",
    "agent_id": "agent-uuid",
    "status": "running | completed | failed",
    "input": "masked input text",
    "output": "result text or null",
    "error": "error message or null",
    "created_at": "2024-01-01T00:00:00"
}
```

**Q: What does the run history endpoint return?**

A: `GET /api/agents/{id}/runs/` returns a list of all runs for an agent:
```json
{
    "runs": [
        { "id": "run-uuid", "status": "completed", "created_at": "...", ... },
        { "id": "run-uuid", "status": "failed", "created_at": "...", ... }
    ],
    "total": 42
}
```
Ordered by `created_at DESC` (newest first).

**Q: How is ownership enforced on run endpoints?**

A: Same pattern — `_check_ownership(db, agent, current_user)` on both endpoints. Users can only see runs of their own agents.

**Q: What are the run status error cases?**

| Scenario | HTTP Status | Detail |
|---|---|---|
| Not logged in | 401 | "Not authenticated" |
| Not the owner | 403 | "You do not own this agent" |
| Agent not found | 404 | "Agent not found" |
| Run not found | 404 | "Run not found" |

---

## P4-5 · Admin User List + 422→400 Handler

**Q: What does the admin user list endpoint do?**

A: `GET /api/users/` returns all users in the system. Only admins can access it:
```json
{
    "users": [
        { "id": "uuid", "username": "admin", "email": "admin@example.com", "roles": ["admin", "user"], "is_active": true, "created_at": "..." },
        { "id": "uuid", "username": "alice", "email": "alice@example.com", "roles": ["user"], "is_active": true, "created_at": "..." }
    ],
    "total": 2
}
```

**Q: What happens if a regular user calls GET /api/users/?**

A: Returns `403 Forbidden`. The `require_admin()` check verifies the user has the `admin` role.

**Q: What does the 422→400 handler do?**

A: FastAPI's default behavior for Pydantic validation errors is to return `422 Unprocessable Entity`. This endpoint handler catches `RequestValidationError` and converts it to `400 Bad Request`:
```python
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc):
    errors = exc.errors()
    detail = "; ".join([f"{err['loc'][-1]}: {err['msg']}" for err in errors])
    raise HTTPException(status_code=400, detail=detail, message="Validation error")
```

**Q: Why is 422→400 needed?**

A: Three reasons:
1. **HTTP standard** — `400 Bad Request` is the standard status for invalid client input. `422 Unprocessable Entity` is from WebDAV and less commonly understood.
2. **LLD requirement** — the design document specifies `400` for validation errors.
3. **Client compatibility** — many HTTP clients and proxies don't understand 422 correctly.

**Q: How is the handler registered?**

A: In `app/main.py`:
```python
app.add_exception_handler(RequestValidationError, validation_exception_handler)
```

**Q: What are the admin user list error cases?**

| Scenario | HTTP Status | Detail |
|---|---|---|
| Not logged in | 401 | "Not authenticated" |
| Not admin | 403 | "Admin access required" |

---

## Test Coverage

**Q: How many tests were added in Phase 4?**

A: 46 tests across 4 test files:
- `test_agents_crud.py` — 13 tests (create, list, get, update, delete)
- `test_agents_deploy.py` — 10 tests (deploy success, not found, wrong owner, unauthenticated, already deployed, archived)
- `test_agents_run.py` — 11 tests (run success, not found, wrong owner, unauthenticated, validation)
- `test_agents_logs.py` — 12 tests (status check, history, ownership, not found)

**Q: How do the tests avoid hitting the real OpenAI API?**

A: The run tests use `FakeAgentExecutor` which patches `litellm.completion` to return canned results. No network calls are made.

**Q: How do the tests simulate different agent statuses?**

A: The CRUD tests create agents in `draft` status by default, then explicitly set `status="deployed"` or `status="archived"` via the update endpoint to test deploy validation.

**Q: How are auth tokens obtained in tests?**

A: `token_a` and `token_b` are pytest fixtures from `conftest.py` that register and log in test users. They return JWT tokens for user A and user B, enabling ownership tests.

---

## Schema Details

**Q: What Pydantic schemas were created in Phase 4?**

A: Two new schemas:
- **`AgentCreate`** — input schema for creating agents. Fields: `name` (2–100 chars, alphanumeric), `description` (optional), `domain` (optional, default `general`), `template_id` (optional UUID), `llm_params` (optional dict), `tools` (optional list), `crewai_config` (optional dict).
- **`AgentUpdate`** — partial update schema. All fields optional. Same structure as `AgentCreate` minus `template_id`.
- **`AgentResponse`** — output schema. Fields: `id`, `name`, `description`, `status`, `domain`, `config` (nested `AgentConfigSchema`), `owner_id`, `created_at`, `updated_at`.

**Q: What is `AgentConfigSchema` and where does it come from?**

A: It's from Phase 3 (P3-2). It defines the structure of an agent's configuration: `llm_params` (dict), `tools` (list of strings), `crewai_config` (dict with `process`, `roles`, `tasks`).

**Q: Why is `AgentUpdate` partial?**

A: To allow updating individual fields without requiring the full agent payload. FastAPI's Pydantic validation with `exclude_unset=True` ensures only provided fields are updated.

**Q: Why is `template_id` only in `AgentCreate`, not `AgentUpdate`?**

A: Templates are used at creation time to pre-fill configuration. After creation, the agent's config is independent of the template and can be updated freely.
