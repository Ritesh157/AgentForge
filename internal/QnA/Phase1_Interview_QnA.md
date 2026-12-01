# Phase 1 — Interview Q&A

> All Phase 1 questions and answers. Covers architecture decisions, implementation details, and trade-offs for every component built in this phase.

---

## General & Architecture

**Q: What is AgentForge and what does it do?**

A: AgentForge is an enterprise platform that lets companies build, deploy, and manage custom AI agents — special-purpose virtual assistants — for domains like finance and healthcare. Think of it as a factory where non-technical users can create AI agents with pre-built templates and custom configurations.

**Q: What's the high-level architecture?**

A: Three-layer architecture:
- **Frontend**: Streamlit UI that users interact with in their browser
- **Backend**: FastAPI REST API that handles business logic and authentication
- **Database**: PostgreSQL for all persistent data

The UI talks to the API only through REST calls — it never touches the database directly. The API is stateless and connects to PostgreSQL for data storage.

**Q: Why did you choose these technologies?**

A:
- **FastAPI**: Python-native, auto-generates OpenAPI docs, built-in dependency injection, great for async
- **SQLAlchemy**: Python's most mature ORM, works well with FastAPI, supports Alembic migrations
- **PostgreSQL**: ACID-compliant, great JSONB support for flexible agent configs, ARRAY type for user roles
- **Streamlit**: Fast for building data/ML apps in Python, perfect for our target audience
- **CrewAI + LangChain**: Best-in-class agent orchestration frameworks
- **Docker Compose**: One-command local development, easy onboarding for new developers

**Q: How does the data flow in the system?**

A: User opens browser → Streamlit UI → REST call to FastAPI → SQLAlchemy → PostgreSQL. Responses flow back the same way. When an agent runs, the API also calls OpenAI's API and logs the result to PostgreSQL.

---

## Configuration (config.py)

**Q: How does configuration work in this project?**

A: We use `pydantic-settings` which automatically reads environment variables from a `.env` file. The `Settings` class defines all configuration with types and defaults:
- `DATABASE_URL` — PostgreSQL connection string
- `SECRET_KEY` — for JWT tokens
- `OPENAI_API_KEY` — for LLM calls
- `APP_ENV` — "development" or "production"

Every other module imports this single `settings` object.

**Q: Why pydantic-settings instead of just `os.environ`?**

A: Three reasons:
1. **Type safety** — values are converted to proper types (int, str, etc.) at startup, not at runtime
2. **Validation** — pydantic validates the values and fails fast if something's wrong
3. **Single source** — one `Settings` class, one `.env` file, one imported `settings` object everywhere

**Q: How are secrets handled?**

A: The `.env` file contains all secrets and is in `.gitignore`. In production, secrets come from environment variables set by the deployment platform (Docker, Kubernetes, cloud provider). We never hard-code secrets in code.

**Q: What's the difference between development and production config?**

A: In development, we use a local PostgreSQL with a simple password. In production, the `DATABASE_URL` points to a managed database, `SECRET_KEY` is a cryptographically random string, and `APP_ENV` is set to "production" which disables auto-creating tables.

---

## Database (database.py)

**Q: How does database connectivity work?**

A: `database.py` creates three things:
1. An **engine** — the connection pool to PostgreSQL, created from `DATABASE_URL`
2. A **SessionLocal** factory — creates new database sessions on demand
3. A **Base** class — the declarative base that all models inherit from

The `get_db()` function is a FastAPI dependency that yields a session and closes it automatically after the request completes.

**Q: What's the difference between engine, session, and Base?**

A:
- **Engine**: The connection pool. One per application. Manages the physical connection to PostgreSQL.
- **Session**: A single unit of work. Created per request. Used to query and save data. Closed after each request.
- **Base**: The parent class for all models. Its `metadata` collects all table definitions so we can create all tables at once.

**Q: Why use SQLAlchemy instead of raw SQL?**

A: Three reasons:
1. **Security**: ORM prevents SQL injection by parameterizing all queries
2. **Maintainability**: Python code instead of SQL strings scattered throughout the codebase
3. **Alembic integration**: SQLAlchemy's metadata is required for Alembic's auto-migration feature

**Q: What happens if the database is unreachable at startup?**

A: In development mode, `main.py` catches the `OperationalError` and logs a warning but doesn't crash. The app starts anyway — it will fail only when someone tries to access data. In production, we use Alembic migrations explicitly and fail fast.

---

## Data Models

**Q: How many tables do you have and what do they store?**

A: Six tables:

| Table | Purpose |
|---|---|
| `users` | Registered users with roles (admin/user) |
| `agents` | AI agents owned by users |
| `agent_configs` | Per-agent settings (LLM params, tools) |
| `agent_logs` | Run history for each agent |
| `audit_logs` | User actions for security/compliance |
| `agent_templates` | Reusable agent blueprints |

**Q: Why are User and Agent related?**

A: Each agent has an `owner_id` foreign key to the `users` table. This is ownership — users can only manage their own agents. The relationship uses `cascade="all, delete-orphan"` so deleting a user also deletes all their agents.

**Q: What's special about the User model's roles?**

A: We use PostgreSQL's `ARRAY` type for roles — it's a list of strings stored in one column. For example, `['admin', 'user']`. This is more efficient than a separate roles table for our use case where each user has only a few roles.

**Q: Why is AgentConfig a separate table instead of part of Agent?**

A: Three reasons:
1. **Flexibility**: Config can change independently of the agent's metadata
2. **JSONB columns**: Config stores complex JSON (LLM params, tool lists, CrewAI settings) which is expensive to query — keeping it separate lets us join only when needed
3. **1:1 relationship**: One config per agent, enforced by `unique=True` on `agent_id`

**Q: What's in AgentConfig's JSONB columns?**

A:
- `llm_params`: temperature, max_tokens, model name — standard LLM settings
- `tools`: list of enabled tool names the agent can use
- `crewai_config`: CrewAI-specific settings like roles, tasks, and process type

**Q: What's the difference between AgentLog and AuditLog?**

A: `AgentLog` tracks agent runs — what input was given, what output was produced, and whether it succeeded. `AuditLog` tracks user actions — who created/deleted/deployed what, for security and compliance. They track completely different things.

**Q: What is AgentTemplate used for?**

A: Templates are pre-configured agent blueprints. When a user wants to create an agent, they can pick a template (e.g., "Clinical Summarizer" for healthcare) and the system clones its config. `is_official` distinguishes between maintainer-provided templates and user-contributed ones.

**Q: Why use string IDs instead of auto-incrementing integers?**

A: We use UUIDs (universally unique identifiers) stored as strings. This gives us:
1. **No coordination needed**: IDs can be generated client-side, no database round-trip
2. **Security**: IDs aren't sequential, so you can't guess other users' IDs
3. **Distributed-friendly**: Important if we add multiple database nodes later

**Q: What's the relationship between Agent and AgentConfig?**

A: One-to-one. `AgentConfig.agent_id` is a foreign key to `Agent.id` with `unique=True`. The SQLAlchemy relationship uses `uselist=False` so `agent.config` returns a single object, not a list. `cascade="all, delete-orphan"` means deleting an agent also deletes its config.

**Q: What does `server_default` do in the models?**

A: It sets the default value at the database level, not just in Python. For example, `server_default="{}"` on JSONB columns means even if Python code forgets to set a value, PostgreSQL will use an empty JSON object. This prevents null values at the database level.

**Q: What's the purpose of `comment` on columns?**

A: It's inline documentation in the database itself. If someone queries the database schema directly (e.g., with `psql \d`), they'll see explanations like "e.g. healthcare, finance" on the domain column. It's especially useful for JSONB columns where the structure isn't obvious.

---

## Logging (logging_config.py)

**Q: Why use JSON structured logging instead of regular text logs?**

A: Three reasons:
1. **Searchability**: JSON fields can be filtered and searched by tools like ELK Stack or CloudWatch
2. **Consistency**: Every log line has the same structure — level, timestamp, logger name, message
3. **Docker-native**: Docker captures stdout as logs. JSON on stdout works perfectly with Docker's log drivers.

**Q: What does a log line look like?**

A:
```json
{"level": "INFO", "ts": "2025-01-01T00:00:00+00:00", "logger": "agentforge.main", "msg": "Database tables ready (development mode)"}
```

For errors, an `exc` field contains the full stack trace.

**Q: How do you log exceptions?**

A: The `JsonFormatter` checks `record.exc_info`. If an exception exists, it adds an `exc` field with the formatted stack trace. The `handle_unhandled_exception` middleware calls `logger.error()` with `exc_info=True`.

**Q: Why silence uvicorn and sqlalchemy loggers?**

A: They're very verbose. Uvicorn logs every request at INFO level. SQLAlchemy logs every SQL query. In production, this creates noise. We set them to WARNING level so only errors show up.

**Q: What logger name does the app use?**

A: `agentforge` — all our loggers are children of this. For example, `agentforge.main`, `agentforge.middleware`. This lets us configure the entire app's logging with one call.

---

## Middleware (middleware.py)

**Q: What is middleware and why do you need it?**

A: Middleware is code that runs on every HTTP request before it reaches the route handler. It's like a security guard that checks every visitor before they enter. We use it for CORS, error handling, and request validation.

**Q: What is CORS and why do you need it?**

A: CORS (Cross-Origin Resource Sharing) is a browser security feature. Since Streamlit runs on port 8501 and FastAPI on port 8000, the browser sees them as different origins. CORS tells the browser "it's OK for localhost:8501 to make requests to localhost:8000."

**Q: Why remap 422 to 400?**

A: FastAPI returns 422 (Unprocessable Entity) for validation errors by default. The HTTP spec says 400 (Bad Request) is more appropriate for invalid input. Our LLD (Low-Level Design) document requires 400, so we remap it.

**Q: What happens when an unhandled exception occurs?**

A: The `handle_unhandled_exception` handler catches any exception that wasn't handled by route code. It logs the full error with stack trace (for engineers) and returns a generic "Internal Server Error" message to the client (so no internal details leak).

**Q: How do you ensure errors don't expose internal details?**

A: Every error handler returns a minimal JSON response. The `detail` field contains a generic message. Full error details go only to the structured logs, which are not accessible to end users.

---

## FastAPI Entry Point (main.py)

**Q: What is the lifespan function?**

A: It's FastAPI's way of running startup and shutdown code. The code before `yield` runs on startup, after `yield` runs on shutdown. We use it to:
1. Set up JSON logging
2. Create database tables (dev mode only)
3. Handle database connection errors gracefully

**Q: Why `asynccontextmanager` for lifespan?**

A: FastAPI requires the lifespan to be an async context manager. It manages the application lifecycle — startup, running, and shutdown. It's the modern replacement for deprecated `@app.on_event("startup")`.

**Q: What happens in development vs production on startup?**

A: Development: `Base.metadata.create_all()` auto-creates all tables from the models. Production: we skip this and use Alembic migrations (`alembic upgrade head`) for controlled, versioned schema changes.

**Q: What are the health check endpoints?**

A:
- `GET /health` — returns `{"status": "ok"}` for liveness probes (used by Docker/orchestrators)
- `GET /` — returns API info and docs link

**Q: What is OpenAPI/Swagger and how does FastAPI provide it?**

A: FastAPI automatically generates OpenAPI documentation from route decorators and type hints. It's available at `/docs` (Swagger UI) and `/redoc` (ReDoc) — interactive API documentation where you can test endpoints directly in the browser.

---

## Alembic Migrations

**Q: What is Alembic and why do you need it?**

A: Alembic is the migration tool for SQLAlchemy, similar to how `git` tracks code changes. It tracks database schema changes as numbered migration files. Instead of manually altering tables, you write migrations and apply them in order.

**Q: How does Alembic know about your models?**

A: `alembic/env.py` does two things:
1. `sys.path.insert()` — adds project root to Python path so `app` is importable
2. `from app.models import *` — imports all models so Alembic's autogenerate sees all table definitions

**Q: What is `sys.path.insert()` in env.py?**

A: Alembic runs from the `alembic/` directory, but our models are in `app/`. Adding the project root to `sys.path` lets Python find the `app` package when we `from app.database import Base`.

**Q: Why override `sqlalchemy.url` in env.py?**

A: `alembic.ini` has a placeholder URL. We override it with `settings.DATABASE_URL` from our `.env` file so Alembic connects to the right database without manual config.

**Q: When do you use `create_all()` vs Alembic?**

A: `create_all()` in development for fast iteration. Alembic in production for controlled, reversible schema changes that work across multiple servers.

---

## Docker & Docker Compose

**Q: What does the Dockerfile do?**

A: It builds a container image with:
1. Python 3.11 slim base (small, security-patched)
2. System dependencies (`gcc`, `libpq-dev`) for compiling `psycopg2`
3. Python packages from `requirements.txt`
4. All project code copied in
5. Runs `uvicorn app.main:app` on port 8000

**Q: Why `python:3.11-slim` instead of `python:3.11`?**

A: `slim` is much smaller (~150MB vs ~900MB) because it excludes documentation, compilers (except what we need), and unnecessary packages. Smaller images mean faster builds, faster pushes, and less attack surface.

**Q: Why install `gcc` and `libpq-dev` in the Dockerfile?**

A: `psycopg2` (the PostgreSQL driver) has C extensions that need to be compiled. `gcc` is the C compiler and `libpq-dev` provides PostgreSQL headers. We clean up apt cache to keep the image small.

**Q: What services does docker-compose.yml define?**

A: Three services:
1. **postgres** — PostgreSQL 16 Alpine image, port 5432, persistent volume
2. **api** — Our FastAPI app, port 8000, reads `.env`, depends on postgres
3. **ui** — Our Streamlit app, port 8501, depends on api

**Q: How do the containers communicate?**

A: Docker Compose creates a bridge network. Containers reach each other by service name:
- `api` connects to `postgres` using hostname `postgres:5432`
- `ui` calls `api` using hostname `api:8000`
- From the host, you use `localhost:8000` and `localhost:8501`

**Q: What is the `pgdata` volume?**

A: A Docker named volume that persists PostgreSQL data. Without it, deleting the container would delete all data. With it, `docker-compose down` stops containers but data survives. Only `docker-compose down -v` removes it.

**Q: Why do api and ui use the same Dockerfile?**

A: Both run the same Python codebase. The Dockerfile builds the base image with all dependencies. The `ui` service just overrides the `command` to run `streamlit run ui/app.py` instead of `uvicorn`. One Dockerfile, two services.

**Q: What is `depends_on` and why is it important?**

A: It defines startup order. `api` depends on `postgres` (API needs DB to be running). `ui` depends on `api` (UI needs API to be running). Without it, containers could start in wrong order and crash.

**Q: How does `.env` reach the API container?**

A: The `env_file: .env` directive in docker-compose loads all variables from the host's `.env` file into the container's environment. But `DATABASE_URL` is overridden in `environment:` to use the internal hostname `postgres` instead of `localhost`.

**Q: What's the difference between `ports` and `expose` in Docker?**

A: `ports` maps container ports to host ports (external access). `expose` only documents the port for other containers in the same network. We use `ports` for all three services so we can access them from the browser.

---

## Security & Compliance

**Q: How are passwords stored?**

A: We store `password_hash` — a one-way cryptographic hash using bcrypt. The actual password is never stored. On login, we hash the input and compare hashes.

**Q: How does authentication work?**

A: OAuth2 with JWT (JSON Web Tokens). User logs in → gets an access token (30 min) and refresh token (7 days). Every API request includes the access token in the Authorization header. The middleware validates the token before processing the request.

**Q: What roles exist?**

A: Two roles: `admin` (full access — manage users, agents, system settings) and `user` (own agents only). Stored as a PostgreSQL array in the `users` table.

**Q: How do you prevent SQL injection?**

A: SQLAlchemy parameterizes all queries — user input is never concatenated into SQL strings. The ORM handles escaping automatically.

**Q: What is DPDP Act compliance and how does it affect the design?**

A: India's Digital Personal Data Protection Act 2025 requires:
- **Consent**: User must consent before data collection
- **Retention**: Data kept only as long as needed
- **72-hour breach reporting**: Any data breach reported within 72 hours
- **Data masking**: Patient identifiers masked before sending to OpenAI (data leaves India)

Our `AuditLog` model supports compliance tracking. `AgentLog` tracks agent runs for audit trails.

**Q: How do you handle patient data in healthcare agents?**

A: Only synthetic (fake) patient data is used until a privacy review approves real data. Patient identifiers are masked before any call to OpenAI's API. Identifiers are kept out of logs.

**Q: How are secrets protected?**

A: Three layers:
1. `.env` in `.gitignore` — never committed to git
2. `SECRET_KEY` used for JWT signing — rotated regularly
3. `OPENAI_API_KEY` in environment only — never in code or config files

---

## Testing

**Q: How do you test the application?**

A: Using `pytest`. The `tests/` directory contains:
- `conftest.py` — shared fixtures (test database, mock clients)
- `test_*.py` — test files that test individual components

Tests use an in-memory SQLite database instead of PostgreSQL for speed and isolation.

**Q: What does a test fixture do?**

A: A fixture sets up test data before each test and cleans up after. For example, the `db` fixture creates a fresh in-memory database for each test, so tests don't interfere with each other.

**Q: How do you test without hitting the real database?**

A: We override `DATABASE_URL` in tests to use SQLite in-memory. SQLAlchemy's ORM works the same way regardless of the database backend, so all model tests pass.

**Q: How do you test without hitting OpenAI's API?**

A: We mock the OpenAI client. The tests provide fake responses so the code runs without making real API calls. This makes tests fast, deterministic, and free.

---

## Development Workflow

**Q: What's the command to start everything locally?**

A: `docker-compose up -d` — starts PostgreSQL, FastAPI, and Streamlit in three containers. Access UI at `localhost:8501`, API at `localhost:8000`, API docs at `localhost:8000/docs`.

**Q: What's the command to run tests?**

A: `python -m pytest` — runs all tests in the `tests/` directory. Add `-v` for verbose output, `-k test_name` to run a specific test.

**Q: How do you add a new model?**

A: 1. Create a new file in `app/models/` that inherits from `Base`. 2. Import it in `app/models/__init__.py`. 3. Run `alembic revision --autogenerate -m "add new model"` to create a migration. 4. Run `alembic upgrade head` to apply it.

**Q: How do you change a model's columns?**

A: 1. Edit the model class. 2. Run `alembic revision --autogenerate -m "describe change"`. 3. Review the generated migration file. 4. Run `alembic upgrade head`.

**Q: What is the project structure?**

A:
```
app/              # FastAPI backend
  main.py         # Entry point
  config.py       # Settings from .env
  database.py     # SQLAlchemy engine & sessions
  logging_config.py  # JSON structured logging
  middleware.py   # CORS, error handlers
  models/         # All database models
ui/               # Streamlit frontend
  app.py          # UI entry point
tests/            # pytest tests
alembic/          # Database migrations
Dockerfile        # Container build instructions
docker-compose.yml  # Multi-container orchestration
```

---

## Common Interview Scenarios

**Q: A user reports that the UI shows a CORS error. How do you debug it?**

A: First, check `middleware.py`'s CORS configuration. Verify the UI's origin (e.g., `http://localhost:8501`) is in `allow_origins`. Then check the browser's network tab for the preflight OPTIONS request and its response headers.

**Q: The API returns 422 instead of 400 for bad input. Why?**

A: That shouldn't happen — `middleware.py` remaps `RequestValidationError` to 400. Check if the error is actually a `RequestValidationError` or something else. If it's a custom validation in the route code, that handler might return 422 directly.

**Q: `alembic upgrade head` fails with "no such table". What's wrong?**

A: The `alembic_version` table doesn't exist yet — Alembic needs to be initialized first. Run `alembic stamp head` to mark the current state, or check if `DATABASE_URL` points to the right database.

**Q: Docker containers keep restarting. How do you debug?**

A: `docker-compose logs <service>` shows the container's logs. Common causes: wrong `DATABASE_URL`, missing `.env` file, port already in use (check with `netstat -an | grep 8000`).

**Q: How would you scale this to 100+ concurrent users?**

A: Three levels:
1. **Horizontal scaling**: Multiple API containers behind a load balancer (Docker Compose `deploy.replicas` or Kubernetes)
2. **Database**: Read replicas for query-heavy workloads, connection pooling with PgBouncer
3. **Agent execution**: Move from FastAPI `BackgroundTasks` to a proper task queue (Celery + Redis) for async agent runs

**Q: How do you deploy this to production?**

A: The Docker setup is already production-ready. Options:
1. **AWS ECS/Fargate**: Deploy containers directly, use RDS for PostgreSQL, Secrets Manager for `.env`
2. **Kubernetes**: Convert `docker-compose.yml` to Kubernetes manifests, use ConfigMaps and Secrets
3. **Railway/Render**: Simplest option — point to Dockerfile and set environment variables

**Q: What would you improve about this Phase 1 foundation?**

A: Three things:
1. **Health checks with database**: `/health` should verify DB connectivity, not just return "ok"
2. **Rate limiting**: Add request rate limiting to prevent API abuse
3. **Input sanitization**: Add a middleware layer for sanitizing inputs before they reach handlers
