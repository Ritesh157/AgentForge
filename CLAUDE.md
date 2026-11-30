# AgentForge — Custom Agent Builder for Enterprises

Platform for enterprises to build, deploy and manage custom AI agents for
domain-specific tasks (finance, healthcare). Open-source and extensible.

## Stack

| Layer | Technology |
|---|---|
| Frontend | Streamlit |
| Backend API | FastAPI (Python) |
| Agent orchestration | CrewAI |
| Agent reasoning | LangChain |
| LLM | OpenAI API |
| Database | PostgreSQL via SQLAlchemy |
| Auth | OAuth2 / JWT |
| Deployment | Docker, Kubernetes-ready; cloud is AWS or Azure (choose in week 1) |

## Architecture

```
Streamlit UI
    │ REST only — never touches the DB or CrewAI directly
FastAPI (auth, business logic, orchestration) ──── PostgreSQL
    │
CrewAI engine (agent workflows)
    │
LangChain (tools, chains, memory)
    │
OpenAI API
```

Rules that follow from the HLD:
- FastAPI stays **stateless**. No sessions or agent memory held in process.
- CrewAI sits behind our own service layer (`AgentExecutor`), so the framework
  can be swapped and tests can use a fake LLM.
- Agent execution may be distributed across worker nodes later.

## Core features and priority

| Feature | Priority |
|---|---|
| Agent Builder (UI workflow to create, configure, deploy) | High |
| Agent Library (pre-built + user-contributed templates) | High |
| User Profiles (auth, admin/user roles, profile management) | High |
| Agent Management (view, edit, deploy, monitor) | High |
| API Access (REST endpoints) | High |
| Domain Specialization (finance, healthcare configs) | Medium |
| Audit & Logging (agent activity, user actions) | Medium |
| Open-Source Extensibility (modular, plugin-friendly) | Medium |

## Roles

- **Admin** — full access: manage users, agents, library, system settings.
- **User** — create/manage own agents, access library, view/edit own profile.

## Data model (LLD, with additions)

```
User        id, username, email, password_hash, roles
Agent       id, name, owner_id (FK), description, created_at
            + domain, status  (added — see Gaps)
AgentConfig id, agent_id (FK), llm_params (JSON), tools (JSON)
            + crewai_config (JSON)  (added)
AgentLog    id, agent_id (FK), timestamp, input, output, status
AgentTemplate  (added — LLD puts templates in Python modules,
                but PRD needs user contributions and import/export)
AuditLog       (added — AgentLog records runs, not user actions)
```

Relationships: `User` 1:N `Agent`; `Agent` 1:1 `AgentConfig`;
`AgentLibrary` provides templates for `Agent`.

## Classes (LLD)

| Class | Responsibility | Key members |
|---|---|---|
| `User` | profile & auth | id, username, email, roles |
| `Agent` | agent entity | id, name, owner_id, config |
| `AgentConfig` | configuration | id, agent_id, llm_params, tools |
| `AgentLibrary` | template registry | `list_templates()`, `get_template()` |
| `AgentExecutor` | runs an agent | `run(input)`, `load_config()` |
| `AuthManager` | JWT auth | `login()`, `verify_token()` |

## Key APIs

From the PRD (all require auth):

```
GET    /api/agents/              list agents
POST   /api/agents/              create agent
GET    /api/agents/{id}/         agent details
POST   /api/agents/{id}/deploy   deploy agent
GET    /api/library/             list templates
GET    /api/users/               list users (admin only)
```

Missing from the PRD but needed — add them and document them:
register, login, update/delete agent, run agent, fetch run status and logs,
template import/export, profile read/update.

## Core flows (LLD)

```python
def create_agent(user, template_id, custom_config):
    template = AgentLibrary.get_template(template_id)
    agent = Agent(owner=user, config=merge(template.config, custom_config))
    db.save(agent)
    return agent

def run_agent(agent_id, input_data):
    agent = db.get_agent(agent_id)
    executor = AgentExecutor(agent.config)
    result = executor.run(input_data)
    AgentLog.save(agent_id, input_data, result)
    return result
```

Deviate from `run_agent` as written: check ownership first, write the
`AgentLog` row **before** executing, then update its status — otherwise
failed runs are never recorded.

## Error handling

| Scenario | Response |
|---|---|
| Invalid auth token | 401 Unauthorized |
| Not the owner / wrong role | 403 Forbidden *(added)* |
| Agent not found | 404 Not Found |
| Invalid agent config | 400 Bad Request |
| LLM / external API failure | log, 503 Service Unavailable |
| Database error | log, 500 Internal Server Error |

FastAPI returns 422 for validation errors by default; add a custom handler
to return 400 as the LLD requires.

## Non-functional requirements

- **Performance** — <1s for UI/API. Agent runs are async and exempt.
- **Security** — OAuth2/JWT, encrypted API keys, RBAC.
- **Scalability** — 100+ concurrent users/agents.
- **Extensibility** — modular, plugin-friendly.
- **Documentation** — open-source, developer-friendly.

## Decisions

- **OpenAI API only** (no Azure OpenAI). One key for the whole platform,
  read from server secrets.
  Ignore `openai_api_key` in the PRD's `AgentConfig` — never store a key
  per agent, never return one from the API.
- **Single company** — no multi-tenant separation.
- **Cloud** — AWS or Azure, chosen in week 1 (confirm account and budget).
  Use an India region where possible.
- **Compliance** — healthcare data from India, so the DPDP Act and Rules
  2025 apply. Most duties start 13 May 2027, after delivery, but build for
  them now: consent, retention/deletion, 72-hour breach reporting.
- **Scope** — nothing is deferred. All PRD features ship.
- **Agent runs** — async: FastAPI background task, status in DB, UI polls.
  Move to a queue (Celery/Redis) only if load requires it.
- **Deploy** — means deploying the platform to the cloud (AWS/Azure). The
  PRD's `/deploy` endpoint stays: it marks an agent `deployed` (runnable
  via the API) on the running platform.

## Hard rules

- **Use synthetic patient data only** until a privacy review approves real data.
- Mask patient identifiers before any OpenAI call (data leaves India);
  keep them out of logs.
- Never commit secrets. Keys live in env vars / Key Vault.
- Streamlit never reaches the database or CrewAI directly.

# Cost and Context Governance (AgentForge)

Follow the project rules in `.claude/rules/`. Use balanced optimization: reduce
avoidable token use without weakening correctness, security, privacy, or tests.

- Prefer the smallest relevant file set; search before reading, and read focused ranges rather than dumping entire files.
- For ordinary coding, use the configured Sonnet default. Reserve Opus for genuinely difficult architecture, multi-step debugging, or high-impact reasoning. Use Haiku for bounded read-only audits and simple summaries.
- Do not spawn subagents for trivial work. Delegate only when isolation, independent analysis, or large noisy output will save more context than it costs.
- Keep tool output concise. Filter logs to relevant errors and summaries.
- For unrelated work, recommend `/clear`; for a long but still relevant task, recommend `/compact` with explicit preservation instructions.
- Preserve stable project instructions and avoid per-turn edits to shared instruction files. Do not claim that a Markdown file enables prompt caching.
- Before broad changes, make a focused plan and confirm the relevant files.
- Verify changes with targeted tests; never skip required tests to save tokens.
- AgentForge-specific hard rules remain mandatory: synthetic patient data only until privacy approval; mask patient identifiers before OpenAI calls; keep identifiers out of logs; never commit secrets; Streamlit accesses the backend only through REST and never accesses PostgreSQL or CrewAI directly.