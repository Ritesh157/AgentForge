"""
AgentForge — OpenAI API Client

Manages a single global OpenAI API key from server secrets.
Used by AgentExecutor to create ChatOpenAI instances.
Never stores or accepts per-agent keys.

Hard rule (from CLAUDE.md / HLD):
- Single OpenAI key from env; never store per-agent keys.
- `openai_api_key` in AgentConfig is ignored.
"""

import logging
import os
from typing import Any

from app.config import settings

logger = logging.getLogger("agentforge.openai")


class OpenAIClient:
    """Thin wrapper around langchain_openai.ChatOpenAI that enforces a single global key.

    The API key is read from ``settings.OPENAI_API_KEY`` (which itself reads
    the ``OPENAI_API_KEY`` environment variable or ``.env`` file).

    Per-agent API keys are **never** accepted. Any attempt to pass ``api_key``
    in ``llm_params`` will be silently ignored with a warning.

    Example:
        ```python
        client = OpenAIClient()
        llm = client.get_llm(model="gpt-4o", temperature=0.7)
        ```
    """

    def __init__(self) -> None:
        self._api_key: str | None = None  # resolved lazily
        self._key_checked = False

    def _resolve_key(self) -> str:
        """Resolve and validate the global API key.

        Returns the key string (may still be a placeholder like "sk-test-..."
        in test environments; empty string raises).

        Raises:
            ValueError: if the key is not set (empty or whitespace).
        """
        if self._key_checked:
            return self._api_key or ""

        # First try settings (which reads .env / env vars)
        key = settings.OPENAI_API_KEY

        # Fallback: direct env var (shouldn't be needed, but defensive)
        if not key:
            key = os.environ.get("OPENAI_API_KEY", "")

        self._api_key = key.strip() if key else ""
        self._key_checked = True

        if not self._api_key:
            logger.error("OPENAI_API_KEY is not set. Agent execution will fail.")
            raise ValueError(
                "OPENAI_API_KEY is not configured. "
                "Set it in your .env file or as an environment variable."
            )

        logger.info("OpenAI API key loaded from environment.")
        return self._api_key

    def is_configured(self) -> bool:
        """Check whether a non-empty API key is available.

        Returns True if the key has been resolved and is non-empty.
        Returns False if the key is missing (does NOT raise).

        Useful for health checks and graceful degradation.
        """
        try:
            self._resolve_key()
            return bool(self._api_key)
        except ValueError:
            return False

    def get_llm(
        self,
        model: str = "gpt-4o",
        temperature: float = 0.7,
        max_tokens: int = 2048,
        **extra_kwargs: Any,
    ) -> Any:
        """Create a ChatOpenAI instance with the global key.

        Args:
            model: OpenAI model name (e.g. "gpt-4o", "gpt-4o-mini").
            temperature: Sampling temperature (0.0-1.0).
            max_tokens: Maximum output tokens.
            **extra_kwargs: Additional kwargs passed to ChatOpenAI.

        Returns:
            A configured ``ChatOpenAI`` instance.

        Raises:
            ValueError: if the API key is not configured.

        Note:
            If ``api_key`` is present in ``extra_kwargs``, it will be
            **ignored** (hard rule: single global key) and a warning is logged.
        """
        api_key = self._resolve_key()

        # Hard rule: never accept a per-agent key
        if "api_key" in extra_kwargs:
            logger.warning(
                "Per-agent api_key in LLM params is ignored. "
                "Only the global OPENAI_API_KEY is used."
            )
            extra_kwargs.pop("api_key")

        # Also strip base_url overrides that might carry embedded keys
        if "openai_api_key" in extra_kwargs:
            logger.warning(
                "openai_api_key in LLM params is ignored. "
                "Only the global OPENAI_API_KEY is used."
            )
            extra_kwargs.pop("openai_api_key")

        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model_name=model,
            temperature=temperature,
            max_tokens=max_tokens,
            api_key=api_key,
            **extra_kwargs,
        )

    def sanitize_llm_params(self, llm_params: dict[str, Any]) -> dict[str, Any]:
        """Remove any API key fields from a config dict.

        Used by AgentExecutor to sanitize user-provided llm_params before
        creating the LLM. This ensures ``openai_api_key`` and ``api_key``
        from AgentConfig never reach ChatOpenAI.

        Args:
            llm_params: A dict with LLM parameters (may contain keys to strip).

        Returns:
            A new dict with key-related fields removed.
        """
        sanitized = dict(llm_params)
        removed = []
        for key_name in ("api_key", "openai_api_key", "openai_api_base"):
            if key_name in sanitized:
                removed.append(key_name)
                del sanitized[key_name]

        if removed:
            logger.warning(
                "Sanitized LLM params: removed %s (global key is used instead)",
                ", ".join(removed),
            )

        return sanitized
