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

    # DPDP Act 2025 compliance
    DATA_RETENTION_DAYS: int = 365  # max age of AgentLog rows before purge
    DPDP_BREACH_EMAIL: str = ""  # DPO / data-protection officer notification address

    # Secrets management (P10-4) — 'none' (default, env/.env only), 'aws'
    # (AWS Secrets Manager via AWS_SECRETS_ARN) or 'azure' (Azure Key Vault
    # via AZURE_KEYVAULT_URL). The provider identifier itself is not a secret;
    # ARN / vault URL / AWS region are plain env vars read in app/secrets.py.
    SECRET_PROVIDER: str = "none"

    # Cloud deployment (P10-5) — which cloud and which region the platform
    # runs in. The decision (CLAUDE.md): AWS, India region. These are plain,
    # non-secret values rendered per environment by the kustomize overlays
    # in deploy/k8s/overlays/{staging,production}/ and exported by the
    # deploy/k8s/bootstrap scripts.
    CLOUD_PROVIDER: str = "aws"        # 'aws' (EKS + RDS) or 'azure' (AKS + PostgreSQL)
    CLOUD_REGION: str = "ap-south-1"   # AWS Mumbai — India region, DPDP Act 2025

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
    }


settings = Settings()
