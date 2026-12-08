"""
P7-5 — Agent Management UI tests.

Covers the management page logic (ui/pages/management.py) and the new
client methods: get_agent, update_agent, delete_agent, run_agent
(POST /api/agents/{id}/run), list_runs (GET /runs/) and get_run
(GET /runs/{run_id}). Deterministic and offline — httpx.MockTransport
only, no Streamlit runtime, mirroring test_ui_library.py.
"""

import httpx

from ui.api_client import APIClient

BASE_URL = "http://testserver"

DRAFT_AGENT = {
    "id": "agent-1",
    "name": "Draft Agent",
    "description": "A draft agent.",
    "owner_id": "user-1",
    "domain": "finance",
    "status": "draft",
    "created_at": "2026-12-08T00:00:00+00:00",
    "config": {"llm_params": {"model": "gpt-4o"}, "tools": ["risk_assessment@1.0.0"],
               "crewai_config": {}},
}

DEPLOYED_AGENT = {
    "id": "agent-2",
    "name": "Deployed Agent",
    "description": "A deployed agent.",
    "owner_id": "user-1",
    "domain": "healthcare",
    "status": "deployed",
    "created_at": "2026-12-08T00:00:00+00:00",
    "config": {"llm_params": {}, "tools": [], "crewai_config": {}},
}

ALL_AGENTS = [DRAFT_AGENT, DEPLOYED_AGENT]

RUNNING_RUN = {
    "id": "run-1",
    "agent_id": "agent-2",
    "status": "running",
    "input": "check drug interaction [PATIENT_ID: 123]",
    "output": None,
    "error": None,
    "created_at": "2026-12-08T01:00:00+00:00",
}

COMPLETED_RUN = RUNNING_RUN | {"status": "completed", "output": "No interactions."}


def make_client(handler):
    """APIClient wired to a MockTransport so no network is touched."""
    return APIClient(base_url=BASE_URL, transport=httpx.MockTransport(handler))


def agents_handler(agents=None, runs=None, run_status_sequence=None):
    """Handler answering the agents list/detail/update/delete/run/runs routes.

    run_status_sequence: statuses the GET /runs/{id} returns on successive
    calls (e.g. ['running', 'completed']); the last one repeats.
    """
    agents = agents if agents is not None else ALL_AGENTS
    runs = runs if runs is not None else [COMPLETED_RUN]
    sequence = list(run_status_sequence or [])
    deleted = []
    updated = []

    def handler(request):
        nonlocal sequence
        path = request.url.path
        method = request.method

        if path == "/api/agents/" and method == "GET":
            return httpx.Response(200, json={"agents": agents,
                                             "total": len(agents)})
        for agent in agents:
            if agent["id"] == "agent-2":
                base = "/api/agents/agent-2"
            elif agent["id"] == "agent-1":
                base = "/api/agents/agent-1"
            else:
                continue
            if path in (base, base + "/") and method == "GET":
                return httpx.Response(200, json=agent)
            if path in (base, base + "/") and method == "PUT":
                import json
                updated.append(json.loads(request.content))
                return httpx.Response(200, json=agent | updated[-1])
            if path in (base, base + "/") and method == "DELETE":
                deleted.append(agent["id"])
                return httpx.Response(200, json={"detail": "Agent deleted"})
            if path == f"{base}/run" and method == "POST":
                return httpx.Response(202, json=dict(RUNNING_RUN, agent_id=agent["id"]))
            if path == f"{base}/runs/" and method == "GET":
                agent_runs = [r for r in runs if r["agent_id"] == agent["id"]]
                return httpx.Response(200, json={"runs": agent_runs,
                                                 "total": len(agent_runs)})
            if path.startswith(f"{base}/runs/") and method == "GET":
                if sequence:
                    status = sequence.pop(0) if len(sequence) > 1 else sequence[0]
                else:
                    status = "completed"
                run = RUNNING_RUN | {"status": status, "agent_id": agent["id"]}
                if status == "completed":
                    run["output"] = "No interactions."
                return httpx.Response(200, json=run)
        return httpx.Response(404, json={"detail": "not found"})

    # wrapper so tests can inspect side effects
    def wrapped(request):
        response = handler(request)
        wrapped.deleted = deleted
        wrapped.updated = updated
        return response

    return wrapped


# ---------------------------------------------------------------------------
# Agent list / search / details
# ---------------------------------------------------------------------------


class TestFetchAgents:
    def test_returns_all_agents_on_success(self):
        from ui.pages.management import fetch_agents

        agents, error = fetch_agents(make_client(agents_handler()))
        assert error is None
        assert [a["id"] for a in agents] == ["agent-1", "agent-2"]

    def test_returns_error_message_on_failure(self):
        from ui.pages.management import fetch_agents

        def handler(request):
            return httpx.Response(500, json={"detail": "boom"})

        agents, error = fetch_agents(make_client(handler))
        assert agents is None
        assert "boom" in error


class TestSearchAgents:
    def test_empty_query_returns_all(self):
        from ui.pages.management import search_agents

        assert len(search_agents(ALL_AGENTS, "")) == 2

    def test_filters_by_name_case_insensitive(self):
        from ui.pages.management import search_agents

        matches = search_agents(ALL_AGENTS, "deployed")
        assert [a["id"] for a in matches] == ["agent-2"]

    def test_filters_by_domain_and_description(self):
        from ui.pages.management import search_agents

        assert [a["id"] for a in search_agents(ALL_AGENTS, "healthcare")] == ["agent-2"]
        assert [a["id"] for a in search_agents(ALL_AGENTS, "draft agent.")] == ["agent-1"]


class TestAgentDetailsLines:
    def test_summarises_agent_config(self):
        from ui.pages.management import agent_details_lines

        lines = agent_details_lines(DRAFT_AGENT)
        joined = "\n".join(lines)
        assert "Draft Agent" in joined
        assert "gpt-4o" in joined
        assert "risk_assessment@1.0.0" in joined
        assert "draft" in joined

    def test_handles_missing_config(self):
        from ui.pages.management import agent_details_lines

        joined = "\n".join(agent_details_lines({"name": "X"}))
        assert "—" in joined


# ---------------------------------------------------------------------------
# Deploy / archive / delete
# ---------------------------------------------------------------------------


def test_deploy_sends_post_to_deploy_endpoint():
    from ui.pages.management import deploy_agent

    seen = []

    def handler(request):
        seen.append(request.url.path)
        return httpx.Response(200, json={"id": "agent-2", "status": "deployed",
                                         "message": "Agent deployed successfully"})

    response, error = deploy_agent(make_client(handler), DEPLOYED_AGENT)
    assert error is None
    assert response["message"] == "Agent deployed successfully"
    assert seen == ["/api/agents/agent-2/deploy"]


def test_archive_agent_sends_put_with_archived_status():
    from ui.pages.management import archive_agent

    client = make_client(agents_handler())
    agent, error = archive_agent(client, "agent-2")
    assert error is None
    assert agent["status"] == "archived"


def test_delete_agent_sends_delete():
    from ui.pages.management import delete_agent

    handler = agents_handler()
    response, error = delete_agent(make_client(handler), "agent-2")
    assert error is None
    assert response == {"detail": "Agent deleted"}


# ---------------------------------------------------------------------------
# Run + polling
# ---------------------------------------------------------------------------


class TestRunAgent:
    def test_returns_error_on_empty_input(self):
        from ui.pages.management import run_agent

        run, error = run_agent(make_client(agents_handler()), "agent-2", "   ")
        assert run is None
        assert "input" in error.lower()

    def test_starts_run_and_returns_running_status(self):
        from ui.pages.management import run_agent

        run, error = run_agent(make_client(agents_handler()), "agent-2", "check it")
        assert error is None
        assert run["status"] == "running"
        assert run["agent_id"] == "agent-2"

    def test_returns_error_when_api_fails(self):
        from ui.pages.management import run_agent

        def handler(request):
            return httpx.Response(403, json={"detail": "Not the owner of this agent"})

        run, error = run_agent(make_client(handler), "agent-2", "check it")
        assert run is None
        assert "owner" in error


class TestPollRun:
    def test_returns_immediately_when_already_completed(self):
        from ui.pages.management import poll_run

        handler = agents_handler(run_status_sequence=["completed"])
        run, error = poll_run(make_client(handler), "agent-2", "run-1")
        assert error is None
        assert run["status"] == "completed"
        assert run["output"] == "No interactions."

    def test_polls_until_terminal_status(self):
        from ui.pages.management import poll_run

        handler = agents_handler(run_status_sequence=["running", "running",
                                                      "completed"])
        run, error = poll_run(make_client(handler), "agent-2", "run-1")
        assert error is None
        assert run["status"] == "completed"

    def test_gives_up_after_attempt_budget(self):
        from ui.pages.management import poll_run

        handler = agents_handler(run_status_sequence=["running"])
        run, error = poll_run(make_client(handler), "agent-2", "run-1",
                              attempts=3)
        assert error is None
        assert run["status"] == "running"  # last known status

    def test_returns_error_on_fetch_failure(self):
        from ui.pages.management import poll_run

        def handler(request):
            return httpx.Response(500, json={"detail": "boom"})

        run, error = poll_run(make_client(handler), "agent-2", "run-1")
        assert run is None
        assert "boom" in error


# ---------------------------------------------------------------------------
# Logs / run listing / rendering helpers
# ---------------------------------------------------------------------------


class TestRuns:
    def test_fetch_runs_returns_newest_first_list(self):
        from ui.pages.management import fetch_runs

        runs, error = fetch_runs(make_client(agents_handler()), "agent-2")
        assert error is None
        assert [r["id"] for r in runs] == ["run-1"]

    def test_fetch_runs_empty_for_agent_without_runs(self):
        from ui.pages.management import fetch_runs

        runs, error = fetch_runs(make_client(agents_handler()), "agent-1")
        assert error is None
        assert runs == []

    def test_fetch_runs_error(self):
        from ui.pages.management import fetch_runs

        def handler(request):
            return httpx.Response(404, json={"detail": "Agent not found"})

        runs, error = fetch_runs(make_client(handler), "agent-1")
        assert runs is None
        assert "not found" in error

    def test_run_status_lines_includes_error_when_failed(self):
        from ui.pages.management import run_status_lines

        failed = RUNNING_RUN | {"status": "failed", "error": "LLM down"}
        joined = "\n".join(run_status_lines(failed))
        assert "failed" in joined
        assert "LLM down" in joined

    def test_runs_table_rows_truncate_input(self):
        from ui.pages.management import runs_table_rows

        long_run = RUNNING_RUN | {"input": "x" * 100}
        rows = runs_table_rows([long_run])
        assert len(rows) == 1
        status, run_id, created, preview = rows[0]
        assert "running" in status
        assert run_id == "run-1"
        assert len(preview) <= 41  # 40 chars + ellipsis


# ---------------------------------------------------------------------------
# Client method paths (MockTransport records what the UI actually calls)
# ---------------------------------------------------------------------------


class TestClientPaths:
    def test_management_methods_hit_expected_endpoints(self):
        seen = []

        def handler(request):
            seen.append((request.method, request.url.path))
            return httpx.Response(200, json={"runs": [], "total": 0,
                                             "agents": [], "status": "completed",
                                             "id": "r", "agent_id": "a",
                                             "created_at": ""})

        client = make_client(handler)
        client.get_agent("a1")
        client.update_agent("a1", {"status": "archived"})
        client.delete_agent("a1")
        client.run_agent("a1", "go")
        client.list_runs("a1")
        client.get_run("a1", "r1")

        assert seen == [
            ("GET", "/api/agents/a1/"),
            ("PUT", "/api/agents/a1/"),
            ("DELETE", "/api/agents/a1/"),
            ("POST", "/api/agents/a1/run"),
            ("GET", "/api/agents/a1/runs/"),
            ("GET", "/api/agents/a1/runs/r1/"),
        ]

    def test_run_agent_sends_input_body(self):
        seen = []

        def handler(request):
            import json
            seen.append(json.loads(request.content))
            return httpx.Response(202, json=RUNNING_RUN)

        make_client(handler).run_agent("a1", "check drug interactions")
        assert seen == [{"input": "check drug interactions"}]