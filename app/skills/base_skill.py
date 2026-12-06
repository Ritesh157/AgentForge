"""
AgentForge — BaseSkill

Base class for all AgentForge domain skills (Phase 6). A skill is a
domain capability an agent can use (finance, healthcare, general). It is
built on the same LangChain tool scaffolding as
:class:`app.tools.base_tool.AgentForgeBaseTool`, so skills plug into the
existing ``tool_registry`` and :class:`AgentExecutor` without changes.

Design:
- Subclasses declare ``name``, ``description`` and ``domain`` and
  implement :meth:`execute`, which returns a dict of structured output.
- :meth:`_run` (the LangChain entry point) parses the input, logs the
  call and serialises the result to a JSON string so skills work
  anywhere a BaseTool works.
- Skills are deterministic and offline: they parse and analyse the input
  they are given; they never call the network or the LLM directly. The
  LLM step is the agent's job (its CrewAI crew); the skill supplies the
  structured analysis the crew reasons over.
- PHI hard rule: finance skills receive financial data, never patient
  data. As defence in depth, :meth:`_run` masks the input with PHIMasker
  before execution, so accidental PHI is de-identified before any
  downstream OpenAI call (the executor masks agent input too).
"""

import json
import logging
from abc import ABC, abstractmethod
from typing import Any

from app.tools.base_tool import AgentForgeBaseTool
from app.tools.registry import tool_registry

logger = logging.getLogger("agentforge.skills")


class BaseSkill(AgentForgeBaseTool, ABC):
    """Base class for domain skills.

    Subclasses set the pydantic fields ``name`` and ``description`` and
    the class attributes ``domain`` and ``tags``, then implement
    :meth:`execute`.
    """

    domain: str | None = None
    tags: list[str] = []

    skill_version: str = "1.0.0"
    """Semver version this skill class implements (P6-5).

    Agents pin to a version in ``AgentConfig.tools`` as ``name`` or
    ``name@version`` (e.g. ``portfolio_analysis@1.0.0``); the global
    skill registry resolves pins to the class registered for that
    version. Bump this when the skill's input/output contract changes.
    """

    @abstractmethod
    def execute(self, input_data: Any) -> dict[str, Any]:
        """Perform the skill's analysis and return structured output.

        Args:
            input_data: JSON string or dict supplied by the agent.

        Returns:
            A JSON-serialisable dict with the skill's results.
        """

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _to_dict(self, input_data: Any) -> dict[str, Any]:
        """Normalise input to a dict.

        A dict is returned as-is; a string is parsed as JSON. Invalid,
        empty or non-dict input is wrapped so skills can report missing
        data instead of crashing the agent run.
        """
        if isinstance(input_data, dict):
            return input_data
        if not isinstance(input_data, str) or not input_data.strip():
            return {}
        try:
            parsed = json.loads(input_data)
        except json.JSONDecodeError:
            logger.warning(
                "Skill '%s' received non-JSON input; passing it as raw_input",
                self.name,
            )
            return {"raw_input": input_data}
        if isinstance(parsed, dict):
            return parsed
        return {"raw_input": parsed}

    def _run(self, *args: Any, **kwargs: Any) -> Any:
        """LangChain entry point: parse, execute, serialise."""
        if args:
            input_data = args[0]
        else:
            input_data = kwargs.get("input_data", kwargs)

        # Defence in depth: mask any PHI that slipped into the input
        # (finance skills must never see patient data; the executor
        # masks agent input before the OpenAI call).
        from app.services.phi_masking import PHIMasker

        if isinstance(input_data, str):
            masker = PHIMasker()
            input_data = masker.mask(input_data).masked_text

        self._log_call(input_data)
        result = self.execute(input_data)
        return json.dumps(result, ensure_ascii=False)

    def register(self) -> None:
        """Register this skill in the global tool registry (idempotent)."""
        tool_registry.register(type(self))


__all__ = ["BaseSkill"]