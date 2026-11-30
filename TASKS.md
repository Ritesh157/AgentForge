# AgentForge — Development Plan

> Phases are ordered to minimise dependency blockers. Run tasks within a phase in the listed merge order unless noted as parallel.

---

## Phase 1 — Project Foundation

> **Depends on:** nothing. **Unblocks:** every later phase. **Merge order:** P1-1 first → P1-2 → P1-3 and P1-4 in parallel after it.

| Task | Branch | Status |
|---|---|---|
| P1-1 · Repo structure, Python packaging, `.env` / secrets setup | `feature/project-scaffold` | Done ✅ |
| P1-2 · PostgreSQL setup, SQLAlchemy base, Alembic init | `feature/database-setup` | Pending ❌ |
| P1-3 · Core data models — User, Agent, AgentConfig, AgentLog, AuditLog, AgentTemplate | `feature/data-models` | Pending ❌ |
| P1-4 · Settings management, JSON structured logging, global error-handling middleware | `feature/core-config-logging` | Pending ❌ |
| P1-5 · Docker base images and docker-compose for local dev | `feature/docker-local` | Pending ❌ |

---

## Phase 2 — Authentication & RBAC

> **Depends on:** Phase 1 (data models, DB). **Unblocks:** Phase 4. **Merge order:** P2-1 → P2-2 → P2-3 → P2-4.

| Task | Branch | Status |
|---|---|---|
| P2-1 · `AuthManager` — JWT token generation, verification, OAuth2 password flow | `feature/auth-jwt` | Pending ❌ |
| P2-2 · `POST /auth/register` and `POST /auth/login` endpoints | `feature/auth-endpoints` | Pending ❌ |
| P2-3 · RBAC middleware — `admin` / `user` role enforcement on all protected routes | `feature/rbac-middleware` | Pending ❌ |
| P2-4 · `GET /api/users/me` and `PUT /api/users/me` — profile read / update | `feature/user-profile-api` | Pending ❌ |

---

## Phase 3 — Agent Orchestration Layer

> **Depends on:** Phase 1 (data models). **Unblocks:** Phase 4, Phase 6. **Merge order:** P3-1 → P3-2 and P3-3 in parallel → P3-4.

| Task | Branch | Status |
|---|---|---|
| P3-1 · `AgentExecutor` service — wraps CrewAI so the framework is swappable | `feature/agent-executor` | Pending ❌ |
| P3-2 · CrewAI integration with fake-LLM hook for tests | `feature/crewai-integration` | Pending ❌ |
| P3-3 · LangChain tool scaffolding — base `BaseTool` wiring, tool registry | `feature/langchain-tools` | Pending ❌ |
| P3-4 · OpenAI API client — single global key from secrets, never per-agent | `feature/openai-client` | Pending ❌ |

---

## Phase 4 — Core REST API (FastAPI Routes)

> **Depends on:** Phase 2 (auth/RBAC), Phase 3 (AgentExecutor). **Unblocks:** Phase 5, Phase 7, Phase 8. **Merge order:** P4-1 → P4-2 and P4-3 in parallel → P4-4 → P4-5.

| Task | Branch | Status |
|---|---|---|
| P4-1 · Agent CRUD — `GET/POST /api/agents/`, `GET/PUT/DELETE /api/agents/{id}/` | `feature/agent-crud-api` | Pending ❌ |
| P4-2 · `POST /api/agents/{id}/deploy` — mark agent `deployed`; ownership check | `feature/agent-deploy-api` | Pending ❌ |
| P4-3 · `POST /api/agents/{id}/run` — async background task; write `AgentLog` row **before** executing | `feature/agent-run-api` | Pending ❌ |
| P4-4 · `GET /api/agents/{id}/runs/` and `GET /api/agents/{id}/runs/{run_id}/` — status & logs | `feature/agent-logs-api` | Pending ❌ |
| P4-5 · `GET /api/users/` — admin-only user list; custom 422→400 handler | `feature/admin-users-api` | Pending ❌ |

---

## Phase 5 — Agent Library & Templates

> **Depends on:** Phase 3 (AgentExecutor), Phase 4 (agent API). **Unblocks:** Phase 6. **Merge order:** P5-1 → P5-2 and P5-3 in parallel → P5-4.

| Task | Branch | Status |
|---|---|---|
| P5-1 · `AgentLibrary` registry — `list_templates()`, `get_template()`, DB-backed template store | `feature/agent-library-core` | Pending ❌ |
| P5-2 · `GET /api/library/` and `GET /api/library/{id}/` endpoints | `feature/agent-library-api` | Pending ❌ |
| P5-3 · Pre-built finance agent templates (portfolio analyser, risk assessor, report generator) | `feature/finance-templates` | Pending ❌ |
| P5-4 · Pre-built healthcare agent templates (clinical summariser, drug-interaction checker) | `feature/healthcare-templates` | Pending ❌ |
| P5-5 · Template import / export — `POST /api/library/import`, `GET /api/library/{id}/export` | `feature/template-import-export` | Pending ❌ |

---

## Phase 6 — Domain Skills & PHI Masking

> **Depends on:** Phase 3 (LangChain tools), Phase 5 (templates). **Unblocks:** Phase 9. **Merge order:** P6-1 first (required by all healthcare skills) → P6-2, P6-3, P6-4 in parallel.

| Task | Branch | Status |
|---|---|---|
| P6-1 · PHI masking pipeline — mask identifiers before every OpenAI call; restore after | `feature/phi-masking` | Pending ❌ |
| P6-2 · Finance skills — `portfolio_analysis`, `risk_assessment`, `financial_reporting`, `market_research` | `feature/finance-skills` | Pending ❌ |
| P6-3 · Healthcare skills — `clinical_summarization`, `drug_interaction_check`, `diagnostic_assist` | `feature/healthcare-skills` | Pending ❌ |
| P6-4 · General skills — `document_qa`, `data_extraction`, `report_generation`, `web_search` | `feature/general-skills` | Pending ❌ |
| P6-5 · Skill versioning — agents pin to a skill version in `AgentConfig.tools` | `feature/skill-versioning` | Pending ❌ |

---

## Phase 7 — Streamlit Frontend

> **Depends on:** Phase 4 (REST API complete). **Unblocks:** Phase 9 (UI smoke tests). **Merge order:** P7-1 first → P7-2, P7-3, P7-4 and P7-5 in parallel.

| Task | Branch | Status |
|---|---|---|
| P7-1 · Streamlit app scaffold — navigation, session state, REST client wrapper (never touches DB directly) | `feature/ui-scaffold` | Pending ❌ |
| P7-2 · Login / register flow and role-aware navigation | `feature/ui-auth` | Pending ❌ |
| P7-3 · Agent Builder UI — multi-step wizard: select template → configure → preview → deploy | `feature/ui-agent-builder` | Pending ❌ |
| P7-4 · Agent Library UI — browse, search, import templates | `feature/ui-agent-library` | Pending ❌ |
| P7-5 · Agent Management UI — list agents, run, monitor status, view logs | `feature/ui-agent-management` | Pending ❌ |
| P7-6 · User Profile UI — view and edit profile; admin user-management panel | `feature/ui-user-profile` | Pending ❌ |

---

## Phase 8 — Audit & Observability

> **Depends on:** Phase 4 (agent API). **Unblocks:** Phase 10 (deployment). **Merge order:** P8-1 and P8-2 in parallel → P8-3.

| Task | Branch | Status |
|---|---|---|
| P8-1 · `AuditLog` — record all user actions (create, update, delete, deploy, run) | `feature/audit-log` | Pending ❌ |
| P8-2 · `AgentLog` hardening — ensure failed / timed-out runs are always recorded | `feature/agent-log-hardening` | Pending ❌ |
| P8-3 · Health-check and readiness endpoints (`GET /health`, `GET /ready`) | `feature/health-monitoring` | Pending ❌ |
| P8-4 · DPDP Act compliance hooks — consent flag, retention TTL, 72-hour breach-report scaffolding | `feature/dpdp-compliance` | Pending ❌ |

---

## Phase 9 — Testing

> **Depends on:** Phase 4, Phase 6, Phase 7, Phase 8. **Unblocks:** Phase 10. **Merge order:** P9-1 → P9-2 → P9-3 and P9-4 in parallel.

| Task | Branch | Status |
|---|---|---|
| P9-1 · Unit tests — models, `AuthManager`, `AgentExecutor` with fake LLM | `feature/unit-tests` | Pending ❌ |
| P9-2 · Integration tests — real PostgreSQL, fake LLM; full create → run → log flow | `feature/integration-tests` | Pending ❌ |
| P9-3 · API tests — all REST endpoints; auth, RBAC, error codes (400/401/403/404/503) | `feature/api-tests` | Pending ❌ |
| P9-4 · PHI masking tests — confirm no raw identifiers reach the OpenAI mock | `feature/phi-masking-tests` | Pending ❌ |
| P9-5 · Streamlit smoke tests — golden-path UI flows against a local API | `feature/ui-smoke-tests` | Pending ❌ |

---

## Phase 10 — Deployment & DevOps

> **Depends on:** Phase 9 (all tests green). **Unblocks:** nothing (final phase). **Merge order:** P10-1 → P10-2 → P10-3 → P10-4 → P10-5.

| Task | Branch | Status |
|---|---|---|
| P10-1 · Production Dockerfiles (multi-stage) for API, UI, and worker | `feature/docker-production` | Pending ❌ |
| P10-2 · Kubernetes manifests — Deployments, Services, Ingress, ConfigMaps | `feature/k8s-manifests` | Pending ❌ |
| P10-3 · GitHub Actions CI/CD — lint, test, build, push image on merge to `main` | `feature/ci-cd` | Pending ❌ |
| P10-4 · Secrets management — AWS Secrets Manager or Azure Key Vault wiring | `feature/secrets-management` | Pending ❌ |
| P10-5 · Cloud deployment — AWS or Azure, India region; staging → production promotion | `feature/cloud-deploy` | Pending ❌ |

---

## Dependency Graph (summary)

```
P1 (Foundation)
 ├── P2 (Auth)
 │    └── P4 (REST API)
 │         ├── P5 (Library)
 │         │    └── P6 (Domain Skills)
 │         ├── P7 (Streamlit UI)
 │         └── P8 (Audit)
 └── P3 (Orchestration)
      ├── P4 (REST API)
      └── P5 (Library)

P4 + P6 + P7 + P8 → P9 (Testing) → P10 (Deployment)
```
