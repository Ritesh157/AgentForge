# AgentForge

Enterprise AI agent builder — build, deploy, and manage custom AI agents for finance and healthcare.

**Stack:** Python · FastAPI · Streamlit · CrewAI · LangChain · OpenAI API · PostgreSQL (SQLAlchemy) · Docker

## Commands

```bash
pip install -r requirements.txt        # install dependencies
python -m pytest                       # run tests
uvicorn app.main:app --reload          # start API (port 8000)
streamlit run ui/app.py                # start UI
alembic upgrade head                   # run migrations
```

Env: `DATABASE_URL`, `SECRET_KEY`, `OPENAI_API_KEY`, `APP_ENV` (dev/prod).

## Layout

| Path | Role |
|---|---|
| `app/main.py` | FastAPI entry point (lifespan, /health, /) |
| `app/config.py` | Settings (pydantic-settings, reads .env) |
| `app/database.py` | SQLAlchemy engine, Base, get_db |
| `app/middleware.py` | Global middleware, 422→400 handler |
| `app/logging_config.py` | JSON structured logging |
| `app/models/` | User, Agent, AgentConfig, AgentLog, AuditLog, AgentTemplate |
| `ui/app.py` | Streamlit UI entry point |
| `alembic/` | Alembic migrations |
| `tests/` | pytest + fixtures (conftest.py) |
| `docker-compose.yml` | Local dev (PostgreSQL + API + UI) |

## Architecture

```
Streamlit UI ──REST──→ FastAPI ──→ PostgreSQL
                         │
                         → AgentExecutor → CrewAI + LangChain → OpenAI
```

**Hard rules:**
- Streamlit talks REST only — never touches DB or CrewAI directly.
- FastAPI is stateless — no sessions or agent memory in-process.
- Single OpenAI key from env; never store per-agent keys.
- Agent runs are async (background task, status in DB).
- Synthetic patient data only until privacy review; mask PHI before OpenAI calls.
- DPDP Act 2025 compliance: consent, retention, 72-hour breach reporting.

## Conventions

- **Error codes:** 401 (bad token), 403 (wrong role/owner), 404 (not found), 400 (invalid config — 422 remapped), 503 (LLM failure), 500 (DB error).
- **Auth:** OAuth2/JWT, RBAC (admin / user roles).
- **Data model deviations from LLD:** `Agent.domain`, `Agent.status` added; `AgentConfig.crewai_config` added; `AgentTemplate` and `AgentLog` written before execution.
- **Dev mode:** auto-create tables on startup; production uses Alembic only.
- **Tests:** deterministic, no network, use mocks/fixtures; `python -m pytest -v 2>&1`.

## Repo map

```
app/          # FastAPI backend (main, config, database, middleware, models/)
ui/           # Streamlit frontend (app.py)
tests/        # pytest (conftest.py, test_*.py)
alembic/      # migrations (env.py, versions/)
docker-compose.yml  # local dev stack
Dockerfile        # API image
```
