"""
AgentForge — Skill Version Registry (P6-5)

Agents pin to a skill version in ``AgentConfig.tools``. Each entry is a
*pin string*:

- ``"portfolio_analysis"``         — bare name, resolves to the version
  currently registered for that skill (normalised to
  ``portfolio_analysis@1.0.0`` when stored).
- ``"portfolio_analysis@1.0.0"``   — exact semver pin.
- ``"portfolio_analysis@1"``       — major-version pin; resolves to any
  registered version whose major matches.

The :class:`SkillRegistry` maps ``name -> {version -> tool class}`` so a
skill can ship several versions side by side. :class:`AgentExecutor`
resolves the pins from the agent config to live tool instances.

Version rules:
- A skill class declares its version via the ``skill_version`` attribute
  on :class:`app.skills.base_skill.BaseSkill` (default ``"1.0.0"``).
- Registering the same name with the same version is idempotent; the
  same name with a *different* version raises ``ValueError``.
- Resolving an unknown skill name or a version that is not registered
  raises :class:`SkillVersionMismatch`.

Usage:
    from app.skills.registry import skill_registry

    skill_registry.register(PortfolioAnalysisSkill)   # startup
    tools = skill_registry.resolve(["portfolio_analysis@1.0.0"])
"""

import logging
import re
from typing import Type

from app.tools.base_tool import AgentForgeBaseTool
from app.tools.registry import tool_registry

logger = logging.getLogger("agentforge.skills.registry")

DEFAULT_SKILL_VERSION = "1.0.0"
"""Version assumed for pins without an explicit version."""

_VERSION_ATTR = "skill_version"
"""The attribute name carrying the version.

The version lives in ``__pydantic_fields__`` (a class attribute is
shadowed by pydantic's ``ModelMetaclass``), with a plain class-attribute
fallback for non-pydantic tool classes.
"""

# Pin format: "name" or "name@version"; version is a numeric semver-ish
# string ("1", "1.2", "1.2.3"). Names are non-empty, contain no '@' and
# no whitespace.
_PIN_RE = re.compile(r"(?P<name>[^@\s]+?)(?:@(?P<version>\d+(?:\.\d+)*))?$")


class SkillVersionMismatch(Exception):
    """Raised when a pin names an unknown skill or an unregistered version."""


def parse_tool_pin(pin: str) -> tuple[str, str]:
    """Split a tool pin into ``(name, version)``.

    Args:
        pin: ``"name"``, ``"name@major"`` or ``"name@major.minor.patch"``.

    Returns:
        The skill name and the version string. A bare name returns the
        default version :data:`DEFAULT_SKILL_VERSION`.

    Raises:
        SkillVersionMismatch: If *pin* is not a string or does not match
            the pin format.
    """
    if not isinstance(pin, str):
        raise SkillVersionMismatch(
            f"Tool pin must be a string, got {type(pin).__name__}"
        )
    if not pin.strip():
        raise SkillVersionMismatch("Tool pin must not be empty")
    match = _PIN_RE.match(pin.strip())
    if match is None or not match.group("name"):
        raise SkillVersionMismatch(
            f"Malformed tool pin '{pin}': expected 'name' or 'name@version' "
            "(version like 1.0.0)"
        )
    name = match.group("name")
    version = match.group("version") or DEFAULT_SKILL_VERSION
    return name, version


def skill_class_name(tool_class: Type[AgentForgeBaseTool]) -> str:
    """Read the ``name`` field of a tool class (pydantic or attribute)."""
    pydantic_fields = getattr(tool_class, "__pydantic_fields__", {})
    name_field = pydantic_fields.get("name")
    if name_field is not None and isinstance(name_field.default, str):
        return name_field.default
    name = getattr(tool_class, "name", None)
    if not isinstance(name, str) or not name.strip():
        raise ValueError(
            f"Tool class {tool_class.__name__} must declare a non-empty 'name'."
        )
    return name


def skill_class_version(tool_class: Type[AgentForgeBaseTool]) -> str:
    """Read the ``skill_version`` field of a tool class.

    Checks the pydantic fields first (class attributes are shadowed by
    pydantic's ``ModelMetaclass``), then falls back to a plain class
    attribute for non-pydantic tool classes.
    """
    pydantic_fields = getattr(tool_class, "__pydantic_fields__", {})
    field = pydantic_fields.get(_VERSION_ATTR)
    version = getattr(field, "default", None) if field is not None else None
    if not isinstance(version, str) or not version.strip():
        version = getattr(tool_class, _VERSION_ATTR, None)
    if not isinstance(version, str) or not version.strip():
        return DEFAULT_SKILL_VERSION
    return version.strip()


class SkillRegistry:
    """Registry mapping skill names to their registered versions.

    Each skill name maps to ``{version: tool_class}``, so several
    versions of the same skill can coexist (e.g. ``1.0.0`` and ``2.0.0``
    of ``portfolio_analysis``).
    """

    def __init__(self) -> None:
        self._skills: dict[str, dict[str, Type[AgentForgeBaseTool]]] = {}

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    def register(self, tool_class: Type[AgentForgeBaseTool]) -> None:
        """Register a tool (or skill) class under ``name@skill_version``.

        Idempotent for the same class; registering a *different* class
        under the same name and version raises ``ValueError``.

        Raises:
            TypeError: If *tool_class* is not an AgentForgeBaseTool.
            ValueError: If the name/version conflicts with a different class.
        """
        if not (isinstance(tool_class, type) and issubclass(tool_class, AgentForgeBaseTool)):
            raise TypeError(
                f"Can only register AgentForgeBaseTool subclasses, got {tool_class!r}"
            )

        name = skill_class_name(tool_class)
        version = skill_class_version(tool_class)

        versions = self._skills.setdefault(name, {})
        existing = versions.get(version)
        if existing is not None:
            if existing is tool_class:
                return  # idempotent
            raise ValueError(
                f"Skill '{name}@{version}' is already registered by "
                f"{existing.__name__}"
            )

        versions[version] = tool_class
        logger.info("Registered skill: %s@%s (%s)", name, version, tool_class.__name__)

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------

    def list_skill_names(self) -> list[str]:
        """Sorted list of all registered skill names."""
        return sorted(self._skills.keys())

    def list_versions(self, name: str) -> list[str]:
        """Sorted list of registered versions for *name* (``[]`` if unknown)."""
        return sorted(self._skills.get(name, {}).keys())

    # ------------------------------------------------------------------
    # Resolution
    # ------------------------------------------------------------------

    def get(self, name: str, version: str = DEFAULT_SKILL_VERSION) -> AgentForgeBaseTool:
        """Create a fresh instance for ``name@version``.

        A *version* may be exact (``"1.0.0"``) or major-only (``"1"``);
        a major-only pin resolves to any registered version whose major
        component matches.

        Raises:
            SkillVersionMismatch: If the skill or version is unknown.
        """
        versions = self._skills.get(name)
        if not versions:
            raise SkillVersionMismatch(f"Skill '{name}' is not registered")

        tool_class: Type[AgentForgeBaseTool] | None = None
        if version in versions:
            tool_class = versions[version]
        else:
            major = version.split(".", 1)[0]
            candidates = [
                v for v in versions if v == major or v.split(".", 1)[0] == major
            ]
            if len(candidates) == 1:
                tool_class = versions[candidates[0]]
            elif candidates:
                # Deterministic: highest matching version wins.
                best = max(candidates, key=lambda v: tuple(int(p) for p in v.split(".")))
                tool_class = versions[best]

        if tool_class is None:
            raise SkillVersionMismatch(
                f"Skill '{name}@{version}' is not registered "
                f"(available versions: {sorted(versions.keys())})"
            )
        return tool_class()

    def resolve(self, pins: list[str]) -> list[AgentForgeBaseTool]:
        """Resolve a list of pins to fresh tool instances.

        Pins are validated with :func:`parse_tool_pin`; malformed or
        unknown entries are skipped with a warning so one bad pin never
        breaks an agent run (CRUD validation rejects them earlier).

        Args:
            pins: List of ``"name"`` or ``"name@version"`` strings.

        Returns:
            A list of tool instances (LangChain BaseTool objects).
        """
        tools: list[AgentForgeBaseTool] = []
        for pin in pins or []:
            try:
                name, version = parse_tool_pin(pin)
                tools.append(self.get(name, version))
            except (SkillVersionMismatch, ValueError) as exc:
                logger.warning("Skipping tool pin '%s': %s", pin, exc)
        return tools

    def validate(self, pins: list[str]) -> list[str]:
        """Validate pins strictly and return them normalised to ``name@version``.

        Unlike :meth:`resolve`, every entry must be well formed and
        registered — this is the gate for agent CRUD so bad pins are
        rejected at write time with a 400.

        Args:
            pins: List of ``"name"`` or ``"name@version"`` strings.

        Returns:
            Normalised pins, e.g. ``["portfolio_analysis@1.0.0",
            "risk_assessment@2"]``.

        Raises:
            SkillVersionMismatch: On the first malformed, unknown or
                unregistered pin.
        """
        normalised: list[str] = []
        for pin in pins or []:
            name, version = parse_tool_pin(pin)  # raises on malformed
            self.get(name, version)  # raises on unknown skill/version
            if version == DEFAULT_SKILL_VERSION:
                normalised.append(f"{name}@{version}")
            else:
                # keep the pin exactly as given (major pins stay major)
                normalised.append(f"{name}@{version}")
        return normalised

    # ------------------------------------------------------------------
    # Copying
    # ------------------------------------------------------------------

    def fork(self) -> "SkillRegistry":
        """Return an independent copy of this registry (for tests)."""
        clone = SkillRegistry()
        clone._skills = {
            name: dict(versions) for name, versions in self._skills.items()
        }
        return clone

    def sync_to_tool_registry(self) -> None:
        """Mirror every registered skill into the plain tool registry.

        Keeps ``tool_registry`` (used by the executor fallback path) in
        step with the versioned registry so both resolve the same classes.
        """
        for versions in self._skills.values():
            for tool_class in versions.values():
                if not tool_registry.has(skill_class_name(tool_class)):
                    tool_registry.register(tool_class)


# ---------------------------------------------------------------------------
# Global singleton
# ---------------------------------------------------------------------------

skill_registry = SkillRegistry()
"""The global versioned skill registry.

    from app.skills.registry import skill_registry

    skill_registry.register(PortfolioAnalysisSkill)          # startup
    skill_registry.validate(["portfolio_analysis@1.0.0"])    # CRUD gate
    tools = skill_registry.resolve(agent_config.tools)       # executor
"""


__all__ = [
    "DEFAULT_SKILL_VERSION",
    "SkillRegistry",
    "SkillVersionMismatch",
    "parse_tool_pin",
    "skill_registry",
]