"""
AgentForge — Tool Registry

Central registry for AgentForge tools. The registry maps tool names
to tool class instances, so :class:`AgentExecutor` can resolve tool
names from :class:`AgentConfig.tools` at runtime.

Usage:
    from app.tools import tool_registry

    tool_registry.register(MyTool)

    # In AgentExecutor:
    tools = tool_registry.resolve_tool_names(config.get("tools", []))
"""

import logging
from typing import Any, Type

from langchain.tools import BaseTool

from .base_tool import AgentForgeBaseTool

logger = logging.getLogger("agentforge.tools")


class ToolRegistry:
    """Central registry that maps tool names to tool instances.

    Each tool class is registered once under its ``name`` attribute.
    Retrieval creates a fresh instance so tools are stateless between calls.
    """

    def __init__(self) -> None:
        self._tools: dict[str, Type[AgentForgeBaseTool]] = {}

    def register(self, tool_class: Type[AgentForgeBaseTool]) -> None:
        """Register a tool class by its ``name``.

        If the class is already registered under the same name, this is
        a no-op (idempotent). Registering a different class with the same
        name raises ``ValueError``.

        Args:
            tool_class: A subclass of :class:`AgentForgeBaseTool`.

        Raises:
            ValueError: If the tool name is empty or conflicts with
                a different class already registered.
        """
        if not issubclass(tool_class, AgentForgeBaseTool):
            raise TypeError(
                f"Can only register AgentForgeBaseTool subclasses, got {tool_class.__name__}"
            )

        # Read the `name` field from the pydantic schema or class attr
        pydantic_fields = getattr(tool_class, "__pydantic_fields__", {})
        name_field = pydantic_fields.get("name")
        if name_field is not None and isinstance(name_field.default, str):
            name = name_field.default
        else:
            name = getattr(tool_class, "name", None)
        if name is None or not isinstance(name, str) or not name.strip():
            raise ValueError(
                f"Tool class {tool_class.__name__} must declare a non-empty 'name' attribute."
            )

        if name in self._tools:
            if self._tools[name] is tool_class:
                return  # idempotent
            raise ValueError(
                f"Tool name '{name}' is already registered by {self._tools[name].__name__}"
            )

        self._tools[name] = tool_class
        logger.info("Registered tool: %s (%s)", name, tool_class.__name__)

    def get(
        self, name: str, raise_missing: bool = True
    ) -> AgentForgeBaseTool | None:
        """Get a new tool instance by name.

        Creates a fresh instance each time so tools are stateless
        between agent calls.

        Args:
            name: The registered tool name.
            raise_missing: If False, return None for unknown names.

        Returns:
            A new tool instance, or None if not found and
            raise_missing is False.

        Raises:
            KeyError: If the tool name is not registered and
                raise_missing is True.
        """
        tool_class = self._tools.get(name)
        if tool_class is None:
            if raise_missing:
                raise KeyError(f"Tool '{name}' is not registered")
            return None
        return tool_class()

    def list_tools(self) -> list[str]:
        """Return a sorted list of all registered tool names."""
        return sorted(self._tools.keys())

    def has(self, name: str) -> bool:
        """Check whether a tool name is registered."""
        return name in self._tools

    def resolve_tool_names(
        self, tool_names: list[str]
    ) -> list[BaseTool]:
        """Resolve a list of tool names to tool instances.

        Unknown names are skipped with a warning log.

        Args:
            tool_names: List of registered tool names.

        Returns:
            A list of tool instances (LangChain BaseTool objects).
        """
        tools: list[BaseTool] = []
        for name in tool_names:
            try:
                tools.append(self.get(name))
            except KeyError:
                logger.warning("Tool '%s' is not registered, skipping", name)
        return tools


# ---------------------------------------------------------------------------
# Global singleton
# ---------------------------------------------------------------------------

tool_registry = ToolRegistry()
"""The global tool registry. Import and use directly:

    from app.tools import tool_registry
    tool_registry.register(MyTool)
"""
