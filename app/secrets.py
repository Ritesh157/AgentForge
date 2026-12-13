"""
AgentForge — Secrets Provider (P10-4)

Fetches application secrets from a cloud secret manager instead of
plain .env values. Two providers are supported, selected by the
``SECRET_PROVIDER`` setting:

- ``aws``    — AWS Secrets Manager (boto3), secret identified by
               ``AWS_SECRETS_ARN`` (e.g. ``arn:aws:secretsmanager:ap-south-1:...``).
               The secret value is a JSON object whose keys are the
               Settings field names (DATABASE_URL, SECRET_KEY, OPENAI_API_KEY).
- ``azure``  — Azure Key Vault (azure-keyvault-secrets). One secret per
               Settings field, named by lower-casing the field
               (``SECRET_KEY`` → ``secret-key``). The vault is identified by
               ``AZURE_KEYVAULT_URL``.
- ``none`` / empty — no remote fetch; env vars / .env remain the only source
               (development default, keeps tests offline).

Resolution order (env vars always win):
1. Environment variables / .env file (explicit local or k8s override).
2. Secrets manager values (applied only for fields that are unset or
   still at their placeholder default).

Hard rules honoured (CLAUDE.md):
- Never log or return secret values — this module only reports field names.
- Single global OpenAI key — the fetched bundle contains no per-agent key.
- No network in tests — the provider is selected by env var and the SDK
  imports happen lazily inside the provider methods.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Dict, Iterable, Optional

from pydantic_settings import BaseSettings

logger = logging.getLogger("agentforge.secrets")

#: Settings fields that MUST be present before the app can serve traffic.
REQUIRED_SECRET_FIELDS: tuple = ("DATABASE_URL", "SECRET_KEY")

#: Values that mean "not configured yet" — the provider may fill these in.
_PLACEHOLDERS = frozenset(
    {
        "",
        "change-me-to-a-random-secret",
        "CHANGE_ME",
        "CHANGE_ME-random-32-byte-hex",
        "sk-proj-your-key-here",
    }
)


class SecretsError(RuntimeError):
    """Raised when a secrets manager cannot be reached or the bundle is invalid."""


def _needs_fetch(current_value: str, placeholder: str) -> bool:
    """A field needs a remote value only if it is unset or still a placeholder."""
    return current_value == "" or current_value == placeholder


class BaseSecretsProvider:
    """Common behaviour: decide which fields to fetch and apply them."""

    name = "base"

    def fetch(self, keys: Iterable[str]) -> Dict[str, str]:
        """Return {field_name: secret_value} for the given Settings fields."""
        raise NotImplementedError

    def resolve(self, settings: BaseSettings, fields: Iterable[str]) -> Dict[str, str]:
        """Fill unset/placeholder fields on ``settings``; return the applied names.

        Environment variables always win: a field is only fetched when it is
        empty or still its placeholder default. Values are never logged.
        """
        field_defaults = type(settings).model_fields
        wanted = [
            f
            for f in fields
            if _needs_fetch(getattr(settings, f, ""), field_defaults[f].default)
        ]
        if not wanted:
            logger.info(
                "secrets.provider=%s all requested fields already set from env — no fetch",
                self.name,
            )
            return {}

        bundle = self.fetch(wanted)
        missing = [f for f in wanted if not bundle.get(f)]
        if missing:
            logger.warning(
                "secrets.provider=%s missing fields in remote store: %s",
                self.name,
                ", ".join(missing),
            )

        applied = []
        for field in wanted:
            value = bundle.get(field)
            if value:
                setattr(settings, field, value)
                applied.append(field)
        logger.info(
            "secrets.provider=%s applied fields: %s",
            self.name,
            ", ".join(applied) if applied else "none",
        )
        return {f: True for f in applied}


class AWSSecretsProvider(BaseSecretsProvider):
    """AWS Secrets Manager provider (boto3 client created lazily)."""

    name = "aws"

    def fetch(self, keys: Iterable[str]) -> Dict[str, str]:
        try:
            import boto3
        except ImportError as exc:  # pragma: no cover - dependency guard
            raise SecretsError(
                "SECRET_PROVIDER=aws requires boto3 — install it "
                "(pip install 'boto3>=1.35')"
            ) from exc

        arn = os.environ.get("AWS_SECRETS_ARN", "")
        if not arn:
            raise SecretsError(
                "SECRET_PROVIDER=aws but AWS_SECRETS_ARN is not set "
                "(arn:aws:secretsmanager:<region>:<account>:secret:<name>)"
            )

        region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or None
        client = boto3.client("secretsmanager", region_name=region)
        try:
            response = client.get_secret_value(SecretId=arn)
        except Exception as exc:
            raise SecretsError(f"AWS Secrets Manager fetch failed for {arn}: {exc}") from exc

        raw = response.get("SecretString")
        if not raw:
            raise SecretsError(f"AWS secret {arn} has no SecretString payload")
        try:
            bundle = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise SecretsError(f"AWS secret {arn} is not valid JSON: {exc}") from exc
        if not isinstance(bundle, dict):
            raise SecretsError(f"AWS secret {arn} must be a JSON object of key/value pairs")

        wanted = set(keys)
        return {k: str(v) for k, v in bundle.items() if k in wanted}


class AzureKeyVaultProvider(BaseSecretsProvider):
    """Azure Key Vault provider — one secret per Settings field.

    Secret names are the field names lower-cased with ``_`` → ``-``
    (``SECRET_KEY`` → ``secret-key``), the Key Vault naming convention.
    """

    name = "azure"

    def fetch(self, keys: Iterable[str]) -> Dict[str, str]:
        try:
            from azure.identity import DefaultAzureCredential
            from azure.keyvault.secrets import SecretClient
        except ImportError as exc:  # pragma: no cover - dependency guard
            raise SecretsError(
                "SECRET_PROVIDER=azure requires azure-keyvault-secrets and "
                "azure-identity — install them (pip install "
                "'azure-keyvault-secrets>=4.9' 'azure-identity>=1.19')"
            ) from exc

        vault_url = os.environ.get("AZURE_KEYVAULT_URL", "")
        if not vault_url:
            raise SecretsError(
                "SECRET_PROVIDER=azure but AZURE_KEYVAULT_URL is not set "
                "(https://<vault-name>.vault.azure.net)"
            )

        client = SecretClient(vault_url=vault_url, credential=DefaultAzureCredential())
        bundle: Dict[str, str] = {}
        for field in keys:
            secret_name = field.lower().replace("_", "-")
            try:
                secret = client.get_secret(secret_name)
            except Exception as exc:
                logger.warning(
                    "azure.keyvault secret '%s' not readable: %s", secret_name, exc
                )
                continue
            if secret.value is not None:
                bundle[field] = secret.value
        return bundle


def get_provider() -> BaseSecretsProvider:
    """Return the provider named by ``SECRET_PROVIDER`` (default: env only)."""
    name = os.environ.get("SECRET_PROVIDER", "none").strip().lower()
    if name in ("", "none", "off", "disabled"):
        return NoneProvider()
    if name in ("aws", "aws-secrets-manager", "secretsmanager"):
        return AWSSecretsProvider()
    if name in ("azure", "keyvault", "azure-key-vault"):
        return AzureKeyVaultProvider()
    raise SecretsError(
        f"Unknown SECRET_PROVIDER={name!r} — use 'aws', 'azure' or 'none'"
    )


class NoneProvider(BaseSecretsProvider):
    """No remote fetch — env vars / .env remain the only source (dev default)."""

    name = "none"

    def fetch(self, keys: Iterable[str]) -> Dict[str, str]:
        return {}


def load_secrets(
    settings: BaseSettings,
    fields: Optional[Iterable[str]] = None,
    provider: Optional[BaseSecretsProvider] = None,
) -> Dict[str, str]:
    """Apply remote secrets onto ``settings`` for the given fields.

    Returns the names of the fields that were filled (never the values).
    In production (APP_ENV=production) a provider failure is fatal so the
    pod crashes fast instead of running with placeholder credentials.
    """
    fields = list(fields) if fields is not None else list(REQUIRED_SECRET_FIELDS)
    provider = provider or get_provider()
    try:
        return provider.resolve(settings, fields)
    except SecretsError:
        if os.environ.get("APP_ENV", "development").lower() == "production":
            raise
        logger.warning(
            "secrets.provider=%s unavailable and APP_ENV is not production — "
            "continuing with env/.env values",
            provider.name,
        )
        return {}