"""
AgentForge — Global Middleware & Error Handling

Centralises:
- CORS configuration (allows Streamlit UI)
- 400 Bad Request for validation errors (instead of FastAPI's default 422)
- 500 Internal Server Error for unhandled exceptions
- 404 Not Found for missing routes
"""

import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import settings

logger = logging.getLogger("agentforge.middleware")


def setup_middleware(app: FastAPI) -> None:
    """Register all middleware and global exception handlers on the app."""

    # --- CORS: allow Streamlit UI to reach the API ---
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:8501", "http://127.0.0.1:8501"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # --- Validation errors: 422 → 400 Bad Request ---
    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(request: Request, exc: RequestValidationError):
        logger.warning("Validation error on %s %s: %s", request.method, request.url, exc.errors())
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": "Bad Request", "errors": exc.errors()},
        )

    # --- HTTP exceptions: standardise response shape ---
    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail},
        )

    # --- Unhandled exceptions: 500 Internal Server Error ---
    @app.exception_handler(Exception)
    async def handle_unhandled_exception(request: Request, exc: Exception):
        logger.error("Unhandled exception on %s %s: %s", request.method, request.url, exc, exc_info=True)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal Server Error"},
        )
