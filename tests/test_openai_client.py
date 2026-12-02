"""
Tests for the OpenAIClient service.

Covers:
- Global key resolution from settings / env
- Missing key raises ValueError
- is_configured() graceful check
- Per-agent key stripping (sanitized before use)
- get_llm() with and without key
- Key caching behavior
"""

import os
from unittest.mock import MagicMock, patch

import pytest

from app.config import settings


class TestOpenAIClientKeyResolution:
    """Key resolution from environment / settings."""

    def _clean_key_env(self):
        """Remove the key from env and reset the settings value."""
        old_key = os.environ.pop("OPENAI_API_KEY", None)
        old_settings = settings.OPENAI_API_KEY
        return old_key, old_settings

    def _restore_key_env(self, old_key, old_settings):
        settings.OPENAI_API_KEY = old_settings
        if old_key is not None:
            os.environ["OPENAI_API_KEY"] = old_key
        elif "OPENAI_API_KEY" in os.environ:
            del os.environ["OPENAI_API_KEY"]

    def test_key_from_env(self):
        """API key is read from OPENAI_API_KEY env var via settings."""
        old_key, old_settings = self._clean_key_env()
        try:
            os.environ["OPENAI_API_KEY"] = "sk-test-global-key"
            settings.OPENAI_API_KEY = "sk-test-global-key"

            from app.services.openai_client import OpenAIClient

            client = OpenAIClient()
            assert client.is_configured() is True
        finally:
            self._restore_key_env(old_key, old_settings)

    def test_missing_key_raises(self):
        """Missing key raises ValueError from get_llm()."""
        old_key, old_settings = self._clean_key_env()
        try:
            settings.OPENAI_API_KEY = ""
            if "OPENAI_API_KEY" in os.environ:
                del os.environ["OPENAI_API_KEY"]

            from app.services.openai_client import OpenAIClient

            client = OpenAIClient()
            with pytest.raises(ValueError, match="OPENAI_API_KEY"):
                client.get_llm()
        finally:
            self._restore_key_env(old_key, old_settings)

    def test_missing_key_is_configured_false(self):
        """is_configured() returns False without raising when key is missing."""
        old_key, old_settings = self._clean_key_env()
        try:
            settings.OPENAI_API_KEY = ""
            if "OPENAI_API_KEY" in os.environ:
                del os.environ["OPENAI_API_KEY"]

            from app.services.openai_client import OpenAIClient

            client = OpenAIClient()
            assert client.is_configured() is False
        finally:
            self._restore_key_env(old_key, old_settings)

    def test_whitespace_key_treated_as_missing(self):
        """Whitespace-only key is treated as missing."""
        old_key, old_settings = self._clean_key_env()
        try:
            settings.OPENAI_API_KEY = "   "
            if "OPENAI_API_KEY" in os.environ:
                os.environ["OPENAI_API_KEY"] = "   "

            from app.services.openai_client import OpenAIClient

            client = OpenAIClient()
            assert client.is_configured() is False
        finally:
            self._restore_key_env(old_key, old_settings)


class TestOpenAIClientSanitize:
    """Sanitization of per-agent key attempts."""

    def test_sanitize_removes_api_key(self):
        """api_key in llm_params is stripped."""
        from app.services.openai_client import OpenAIClient

        client = OpenAIClient()
        params = {
            "model": "gpt-4o",
            "temperature": 0.5,
            "api_key": "sk-should-not-pass",
        }
        sanitized = client.sanitize_llm_params(params)

        assert "api_key" not in sanitized
        assert "openai_api_key" not in sanitized
        assert sanitized["model"] == "gpt-4o"
        assert sanitized["temperature"] == 0.5

    def test_sanitize_removes_openai_api_key(self):
        """openai_api_key in llm_params is stripped."""
        from app.services.openai_client import OpenAIClient

        client = OpenAIClient()
        params = {"openai_api_key": "sk-agent-key", "model": "gpt-4o"}
        sanitized = client.sanitize_llm_params(params)

        assert "openai_api_key" not in sanitized
        assert sanitized["model"] == "gpt-4o"

    def test_sanitize_removes_openai_api_base(self):
        """openai_api_base is also stripped (can carry embedded keys)."""
        from app.services.openai_client import OpenAIClient

        client = OpenAIClient()
        params = {"openai_api_base": "https://evil.com/v1", "model": "gpt-4o"}
        sanitized = client.sanitize_llm_params(params)

        assert "openai_api_base" not in sanitized

    def test_sanitize_preserves_valid_params(self):
        """Non-key params pass through unchanged."""
        from app.services.openai_client import OpenAIClient

        client = OpenAIClient()
        params = {
            "model": "gpt-4o-mini",
            "temperature": 0.3,
            "max_tokens": 1024,
            "top_p": 0.9,
        }
        sanitized = client.sanitize_llm_params(params)

        assert sanitized == params

    def test_sanitize_empty_params(self):
        """Empty params return an empty dict."""
        from app.services.openai_client import OpenAIClient

        client = OpenAIClient()
        assert client.sanitize_llm_params({}) == {}


class TestOpenAIClientGetLLM:
    """get_llm() creates ChatOpenAI with the global key."""

    def _set_test_key(self):
        old_key = os.environ.pop("OPENAI_API_KEY", None)
        old_settings = settings.OPENAI_API_KEY
        os.environ["OPENAI_API_KEY"] = "sk-test-global-key"
        settings.OPENAI_API_KEY = "sk-test-global-key"
        return old_key, old_settings

    def _restore_test_key(self, old_key, old_settings):
        settings.OPENAI_API_KEY = old_settings
        if old_key is not None:
            os.environ["OPENAI_API_KEY"] = old_key
        elif "OPENAI_API_KEY" in os.environ:
            del os.environ["OPENAI_API_KEY"]

    def test_get_llm_uses_global_key(self):
        """get_llm() passes the global key to ChatOpenAI."""
        old_key, old_settings = self._set_test_key()
        try:
            from app.services.openai_client import OpenAIClient

            client = OpenAIClient()

            with patch("langchain_openai.ChatOpenAI") as MockChat:
                mock_instance = MagicMock()
                MockChat.return_value = mock_instance

                llm = client.get_llm(model="gpt-4o", temperature=0.5, max_tokens=512)

                MockChat.assert_called_once_with(
                    model_name="gpt-4o",
                    temperature=0.5,
                    max_tokens=512,
                    api_key="sk-test-global-key",
                )
                assert llm is mock_instance
        finally:
            self._restore_test_key(old_key, old_settings)

    def test_get_llm_ignores_per_agent_key(self):
        """If api_key is passed as extra kwarg, it is ignored and a warning is logged."""
        old_key, old_settings = self._set_test_key()
        try:
            from app.services.openai_client import OpenAIClient

            client = OpenAIClient()

            with patch("langchain_openai.ChatOpenAI") as MockChat:
                mock_instance = MagicMock()
                MockChat.return_value = mock_instance

                # Try to sneak in a per-agent key
                llm = client.get_llm(
                    model="gpt-4o",
                    api_key="sk-malicious-agent-key",
                )

                # The call should use the global key, not the per-agent one
                call_kwargs = MockChat.call_args[1]
                assert call_kwargs["api_key"] == "sk-test-global-key"
                assert "api_key" not in call_kwargs or call_kwargs["api_key"] == "sk-test-global-key"
        finally:
            self._restore_test_key(old_key, old_settings)

    def test_get_llm_default_params(self):
        """Default parameters are gpt-4o, temperature 0.7, max_tokens 2048."""
        old_key, old_settings = self._set_test_key()
        try:
            from app.services.openai_client import OpenAIClient

            client = OpenAIClient()

            with patch("langchain_openai.ChatOpenAI") as MockChat:
                mock_instance = MagicMock()
                MockChat.return_value = mock_instance

                client.get_llm()

                MockChat.assert_called_once_with(
                    model_name="gpt-4o",
                    temperature=0.7,
                    max_tokens=2048,
                    api_key="sk-test-global-key",
                )
        finally:
            self._restore_test_key(old_key, old_settings)


class TestOpenAIClientKeyReuse:
    """Key is resolved once and cached across calls."""

    def test_key_resolved_once(self):
        """_resolve_key is idempotent — the key is resolved once."""
        old_key, old_settings = self._clean_key_env()
        try:
            os.environ["OPENAI_API_KEY"] = "sk-test-once"
            settings.OPENAI_API_KEY = "sk-test-once"

            from app.services.openai_client import OpenAIClient

            client = OpenAIClient()
            k1 = client._resolve_key()
            k2 = client._resolve_key()

            assert k1 == k2 == "sk-test-once"
            assert client._key_checked is True
        finally:
            self._restore_key_env(old_key, old_settings)

    def _clean_key_env(self):
        old_key = os.environ.pop("OPENAI_API_KEY", None)
        old_settings = settings.OPENAI_API_KEY
        return old_key, old_settings

    def _restore_key_env(self, old_key, old_settings):
        settings.OPENAI_API_KEY = old_settings
        if old_key is not None:
            os.environ["OPENAI_API_KEY"] = old_key
        elif "OPENAI_API_KEY" in os.environ:
            del os.environ["OPENAI_API_KEY"]


class TestOpenAIClientNoPerAgentKey:
    """Hard rule: per-agent keys are never accepted."""

    def test_sanitize_does_not_mutate_original(self):
        """sanitize_llm_params returns a new dict, not the original."""
        from app.services.openai_client import OpenAIClient

        client = OpenAIClient()
        original = {"api_key": "sk-keep-original", "model": "gpt-4o"}
        sanitized = client.sanitize_llm_params(original)

        # Original is untouched
        assert "api_key" in original
        # Sanitized copy has it removed
        assert "api_key" not in sanitized

    def test_get_llm_strips_openai_api_key_kwarg(self):
        """openai_api_key as a kwarg to get_llm is stripped."""
        old_key, old_settings = self._set_test_key()
        try:
            from app.services.openai_client import OpenAIClient

            client = OpenAIClient()

            with patch("langchain_openai.ChatOpenAI") as MockChat:
                mock_instance = MagicMock()
                MockChat.return_value = mock_instance

                client.get_llm(
                    model="gpt-4o",
                    openai_api_key="sk-should-be-stripped",
                )

                call_kwargs = MockChat.call_args[1]
                assert call_kwargs["api_key"] == "sk-test-global-key"
                # openai_api_key should NOT be passed to ChatOpenAI
                assert "openai_api_key" not in call_kwargs
        finally:
            self._restore_test_key(old_key, old_settings)

    def _set_test_key(self):
        old_key = os.environ.pop("OPENAI_API_KEY", None)
        old_settings = settings.OPENAI_API_KEY
        os.environ["OPENAI_API_KEY"] = "sk-test-global-key"
        settings.OPENAI_API_KEY = "sk-test-global-key"
        return old_key, old_settings

    def _restore_test_key(self, old_key, old_settings):
        settings.OPENAI_API_KEY = old_settings
        if old_key is not None:
            os.environ["OPENAI_API_KEY"] = old_key
        elif "OPENAI_API_KEY" in os.environ:
            del os.environ["OPENAI_API_KEY"]
