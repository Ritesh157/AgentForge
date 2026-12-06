"""
AgentForge — FastAPI Application Entry Point

Run with:
    uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
"""

import logging

from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.exc import OperationalError

from .config import settings
from .database import engine, Base
from .logging_config import setup_logging
from .middleware import setup_middleware
from .auth_manager import auth_manager
from .routers import auth_router
from .routers.users import router as users_router
from .routers.agents import router as agents_router
from .routers.library import router as library_router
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


@app.get("/health")
def health_check():
    """Liveness probe for orchestrators."""
    return {"status": "ok", "app": "AgentForge"}


@app.get("/")
def root():
    return {"message": "AgentForge API", "docs": "/docs"}
