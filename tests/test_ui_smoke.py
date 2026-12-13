"""
P9-5 · Streamlit smoke tests — golden-path UI flows against a local API.

Covers end-to-end user journeys by driving the pure UI helper functions
through a mocked REST client (httpx.MockTransport — deterministic, no
network, no Streamlit runtime):

1.  **Register + Auto-login** — register_user() creates an account and
    signs in; session has a token and user profile.
2.  **Login** — login_user() authenticates an existing user.
3.  **Builder wizard** — fetch templates → select → configure → create
    agent (via POST /api/agents/) → deploy (POST /deploy).
4.  **Agent management** — fetch deployed agent → run it (POST /run) →
    poll runs (GET /runs/) → view completed log → delete agent.
5.  **Profile update** — fetch own profile → update username/email via
    PUT /users/me → verify updated values.
6.  **Admin flow** — admin user lists all registered users.
7.  **Logout** — state is cleared after logout.

Each test sets up its own mock transport so they can run in any order.
"""

import json
import uuid

import httpx
import pytest

from ui.api_client import APIClient

BASE_URL = "http://testserver"

# -- canned data shared across test classes ----------------------------------

PROFILE = {
    "id": "u-alice",
    "username": "alice",
    "email": "alice@example.com",
    "roles": ["user"],
    "created_at": "2026-12-13T00:00:00+00:00",
}

ADMIN_PROFILE = dict(PROFILE, username="root", roles=["admin", "user"])

_TEMPLATE = {
    "id": "finance-portfolio-analyser",
    "name": "Portfolio Analyser",
    "description": "Analyses an investment portfolio.",
    "category": "finance",
    "config": {
        "llm_params": {"model": "gpt-4o", "temperature": 0.2, "max_tokens": 2048},
        "tools": ["portfolio_analysis"],
        "crewai_config": {"process": "sequential", "roles": [], "tasks": []},
    },
    "is_official": True,
    "created_at": "2026-12-13T00:00:00+00:00",
}

AGENT_ID = "agent-smoke-1"
RUN_ID = "run-smoke-1"

_CREATED_AGENT = {
    "id": AGENT_ID,
    "name": "My Smoke Agent",
    "description": "End-to-end smoke test",
    "owner_id": "u-alice",
    "domain": "finance",
    "status": "draft",
    "created_at": "2026-12-13T00:00:00+00:00",
    "config": {
        "llm_params": {"model": "gpt-4o", "temperature": 0.2, "max_tokens": 2048},
        "tools": ["portfolio_analysis"],
        "crewai_config": {"process": "sequential", "roles": [], "tasks": []},
    },
}

_DEPLOYED_AGENT = dict(_CREATED_AGENT, status="deployed")

_COMPLETED_RUN = {
    "id": RUN_ID,
    "agent_id": AGENT_ID,
    "status": "completed",
    "input": "***MASKED*** Smoke test input",
    "output": "Final Answer: Smoke test output",
    "error": None,
    "created_at": "2026-12-13T00:00:01+00:00",
}

_RUNNING_RUN = dict(_COMPLETED_RUN, status="running", output=None)

_FULL_PROFILE_UPDATE = {
    "id": "u-alice",
    "username": "alice-new",
    "email": "alice-new@example.com",
    "roles": ["user"],
    "created_at": "2026-12-13T00:00:00+00:00",
}

_TOKEN = "tok-smoke-123"


# -- helper -----------------------------------------------------------------

def _make_client(handler):
    return APIClient(base_url=BASE_URL, transport=httpx.MockTransport(handler))


# -- handler builders -------------------------------------------------------


def _register_login_me_handler(profile=None):
    """Handles /auth/register (201), /auth/login (200), /users/me (200)."""
    profile = profile or PROFILE

    def handler(request):
        path = request.url.path
        if path == "/auth/register" and request.method == "POST":
            return httpx.Response(201, json={"id": profile["id"]})
        if path == "/auth/login" and request.method == "POST":
            return httpx.Response(200, json={
                "access_token": _TOKEN, "refresh_token": "ref-123", "token_type": "bearer",
            })
        if path == "/users/me":
            return httpx.Response(200, json=profile)
        if path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(404, json={"detail": "not found"})

    return handler


def _full_lifecycle_handler(profile=None, run_status="completed",
                            pre_seed_agent=True):
    """Handles the full golden-path: register, login, me, library, agents CRUD,
    deploy, run, runs, get-run, delete agent.

    Set *pre_seed_agent* to True (default) so fetch_agents returns an agent
    without requiring a preceding create-agent call (simulates a deployed
    agent that already exists).
    """
    profile = profile or PROFILE
    run_data = _COMPLETED_RUN if run_status == "completed" else _RUNNING_RUN
    state = {
        "agents": {AGENT_ID: dict(_DEPLOYED_AGENT if pre_seed_agent else _CREATED_AGENT)} if pre_seed_agent else {},
        "runs": {RUN_ID: dict(run_data)},
    }

    def handler(request):
        path = request.url.path
        method = request.method

        # Auth
        if path == "/auth/register" and method == "POST":
            return httpx.Response(201, json={"id": profile["id"]})
        if path == "/auth/login" and method == "POST":
            return httpx.Response(200, json={
                "access_token": _TOKEN, "refresh_token": "ref-123", "token_type": "bearer",
            })
        if path == "/users/me":
            if method == "PUT":
                body = json.loads(request.content) if request.content else {}
                updated = dict(profile)
                updated.update({k: v for k, v in body.items() if v is not None})
                return httpx.Response(200, json=updated)
            return httpx.Response(200, json=profile)

        # Library
        if path == "/api/library/" and method == "GET":
            return httpx.Response(200, json={"templates": [_TEMPLATE], "total": 1})

        # Agents
        if path == "/api/agents/" and method == "POST":
            body = json.loads(request.content) if request.content else {}
            agent = dict(_CREATED_AGENT)
            if body.get("name"):
                agent["name"] = body["name"]
            if body.get("description"):
                agent["description"] = body["description"]
            if body.get("domain"):
                agent["domain"] = body["domain"]
            state["agents"][AGENT_ID] = agent
            return httpx.Response(201, json=agent)

        if path == "/api/agents/" and method == "GET":
            return httpx.Response(200, json={
                "agents": list(state["agents"].values()), "total": len(state["agents"]),
            })

        # Single-agent endpoints — APIClient sends a trailing slash
        agent_path = f"/api/agents/{AGENT_ID}/"
        if path.rstrip("/") == agent_path.rstrip("/"):
            if method == "GET":
                agent = state["agents"].get(AGENT_ID, _CREATED_AGENT)
                return httpx.Response(200, json=agent)
            if method == "PUT":
                body = json.loads(request.content) if request.content else {}
                agent = dict(state["agents"].get(AGENT_ID, _CREATED_AGENT))
                agent.update({k: v for k, v in body.items() if v is not None})
                state["agents"][AGENT_ID] = agent
                return httpx.Response(200, json=agent)
            if method == "DELETE":
                state["agents"].pop(AGENT_ID, None)
                return httpx.Response(204)

        if path == f"/api/agents/{AGENT_ID}/deploy":
            agent = dict(state["agents"].get(AGENT_ID, _CREATED_AGENT))
            agent["status"] = "deployed"
            state["agents"][AGENT_ID] = agent
            return httpx.Response(200, json={"id": AGENT_ID, "status": "deployed", "message": "Agent deployed"})

        # Runs
        if path == f"/api/agents/{AGENT_ID}/run":
            new_run_id = str(uuid.uuid4())
            state["runs"][new_run_id] = dict(_RUNNING_RUN, id=new_run_id)
            # Simulate immediate completion for smoke tests (background task
            # already ran and set completed before the first poll)
            if run_status == "completed":
                state["runs"][new_run_id] = dict(run_data, id=new_run_id)
            return httpx.Response(202, json=state["runs"][new_run_id])

        if path == f"/api/agents/{AGENT_ID}/runs/" and method == "GET":
            runs = list(state["runs"].values())
            return httpx.Response(200, json={"runs": runs, "total": len(runs)})

        # Match /api/agents/{agent_id}/runs/{run_id}/
        parts = path.rstrip("/").split("/")
        if len(parts) >= 6 and parts[1] == "api" and parts[2] == "agents" and parts[4] == "runs":
            run_id = parts[5]
            run = state["runs"].get(run_id)
            if run:
                return httpx.Response(200, json=run)

        # Users list (admin only)
        if path == "/users":
            return httpx.Response(200, json={"users": [profile], "total": 1})

        # Health
        if path == "/health":
            return httpx.Response(200, json={"status": "ok"})

        return httpx.Response(404, json={"detail": f"not found: {path}"})

    return handler


# ==========================================================================
# Smoke 1 — Register then auto-login
# ==========================================================================


class TestSmokeRegisterAndLogin:
    """Golden-path: register a new user and verify auto-login state."""

    def test_register_creates_account_and_logs_in(self):
        from ui.pages.auth import register_user
        from ui.session import has_role, is_authenticated

        client = _make_client(_register_login_me_handler())
        state = {}

        ok, result = register_user(state, client, "alice", "alice@example.com", "testpassword123")
        assert ok is True
        assert is_authenticated(state)
        assert state["token"] == _TOKEN
        assert result["username"] == "alice"
        assert result["email"] == "alice@example.com"
        assert has_role(state, "user")

    def test_register_with_validation_failure(self):
        from ui.pages.auth import register_user

        calls = []

        def handler(request):
            calls.append(1)
            return httpx.Response(200, json={})

        client = _make_client(handler)
        ok, result = register_user({}, client, "", "", "")
        assert ok is False
        assert isinstance(result, list)
        assert calls == []

    def test_login_with_valid_credentials(self):
        from ui.pages.auth import login_user
        from ui.session import is_authenticated

        client = _make_client(_register_login_me_handler())
        state = {}

        ok, result = login_user(state, client, "alice", "testpassword123")
        assert ok is True
        assert is_authenticated(state)
        assert result["username"] == "alice"

    def test_login_with_wrong_credentials(self):
        from ui.pages.auth import login_user
        from ui.session import is_authenticated

        def handler(request):
            if request.url.path == "/auth/login":
                return httpx.Response(401, json={"detail": "Invalid credentials"})
            return httpx.Response(404, json={"detail": "not found"})

        client = _make_client(handler)
        state = {}
        ok, error = login_user(state, client, "alice", "wrong")
        assert ok is False
        assert "Invalid" in error
        assert not is_authenticated(state)


# ==========================================================================
# Smoke 2 — Full builder wizard: template → create → deploy
# ==========================================================================


class TestSmokeBuilderWizard:
    """Golden-path: select a template, configure, create agent, deploy."""

    def test_builder_create_and_deploy(self):
        from ui.pages.builder import (create_agent, deploy_agent,
                                      fetch_templates, template_options)

        client = _make_client(_full_lifecycle_handler())

        # Step 1: fetch templates
        templates, error = fetch_templates(client)
        assert error is None
        assert len(templates) >= 1
        assert templates[0]["id"] == _TEMPLATE["id"]

        opts = template_options(templates)
        assert len(opts) == 1

        # Step 2: create agent with config from template
        agent, error = create_agent(
            client,
            name="My Smoke Agent",
            description="End-to-end smoke test",
            domain="finance",
            llm_params={"model": "gpt-4o", "temperature": 0.2, "max_tokens": 2048},
            tools=["portfolio_analysis"],
            template=_TEMPLATE,
        )
        assert error is None
        assert agent["id"] == AGENT_ID
        assert agent["name"] == "My Smoke Agent"
        assert agent["status"] == "draft"

        # Step 3: deploy
        deployed, error = deploy_agent(client, agent)
        assert error is None
        assert deployed["status"] == "deployed"

    def test_builder_without_template_works(self):
        """Creating an agent without picking a template should still succeed."""
        from ui.pages.builder import create_agent

        client = _make_client(_full_lifecycle_handler())
        agent, error = create_agent(
            client,
            name="Manual Agent",
            description="No template",
            domain="healthcare",
            llm_params={},
            tools=[],
            # no template
        )
        assert error is None
        assert agent["name"] == "Manual Agent"

    def test_builder_empty_name_rejected(self):
        from ui.pages.builder import create_agent

        client = _make_client(_full_lifecycle_handler())
        agent, error = create_agent(
            client, "", "", "finance", {}, [], _TEMPLATE,
        )
        assert agent is None
        # error is a list of validation messages
        assert isinstance(error, list)
        assert len(error) > 0


# ==========================================================================
# Smoke 3 — Agent management: run → poll → log
# ==========================================================================


class TestSmokeAgentRun:
    """Golden-path: run a deployed agent, poll until complete, inspect log."""

    def test_run_and_poll_until_complete(self):
        from ui.pages.management import (delete_agent, fetch_agents,
                                         fetch_run, fetch_runs, run_agent,
                                         poll_run)

        client = _make_client(_full_lifecycle_handler(run_status="completed"))

        # Verify the agent exists
        agents, error = fetch_agents(client)
        assert error is None
        assert len(agents) == 1
        assert agents[0]["id"] == AGENT_ID

        # Run it
        run_result, error = run_agent(client, AGENT_ID, "Test input for smoke")
        assert error is None
        run_id = run_result["id"]
        assert run_id is not None

        # Poll it
        final, error = poll_run(client, AGENT_ID, run_id)
        assert error is None
        assert final["status"] == "completed"
        assert final["output"] == "Final Answer: Smoke test output"

        # Fetch the full run
        fetched, error = fetch_run(client, AGENT_ID, run_id)
        assert error is None
        assert fetched["status"] == "completed"

        # List runs — the new run must be present (order not guaranteed here)
        runs, error = fetch_runs(client, AGENT_ID)
        assert error is None
        run_ids = [r["id"] for r in runs]
        assert run_id in run_ids

    def test_run_agent_empty_input_rejected_locally(self):
        from ui.pages.management import run_agent

        client = _make_client(_full_lifecycle_handler())
        result, error = run_agent(client, AGENT_ID, "")
        assert result is None
        assert "input" in error.lower()

    def test_delete_agent_cleans_up(self):
        from ui.pages.management import delete_agent, fetch_agents

        client = _make_client(_full_lifecycle_handler())

        # Agent exists
        agents, _ = fetch_agents(client)
        assert len(agents) == 1

        # Delete
        response, error = delete_agent(client, AGENT_ID)
        assert error is None

        # Agent gone
        agents, error = fetch_agents(client)
        assert error is None
        assert len(agents) == 0


# ==========================================================================
# Smoke 4 — Profile update
# ==========================================================================


class TestSmokeProfileUpdate:
    """Golden-path: fetch current profile, update username + email."""

    def test_update_profile_succeeds(self):
        from ui.pages.profile import (build_update_fields, fetch_profile,
                                      update_profile, validate_profile_update)

        client = _make_client(_full_lifecycle_handler())

        # Fetch
        profile, error = fetch_profile(client)
        assert error is None
        assert profile["username"] == "alice"
        assert profile["email"] == "alice@example.com"

        # Validate
        assert validate_profile_update("alice-new", "alice-new@example.com") == []

        # Build update fields
        fields, err = build_update_fields(profile, "alice-new", "alice-new@example.com")
        assert err is None
        assert fields["username"] == "alice-new"
        assert fields["email"] == "alice-new@example.com"

        # Update
        updated, error = update_profile(client, profile, "alice-new", "alice-new@example.com")
        assert error is None
        assert updated["username"] == "alice-new"
        assert updated["email"] == "alice-new@example.com"

    def test_profile_update_validation_rejects_invalid(self):
        from ui.pages.profile import validate_profile_update

        errors = validate_profile_update("ab", "not-email")
        assert len(errors) > 0

    def test_profile_update_no_changes(self):
        from ui.pages.profile import build_update_fields

        fields, err = build_update_fields(PROFILE, "alice", "alice@example.com")
        assert fields is None
        assert "Nothing to update" in err

    def test_profile_update_partial_email_only(self):
        """Only changing email should produce a payload with just 'email'."""
        from ui.pages.profile import build_update_fields

        fields, err = build_update_fields(PROFILE, "alice", "alice-new@example.com")
        assert err is None
        assert len(fields) == 1
        assert fields == {"email": "alice-new@example.com"}


# ==========================================================================
# Smoke 5 — Admin list users
# ==========================================================================


class TestSmokeAdminUsers:
    """Golden-path: admin fetches the full user list."""

    def test_admin_lists_all_users(self):
        from ui.pages.profile import fetch_users, search_users

        client = _make_client(_full_lifecycle_handler(profile=ADMIN_PROFILE))

        users, error = fetch_users(client)
        assert error is None
        assert len(users) >= 1
        assert users[0]["username"] == "root"
        assert "admin" in users[0]["roles"]

    def test_admin_search_filters_users(self):
        from ui.pages.profile import fetch_users, search_users

        client = _make_client(_full_lifecycle_handler(profile=ADMIN_PROFILE))
        users, error = fetch_users(client)
        assert error is None

        results = search_users(users, "root")
        assert len(results) == 1
        assert results[0]["username"] == "root"

        results = search_users(users, "nonexistent")
        assert len(results) == 0


# ==========================================================================
# Smoke 6 — Logout clears state
# ==========================================================================


class TestSmokeLogout:
    """Golden-path: logout clears token and user from session state."""

    def test_logout_clears_state(self):
        from ui.session import is_authenticated, login, logout

        state = {}
        login(state, _TOKEN, PROFILE)
        assert is_authenticated(state)
        assert state["token"] == _TOKEN
        assert state["user"] == PROFILE

        logout(state)
        assert not is_authenticated(state)
        assert state["token"] is None
        assert state["user"] is None
        assert state["page"] == "Home"


# ==========================================================================
# Smoke 7 — Library browse, get details, export
# ==========================================================================


class TestSmokeLibrary:
    """Golden-path: browse the library, get a template, export it."""

    def test_browse_library_and_export(self):
        from ui.pages.library import (export_template, fetch_templates,
                                      search_templates, template_details_lines)

        def handler(request):
            path = request.url.path
            if path == "/api/library/":
                return httpx.Response(200, json={"templates": [_TEMPLATE], "total": 1})
            if path == f"/api/library/{_TEMPLATE['id']}/":
                return httpx.Response(200, json=_TEMPLATE)
            if path == f"/api/library/{_TEMPLATE['id']}/export":
                return httpx.Response(200, json={"template": _TEMPLATE})
            if path == "/auth/login":
                return httpx.Response(200, json={"access_token": _TOKEN, "refresh_token": "ref", "token_type": "bearer"})
            return httpx.Response(404, json={"detail": "not found"})

        client = _make_client(handler)

        # Browse
        templates, error = fetch_templates(client)
        assert error is None
        assert len(templates) == 1
        assert templates[0]["name"] == "Portfolio Analyser"

        # Search
        results = search_templates(templates, "portfolio")
        assert len(results) == 1
        results = search_templates(templates, "healthcare")
        assert len(results) == 0

        # Details
        lines = template_details_lines(templates[0])
        assert any("Portfolio Analyser" in line for line in lines)

        # Export
        exported, error = export_template(client, _TEMPLATE["id"])
        assert error is None
        assert exported["template"]["id"] == _TEMPLATE["id"]


# ==========================================================================
# Smoke 8 — Agent search
# ==========================================================================


class TestSmokeAgentSearch:
    """Golden-path: list agents, filter by search query."""

    def test_search_finds_agent_by_name(self):
        from ui.pages.management import fetch_agents, search_agents

        client = _make_client(_full_lifecycle_handler())
        agents, error = fetch_agents(client)
        assert error is None

        results = search_agents(agents, "smoke")
        assert len(results) == 1
        assert "Smoke Agent" in results[0]["name"]

        results = search_agents(agents, "NOMATCH")
        assert len(results) == 0

    def test_search_handles_empty_agent_list(self):
        from ui.pages.management import search_agents

        assert search_agents([], "anything") == []
        assert search_agents(None, "anything") == []
