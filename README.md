# AgentForge

**Enterprise AI Agent Builder** — an open-source platform for building, deploying, and managing custom AI agents for domain-specific tasks (finance, healthcare).

![Python](https://img.shields.io/badge/python-3.11-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115-green)
![CrewAI](https://img.shields.io/badge/CrewAI-0.34-orange)
![Tests](https://img.shields.io/badge/tests-909/910-green)
![License](https://img.shields.io/badge/license-MIT-blue)
![AWS](https://img.shields.io/badge/deploy-AWS%20ap--south--1-FF9900)

---

## Stack

| Layer | Technology |
|---|---|
| Frontend | Streamlit |
| Backend API | FastAPI (Python 3.11) |
| Agent Orchestration | CrewAI |
| Agent Reasoning | LangChain |
| LLM | OpenAI API |
| Database | PostgreSQL via SQLAlchemy (Alembic migrations) |
| Auth | OAuth2 / JWT (access + refresh tokens) |
| Secrets | AWS Secrets Manager / Azure Key Vault |
| Deployment | Docker, Kubernetes (EKS), staged environments |

---

## Architecture

```
Streamlit UI
    │  REST only — never touches the DB or CrewAI directly
FastAPI (auth, business logic, orchestration) ──── PostgreSQL
    │
AgentExecutor (service layer)
    │
CrewAI + LangChain
    │
OpenAI API
```

Key design decisions:

- **Stateless API** — no sessions or agent memory held in process.
- **CrewAI behind a service layer** — swap frameworks without changing routes or tests.
- **Async agent runs** — background task, status in DB, UI polls.
- **Synthetic patient data only** until privacy review — PHI masked before OpenAI calls.

---

## Key Features

- **Agent Builder** — UI workflow to create, configure, and deploy agents
- **Agent Library** — Pre-built and user-contributed agent templates (finance, healthcare, general)
- **User Profiles** — Auth with admin/user RBAC, profile management
- **Agent Management** — View, edit, deploy, monitor agents including run history
- **REST API** — Full CRUD for agents, runs, templates, users, audit logs
- **Domain Specialization** — Finance (NSE/BSE stock tools) and healthcare (symptom checkers) configurations
- **Audit & Logging** — Agent activity (AgentLog) and user actions (AuditLog)
- **Open-Source** — Modular, plugin-friendly architecture

---

## Project Structure

```
app/
├── main.py                  # FastAPI entry point (lifespan, health, readiness)
├── config.py                # Pydantic-settings (reads .env)
├── database.py              # SQLAlchemy engine & session
├── auth_manager.py          # JWT creation, verification, token refresh
├── middleware.py             # Global error handler (422→400)
├── logging_config.py         # JSON structured logging
├── secrets.py                # Secret provider (AWS / Azure / local)
├── models/                   # SQLAlchemy models
│   ├── user.py, agent.py, agent_config.py, agent_log.py
│   ├── agent_template.py, audit_log.py, breach_report.py
├── schemas/                  # Pydantic request/response schemas
├── routers/                  # FastAPI route handlers
│   ├── auth.py, users.py, agents.py, library.py, compliance.py
├── services/                 # Business logic
│   ├── agent_executor.py, agent_library.py, openai_client.py
│   └── phi_masking.py, tool_registry.py
├── skills/                   # Domain-specific skills (general, finance, healthcare)
├── templates/                # Pre-built agent templates
└── tools/                    # Custom LangChain tools

ui/
├── app.py                    # Streamlit entry point
├── api_client.py             # REST client (talks to FastAPI only)
├── session.py                # Auth token management
├── navigation.py             # Multi-page routing
└── pages/                    # Streamlit pages
    ├── auth.py, builder.py, library.py
    ├── management.py, profile.py

k8s/                          # Kubernetes manifests (P10-2)
├── 10-configmap.yaml         # Base ConfigMap (all envs)
├── 20-deployment.yaml        # Deployments (api, ui, worker)
├── 30-service.yaml           # ClusterIP services
├── 40-ingress.yaml           # ALB Ingress
├── 50-hpa.yaml               # Horizontal Pod Autoscalers
├── 60-pdb.yaml               # PodDisruptionBudgets
└── 70-migration-job.yaml     # Alembic migration Job

deploy/                       # Cloud deployment (P10-5)
├── README.md                 # Full deployment guide
├── overlays/                 # Kustomize overlays (staging, production)
└── k8s/bootstrap/            # One-time AWS bootstrap scripts

.github/workflows/
├── ci-cd.yml                 # Lint → test → Docker build & push
└── deploy.yml                # OIDC auth → ECR → EKS (staging → production)

internal/                     # Design docs, QnA, infra evolution (per phase)
```

---

## Getting Started

```bash
# Clone the repo
git clone <repo-url>
cd AgentForge

# Create and activate a virtual environment
python -m venv .venv
source .venv/bin/activate   # or .venv\Scripts\activate on Windows

# Install dependencies (full suite)
pip install -r requirements.txt

# Install production-only (slim image)
pip install -r requirements-prod.txt

# Configure environment
cp .env.example .env
# Set OPENAI_API_KEY, DATABASE_URL, SECRET_KEY in .env
# (APP_ENV=development enables auto-create-tables; production uses Alembic only)

# Run database migrations
alembic upgrade head

# Start the API
uvicorn app.main:app --reload         # http://localhost:8000

# Start the UI (separate terminal)
streamlit run ui/app.py               # http://localhost:8501
```

### Quick health check

```bash
curl http://localhost:8000/health     # {"status": "healthy"}
curl http://localhost:8000/ready      # {"status": "ready"}
```

---

## Testing

AgentForge has a suite of **910+ offline, deterministic tests** covering every layer.

```bash
# Run the full suite
python -m pytest

# Run tests for a specific module
python -m pytest tests/test_agents_crud.py -v
python -m pytest tests/test_agent_executor.py -v
python -m pytest tests/test_dpdp_compliance.py -v
python -m pytest tests/test_ui_builder.py -v

# Run with coverage
python -m pytest --cov=app tests/
```

**Test categories:**

| Category | File(s) | What it covers |
|---|---|---|
| Auth | `test_auth_manager.py`, `test_auth_endpoints.py` | JWT lifecycle, RBAC, token refresh |
| Agents CRUD | `test_agents_crud.py`, `test_agents_run.py`, `test_agents_logs.py` | Create/read/update/delete, run execution, run logs |
| Agent executor | `test_agent_executor.py`, `test_openai_client.py` | CrewAI orchestration, fake LLM, timeout handling |
| Agent logs | `test_agent_log_hardening.py` | Failed-run recording, error cases |
| Library | `test_library_api.py`, `test_library_import_export.py`, `test_agent_library.py` | Template CRUD, import/export JSON |
| Skills | `test_general_skills.py`, `test_finance_skills.py`, `test_healthcare_skills.py` | Domain skill execution |
| Templates | `test_finance_templates.py`, `test_healthcare_templates.py` | Pre-built template agents |
| Compliance | `test_dpdp_compliance.py` | DPDP Act retention purge, breach reporting |
| RBAC | `test_rbac.py` | Permission checks per role |
| UI | `test_ui_auth.py`, `test_ui_builder.py`, `test_ui_library.py`, `test_ui_management.py`, `test_ui_profile.py`, `test_ui_scaffold.py` | Streamlit page structure and flow |
| Deployment | `test_cloud_deploy.py`, `test_secrets.py` | Overlay rendering, bootstrap scripts, no secret leaks |
| Integration | `test_integration_flow.py` | End-to-end flows (register → create agent → run) |

---

## CI/CD

Two GitHub Actions workflows:

| Workflow | Trigger | Jobs |
|---|---|---|
| **ci-cd.yml** | Push/PR to `main` | Lint (ruff) → Test (pytest) → Docker build & push (api, ui, worker to Docker Hub) |
| **deploy.yml** | Push to `main` + cloud setup | OIDC auth → ECR build & push → deploy to staging → promote to production via `kustomize edit set image` |

See [`.github/workflows/`](.github/workflows/) and the [deployment guide](deploy/README.md) for
required repository secrets and variables.

---

## Compliance

This platform processes healthcare data subject to India's **DPDP Act and Rules 2025**.

- **Synthetic data only** — real patient data requires a formal privacy review.
- **PHI masking** — patient identifiers are masked before any OpenAI API call.
- **Data retention** — configurable TTL per environment (30d staging, 365d production).
- **Breach reporting** — 72-hour breach notification endpoint per DPDP Act.
- **Consent** — deletion and retention-policy framework built into the API.

---

## Contributing

1. Fork the repository.
2. Create a feature branch: `git checkout -b feature/my-feature`.
3. Add or update tests. All code must come with tests that pass.
4. Run lint: `python -m ruff check .`
5. Run tests: `python -m pytest`
6. Open a pull request against `main`.

See `TASKS.md` for the phased development plan and `deploy/README.md` for the
staging → production promotion workflow.

---

## License

Open-source under the MIT License.