# Code map: AgentForge

Built by Euron Code on 2026-12-13 06:44 from 140 files (96 source, 38 test). Local analysis, no model call. Rebuilt automatically when the code moves on.

Stack: Python, FastAPI, pytest, SQLAlchemy, Streamlit, LangChain, Docker, Docker Compose

## Commands
- `pip install -r requirements.txt`
- `python -m pytest`

## Layout
```
.euron/  (9 files)
alembic/  (3 files)
app/  (46 files)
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
  skills/
  ... 2 more
internal/  (32 files)
  design_evolution/
  explain_codebase/
  Infra_design_evolution/
  QnA/
tests/  (38 files)
ui/  (11 files)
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
- GET /ready  (app/main.py)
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
- POST /retention/purge  (app/routers/compliance.py)
- POST /breaches  (app/routers/compliance.py)
- GET /breaches  (app/routers/compliance.py)
- GET /breaches/{breach_id}  (app/routers/compliance.py)
- POST /breaches/{breach_id}/close  (app/routers/compliance.py)
- GET /  (app/routers/library.py)
- GET /{template_id}/  (app/routers/library.py)
- GET /{template_id}/export  (app/routers/library.py)
- POST /import  (app/routers/library.py)
- GET /me  (app/routers/users.py)
- PUT /me  (app/routers/users.py)

## Environment variables read by the code (names only)
`OPENAI_API_KEY`, `API_BASE_URL`, `APP_ENV`, `DATABASE_URL`, `SECRET_KEY`, `TEST_POSTGRES_URL`

## Config and CI
- `Dockerfile`
- `docker-compose.yml`
- `requirements.txt`

## Tests (38 files)
- `tests/__init__.py`
- `tests/conftest.py`
- `tests/test_admin_users.py`
- `tests/test_agent_executor.py`
- `tests/test_agent_library.py`
- `tests/test_agent_log_hardening.py`
- `tests/test_agents_crud.py`
- `tests/test_agents_deploy.py`
- `tests/test_agents_logs.py`
- `tests/test_agents_run.py`
- `tests/test_api_endpoints.py`
- `tests/test_app.py`
- `tests/test_audit_log.py`
- `tests/test_auth_endpoints.py`
- `tests/test_auth_manager.py`
- `tests/test_dpdp_compliance.py`
- `tests/test_finance_skills.py`
- `tests/test_finance_templates.py`
- `tests/test_general_skills.py`
- `tests/test_healthcare_skills.py`
- `tests/test_healthcare_templates.py`
- `tests/test_integration_flow.py`
- `tests/test_library_api.py`
- `tests/test_library_import_export.py`
- `tests/test_models.py`
- ... 13 more

## Source files (58 of 58 indexed)
- `app/__init__.py` (4 lines): AgentForge — FastAPI Backend
- `app/auth_manager.py` (297 lines): AgentForge — Authentication Manager [AuthManager]
- `app/config.py` (47 lines): AgentForge — Application Configuration [Settings]
- `app/database.py` (32 lines): AgentForge — Database Connection [Base, get_db]
- `app/logging_config.py` (54 lines): AgentForge — JSON Structured Logging [JsonFormatter, setup_logging]
- `app/main.py` (135 lines): AgentForge — FastAPI Application Entry Point [seed_builtin_templates, register_builtin_skills, lifespan, health_check, readiness_check, root]
- `app/middleware.py` (61 lines): AgentForge — Global Middleware & Error Handling [setup_middleware]
- `app/models/__init__.py` (24 lines): AgentForge — Models Package
- `app/models/agent.py` (31 lines): AgentForge — Agent Model [Agent]
- `app/models/agent_config.py` (27 lines): AgentForge — AgentConfig Model [AgentConfig]
- `app/models/agent_log.py` (35 lines): AgentForge — AgentLog Model [AgentLog]
- `app/models/agent_template.py` (27 lines): AgentForge — AgentTemplate Model [AgentTemplate]
- `app/models/audit_log.py` (27 lines): AgentForge — AuditLog Model [AuditLog]
- `app/models/breach_report.py` (40 lines): AgentForge — BreachReport Model (P8-4, DPDP Act 2025) [BreachReport]
- `app/models/user.py` (37 lines): AgentForge — User Model [User]
- `app/routers/__init__.py` (8 lines): AgentForge — API Routers Package"""
- `app/routers/agents.py` (581 lines): AgentForge — Agent CRUD Router [list_agents, create_agent, get_agent, update_agent, delete_agent, deploy_agent, run_agent, list_runs]
- `app/routers/auth.py` (143 lines): AgentForge — Auth Router [register, login]
- `app/routers/compliance.py` (233 lines): AgentForge — Compliance Router (P8-4, DPDP Act 2025) [retention_purge, create_breach, list_breaches, get_breach, close_breach]
- `app/routers/library.py` (190 lines): AgentForge — Agent Library Router (P5-2, P5-5) [get_library, list_templates, get_template, export_template, import_template]
- `app/routers/users.py` (143 lines): AgentForge — Users Router [get_my_profile, update_my_profile, list_users]
- `app/schemas/__init__.py` (58 lines): AgentForge — Pydantic Schemas Package"""
- `app/schemas/agent.py` (71 lines): AgentForge — Agent CRUD Schemas [AgentConfigInput, CreateAgent, UpdateAgent, AgentResponse, AgentListResponse, DeployResponse, ErrorResponse]
- `app/schemas/agent_executor.py` (54 lines): AgentForge — Agent Execution Schemas [AgentRunRequest, AgentRunResponse, AgentRunStatus, AgentRunListResponse, AgentConfigSchema]
- `app/schemas/auth.py` (85 lines): AgentForge — Auth Schemas [RegisterRequest, RegisterResponse, LoginRequest, TokenResponse, ProfileResponse, ProfileUpdateRequest, UserListResponse]
- `app/schemas/compliance.py` (94 lines): AgentForge — DPDP Compliance Schemas (P8-4) [ConsentUpdate, RetentionPurgeRequest, RetentionPurgeResponse, BreachReportCreate, BreachReportResponse, BreachReportListResponse, BreachCloseRequest]
- `app/schemas/library.py` (49 lines): AgentForge — Agent Library Schemas (P5-2, P5-5) [TemplateResponse, TemplateListResponse, TemplateExport, TemplateImportResponse]
- `app/services/__init__.py` (25 lines): AgentForge — Services Package
- `app/services/agent_executor.py` (328 lines): AgentForge — AgentExecutor Service [BaseAgentExecutor, AgentExecutor, FakeAgentExecutor, MockAgentExecutor]
- `app/services/agent_library.py` (239 lines): AgentForge — AgentLibrary Service (P5-1) [AgentForgeAgentLibrary, BaseAgentExecutorSubstitute]
- `app/services/audit.py` (62 lines): AgentForge — Audit Service (P8-1) [record_audit]
- `app/services/dpdp.py` (145 lines): AgentForge — DPDP Act 2025 Compliance Service (P8-4) [breach_report_deadline, purge_expired_data, report_breach]
- `app/services/openai_client.py` (168 lines): AgentForge — OpenAI API Client [OpenAIClient]
- `app/services/phi_masking.py` (185 lines): AgentForge — PHI Masking Pipeline (P6-1) [PHIMaskingResult, PHIMasker, mask_phi, restore_phi]
- `app/skills/__init__.py` (92 lines): AgentForge — Domain Skills (Phase 6)
- `app/skills/base_skill.py` (120 lines): AgentForge — BaseSkill [BaseSkill]
- `app/skills/finance.py` (468 lines): AgentForge — Finance Skills (P6-2) [PortfolioAnalysisSkill, RiskAssessmentSkill, FinancialReportingSkill, MarketResearchSkill, register_finance_skills]
- `app/skills/general.py` (568 lines): AgentForge — General Skills (P6-4) [DocumentQASkill, DataExtractionSkill, ReportGenerationSkill, WebSearchSkill, register_general_skills]
- `app/skills/healthcare.py` (575 lines): AgentForge — Healthcare Skills (P6-3) [ClinicalSummarizationSkill, DrugInteractionCheckSkill, DiagnosticAssistSkill, register_healthcare_skills]
- `app/skills/registry.py` (319 lines): AgentForge — Skill Version Registry (P6-5) [SkillVersionMismatch, parse_tool_pin, skill_class_name, skill_class_version, SkillRegistry]
- `app/templates/__init__.py` (37 lines): AgentForge — Built-in Agent Templates Package
- `app/templates/finance.py` (297 lines): AgentForge — Built-in Finance Agent Templates (P5-3) [seed_finance_templates]
- `app/templates/healthcare.py` (253 lines): AgentForge — Built-in Healthcare Agent Templates (P5-4) [seed_healthcare_templates]
- `app/tools/__init__.py` (24 lines): AgentForge — LangChain Tool Scaffolding
- `app/tools/base_tool.py` (63 lines): AgentForge — BaseTool [AgentForgeBaseTool]
- `app/tools/registry.py` (145 lines): AgentForge — Tool Registry [ToolRegistry]
- `alembic/env.py` (89 lines): [run_migrations_offline, run_migrations_online]
- `ui/__init__.py` (7 lines): AgentForge — Streamlit Frontend
- `ui/api_client.py` (232 lines): AgentForge — Streamlit REST Client Wrapper [APIError, AuthError, NotFoundError, ValidationError, ServerError, APIClient]
- `ui/app.py` (106 lines): AgentForge — Streamlit UI Entry Point (P7-1..P7-6) [render_sidebar_auth]
- `ui/navigation.py` (54 lines): AgentForge — Streamlit Navigation [visible_pages, render_navigation]
- `ui/session.py` (60 lines): AgentForge — Streamlit Session State Helpers [init_session_state, login, logout, is_authenticated, has_role, get_client]
- `ui/pages/__init__.py` (7 lines): AgentForge — Streamlit Page Modules
- `ui/pages/auth.py` (163 lines): AgentForge — Login / Register Page Logic (P7-2) [validate_login, validate_register, login_user, register_user, logout_user, render_login_page, render_register_page]
- `ui/pages/builder.py` (424 lines): AgentForge — Agent Builder Wizard (P7-3) [next_step, previous_step, set_step, fetch_templates, template_options, get_template_by_id, base_config_from_template, parse_temperature]
- `ui/pages/library.py` (232 lines): AgentForge — Agent Library UI (P7-4) [fetch_templates, search_templates, template_categories, validate_import_payload, import_template, export_template, template_details_lines, render_library_page]
- `ui/pages/management.py` (370 lines): AgentForge — Agent Management UI (P7-5) [fetch_agents, search_agents, agent_details_lines, fetch_runs, fetch_run, run_agent, poll_run, deploy_agent]
- `ui/pages/profile.py` (251 lines): AgentForge — User Profile & Admin Panel UI (P7-6) [fetch_profile, validate_profile_update, build_update_fields, update_profile, fetch_users, search_users, profile_details_lines, users_table_rows]
