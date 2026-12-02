"""
AgentForge — BaseTool

Extends LangChain's BaseTool with AgentForge-specific fields (domain, tags)
and structured logging around tool execution.
"""

import logging
from typing import Any

from langchain.tools import BaseTool as _LangChainBaseTool

logger = logging.getLogger("agentforge.tools")


class AgentForgeBaseTool(_LangChainBaseTool):
    """Base class for all AgentForge tools.

    Adds domain categorisation, optional tags, and logging around
    every tool call. Subclasses only need to implement :meth:`_run`.

    Attributes:
        domain: Optional domain label (e.g. "finance", "healthcare").
        tags: Optional list of tags for filtering/searching tools.
    """

    domain: str | None = None
    """Optional domain this tool belongs to (e.g. 'finance', 'healthcare')."""

    tags: list[str] = []
    """Optional tags for categorising and filtering tools."""

    model_config = {"extra": "allow"}

    def __init__(
        self,
        domain: str | None = None,
        tags: list[str] | None = None,
        **kwargs: Any,
    ) -> None:
        if domain is not None:
            kwargs["domain"] = domain
        if tags is not None:
            kwargs["tags"] = tags
        super().__init__(**kwargs)

    def _run(self, *args: Any, **kwargs: Any) -> Any:
        raise NotImplementedError(
            f"Subclass {type(self).__name__} must implement _run()"
        )

    async def _arun(self, *args: Any, **kwargs: Any) -> Any:
        """Async tools should override this. Default falls back to _run."""
        return self._run(*args, **kwargs)

    def _log_call(self, input_data: str | dict[str, Any]) -> None:
        """Log a tool invocation."""
        logger.info(
            "Tool call: %s(input=%s)",
            self.name,
            str(input_data)[:200],  # truncate long inputs
        )
