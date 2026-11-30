# AgentForge — Implementation Plan

> Derived from CLAUDE.md (source of truth), TASKS.md, and SKILL.md.
> Last updated: 2026-11-28

---

## Architecture

```
Streamlit UI
    │  REST only — never touches DB or CrewAI directly
FastAPI (auth, business logic, orchestration) ──── PostgreSQL
    │
AgentExecutor (service layer)
    │
CrewAI + LangChain
    │
OpenAI API
```

**Hard rules:**
- FastAPI stays **stateless** — no in-process sessions or agent memory.
- CrewAI sits behind `AgentExecutor` so the framework can be swapped and tests can use a fake LLM.
- Single OpenAI key from server secrets — never per-agent, never returned from the API.
- Agent runs are **async** (FastAPI background task); write `AgentLog` **before** executing; UI polls for status.
- Streamlit talks to FastAPI over REST only.
- Use synthetic patient data only; mask PHI before any OpenAI call.

---

## Phase 1 — Project Foundation

> **Depends on:** nothing. **Unblocks:** every later phase.

| Task | Branch | What | Files |
|---|---|---|---|
| P1-1 | `feature/project-scaffold` | Python package structure, `.env.example` | `app/__init__.py`, `app/main.py`, `ui/__init__.py`, `ui/app.py`, `tests/__init__.py`, `pyproject.toml` (or `requirements.txt`), `.env.example` |
| P1-2 | `feature/database-setup` | PostgreSQL connection, async SQLAlchemy engine, session factory, Alembic init | `app/database.py`, `alembic.ini`, `alembic/env.py`, `alembic/versions/` |
| P1-3 | `feature/data-models` | All 6 ORM models with relationships (User, Agent, AgentConfig, AgentLog, AgentTemplate, AuditLog) + first migration | `app/models/user.py`, `app/models/agent.py`, `app/models/agent_config.py`, `app/models/agent_log.py`, `app/models/agent_template.py`, `app/models/audit_log.py`, `app/models/__init__.py` |
| P1-4 | `feature/core-config-logging` | Pydantic `BaseSettings`, JSON structured logging, global error middleware (422→400) | `app/config.py`, `app/logging_config.py`, `app/middleware.py` |
| P1-5 | `feature/docker-local` | Docker Compose (PostgreSQL), Dockerfile for API | `docker-compose.yml`, `Dockerfile` |

**Verify:** `uvicorn app.main:app --reload` starts; DB migrations run; `.env.example` has all required keys.

---

## Phase 2 — Authentication & RBAC

> **Depends on:** Phase 1 (data models, DB). **Unblocks:** Phase 4.

| Task | Branch | What | Files |
|---|---|---|---|
| P2-1 | `feature/auth-jwt` | `AuthManager` — password hashing (bcrypt), JWT create/verify, OAuth2 password flow | `app/auth/auth_manager.py` |
| P2-2 | `feature/auth-endpoints` | `POST /auth/register` (creates User with `user` role), `POST /auth/login` (returns access + refresh tokens) | `app/api/auth.py` |
| P2-3 | `feature/rbac-middleware` | `get_current_user()`, `require_admin()` dependencies | `app/auth/deps.py` |
| P2-4 | `feature/user-profile-api` | `GET /api/users/me`, `PUT /api/users/me` (profile read/update) | `app/api/users.py` |

**Verify:** Register → Login → get JWT → `/api/users/me` with Bearer token returns profile. Non-admin gets 403 on admin routes.

---

## Phase 3 — Agent Orchestration Layer

> **Depends on:** Phase 1 (data models). **Unblocks:** Phase 4, Phase 6.
> **Can run in parallel with Phase 2.**

| Task | Branch | What | Files |
|---|---|---|---|
| P3-1 | `feature/agent-executor` | `AgentExecutor` service — `run(input)`, `load_config()`, framework-agnostic interface | `app/orchestration/executor.py` |
| P3-2 | `feature/crewai-integration` | CrewAI integration: build crew from config, call executor; fake-LLM hook for tests | `app/orchestration/crewai_adapter.py`, `app/orchestration/fake_llm.py` |
| P3-3 | `feature/langchain-tools` | LangChain tool base class + registry | `app/skills/base.py`, `app/skills/__init__.py` |
| P3-4 | `feature/openai-client` | OpenAI client — single global key from secrets, never per-agent | `app/orchestration/openai_client.py` |

**Verify:** `AgentExecutor.run()` with fake LLM returns a result; no real OpenAI call made.

---

## Phase 4 — Core REST API

> **Depends on:** Phase 2 (auth/RBAC), Phase 3 (AgentExecutor). **Unblocks:** Phase 5, Phase 7, Phase 8.

| Task | Branch | What | Files |
|---|---|---|---|
| P4-1 | `feature/agent-crud-api` | `GET/POST /api/agents/`, `GET/PUT/DELETE /api/agents/{id}/` | `app/api/agents.py` |
| P4-2 | `feature/agent-deploy-api` | `POST /api/agents/{id}/deploy` — ownership check, set `status=deployed` | `app/api/agents.py` |
| P4-3 | `feature/agent-run-api` | `POST /api/agents/{id}/run` — async background task; write `AgentLog` **before** executing, update on completion | `app/api/agents.py` |
| P4-4 | `feature/agent-logs-api` | `GET /api/agents/{id}/runs/`, `GET /api/agents/{id}/runs/{run_id}/` | `app/api/logs.py` |
| P4-5 | `feature/admin-users-api` | `GET /api/users/` (admin only); custom 422→400 handler | `app/api/users.py`, `app/middleware.py` |

**Verify:** Create → deploy → run → poll run status → get logs. Failed runs are recorded. Ownership enforces 403.

---

## Phase 5 — Agent Library & Templates

> **Depends on:** Phase 3 (AgentExecutor), Phase 4 (agent API). **Unblocks:** Phase 6.

| Task | Branch | What | Files |
|---|---|---|---|
| P5-1 | `feature/agent-library-core` | `AgentLibrary` registry — `list_templates()`, `get_template()`, DB-backed template store | `app/services/agent_library.py` |
| P5-2 | `feature/agent-library-api` | `GET /api/library/`, `GET /api/library/{id}/` | `app/api/library.py` |
| P5-3 | `feature/finance-templates` | Pre-built finance templates: portfolio analyzer, risk assessor, report generator | `app/templates/finance/*.json` |
| P5-4 | `feature/healthcare-templates` | Pre-built healthcare templates: clinical summarizer, drug-interaction checker | `app/templates/healthcare/*.json` |
| P5-5 | `feature/template-import-export` | `POST /api/library/import`, `GET /api/library/{id}/export` | `app/api/library.py` |

**Verify:** Browse library → get template → import → create agent from template.

---

## Phase 6 — Domain Skills & PHI Masking

> **Depends on:** Phase 3 (LangChain tools), Phase 5 (templates). **Unblocks:** Phase 9.

| Task | Branch | What | Files |
|---|---|---|---|
| P6-1 | `feature/phi-masking` | PHI masking pipeline — mask identifiers before OpenAI calls, restore after; entities: name, DOB, address, phone, email, MRN, Aadhaar, PAN | `app/phi_masking/masker.py`, `app/phi_masking/entities.py` |
| P6-2 | `feature/finance-skills` | `portfolio_analysis`, `risk_assessment`, `financial_reporting`, `market_research` | `app/skills/finance/*.py` |
| P6-3 | `feature/healthcare-skills` | `clinical_summarization`, `drug_interaction_check`, `diagnostic_assist` | `app/skills/healthcare/*.py` |
| P6-4 | `feature/general-skills` | `document_qa`, `data_extraction`, `report_generation`, `web_search` | `app/skills/general/*.py` |
| P6-5 | `feature/skill-versioning` | Agents pin to a skill version in `AgentConfig.tools` | `app/skills/registry.py` |

**Verify:** Healthcare agent runs → no raw identifiers reach OpenAI mock. Each skill returns structured output.

---

## Phase 7 — Streamlit Frontend

> **Depends on:** Phase 4 (REST API complete). **Unblocks:** Phase 9 (UI smoke tests).

| Task | Branch | What | Files |
|---|---|---|---|
| P7-1 | `feature/ui-scaffold` | Navigation sidebar, session state, REST client wrapper | `ui/app.py`, `ui/client.py` |
| P7-2 | `feature/ui-auth` | Login/register flow, role-aware navigation | `ui/pages/auth.py` |
| P7-3 | `feature/ui-agent-builder` | Multi-step wizard: select template → configure → preview → deploy | `ui/pages/builder.py` |
| P7-4 | `feature/ui-agent-library` | Browse, search, import templates | `ui/pages/library.py` |
| P7-5 | `feature/ui-agent-management` | List agents, run, monitor status, view logs | `ui/pages/agents.py` |
| P7-6 | `feature/ui-user-profile` | View/edit own profile; admin user-management panel | `ui/pages/profile.py` |

**Verify:** `streamlit run ui/app.py` → login → build agent → deploy → run → view logs, all via REST to FastAPI.

---

## Phase 8 — Audit & Observability

> **Depends on:** Phase 4 (agent API). **Unblocks:** Phase 10.

| Task | Branch | What | Files |
|---|---|---|---|
| P8-1 | `feature/audit-log` | `AuditLog` middleware — record all user actions (create, update, delete, deploy, run) | `app/middleware/audit.py` |
| P8-2 | `feature/agent-log-hardening` | Failed/timed-out runs always recorded | `app/api/agents.py` (update run flow) |
| P8-3 | `feature/health-monitoring` | `GET /health`, `GET /ready` | `app/api/health.py` |
| P8-4 | `feature/dpdp-compliance` | Consent flag, retention TTL, 72-hour breach-report scaffolding | `app/compliance/dpdp.py` |

**Verify:** Every action creates an audit row. Failed runs leave `status=failed`. Health endpoint responds.

---

## Phase 9 — Testing

> **Depends on:** Phase 4, Phase 6, Phase 7, Phase 8. **Unblocks:** Phase 10.

| Task | Branch | What | Files |
|---|---|---|---|
| P9-1 | `feature/unit-tests` | Models, AuthManager, AgentExecutor (fake LLM) | `tests/unit/test_models.py`, `tests/unit/test_auth.py`, `tests/unit/test_executor.py` |
| P9-2 | `feature/integration-tests` | Real PostgreSQL in Docker, fake LLM, full create→run→log flow | `tests/integration/test_create_run.py` |
| P9-3 | `feature/api-tests` | All REST endpoints; auth, RBAC, error codes (400/401/403/404/503) | `tests/api/test_agents.py`, `tests/api/test_auth.py`, `tests/api/test_library.py` |
| P9-4 | `feature/phi-masking-tests` | No raw identifiers reach OpenAI mock | `tests/test_phi_masking.py` |
| P9-5 | `feature/ui-smoke-tests` | Golden-path UI flows against local API | `tests/ui/test_smoke.py` |

**Verify:** `pytest` passes 100%.

---

## Phase 10 — Deployment & DevOps

> **Depends on:** Phase 9 (all tests green). **Unblocks:** nothing (final phase).

| Task | Branch | What | Files |
|---|---|---|---|
| P10-1 | `feature/docker-production` | Multi-stage Dockerfiles: API, UI, worker | `Dockerfile.api`, `Dockerfile.ui`, `Dockerfile.worker` |
| P10-2 | `feature/k8s-manifests` | Deployments, Services, Ingress, ConfigMaps | `k8s/*.yaml` |
| P10-3 | `feature/ci-cd` | GitHub Actions: lint, test, build, push on merge to `main` | `.github/workflows/ci.yml` |
| P10-4 | `feature/secrets-management` | AWS Secrets Manager or Azure Key Vault wiring | `app/config.py` (add secrets provider) |
| P10-5 | `feature/cloud-deploy` | Cloud deployment guide (AWS or Azure, India region) | `docs/DEPLOY.md` |

**Verify:** `docker-compose up` runs full stack locally. CI pipeline green on merge.

---

## Dependency Graph

```
P1 (Foundation)
 ├── P2 (Auth) ──────────────┐
 │                            ├── P4 (REST API) ──────────────────┐
 │                            │    ├── P5 (Library) ─────── P6 (Skills)
 │                            │    ├── P7 (Streamlit UI)
 │                            │    └── P8 (Audit + Compliance)
 │                            │                                    │
 └── P3 (Orchestration) ────┘                                    │
                                                                  │
P4 + P6 + P7 + P8 ───────────────────────────────────────→ P9 (Testing) ─→ P10 (Deploy)
```

## Data Model

```
User           id, username, email, password_hash, roles
Agent          id, name, owner_id (FK→User), description, domain, status, created_at
AgentConfig    id, agent_id (FK→Agent), llm_params (JSON), tools (JSON), crewai_config (JSON)
AgentLog       id, agent_id (FK→Agent), timestamp, input, output, status
AgentTemplate  id, name, domain, description, config (JSON), created_at
AuditLog       id, user_id (FK→User), action, target_type, target_id, timestamp, details (JSON)
```

## Error Response Codes

| Scenario | Status |
|---|---|
| Invalid auth token | 401 Unauthorized |
| Not owner / wrong role | 403 Forbidden |
| Resource not found | 404 Not Found |
| Invalid config / validation error | 400 Bad Request (custom 422→400 handler) |
| LLM / external API failure | 503 Service Unavailable |
| Database error | 500 Internal Server Error |

## Compliance

- **DPDP Act & Rules 2025 (India):** consent flag, retention/deletion, 72-hour breach reporting — built from day one.
- **PHI masking:** patient identifiers stripped before any OpenAI call; synthetic data only until privacy review.
- **Secrets:** env vars / Key Vault only; never committed.
- **Single company:** no multi-tenant separation.
