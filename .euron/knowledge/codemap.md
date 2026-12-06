# Code map: AgentForge

Built by Euron Code on 2026-12-06 23:26 from 89 files (57 source, 20 test). Local analysis, no model call. Rebuilt automatically when the code moves on.

Stack: Python, FastAPI, pytest, SQLAlchemy, Streamlit, LangChain, Docker, Docker Compose

## Commands
- `pip install -r requirements.txt`
- `python -m pytest`

## Layout
```
.euron/  (9 files)
alembic/  (3 files)
app/  (34 files)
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
  templates/
  ... 1 more
internal/  (20 files)
  design_evolution/
  explain_codebase/
  Infra_design_evolution/
  QnA/
tests/  (20 files)
ui/  (2 files)
alembic.ini
CLAUDE.md
docker-compose.yml
Dockerfile
EURON.md
PLAN.md
README.md
...
```

Entry points: app/main.py, ui/app.py

## HTTP routes
- GET /health  (app/main.py)
- GET /  (app/main.py)
- GET /  (app/routers/agents.py)
- POST /  (app/routers/agents.py)
- GET /{agent_id}/  (app/routers/agents.py)
- PUT /{agent_id}/  (app/routers/agents.py)
- DELETE /{agent_id}/  (app/routers/agents.py)
- POST /{agent_id}/deploy  (app/routers/agents.py)
- POST /{agent_id}/run  (app/routers/agents.py)
- GET /{agent_id}/runs/  (app/routers/agents.py)
- GET /{agent_id}/runs/{run_id}/  (app/routers/agents.py)
- POST /register  (app/routers/auth.py)
- POST /login  (app/routers/auth.py)
- GET /  (app/routers/library.py)
- GET /{template_id}/  (app/routers/library.py)
- GET /{template_id}/export  (app/routers/library.py)
- POST /import  (app/routers/library.py)
- GET /me  (app/routers/users.py)
- PUT /me  (app/routers/users.py)

## Environment variables read by the code (names only)
`OPENAI_API_KEY`, `APP_ENV`, `DATABASE_URL`, `SECRET_KEY`

## Config and CI
- `Dockerfile`
- `docker-compose.yml`
- `requirements.txt`

## Tests (20 files)
- `tests/__init__.py`
- `tests/conftest.py`
- `tests/test_admin_users.py`
- `tests/test_agent_executor.py`
- `tests/test_agent_library.py`
- `tests/test_agents_crud.py`
- `tests/test_agents_deploy.py`
- `tests/test_agents_logs.py`
- `tests/test_agents_run.py`
- `tests/test_app.py`
- `tests/test_auth_endpoints.py`
- `tests/test_auth_manager.py`
- `tests/test_finance_templates.py`
- `tests/test_healthcare_templates.py`
- `tests/test_library_api.py`
- `tests/test_library_import_export.py`
- `tests/test_openai_client.py`
- `tests/test_profile.py`
- `tests/test_rbac.py`
- `tests/test_tools.py`

## Source files (37 of 37 indexed)
- `app/__init__.py` (4 lines): AgentForge — FastAPI Backend
- `app/auth_manager.py` (297 lines): AgentForge — Authentication Manager [AuthManager]
- `app/config.py` (40 lines): AgentForge — Application Configuration [Settings]
- `app/database.py` (32 lines): AgentForge — Database Connection [Base, get_db]
- `app/logging_config.py` (54 lines): AgentForge — JSON Structured Logging [JsonFormatter, setup_logging]
- `app/main.py` (81 lines): AgentForge — FastAPI Application Entry Point [seed_builtin_templates, lifespan, health_check, root]
- `app/middleware.py` (61 lines): AgentForge — Global Middleware & Error Handling [setup_middleware]
- `app/models/__init__.py` (22 lines): AgentForge — Models Package
- `app/models/agent.py` (31 lines): AgentForge — Agent Model [Agent]
- `app/models/agent_config.py` (27 lines): AgentForge — AgentConfig Model [AgentConfig]
- `app/models/agent_log.py` (30 lines): AgentForge — AgentLog Model [AgentLog]
- `app/models/agent_template.py` (27 lines): AgentForge — AgentTemplate Model [AgentTemplate]
- `app/models/audit_log.py` (27 lines): AgentForge — AuditLog Model [AuditLog]
- `app/models/user.py` (33 lines): AgentForge — User Model [User]
- `app/routers/__init__.py` (8 lines): AgentForge — API Routers Package"""
- `app/routers/agents.py` (467 lines): AgentForge — Agent CRUD Router [list_agents, create_agent, get_agent, update_agent, delete_agent, deploy_agent, run_agent, list_runs]
- `app/routers/auth.py` (103 lines): AgentForge — Auth Router [register, login]
- `app/routers/library.py` (180 lines): AgentForge — Agent Library Router (P5-2, P5-5) [get_library, list_templates, get_template, export_template, import_template]
- `app/routers/users.py` (112 lines): AgentForge — Users Router [get_my_profile, update_my_profile, list_users]
- `app/schemas/__init__.py` (44 lines): AgentForge — Pydantic Schemas Package"""
- `app/schemas/agent.py` (71 lines): AgentForge — Agent CRUD Schemas [AgentConfigInput, CreateAgent, UpdateAgent, AgentResponse, AgentListResponse, DeployResponse, ErrorResponse]
- `app/schemas/agent_executor.py` (54 lines): AgentForge — Agent Execution Schemas [AgentRunRequest, AgentRunResponse, AgentRunStatus, AgentRunListResponse, AgentConfigSchema]
- `app/schemas/auth.py` (73 lines): AgentForge — Auth Schemas [RegisterRequest, RegisterResponse, LoginRequest, TokenResponse, ProfileResponse, ProfileUpdateRequest, UserListResponse]
- `app/schemas/library.py` (49 lines): AgentForge — Agent Library Schemas (P5-2, P5-5) [TemplateResponse, TemplateListResponse, TemplateExport, TemplateImportResponse]
- `app/services/__init__.py` (25 lines): AgentForge — Services Package
- `app/services/agent_executor.py` (313 lines): AgentForge — AgentExecutor Service [BaseAgentExecutor, AgentExecutor, FakeAgentExecutor, MockAgentExecutor]
- `app/services/agent_library.py` (239 lines): AgentForge — AgentLibrary Service (P5-1) [AgentForgeAgentLibrary, BaseAgentExecutorSubstitute]
- `app/services/openai_client.py` (168 lines): AgentForge — OpenAI API Client [OpenAIClient]
- `app/templates/__init__.py` (37 lines): AgentForge — Built-in Agent Templates Package
- `app/templates/finance.py` (297 lines): AgentForge — Built-in Finance Agent Templates (P5-3) [seed_finance_templates]
- `app/templates/healthcare.py` (253 lines): AgentForge — Built-in Healthcare Agent Templates (P5-4) [seed_healthcare_templates]
- `app/tools/__init__.py` (24 lines): AgentForge — LangChain Tool Scaffolding
- `app/tools/base_tool.py` (63 lines): AgentForge — BaseTool [AgentForgeBaseTool]
- `app/tools/registry.py` (145 lines): AgentForge — Tool Registry [ToolRegistry]
- `alembic/env.py` (89 lines): [run_migrations_offline, run_migrations_online]
- `ui/__init__.py` (7 lines): AgentForge — Streamlit Frontend
- `ui/app.py` (15 lines): AgentForge — Streamlit UI Entry Point
