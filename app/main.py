"""
AgentForge — FastAPI Application Entry Point

Run with:
    uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
"""

import logging

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text as sa_text
from sqlalchemy.exc import OperationalError

from .config import settings
from .database import engine, Base
from .logging_config import setup_logging
from .secrets import REQUIRED_SECRET_FIELDS, load_secrets
from .middleware import setup_middleware
from .auth_manager import auth_manager
from .routers import auth_router
from .routers.users import router as users_router
from .routers.agents import router as agents_router
from .routers.library import router as library_router
from .routers.compliance import router as compliance_router
from .templates.finance import seed_finance_templates
from .templates.healthcare import seed_healthcare_templates
from .skills.finance import register_finance_skills
from .skills.healthcare import register_healthcare_skills
from .skills.general import register_general_skills

logger = logging.getLogger("agentforge.main")


def seed_builtin_templates() -> None:
    """Register all built-in official templates into the global library.

    Idempotent: the library treats identical re-registration as a no-op,
    so this can run on every startup.
    """
    seed_finance_templates()
    seed_healthcare_templates()


def register_builtin_skills() -> None:
    """Register all built-in domain skills into the global tool registry.

    Idempotent: the registry treats identical re-registration as a no-op.
    """
    register_finance_skills()
    register_healthcare_skills()
    register_general_skills()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Create tables on startup (dev only); production uses Alembic migrations."""
    setup_logging()
    # P10-4: pull secrets from the configured provider (AWS Secrets Manager /
    # Azure Key Vault) before anything reads settings. Env vars always win;
    # in production a provider failure is fatal (crash fast, no placeholder creds).
    load_secrets(settings, REQUIRED_SECRET_FIELDS)
    seed_builtin_templates()
    register_builtin_skills()
    if settings.APP_ENV == "development":
        try:
            Base.metadata.create_all(bind=engine)
            logger.info("Database tables ready (development mode)")
        except OperationalError as exc:
            logger.warning(
                "Database not reachable — start PostgreSQL or set "
                "DATABASE_URL in .env. %s", exc
            )
    yield


app = FastAPI(
    title="AgentForge",
    description="Enterprise AI Agent Builder",
    version="0.1.0",
    lifespan=lifespan,
)

setup_middleware(app)

app.include_router(auth_router)
app.include_router(users_router)
app.include_router(agents_router)
app.include_router(library_router)
app.include_router(compliance_router)


@app.get("/health")
def health_check():
    """Liveness probe for orchestrators — 200 while the process is up.

    Never touches dependencies: a dependency outage must not restart the
    pod. Use /ready for dependency health.
    """
    return {"status": "ok", "app": "AgentForge"}


def _check_database() -> bool:
    """Return True when the database accepts a trivial query."""
    try:
        with engine.connect() as conn:
            conn.execute(sa_text("SELECT 1"))
        return True
    except OperationalError:
        logger.warning("Readiness check: database unreachable", exc_info=True)
        return False


@app.get("/ready")
def readiness_check():
    """Readiness probe — 200 when dependencies are usable, else 503.

    Checks (each reported per-check so operators can see what failed):
    - database: PostgreSQL accepts a trivial query.
    """
    checks = {
        "database": "ok" if _check_database() else "unavailable",
    }
    ready = all(value == "ok" for value in checks.values())
    status_code = 200 if ready else 503
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "ready" if ready else "not_ready",
            "checks": checks,
        },
    )


@app.get("/")
def root():
    return {"message": "AgentForge API", "docs": "/docs"}
