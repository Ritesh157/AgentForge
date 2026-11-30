"""
AgentForge — FastAPI Application Entry Point

Run with:
    uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application startup and shutdown events."""
    yield


app = FastAPI(
    title="AgentForge",
    description="Enterprise AI Agent Builder",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/health")
def health_check():
    """Liveness probe for orchestrators."""
    return {"status": "ok", "app": "AgentForge"}


@app.get("/")
def root():
    return {"message": "AgentForge API", "docs": "/docs"}
