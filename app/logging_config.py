"""
AgentForge — JSON Structured Logging

All logs are emitted as JSON with consistent fields:
{
    "level": "INFO",
    "ts": "2025-01-01T00:00:00Z",
    "logger": "agentforge.main",
    "msg": "message here"
}

Configure once at startup via setup_logging().
"""

import json
import logging
import sys
from datetime import datetime, timezone


class JsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON for structured log collection."""

    def format(self, record: logging.LogRecord) -> str:
        log_data = {
            "level": record.levelname,
            "ts": datetime.now(timezone.utc).isoformat(),
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info and record.exc_info[0] is not None:
            log_data["exc"] = self.formatException(record.exc_info)
        if record.args:
            log_data["args"] = record.args
        return json.dumps(log_data, default=str)


def setup_logging() -> None:
    """Configure the root logger and the 'agentforge' package logger with JSON format."""
    from .config import settings

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())

    agentforge_logger = logging.getLogger("agentforge")
    agentforge_logger.setLevel(getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO))
    agentforge_logger.handlers.clear()
    agentforge_logger.addHandler(handler)

    # Silence noisy third-party loggers
    logging.getLogger("uvicorn.error").setLevel(logging.INFO)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)

