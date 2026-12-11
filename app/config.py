"""
AgentForge — Application Configuration

Loaded from .env file. See .env.example for all available settings.
"""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application configuration loaded from environment variables."""

    # Database
    DATABASE_URL: str = "postgresql+psycopg2://agentforge:change_me@localhost:5432/agentforge"

    # Authentication
    SECRET_KEY: str = "change-me-to-a-random-secret"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # OpenAI
    OPENAI_API_KEY: str = ""

    # Application
    APP_NAME: str = "AgentForge"
    APP_ENV: str = "development"
    LOG_LEVEL: str = "INFO"

    # Agent execution
    RUN_TIMEOUT_SECONDS: int = 300  # max seconds for a single agent run

    # API server
    API_HOST: str = "0.0.0.0"
    API_PORT: int = 8000

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
    }


settings = Settings()
