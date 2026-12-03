# Code map: AgentForge

Built by Euron Code on 2026-12-03 21:40 from 63 files (39 source, 10 test). Local analysis, no model call. Rebuilt automatically when the code moves on.

Stack: Python, FastAPI, pytest, SQLAlchemy, Streamlit, LangChain, Docker, Docker Compose

## Commands
- `pip install -r requirements.txt`
- `python -m pytest`

## Layout
```
.euron/  (9 files)
alembic/  (3 files)
app/  (26 files)
  __init__.py
  auth_manager.py
  config.py
  database.py
  logging_config.py
  main.py
  middleware.py
  models/
  routers/
  schemas/
  services/
  tools/
internal/  (12 files)
  design_evolution/
  explain_codebase/
  Infra_design_evolution/
  QnA/
tests/  (10 files)
ui/  (2 files)
alembic.ini
CLAUDE.md
docker-compose.yml
Dockerfile
EURON.md
PLAN.md
README.md
requirements.txt
...
```

Entry points: app/main.py, ui/app.py

## HTTP routes
- GET /health  (app/main.py)
- GET /  (app/main.py)
- POST /register  (app/routers/auth.py)
- POST /login  (app/routers/auth.py)
- GET /me  (app/routers/users.py)
- PUT /me  (app/routers/users.py)

## Environment variables read by the code (names only)
`OPENAI_API_KEY`, `APP_ENV`, `DATABASE_URL`, `SECRET_KEY`

## Config and CI
- `Dockerfile`
- `docker-compose.yml`
- `requirements.txt`

## Tests (10 files)
- `tests/__init__.py`
- `tests/conftest.py`
- `tests/test_agent_executor.py`
- `tests/test_app.py`
- `tests/test_auth_endpoints.py`
- `tests/test_auth_manager.py`
- `tests/test_openai_client.py`
- `tests/test_profile.py`
- `tests/test_rbac.py`
- `tests/test_tools.py`

## Source files (29 of 29 indexed)
- `app/__init__.py` (4 lines): AgentForge — FastAPI Backend
- `app/auth_manager.py` (258 lines): AgentForge — Authentication Manager [AuthManager]
- `app/config.py` (40 lines): AgentForge — Application Configuration [Settings]
- `app/database.py` (32 lines): AgentForge — Database Connection [Base, get_db]
- `app/logging_config.py` (54 lines): AgentForge — JSON Structured Logging [JsonFormatter, setup_logging]
- `app/main.py` (64 lines): AgentForge — FastAPI Application Entry Point [lifespan, health_check, root]
- `app/middleware.py` (61 lines): AgentForge — Global Middleware & Error Handling [setup_middleware]
- `app/models/__init__.py` (22 lines): AgentForge — Models Package
- `app/models/agent.py` (31 lines): AgentForge — Agent Model [Agent]
- `app/models/agent_config.py` (27 lines): AgentForge — AgentConfig Model [AgentConfig]
- `app/models/agent_log.py` (29 lines): AgentForge — AgentLog Model [AgentLog]
- `app/models/agent_template.py` (27 lines): AgentForge — AgentTemplate Model [AgentTemplate]
- `app/models/audit_log.py` (27 lines): AgentForge — AuditLog Model [AuditLog]
- `app/models/user.py` (33 lines): AgentForge — User Model [User]
- `app/routers/__init__.py` (6 lines): AgentForge — API Routers Package"""
- `app/routers/auth.py` (103 lines): AgentForge — Auth Router [register, login]
- `app/routers/users.py` (98 lines): AgentForge — Users Router [get_my_profile, update_my_profile]
- `app/schemas/__init__.py` (30 lines): AgentForge — Pydantic Schemas Package"""
- `app/schemas/agent_executor.py` (47 lines): AgentForge — Agent Execution Schemas [AgentRunRequest, AgentRunResponse, AgentRunStatus, AgentConfigSchema]
- `app/schemas/auth.py` (66 lines): AgentForge — Auth Schemas [RegisterRequest, RegisterResponse, LoginRequest, TokenResponse, ProfileResponse, ProfileUpdateRequest]
- `app/services/__init__.py` (21 lines): AgentForge — Services Package
- `app/services/agent_executor.py` (313 lines): AgentForge — AgentExecutor Service [BaseAgentExecutor, AgentExecutor, FakeAgentExecutor, MockAgentExecutor]
- `app/services/openai_client.py` (168 lines): AgentForge — OpenAI API Client [OpenAIClient]
- `app/tools/__init__.py` (24 lines): AgentForge — LangChain Tool Scaffolding
- `app/tools/base_tool.py` (63 lines): AgentForge — BaseTool [AgentForgeBaseTool]
- `app/tools/registry.py` (145 lines): AgentForge — Tool Registry [ToolRegistry]
- `alembic/env.py` (89 lines): [run_migrations_offline, run_migrations_online]
- `ui/__init__.py` (7 lines): AgentForge — Streamlit Frontend
- `ui/app.py` (15 lines): AgentForge — Streamlit UI Entry Point
