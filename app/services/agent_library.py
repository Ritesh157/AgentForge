"""
AgentForge — AgentLibrary Service (P5-1)

Registry of reusable agent templates. In-process templates are stored as
:class:`app.models.agent_template.AgentTemplate` instances (the same model
used by the DB-backed ``agent_templates`` table), keyed by template id.

Public API (per LLD):
- ``list_templates()``  — list available templates (optionally filtered)
- ``get_template()``    — fetch one template by id
- ``register()``        — add or refresh a template in the store
- ``get_template_config()`` / ``build_agent_config()`` — config helpers
  used when creating agents from templates

The REST endpoints (``GET /api/library/`` etc.) come in P5-2; they will
read templates through this service and can persist them to PostgreSQL
via the existing AgentTemplate model.
"""

import copy
import logging
import threading

from app.models.agent_template import AgentTemplate
from .agent_executor import BaseAgentExecutor

logger = logging.getLogger("agentforge.library")


class AgentForgeAgentLibrary:
    """Template registry backed by :class:`AgentTemplate` records.

    Thread-safe: registrations and reads are guarded by a lock so the
    registry can be used from FastAPI request handlers and background
    tasks without races.
    """

    def __init__(self, executor: BaseAgentExecutor | None = None) -> None:
        self._templates: dict[str, AgentTemplate] = {}
        self._lock = threading.Lock()
        self._executor = executor or BaseAgentExecutorSubstitute()

    # -- registration ----------------------------------------------------

    def register(self, template: dict | AgentTemplate) -> AgentTemplate:
        """Add or refresh a template in the store.

        Args:
            template: an :class:`AgentTemplate` instance, or a dict with
                keys ``id`` and ``name`` (required) and ``description``,
                ``category``, ``config``, ``is_official``, ``is_active``
                (optional).

        Returns:
            The stored :class:`AgentTemplate`.

        Raises:
            ValueError: if ``id`` or ``name`` is empty, ``config`` is not
                a dict, or the id is already registered with a different
                template. Re-registering an identical template is a no-op.
        """
        if isinstance(template, AgentTemplate):
            tpl_id = template.id
            name = template.name
            config = template.config if template.config is not None else {}
            if not isinstance(config, dict):
                raise ValueError("AgentTemplate.config must be a dict")
            description = template.description
            category = template.category
            is_official = bool(template.is_official)
            is_active = bool(template.is_active)
        elif isinstance(template, dict):
            tpl_id = template.get("id")
            name = template.get("name")
            config = template.get("config", {})
            if not isinstance(config, dict):
                raise ValueError("Template 'config' must be a dict")
            description = template.get("description")
            category = template.get("category")
            is_official = bool(template.get("is_official", False))
            is_active = bool(template.get("is_active", True))
        else:
            raise TypeError(
                f"Template must be an AgentTemplate or dict, got {type(template).__name__}"
            )

        if not isinstance(tpl_id, str) or not tpl_id.strip():
            raise ValueError("Template 'id' must be a non-empty string")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Template 'name' must be a non-empty string")

        with self._lock:
            existing = self._templates.get(tpl_id)
            if existing is not None:
                if (
                    existing.name == name
                    and (existing.config or {}) == config
                    and existing.is_official == is_official
                    and existing.is_active == is_active
                ):
                    return existing  # idempotent re-registration
                raise ValueError(
                    f"Template '{tpl_id}' is already registered with different data"
                )

            stored = AgentTemplate(
                id=tpl_id,
                name=name,
                description=description,
                category=category,
                config=config,
                is_official=is_official,
                is_active=is_active,
            )
            # Populate server-side defaults without a DB session.
            if stored.created_at is None:
                stored.created_at = stored.__table__.c.created_at.default.arg(None)
            self._templates[tpl_id] = stored
            logger.info("Registered template: %s (%s)", tpl_id, name)
            return stored

    # -- reads -------------------------------------------------------------

    def list_templates(
        self,
        category: str | None = None,
        is_official: bool | None = None,
    ) -> list[AgentTemplate]:
        """List available templates, sorted by name.

        Only active templates are returned. Optionally filter by
        ``category`` (case-insensitive) and ``is_official``.
        """
        with self._lock:
            templates = [t for t in self._templates.values() if t.is_active]

        if category is not None:
            wanted = category.strip().lower()
            templates = [
                t for t in templates if (t.category or "").lower() == wanted
            ]
        if is_official is not None:
            templates = [t for t in templates if bool(t.is_official) == is_official]

        return sorted(templates, key=lambda t: t.name)

    def get_template(self, template_id: str) -> AgentTemplate:
        """Fetch one active template by id.

        Returns a copy so callers cannot mutate the registry's record.

        Raises:
            KeyError: if the id is unknown or the template is inactive.
        """
        with self._lock:
            tpl = self._templates.get(template_id)
        if tpl is None or not tpl.is_active:
            raise KeyError(f"Template '{template_id}' not found")
        clone = copy.copy(tpl)
        clone.config = copy.deepcopy(tpl.config or {})
        return clone

    def has(self, template_id: str) -> bool:
        """Check whether an active template with this id exists."""
        try:
            self.get_template(template_id)
            return True
        except KeyError:
            return False

    # -- config helpers ----------------------------------------------------

    def get_template_config(self, template_id: str) -> dict:
        """Return the template's default config merged with executor defaults.

        The result has keys ``llm_params``, ``tools`` and ``crewai_config``
        and can be passed straight to an :class:`AgentExecutor`.
        """
        tpl = self.get_template(template_id)
        config = tpl.config or {}
        return self._executor.load_config(
            llm_params=config.get("llm_params"),
            tools=config.get("tools"),
            crewai_config=config.get("crewai_config"),
        )

    def build_agent_config(
        self, template_id: str, custom_config: dict | None = None
    ) -> dict:
        """Merge a custom config over the template's defaults.

        ``custom_config`` may override ``llm_params`` keys, ``tools`` or
        ``crewai_config``; anything not provided falls back to the
        template (then to executor defaults).

        Raises:
            KeyError: if the template does not exist.
            ValueError: if ``custom_config`` is not a dict.
        """
        if custom_config is not None and not isinstance(custom_config, dict):
            raise ValueError("custom_config must be a dict or None")

        config = self.get_template(template_id).config or {}
        custom = custom_config or {}
        merged = {
            "llm_params": {**config.get("llm_params", {}), **custom.get("llm_params", {})},
            "tools": custom.get("tools", config.get("tools", [])),
            "crewai_config": {
                **config.get("crewai_config", {}),
                **custom.get("crewai_config", {}),
            },
        }
        return self._executor.load_config(**merged)


class BaseAgentExecutorSubstitute(BaseAgentExecutor):
    """Config-only executor used for default merging.

    ``load_config`` is implemented on the abstract base, so this concrete
    subclass only needs to provide ``run`` — which the library never calls.
    """

    def run(self, input_text: str, config: dict) -> object:
        raise NotImplementedError("AgentLibrary only merges configs; it never runs agents")


# ---------------------------------------------------------------------------
# Global singleton
# ---------------------------------------------------------------------------

agent_library = AgentForgeAgentLibrary()
"""The global template registry. Import and use directly:

    from app.services.agent_library import agent_library
    agent_library.register({"id": "tpl-1", "name": "Portfolio Analyser", ...})
"""

# Convenience alias matching the LLD class name.
AgentLibrary = AgentForgeAgentLibrary