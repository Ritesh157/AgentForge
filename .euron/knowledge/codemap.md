# Code map: AgentForge

Built by Euron Code on 2026-12-01 01:02 from 31 files (19 source, 3 test). Local analysis, no model call. Rebuilt automatically when the code moves on.

Stack: Python, FastAPI, pytest, SQLAlchemy, Streamlit, LangChain, Docker, Docker Compose

## Commands
- `pip install -r requirements.txt`
- `python -m pytest`

## Layout
```
.euron/  (9 files)
alembic/  (3 files)
app/  (13 files)
  __init__.py
  config.py
  database.py
  logging_config.py
  main.py
  middleware.py
  models/
tests/  (3 files)
ui/  (2 files)
alembic.ini
CLAUDE.md
docker-compose.yml
Dockerfile
EURON.md
PLAN.md
README.md
requirements.txt
SKILL.md
TASKS.md
```

Entry points: app/main.py, ui/app.py

## HTTP routes
- GET /health  (app/main.py)
- GET /  (app/main.py)

## Environment variables read by the code (names only)
`APP_ENV`, `DATABASE_URL`, `SECRET_KEY`

## Config and CI
- `Dockerfile`
- `docker-compose.yml`
- `requirements.txt`

## Tests (3 files)
- `tests/__init__.py`
- `tests/conftest.py`
- `tests/test_app.py`

## Source files (16 of 16 indexed)
- `app/__init__.py` (4 lines): AgentForge — FastAPI Backend
- `app/config.py` (40 lines): AgentForge — Application Configuration [Settings]
- `app/database.py` (32 lines): AgentForge — Database Connection [Base, get_db]
- `app/logging_config.py` (54 lines): AgentForge — JSON Structured Logging [JsonFormatter, setup_logging]
- `app/main.py` (58 lines): AgentForge — FastAPI Application Entry Point [lifespan, health_check, root]
- `app/middleware.py` (61 lines): AgentForge — Global Middleware & Error Handling [setup_middleware]
- `app/models/__init__.py` (22 lines): AgentForge — Models Package
- `app/models/agent.py` (31 lines): AgentForge — Agent Model [Agent]
- `app/models/agent_config.py` (28 lines): AgentForge — AgentConfig Model [AgentConfig]
- `app/models/agent_log.py` (29 lines): AgentForge — AgentLog Model [AgentLog]
- `app/models/agent_template.py` (28 lines): AgentForge — AgentTemplate Model [AgentTemplate]
- `app/models/audit_log.py` (27 lines): AgentForge — AuditLog Model [AuditLog]
- `app/models/user.py` (34 lines): AgentForge — User Model [User]
- `alembic/env.py` (89 lines): [run_migrations_offline, run_migrations_online]
- `ui/__init__.py` (7 lines): AgentForge — Streamlit Frontend
- `ui/app.py` (15 lines): AgentForge — Streamlit UI Entry Point
