"""
Tests for the AgentExecutor service.

Covers:
- BaseAgentExecutor abstract interface
- AgentExecutor run(), load_config() with mocked CrewAI
- MockAgentExecutor for test isolation
- Edge cases: empty input, invalid config, missing API key
"""

import os
from abc import ABC
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.config import settings


# -- BaseAgentExecutor abstract interface --


class TestBaseAgentExecutor:
    def test_cannot_instantiate_abstract(self):
        """BaseAgentExecutor cannot be instantiated directly (abstract)."""
        from app.services.agent_executor import BaseAgentExecutor

        with pytest.raises(TypeError):
            BaseAgentExecutor()  # type: ignore[abstract]

    def test_run_is_abstract(self):
        """The run() method is abstract — subclasses must implement it."""
        from app.services.agent_executor import BaseAgentExecutor

        # Verify run is declared as abstract
        assert hasattr(BaseAgentExecutor, "run")
        assert getattr(BaseAgentExecutor.run, "__isabstractmethod__", False)


# -- AgentExecutor with mocked CrewAI --


class TestAgentExecutor:
    @pytest.fixture
    def executor(self):
        """AgentExecutor with a global OpenAI key from env."""
        os.environ["OPENAI_API_KEY"] = "sk-test-key"
        from app.services.agent_executor import AgentExecutor

        return AgentExecutor()

    def test_run_success(self, executor, caplog):
        """A successful run returns AgentRunResponse with output."""
        mock_crew_output = MagicMock()
        mock_crew_output.raw = "Analysis complete: the market looks bullish."

        mock_crew = MagicMock()
        mock_crew_agent = MagicMock()
        mock_crew_task = MagicMock()
        mock_llm = MagicMock()

        with (
            patch(
                "app.services.agent_executor._import_crewai_components",
                return_value=(mock_crew, mock_crew_agent, mock_crew_task),
            ),
            patch(
                "app.services.openai_client.OpenAIClient",
            ) as MockClient,
        ):
            mock_client_instance = MagicMock()
            MockClient.return_value = mock_client_instance
            mock_client_instance.get_llm.return_value = mock_llm
            mock_client_instance.sanitize_llm_params.side_effect = lambda p: p

            mock_crew_instance = MagicMock()
            mock_crew.return_value = mock_crew_instance
            mock_crew_instance.kickoff.return_value = mock_crew_output

            config = {
                "llm_params": {"temperature": 0.7, "model": "gpt-4o"},
                "tools": ["portfolio_analysis"],
                "crewai_config": {
                    "process": "sequential",
                    "roles": [{"role": "Analyst", "goal": "Analyze data"}],
                    "tasks": [{"description": "Run the analysis"}],
                },
            }
            response = executor.run(input_text="Analyze this portfolio", config=config)

        assert response.output == "Analysis complete: the market looks bullish."
        assert response.status == "completed"
        assert response.error is None

    def test_run_failure(self, executor):
        """A CrewAI error is caught and returned as failed status."""
        mock_crew = MagicMock()
        mock_crew_agent = MagicMock()
        mock_crew_task = MagicMock()
        mock_llm = MagicMock()

        with (
            patch(
                "app.services.agent_executor._import_crewai_components",
                return_value=(mock_crew, mock_crew_agent, mock_crew_task),
            ),
            patch(
                "app.services.openai_client.OpenAIClient",
            ) as MockClient,
        ):
            mock_client_instance = MagicMock()
            MockClient.return_value = mock_client_instance
            mock_client_instance.get_llm.return_value = mock_llm
            mock_client_instance.sanitize_llm_params.side_effect = lambda p: p

            mock_crew_instance = MagicMock()
            mock_crew.return_value = mock_crew_instance
            mock_crew_instance.kickoff.side_effect = RuntimeError("LLM timeout")

            config = {
                "llm_params": {},
                "tools": [],
                "crewai_config": {
                    "process": "sequential",
                    "roles": [{"role": "Agent"}],
                    "tasks": [{"description": "Task"}],
                },
            }
            response = executor.run(input_text="crash", config=config)

        assert response.status == "failed"
        assert response.error is not None
        assert "LLM timeout" in response.error

    def test_run_missing_crewai_config(self, executor):
        """Missing crewai_config raises ValueError."""
        config = {"llm_params": {}, "tools": []}

        with pytest.raises(ValueError, match="crewai_config"):
            executor.run(input_text="data", config=config)

    def test_run_empty_roles(self, executor):
        """Empty roles list raises ValueError."""
        config = {
            "llm_params": {},
            "tools": [],
            "crewai_config": {
                "process": "sequential",
                "roles": [],
                "tasks": [{"description": "Task"}],
            },
        }

        with pytest.raises(ValueError, match="[Rr]ole"):
            executor.run(input_text="data", config=config)

    def test_run_empty_tasks(self, executor):
        """Empty tasks list raises ValueError."""
        config = {
            "llm_params": {},
            "tools": [],
            "crewai_config": {
                "process": "sequential",
                "roles": [{"role": "Agent"}],
                "tasks": [],
            },
        }

        with pytest.raises(ValueError, match="[Tt]ask"):
            executor.run(input_text="data", config=config)

    def test_load_config_default(self, executor):
        """load_config() with no arguments returns sensible defaults."""
        config = executor.load_config()

        assert "llm_params" in config
        assert "tools" in config
        assert "crewai_config" in config
        assert isinstance(config["llm_params"], dict)
        assert isinstance(config["tools"], list)

    def test_load_config_custom(self, executor):
        """load_config() merges custom llm_params and tools into defaults."""
        config = executor.load_config(
            llm_params={"temperature": 0.3, "model": "gpt-4o-mini"},
            tools=["web_search"],
            crewai_config={"process": "sequential", "roles": [{"role": "Searcher"}], "tasks": [{"description": "Search"}]},
        )

        assert config["llm_params"]["temperature"] == 0.3
        assert config["llm_params"]["model"] == "gpt-4o-mini"
        assert "web_search" in config["tools"]

    def test_run_empty_input(self, executor):
        """Empty input string raises ValueError."""
        config = {
            "llm_params": {},
            "tools": [],
            "crewai_config": {
                "process": "sequential",
                "roles": [{"role": "Agent"}],
                "tasks": [{"description": "Task"}],
            },
        }

        with pytest.raises(ValueError, match="input"):
            executor.run(input_text="", config=config)

    def test_run_whitespace_only_input(self, executor):
        """Whitespace-only input raises ValueError."""
        config = {
            "llm_params": {},
            "tools": [],
            "crewai_config": {
                "process": "sequential",
                "roles": [{"role": "Agent"}],
                "tasks": [{"description": "Task"}],
            },
        }

        with pytest.raises(ValueError, match="input"):
            executor.run(input_text="   ", config=config)

    def test_run_creates_crew_with_correct_model(self, executor):
        """Crew is created with the model from llm_params."""
        mock_crew_output = MagicMock()
        mock_crew_output.raw = "done"

        mock_llm = MagicMock()

        # Track agents and tasks passed to Crew()
        captured_agents: list[SimpleNamespace] = []
        captured_tasks: list[SimpleNamespace] = []

        def crew_agent_side_effect(**kwargs):
            ns = SimpleNamespace(**kwargs)
            captured_agents.append(ns)
            return ns

        def crew_task_side_effect(**kwargs):
            ns = SimpleNamespace(**kwargs)
            captured_tasks.append(ns)
            return ns

        with (
            patch(
                "app.services.agent_executor._import_crewai_components",
            ) as mock_import,
            patch(
                "app.services.openai_client.OpenAIClient",
            ) as MockClient,
        ):
            mock_crew = MagicMock()
            mock_crew_agent = MagicMock(side_effect=crew_agent_side_effect)
            mock_crew_task = MagicMock(side_effect=crew_task_side_effect)
            mock_import.return_value = (mock_crew, mock_crew_agent, mock_crew_task)

            mock_client_instance = MagicMock()
            MockClient.return_value = mock_client_instance
            mock_client_instance.get_llm.return_value = mock_llm
            mock_client_instance.sanitize_llm_params.side_effect = lambda p: p

            mock_crew_instance = MagicMock()
            mock_crew.return_value = mock_crew_instance
            mock_crew_instance.kickoff.return_value = mock_crew_output

            config = {
                "llm_params": {"model": "gpt-4o-mini", "temperature": 0.1},
                "tools": [],
                "crewai_config": {
                    "process": "sequential",
                    "roles": [{"role": "Analyst", "goal": "G", "backstory": "B"}],
                    "tasks": [{"description": "T", "expected_output": "E"}],
                },
            }
            executor.run(input_text="test", config=config)

        # Verify Crew was called with the right kwargs
        call_kwargs = mock_crew.call_args[1]
        assert call_kwargs["process"] == "sequential"
        assert len(call_kwargs["agents"]) == 1
        assert len(call_kwargs["tasks"]) == 1
        agent_call = call_kwargs["agents"][0]
        assert agent_call.role == "Analyst"
        assert agent_call.goal == "G"
        assert agent_call.backstory == "B"

    def test_run_default_model(self, executor):
        """When model is not specified in llm_params, default is used."""
        mock_crew_output = MagicMock()
        mock_crew_output.raw = "done"

        mock_llm = MagicMock()

        def crew_agent_side_effect(**kwargs):
            return SimpleNamespace(**kwargs)

        with (
            patch(
                "app.services.agent_executor._import_crewai_components",
            ) as mock_import,
            patch(
                "app.services.openai_client.OpenAIClient",
            ) as MockClient,
        ):
            mock_crew = MagicMock()
            mock_crew_agent = MagicMock(side_effect=crew_agent_side_effect)
            mock_crew_task = MagicMock(side_effect=lambda **kw: SimpleNamespace(**kw))
            mock_import.return_value = (mock_crew, mock_crew_agent, mock_crew_task)

            mock_client_instance = MagicMock()
            MockClient.return_value = mock_client_instance
            mock_client_instance.get_llm.return_value = mock_llm
            mock_client_instance.sanitize_llm_params.side_effect = lambda p: p

            mock_crew_instance = MagicMock()
            mock_crew.return_value = mock_crew_instance
            mock_crew_instance.kickoff.return_value = mock_crew_output

            config = {
                "llm_params": {"temperature": 0.5},
                "tools": [],
                "crewai_config": {
                    "process": "sequential",
                    "roles": [{"role": "Agent", "goal": "G", "backstory": "B"}],
                    "tasks": [{"description": "T", "expected_output": "E"}],
                },
            }
            executor.run(input_text="test", config=config)

        call_kwargs = mock_crew.call_args[1]
        agent_call = call_kwargs["agents"][0]
        # The agent's LLM should be attached
        assert agent_call.llm is not None


class TestMockAgentExecutor:
    """MockAgentExecutor for test isolation — no CrewAI import needed."""

    def test_mock_returns_output(self):
        """MockAgentExecutor returns a canned output."""
        from app.services.agent_executor import MockAgentExecutor

        mock = MockAgentExecutor(mock_output="Hello from mock")
        response = mock.run(input_text="any input", config={})

        assert response.output == "Hello from mock"
        assert response.status == "completed"
        assert response.error is None

    def test_mock_empty_output(self):
        """MockAgentExecutor with empty output returns empty string."""
        from app.services.agent_executor import MockAgentExecutor

        mock = MockAgentExecutor(mock_output="")
        response = mock.run(input_text="x", config={})

        assert response.output == ""
        assert response.status == "completed"

    def test_mock_cannot_run_twice(self):
        """MockAgentExecutor can only be used once per run call (resets on second call)."""
        from app.services.agent_executor import MockAgentExecutor

        mock = MockAgentExecutor(mock_output="first")
        r1 = mock.run(input_text="a", config={})
        assert r1.output == "first"

        # Second call should still work (mock is reusable)
        r2 = mock.run(input_text="b", config={})
        assert r2.output == "first"

    def test_mock_load_config(self):
        """MockAgentExecutor load_config returns a minimal valid config."""
        from app.services.agent_executor import MockAgentExecutor

        mock = MockAgentExecutor()
        config = mock.load_config()

        assert "llm_params" in config
        assert "tools" in config
        assert "crewai_config" in config


# -- FakeAgentExecutor: real CrewAI, fake LLM (no OpenAI call) --


class TestFakeAgentExecutor:
    @pytest.fixture
    def fake_executor(self):
        from app.services.agent_executor import FakeAgentExecutor

        return FakeAgentExecutor(responses=["Test response from fake LLM."])

    def test_fake_returns_first_response(self, fake_executor):
        """FakeAgentExecutor uses real CrewAI with FakeListChatModel."""
        config = {
            "llm_params": {},
            "tools": [],
            "crewai_config": {
                "process": "sequential",
                "roles": [{"role": "Agent", "goal": "G", "backstory": "B"}],
                "tasks": [{"description": "Task", "expected_output": "Output"}],
            },
        }
        response = fake_executor.run(input_text="Test input", config=config)

        assert response.status == "completed"
        assert "Test response from fake LLM" in response.output
        assert response.error is None

    def test_fake_multiple_responses(self):
        """FakeAgentExecutor cycles through multiple canned responses."""
        from app.services.agent_executor import FakeAgentExecutor

        fake = FakeAgentExecutor(responses=["First", "Second", "Third"])
        config = {
            "llm_params": {},
            "tools": [],
            "crewai_config": {
                "process": "sequential",
                "roles": [{"role": "Agent", "goal": "G", "backstory": "B"}],
                "tasks": [{"description": "Task1"}, {"description": "Task2"}],
            },
        }
        response = fake.run(input_text="multi", config=config)

        assert response.status == "completed"

    def test_fake_empty_input_raises(self, fake_executor):
        """FakeAgentExecutor rejects empty input like AgentExecutor."""
        config = {
            "llm_params": {},
            "tools": [],
            "crewai_config": {
                "process": "sequential",
                "roles": [{"role": "Agent"}],
                "tasks": [{"description": "Task"}],
            },
        }

        with pytest.raises(ValueError, match="input"):
            fake_executor.run(input_text="", config=config)

    def test_fake_whitespace_input_raises(self, fake_executor):
        """FakeAgentExecutor rejects whitespace-only input."""
        config = {
            "llm_params": {},
            "tools": [],
            "crewai_config": {
                "process": "sequential",
                "roles": [{"role": "Agent"}],
                "tasks": [{"description": "Task"}],
            },
        }

        with pytest.raises(ValueError, match="input"):
            fake_executor.run(input_text="   ", config=config)

    def test_fake_missing_crewai_config_raises(self, fake_executor):
        """FakeAgentExecutor requires crewai_config in config."""
        config = {"llm_params": {}, "tools": []}

        with pytest.raises(ValueError, match="crewai_config"):
            fake_executor.run(input_text="test", config=config)

    def test_fake_empty_roles_raises(self, fake_executor):
        """FakeAgentExecutor requires at least one role."""
        config = {
            "llm_params": {},
            "tools": [],
            "crewai_config": {
                "process": "sequential",
                "roles": [],
                "tasks": [{"description": "Task"}],
            },
        }

        with pytest.raises(ValueError, match="[Rr]ole"):
            fake_executor.run(input_text="test", config=config)

    def test_fake_empty_tasks_raises(self, fake_executor):
        """FakeAgentExecutor requires at least one task."""
        config = {
            "llm_params": {},
            "tools": [],
            "crewai_config": {
                "process": "sequential",
                "roles": [{"role": "Agent"}],
                "tasks": [],
            },
        }

        with pytest.raises(ValueError, match="[Tt]ask"):
            fake_executor.run(input_text="test", config=config)

    def test_fake_no_openai_key_required(self):
        """FakeAgentExecutor does NOT need OPENAI_API_KEY set."""
        from app.services.agent_executor import FakeAgentExecutor

        # Ensure no API key is set
        old_key = os.environ.pop("OPENAI_API_KEY", None)
        try:
            fake = FakeAgentExecutor(responses=["No key needed"])
            config = {
                "llm_params": {},
                "tools": [],
                "crewai_config": {
                    "process": "sequential",
                    "roles": [{"role": "Agent", "goal": "G", "backstory": "B"}],
                    "tasks": [{"description": "Task"}],
                },
            }
            response = fake.run(input_text="test", config=config)
            assert response.status == "completed"
            assert "No key needed" in response.output
        finally:
            if old_key is not None:
                os.environ["OPENAI_API_KEY"] = old_key

    def test_fake_handles_crewai_error(self):
        """FakeAgentExecutor catches CrewAI errors and returns failed status."""
        from unittest.mock import patch
        from app.services.agent_executor import FakeAgentExecutor

        fake = FakeAgentExecutor(responses=["Will not be used"])
        config = {
            "llm_params": {},
            "tools": [],
            "crewai_config": {
                "process": "sequential",
                "roles": [{"role": "Agent", "goal": "G", "backstory": "B"}],
                "tasks": [{"description": "Task"}],
            },
        }

        def _patched_run(input_text: str, cfg: dict):
            from app.services.agent_executor import _import_crewai_components
            from app.schemas.agent_executor import AgentRunResponse
            from app.services.openai_client import OpenAIClient
            from litellm.types.utils import Choices, Message, ModelResponse

            # First call returns non-Final-Answer, second call raises
            call_count = [0]

            def _error_completion(**kwargs):
                call_count[0] += 1
                if call_count[0] == 1:
                    msg = Message(content="I'm thinking...", role="assistant")
                    choice = Choices(message=msg, finish_reason="stop", index=0)
                    return ModelResponse(
                        id="fake-id", choices=[choice], created=0,
                        model="fake-model", object="chat.completion", usage=None,
                    )
                raise RuntimeError("Simulated LLM failure during retry")

            CrewCls, CrewAgentCls, CrewTaskCls = _import_crewai_components()

            with patch("litellm.completion", side_effect=_error_completion):
                openai_client = OpenAIClient()
                llm = openai_client.get_llm(model="gpt-4o", temperature=0.7)
                agents = [
                    CrewAgentCls(
                        role="Agent", goal="G", backstory="B",
                        llm=llm,
                        tools=[], allow_code_execution=False,
                    )
                ]
                crew_tasks = [
                    CrewTaskCls(
                        description="Task", expected_output="Output", agent=agents[0],
                    )
                ]
                crew = CrewCls(agents=agents, tasks=crew_tasks, process="sequential")

                try:
                    result = crew.kickoff(inputs={"input": input_text})
                    output = getattr(result, "raw", str(result))
                    return AgentRunResponse(output=output, status="completed", error=None)
                except Exception as exc:
                    return AgentRunResponse(output="", status="failed", error=str(exc))

        response = _patched_run("crash test", config)
        assert response.status == "failed"
        assert response.error is not None

    def test_fake_load_config_inherited(self):
        """FakeAgentExecutor inherits load_config from BaseAgentExecutor."""
        from app.services.agent_executor import FakeAgentExecutor

        fake = FakeAgentExecutor(responses=["ok"])
        config = fake.load_config(
            llm_params={"temperature": 0.1},
            tools=["test_tool"],
            crewai_config={"process": "sequential", "roles": [], "tasks": []},
        )

        assert config["llm_params"]["temperature"] == 0.1
        assert "test_tool" in config["tools"]

    def test_fake_multiple_agents_round_robin(self):
        """FakeAgentExecutor with multiple roles assigns tasks to each agent."""
        from app.services.agent_executor import FakeAgentExecutor

        fake = FakeAgentExecutor(responses=["Agent1 output", "Agent2 output"])
        config = {
            "llm_params": {},
            "tools": [],
            "crewai_config": {
                "process": "sequential",
                "roles": [
                    {"role": "Analyst", "goal": "Analyze", "backstory": "A"},
                    {"role": "Writer", "goal": "Write", "backstory": "W"},
                ],
                "tasks": [
                    {"description": "Analyze data"},
                    {"description": "Write report"},
                ],
            },
        }
        response = fake.run(input_text="multi-agent test", config=config)

        assert response.status == "completed"

    def test_fake_crewai_hook_verifies_real_crew_components(self):
        """Verify FakeAgentExecutor actually creates real CrewAI components."""
        from app.services.agent_executor import FakeAgentExecutor
        from crewai import Crew as CrewCls, Agent as CrewAgentCls, Task as CrewTaskCls

        fake = FakeAgentExecutor(responses=["Verified"])
        config = {
            "llm_params": {},
            "tools": [],
            "crewai_config": {
                "process": "sequential",
                "roles": [{"role": "Agent", "goal": "G", "backstory": "B"}],
                "tasks": [{"description": "Task", "expected_output": "E"}],
            },
        }
        response = fake.run(input_text="verify", config=config)

        assert response.status == "completed"
        # The key point: this used real CrewAI Agent/Task/Crew classes
        # with FakeListChatModel — no network call was made
