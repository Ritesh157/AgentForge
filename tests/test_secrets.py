"""
Tests for the secrets provider (P10-4 — AWS Secrets Manager / Azure Key Vault).

All provider tests are offline: the AWS and Azure SDK calls are replaced
with fake clients; the SDK imports themselves happen lazily inside the
provider, so no network and no cloud SDK is required.
"""

import json

import pytest

from app import secrets as secrets_mod
from app.secrets import (
    AzureKeyVaultProvider,
    AWSSecretsProvider,
    NoneProvider,
    SecretsError,
    get_provider,
    load_secrets,
)


class _FieldInfo:
    def __init__(self, default):
        self.default = default


class FakeSettings:
    """Minimal stand-in for app.config.Settings (pydantic exposes
    model_fields on the class, so the test double does the same)."""

    # Same defaults as app.config.Settings — the provider only replaces
    # fields that are empty or still at these placeholder values.
    model_fields = {name: _FieldInfo("") for name in ("DATABASE_URL", "OPENAI_API_KEY")}
    model_fields["SECRET_KEY"] = _FieldInfo("change-me-to-a-random-secret")
    model_fields["DATA_RETENTION_DAYS"] = _FieldInfo(365)

    def __init__(self, **overrides):
        self.DATABASE_URL = ""
        self.SECRET_KEY = ""
        self.OPENAI_API_KEY = ""
        self.DATA_RETENTION_DAYS = 365
        for key, value in overrides.items():
            setattr(self, key, value)


# ---------------------------------------------------------------------
# Provider selection
# ---------------------------------------------------------------------


class TestGetProvider:
    def test_default_is_none(self, monkeypatch):
        monkeypatch.delenv("SECRET_PROVIDER", raising=False)
        assert isinstance(get_provider(), NoneProvider)

    def test_none_aliases(self, monkeypatch):
        for value in ("none", "off", "", "disabled"):
            monkeypatch.setenv("SECRET_PROVIDER", value)
            assert isinstance(get_provider(), NoneProvider)

    def test_aws_aliases(self, monkeypatch):
        for value in ("aws", "aws-secrets-manager", "secretsmanager"):
            monkeypatch.setenv("SECRET_PROVIDER", value)
            assert isinstance(get_provider(), AWSSecretsProvider)

    def test_azure_aliases(self, monkeypatch):
        for value in ("azure", "keyvault", "azure-key-vault"):
            monkeypatch.setenv("SECRET_PROVIDER", value)
            assert isinstance(get_provider(), AzureKeyVaultProvider)

    def test_case_insensitive(self, monkeypatch):
        monkeypatch.setenv("SECRET_PROVIDER", "AWS")
        assert isinstance(get_provider(), AWSSecretsProvider)

    def test_unknown_provider_raises(self, monkeypatch):
        monkeypatch.setenv("SECRET_PROVIDER", "gcp")
        with pytest.raises(SecretsError, match="Unknown SECRET_PROVIDER"):
            get_provider()


# ---------------------------------------------------------------------
# AWS Secrets Manager provider
# ---------------------------------------------------------------------


class FakeSecretsManagerClient:
    def __init__(self, payload=None, exc=None):
        self._payload = payload
        self._exc = exc
        self.calls = []

    def get_secret_value(self, SecretId):
        self.calls.append(SecretId)
        if self._exc:
            raise self._exc
        return {"SecretString": self._payload}


class TestAWSSecretsProvider:
    def _install_fake_boto3(self, monkeypatch, client):
        import sys
        import types

        boto3 = types.ModuleType("boto3")
        boto3.client = lambda service, region_name=None: client
        monkeypatch.setitem(sys.modules, "boto3", boto3)

    def test_fetch_parses_json_bundle(self, monkeypatch):
        bundle = {"SECRET_KEY": "remote-key", "OPENAI_API_KEY": "sk-remote"}
        client = FakeSecretsManagerClient(payload=json.dumps(bundle))
        self._install_fake_boto3(monkeypatch, client)
        monkeypatch.setenv("AWS_SECRETS_ARN", "arn:aws:secretsmanager:ap-south-1:1:secret:agentforge-x")
        monkeypatch.setenv("AWS_REGION", "ap-south-1")

        result = AWSSecretsProvider().fetch(["SECRET_KEY", "OPENAI_API_KEY"])
        assert result == bundle
        assert client.calls == ["arn:aws:secretsmanager:ap-south-1:1:secret:agentforge-x"]

    def test_fetch_ignores_unknown_keys(self, monkeypatch):
        bundle = {"SECRET_KEY": "remote-key", "SOMETHING_ELSE": "no"}
        self._install_fake_boto3(monkeypatch, FakeSecretsManagerClient(payload=json.dumps(bundle)))
        monkeypatch.setenv("AWS_SECRETS_ARN", "arn:aws:secretsmanager:ap-south-1:1:secret:x")

        assert AWSSecretsProvider().fetch(["SECRET_KEY"]) == {"SECRET_KEY": "remote-key"}

    def test_fetch_requires_arn(self, monkeypatch):
        self._install_fake_boto3(monkeypatch, FakeSecretsManagerClient())
        monkeypatch.delenv("AWS_SECRETS_ARN", raising=False)
        with pytest.raises(SecretsError, match="AWS_SECRETS_ARN"):
            AWSSecretsProvider().fetch(["SECRET_KEY"])

    def test_fetch_requires_valid_json(self, monkeypatch):
        self._install_fake_boto3(
            monkeypatch, FakeSecretsManagerClient(payload="not-json")
        )
        monkeypatch.setenv("AWS_SECRETS_ARN", "arn:aws:secretsmanager:ap-south-1:1:secret:x")
        with pytest.raises(SecretsError, match="not valid JSON"):
            AWSSecretsProvider().fetch(["SECRET_KEY"])

    def test_fetch_requires_json_object(self, monkeypatch):
        self._install_fake_boto3(monkeypatch, FakeSecretsManagerClient(payload='["a"]'))
        monkeypatch.setenv("AWS_SECRETS_ARN", "arn:aws:secretsmanager:ap-south-1:1:secret:x")
        with pytest.raises(SecretsError, match="JSON object"):
            AWSSecretsProvider().fetch(["SECRET_KEY"])

    def test_fetch_requires_secret_string(self, monkeypatch):
        self._install_fake_boto3(
            monkeypatch, FakeSecretsManagerClient(payload=None)
        )
        monkeypatch.setenv("AWS_SECRETS_ARN", "arn:aws:secretsmanager:ap-south-1:1:secret:x")
        with pytest.raises(SecretsError, match="SecretString"):
            AWSSecretsProvider().fetch(["SECRET_KEY"])

    def test_fetch_wraps_client_error(self, monkeypatch):
        exc = RuntimeError("access denied")
        self._install_fake_boto3(monkeypatch, FakeSecretsManagerClient(exc=exc))
        monkeypatch.setenv("AWS_SECRETS_ARN", "arn:aws:secretsmanager:ap-south-1:1:secret:x")
        with pytest.raises(SecretsError, match="fetch failed"):
            AWSSecretsProvider().fetch(["SECRET_KEY"])


# ---------------------------------------------------------------------
# Azure Key Vault provider
# ---------------------------------------------------------------------


class FakeKeyVaultSecret:
    def __init__(self, value):
        self.value = value


class FakeSecretClient:
    def __init__(self, secrets=None, fail_names=()):
        self._secrets = secrets or {}
        self._fail = set(fail_names)
        self.requested = []

    def get_secret(self, name):
        self.requested.append(name)
        if name in self._fail:
            raise RuntimeError(f"SecretClient: secret '{name}' not found")
        if name not in self._secrets:
            raise RuntimeError("not found")
        return FakeKeyVaultSecret(self._secrets[name])


class TestAzureKeyVaultProvider:
    def _install_fake_azure(self, monkeypatch, client):
        import sys
        import types

        identity = types.ModuleType("azure.identity")
        identity.DefaultAzureCredential = lambda: object()
        azure_pkg = types.ModuleType("azure")
        identity_pkg = types.ModuleType("azure.identity")
        identity_pkg.DefaultAzureCredential = lambda: object()
        kv_mod = types.ModuleType("azure.keyvault.secrets")
        kv_mod.SecretClient = lambda vault_url, credential: client
        kv_pkg = types.ModuleType("azure.keyvault")
        monkeypatch.setitem(sys.modules, "azure", azure_pkg)
        monkeypatch.setitem(sys.modules, "azure.identity", identity_pkg)
        monkeypatch.setitem(sys.modules, "azure.keyvault", kv_pkg)
        monkeypatch.setitem(sys.modules, "azure.keyvault.secrets", kv_mod)

    def test_field_names_map_to_keyvault_names(self, monkeypatch):
        client = FakeSecretClient(secrets={"secret-key": "remote-key"})
        self._install_fake_azure(monkeypatch, client)
        monkeypatch.setenv("AZURE_KEYVAULT_URL", "https://kv-test.vault.azure.net")

        result = AzureKeyVaultProvider().fetch(["SECRET_KEY"])
        assert result == {"SECRET_KEY": "remote-key"}
        assert client.requested == ["secret-key"]

    def test_missing_secret_is_skipped_not_fatal(self, monkeypatch):
        client = FakeSecretClient(secrets={"secret-key": "k"}, fail_names=("openai-api-key",))
        self._install_fake_azure(monkeypatch, client)
        monkeypatch.setenv("AZURE_KEYVAULT_URL", "https://kv-test.vault.azure.net")

        result = AzureKeyVaultProvider().fetch(["SECRET_KEY", "OPENAI_API_KEY"])
        assert result == {"SECRET_KEY": "k"}

    def test_fetch_requires_vault_url(self, monkeypatch):
        self._install_fake_azure(monkeypatch, FakeSecretClient())
        monkeypatch.delenv("AZURE_KEYVAULT_URL", raising=False)
        with pytest.raises(SecretsError, match="AZURE_KEYVAULT_URL"):
            AzureKeyVaultProvider().fetch(["SECRET_KEY"])


# ---------------------------------------------------------------------
# load_secrets resolution behaviour
# ---------------------------------------------------------------------


class TestLoadSecrets:
    def test_env_values_win_over_provider(self):
        settings = FakeSettings(SECRET_KEY="from-env")
        settings.SECRET_KEY = "from-env"
        provider = AWSSecretsProvider()
        provider.fetch = lambda keys: {"SECRET_KEY": "from-cloud"}

        applied = load_secrets(
            settings, ["SECRET_KEY"], provider=provider
        )
        assert applied == {}
        assert settings.SECRET_KEY == "from-env"

    def test_placeholder_values_are_replaced(self):
        settings = FakeSettings()
        settings.SECRET_KEY = "change-me-to-a-random-secret"
        provider = NoneProvider()
        provider.fetch = lambda keys: {"SECRET_KEY": "real-random-key"}

        applied = load_secrets(settings, ["SECRET_KEY"], provider=provider)
        assert applied == {"SECRET_KEY": True}
        assert settings.SECRET_KEY == "real-random-key"

    def test_none_provider_changes_nothing(self):
        settings = FakeSettings()
        applied = load_secrets(settings, ["SECRET_KEY", "OPENAI_API_KEY"])
        assert applied == {}
        assert settings.SECRET_KEY == ""

    def test_production_provider_failure_is_fatal(self, monkeypatch):
        monkeypatch.setenv("APP_ENV", "production")

        class BrokenProvider(NoneProvider):
            name = "broken"

            def fetch(self, keys):
                raise SecretsError("vault unreachable")

        with pytest.raises(SecretsError):
            load_secrets(FakeSettings(), ["SECRET_KEY"], provider=BrokenProvider())

    def test_dev_provider_failure_continues(self, monkeypatch):
        monkeypatch.setenv("APP_ENV", "development")

        class BrokenProvider(NoneProvider):
            name = "broken"

            def fetch(self, keys):
                raise SecretsError("vault unreachable")

        applied = load_secrets(FakeSettings(), ["SECRET_KEY"], provider=BrokenProvider())
        assert applied == {}


# ---------------------------------------------------------------------
# Startup wiring — the API must call load_secrets in its lifespan
# ---------------------------------------------------------------------


class TestStartupWiring:
    def test_lifespan_calls_load_secrets(self, transport):
        """app.main.lifespan must invoke load_secrets with the real settings."""
        import app.main

        calls = []
        original = app.main.load_secrets

        def spy(settings, fields=None, **kwargs):
            calls.append(fields)
            return original(settings, fields=fields, **kwargs)

        monkeypatch_load = spy
        app.main.load_secrets = monkeypatch_load
        try:
            import anyio

            from fastapi import FastAPI

            async def run():
                async with app.main.lifespan(app.main.app):
                    pass

            anyio.run(run)
        finally:
            app.main.load_secrets = original

        assert calls, "lifespan did not call load_secrets"
        # Production-required fields must be part of the fetch list
        assert "SECRET_KEY" in calls[0]
        assert "DATABASE_URL" in calls[0]

    def test_production_settings_class_has_provider_field(self):
        from app.config import Settings

        assert "SECRET_PROVIDER" in Settings.model_fields
        assert Settings().SECRET_PROVIDER == "none"