"""
AgentForge — LangChain Tool Scaffolding

Base class and registry for domain-specific tools (finance, healthcare, etc.)
built on top of LangChain's BaseTool. Tools are registered globally so
AgentExecutor can resolve them by name from agent config.

Usage:
    class MyTool(AgentForgeBaseTool):
        name: str = "my_tool"
        description: str = "Does something useful"
        domain: str = "finance"

        def _run(self, query: str, **kwargs) -> str:
            return f"processed({query})"

    tool_registry.register(MyTool)
"""

from .base_tool import AgentForgeBaseTool
from .registry import ToolRegistry, tool_registry

__all__ = ["AgentForgeBaseTool", "ToolRegistry", "tool_registry"]
