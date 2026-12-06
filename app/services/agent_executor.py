"""
AgentForge — AgentExecutor Service

Wraps CrewAI so the framework is swappable. Tests use MockAgentExecutor
or patch the CrewAI imports to avoid network calls.

The abstract BaseAgentExecutor defines the interface; AgentExecutor
delegates to CrewAI; MockAgentExecutor returns canned output for tests.
"""

import logging
from abc import ABC, abstractmethod
from typing import Any

from app.schemas import AgentRunResponse

logger = logging.getLogger("agentforge.executor")

# Default LLM model used when not specified in config
DEFAULT_MODEL = "gpt-4o"
DEFAULT_MAX_TOKENS = 2048
DEFAULT_TEMPERATURE = 0.7


def _import_crewai_components():
    """Lazy import of CrewAI classes.

    Patchable in tests so the real CrewAI is never imported during testing.
    Returns (Crew, Agent, Task).

    Note: ChatOpenAI is no longer returned here. It is created by OpenAIClient.
    """
    from crewai import Crew, Agent as CrewAgent, Task as CrewTask  # noqa: F401

    return Crew, CrewAgent, CrewTask


class BaseAgentExecutor(ABC):
    """Abstract interface for agent execution backends.

    Subclasses provide the concrete orchestration framework (CrewAI,
    LangChain solo, custom, etc.). This keeps the framework swappable.
    """

    @abstractmethod
    def run(self, input_text: str, config: dict[str, Any]) -> AgentRunResponse:
        """Run the agent with *input_text* using *config* and return the result."""

    def load_config(
        self,
        llm_params: dict[str, Any] | None = None,
        tools: list[str] | None = None,
        crewai_config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Merge custom parameters into a default configuration dict.

        Returns a dict with keys ``llm_params``, ``tools`` and ``crewai_config``
        suitable for passing to :meth:`run`.
        """
        default_llm = {
            "model": DEFAULT_MODEL,
            "temperature": DEFAULT_TEMPERATURE,
            "max_tokens": DEFAULT_MAX_TOKENS,
        }
        merged_llm = dict(default_llm)
        if llm_params:
            merged_llm.update(llm_params)

        default_crew = {
            "process": "sequential",
            "roles": [],
            "tasks": [],
        }
        merged_crew = dict(default_crew)
        if crewai_config:
            merged_crew.update(crewai_config)

        return {
            "llm_params": merged_llm,
            "tools": tools if tools is not None else [],
            "crewai_config": merged_crew,
        }


class AgentExecutor(BaseAgentExecutor):
    """Production AgentExecutor that wraps CrewAI.

    CrewAI is imported lazily at :meth:`run` time so tests can mock it
    without the full CrewAI dependency graph being a problem.
    """

    def run(self, input_text: str, config: dict[str, Any]) -> AgentRunResponse:
        """Execute an agent run using CrewAI.

        *input_text* is the user input.
        *config* is a dict with keys ``llm_params``, ``tools`` and ``crewai_config``.

        PHI masking (hard rule): *input_text* is masked before any OpenAI
        call and model output is restored afterwards, so the caller always
        sees the original identifiers back in the output.

        Returns :class:`AgentRunResponse` with ``status='completed'`` on success
        or ``status='failed'`` with an error message.
        """
        # Validate input
        if not input_text or not input_text.strip():
            raise ValueError("input_text must not be empty or whitespace-only")

        # PHI masking: mask identifiers before the OpenAI call
        from app.services.phi_masking import PHIMasker

        masker = PHIMasker()
        mask_result = masker.mask(input_text)
        masked_input = mask_result.masked_text

        # Validate config
        crewai_config = config.get("crewai_config")
        if not crewai_config:
            raise ValueError("config must contain 'crewai_config' with roles and tasks")

        roles = crewai_config.get("roles", [])
        tasks = crewai_config.get("tasks", [])

        if not roles:
            raise ValueError("crewai_config must contain at least one role")
        if not tasks:
            raise ValueError("crewai_config must contain at least one task")

        llm_params = config.get("llm_params", {})

        # Sanitize: remove any per-agent key attempts (hard rule: single global key)
        from app.services.openai_client import OpenAIClient

        openai_client = OpenAIClient()
        sanitized_params = openai_client.sanitize_llm_params(llm_params)

        model = sanitized_params.get("model", DEFAULT_MODEL)
        temperature = sanitized_params.get("temperature", DEFAULT_TEMPERATURE)
        max_tokens = sanitized_params.get("max_tokens", DEFAULT_MAX_TOKENS)

        # Lazy import via patchable helper
        CrewCls, CrewAgentCls, CrewTaskCls = _import_crewai_components()

        # Build LLM using the global key from OpenAIClient
        llm = openai_client.get_llm(
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
        )

        tools = []
        if config.get("tools"):
            try:
                # P6-5: tools may be version pins ("name" or "name@version");
                # the versioned skill registry resolves them.
                from app.skills.registry import skill_registry

                tools = skill_registry.resolve(config["tools"])
            except Exception:
                logger.warning("Failed to resolve tools, continuing without them")

        # Build agents from roles
        agents: list[Any] = []
        for role_def in roles:
            agent = CrewAgentCls(
                role=role_def.get("role", "Agent"),
                goal=role_def.get("goal", "Process the input"),
                backstory=role_def.get("backstory", "You are a helpful assistant."),
                llm=llm,
                tools=tools,
            )
            agents.append(agent)

        # Build tasks
        crew_tasks: list[Any] = []
        for i, task_def in enumerate(tasks):
            assignee = agents[i % len(agents)]
            crew_task = CrewTaskCls(
                description=task_def.get("description", "Process the input"),
                expected_output=task_def.get(
                    "expected_output", "A well-structured response."
                ),
                agent=assignee,
            )
            crew_tasks.append(crew_task)

        # Build crew and run
        process = crewai_config.get("process", "sequential")
        crew = CrewCls(agents=agents, tasks=crew_tasks, process=process)

        try:
            result = crew.kickoff(inputs={"input": masked_input})
            output = getattr(result, "raw", str(result))
            # Restore any PHI tokens the model echoed back in its output
            output = masker.restore(output, mask_result.mapping)
            return AgentRunResponse(output=output, status="completed", error=None)
        except Exception as exc:
            logger.exception("Agent run failed")
            return AgentRunResponse(
                output="",
                status="failed",
                error=str(exc),
            )


class FakeAgentExecutor(BaseAgentExecutor):
    """Test/CI executor: real CrewAI with patched litellm so no OpenAI call is made.

    Creates real CrewAI Agent/Task/Crew components and patches
    ``litellm.completion`` to return canned responses formatted as
    ``Final Answer: …`` so the CrewAI parser terminates cleanly.

    Ideal for integration tests and CI where you want to verify the
    CrewAI wiring (agent creation, task assignment, crew kickoff) without
    hitting the network.
    """

    def __init__(self, responses: list[str] | None = None) -> None:
        self._responses = responses or ["Default fake response"]

    def _build_fake_llm(self) -> Any:
        """Build a ChatOpenAI instance with a fake key for testing.

        Safe because litellm.completion is patched in run() before this is used,
        so no real API calls are made.
        """
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(model_name="gpt-4o", temperature=0.7, api_key="fake")

    def run(self, input_text: str, config: dict[str, Any]) -> AgentRunResponse:
        """Execute an agent run with real CrewAI and a fake LLM."""
        # Validate input
        if not input_text or not input_text.strip():
            raise ValueError("input_text must not be empty or whitespace-only")

        # Validate config
        crewai_config = config.get("crewai_config")
        if not crewai_config:
            raise ValueError("config must contain 'crewai_config' with roles and tasks")

        roles = crewai_config.get("roles", [])
        tasks = crewai_config.get("tasks", [])

        if not roles:
            raise ValueError("crewai_config must contain at least one role")
        if not tasks:
            raise ValueError("crewai_config must contain at least one task")

        # Import real CrewAI components
        CrewCls, CrewAgentCls, CrewTaskCls = _import_crewai_components()

        # Build the canned LLM responses in the format CrewAI's parser expects
        # (Final Answer: ...) so the agent loop terminates after one call.
        formatted_responses = [f"Final Answer: {str(r)}" for r in self._responses]

        # Patch litellm.completion with a proper ModelResponse
        from unittest.mock import patch

        def _fake_litellm_completion(**kwargs: Any) -> Any:
            content = formatted_responses.pop(0) if formatted_responses else "Final Answer: Done"
            from litellm.types.utils import Choices, Message, ModelResponse

            msg = Message(content=content, role="assistant")
            choice = Choices(message=msg, finish_reason="stop", index=0)
            return ModelResponse(
                id="fake-completion-id",
                choices=[choice],
                created=0,
                model="fake-model",
                object="chat.completion",
                usage=None,
            )

        with patch("litellm.completion", side_effect=_fake_litellm_completion):
            # Build agents from roles
            agents: list[Any] = []
            for role_def in roles:
                agent = CrewAgentCls(
                    role=role_def.get("role", "Agent"),
                    goal=role_def.get("goal", "Process the input"),
                    backstory=role_def.get("backstory", "You are a helpful assistant."),
                    llm=self._build_fake_llm(),
                    tools=[],
                    allow_code_execution=False,
                )
                agents.append(agent)

            # Build tasks
            crew_tasks: list[Any] = []
            for i, task_def in enumerate(tasks):
                assignee = agents[i % len(agents)]
                crew_task = CrewTaskCls(
                    description=task_def.get("description", "Process the input"),
                    expected_output=task_def.get(
                        "expected_output", "A well-structured response."
                    ),
                    agent=assignee,
                )
                crew_tasks.append(crew_task)

            # Build crew and run
            process = crewai_config.get("process", "sequential")
            crew = CrewCls(agents=agents, tasks=crew_tasks, process=process)

            try:
                result = crew.kickoff(inputs={"input": input_text})
                output = getattr(result, "raw", str(result))
                return AgentRunResponse(output=output, status="completed", error=None)
            except Exception as exc:
                logger.exception("Agent run failed")
                return AgentRunResponse(
                    output="",
                    status="failed",
                    error=str(exc),
                )


class MockAgentExecutor(BaseAgentExecutor):
    """Test double that returns a canned output without calling CrewAI."""

    def __init__(self, mock_output: str = "Mock agent output") -> None:
        self._mock_output = mock_output

    def run(self, input_text: str, config: dict[str, Any]) -> AgentRunResponse:
        """Return the canned output without any real work."""
        return AgentRunResponse(output=self._mock_output, status="completed", error=None)
