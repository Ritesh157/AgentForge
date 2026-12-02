"""
Tests for the LangChain tool scaffolding: base class and registry.

Covers:
- AgentForgeBaseTool: extends langchain.tools.BaseTool, provides _run, logging
- ToolRegistry: register, get, resolve, list tools by name
- Edge cases: duplicate registration, missing tool, empty tool name
"""

import pytest

from app.tools.base_tool import AgentForgeBaseTool
from app.tools.registry import ToolRegistry, tool_registry


# -- AgentForgeBaseTool --


class _TestTool(AgentForgeBaseTool):
    name: str = "test_tool"
    description: str = "A test tool"

    def _run(self, query: str, **kwargs) -> str:
        return f"result({query})"


class TestAgentForgeBaseTool:
    def test_inherits_from_langchain_basetool(self):
        """AgentForgeBaseTool is a subclass of langchain.tools.BaseTool."""
        from langchain.tools import BaseTool

        assert issubclass(AgentForgeBaseTool, BaseTool)

    def test_tool_has_name_and_description(self):
        """A concrete tool has name and description attributes."""
        tool = _TestTool()
        assert tool.name == "test_tool"
        assert tool.description == "A test tool"

    def test_tool_run_returns_result(self):
        """Calling the tool invokes _run and returns the result."""
        tool = _TestTool()
        result = tool.run("hello")
        assert result == "result(hello)"

    def test_tool_run_with_dict_input(self):
        """Calling the tool with a dict input passes kwargs to _run."""
        tool = _TestTool()
        result = tool.run({"query": "world"})
        assert result == "result(world)"

    def test_tool_metadata(self):
        """AgentForgeBaseTool stores extra metadata fields."""
        tool = _TestTool(domain="finance", tags=["risk", "portfolio"])
        assert tool.domain == "finance"
        assert "risk" in tool.tags
        assert "portfolio" in tool.tags

    def test_tool_default_metadata(self):
        """Default metadata: no domain, empty tags."""
        tool = _TestTool()
        assert tool.domain is None
        assert tool.tags == []

    def test_tool_run_empty_query(self):
        """_run can handle an empty query string."""
        tool = _TestTool()
        result = tool.run("")
        assert result == "result()"


# -- ToolRegistry --


class _FooTool(AgentForgeBaseTool):
    name: str = "foo_tool"
    description: str = "Foo tool for testing"

    def _run(self, **kwargs) -> str:
        return "foo"


class _BarTool(AgentForgeBaseTool):
    name: str = "bar_tool"
    description: str = "Bar tool for testing"

    def _run(self, **kwargs) -> str:
        return "bar"


class TestToolRegistry:
    @pytest.fixture
    def registry(self):
        """A fresh ToolRegistry for each test."""
        return ToolRegistry()

    def test_register_and_get(self, registry):
        """Register a tool class and retrieve it by name."""
        registry.register(_FooTool)
        tool = registry.get("foo_tool")
        assert tool is not None
        assert tool.name == "foo_tool"

    def test_register_same_class_twice_is_idempotent(self, registry):
        """Registering the same class twice does not raise."""
        registry.register(_FooTool)
        registry.register(_FooTool)
        tool = registry.get("foo_tool")
        assert tool is not None

    def test_register_duplicate_name_raises(self, registry):
        """Registering two different classes with the same name raises ValueError."""

        class _Dup1(AgentForgeBaseTool):
            name: str = "dup"
            description: str = "First"

            def _run(self, **kwargs) -> str:
                return "first"

        class _Dup2(AgentForgeBaseTool):
            name: str = "dup"
            description: str = "Second"

            def _run(self, **kwargs) -> str:
                return "second"

        registry.register(_Dup1)
        with pytest.raises(ValueError, match="already registered"):
            registry.register(_Dup2)

    def test_register_empty_name_raises(self, registry):
        """Registering a tool with an empty name raises ValueError."""

        class _Empty(AgentForgeBaseTool):
            name: str = ""
            description: str = "Empty"

            def _run(self, **kwargs) -> str:
                return ""

        with pytest.raises(ValueError, match="name"):
            registry.register(_Empty)

    def test_get_missing_tool_raises_keyerror(self, registry):
        """Getting a tool that is not registered raises KeyError."""
        with pytest.raises(KeyError):
            registry.get("nonexistent")

    def test_get_optional_missing_returns_none(self, registry):
        """get() with raise_missing=False returns None for missing tools."""
        result = registry.get("nonexistent", raise_missing=False)
        assert result is None

    def test_list_tools(self, registry):
        """list_tools() returns all registered tool names."""
        registry.register(_FooTool)
        registry.register(_BarTool)
        assert "foo_tool" in registry.list_tools()
        assert "bar_tool" in registry.list_tools()
        assert len(registry.list_tools()) == 2

    def test_list_tools_empty(self, registry):
        """list_tools() returns an empty list when no tools are registered."""
        assert registry.list_tools() == []

    def test_resolve_tool_names(self, registry):
        """resolve_tool_names() returns tool instances for valid names."""
        registry.register(_FooTool)
        registry.register(_BarTool)
        tools = registry.resolve_tool_names(["foo_tool", "bar_tool"])
        assert len(tools) == 2
        assert tools[0].name == "foo_tool"
        assert tools[1].name == "bar_tool"

    def test_resolve_tool_names_empty_list(self, registry):
        """resolve_tool_names() with empty list returns empty list."""
        registry.register(_FooTool)
        tools = registry.resolve_tool_names([])
        assert tools == []

    def test_resolve_tool_names_skips_unknown(self, registry):
        """resolve_tool_names() skips unknown names and warns."""
        registry.register(_FooTool)
        tools = registry.resolve_tool_names(["foo_tool", "unknown_tool"])
        assert len(tools) == 1
        assert tools[0].name == "foo_tool"

    def test_has(self, registry):
        """has() returns True/False for registered/unregistered tools."""
        assert not registry.has("foo_tool")
        registry.register(_FooTool)
        assert registry.has("foo_tool")
        assert not registry.has("bar_tool")


# -- Global tool_registry singleton --


class TestGlobalToolRegistry:
    def test_singleton_is_tool_registry(self):
        """The global tool_registry is a ToolRegistry instance."""
        assert isinstance(tool_registry, ToolRegistry)

    def test_register_on_global(self):
        """Can register and retrieve tools on the global singleton."""
        tool_registry.register(_FooTool)
        tool = tool_registry.get("foo_tool")
        assert tool is not None
        assert tool.name == "foo_tool"
