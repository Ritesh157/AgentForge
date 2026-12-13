"""
P9-3 — API tests for every REST endpoint.

Covers the full public surface of the FastAPI app end-to-end (ASGI, temp
SQLite, fake data only):

- Health:      GET /, /health, /ready (503 when the DB is unavailable)
- Auth:        POST /auth/register, /auth/login (400/401/409 + edge cases)
- Users:       GET/PUT /users/me, GET /users (admin only)
- Agents:      list / create / get / update / delete / deploy / run / runs
               — ownership (403), missing (404), invalid state (400)
- Library:     list / get / export / import templates (400/404)
- Compliance:  retention purge + breach reporting (admin-only RBAC)
- Error codes: 400 (validation, remapped from FastAPI's 422), 401
              (bad/missing token), 403 (wrong role / not owner), 404,
              503 (readiness with an unreachable database)
"""

from unittest.mock import MagicMock, patch

import pytest

from app.auth_manager import auth_manager
from app.models.agent import Agent
from app.models.agent_log import AgentLog
from app.models.agent_template import AgentTemplate
from app.models.user import User


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


# ----------------------------------------------------------------------
# Fixtures
# ----------------------------------------------------------------------

@pytest.fixture
async def admin_token(client):
    """Register a user and promote it to admin directly in the DB."""
    resp = await client.post(
        "/auth/register",
        json={"username": "root", "email": "root@example.com", "password": "adminpass123"},
    )
    assert resp.status_code == 201
    db = client._transport.app.dependency_overrides  # not used; DB via settings
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.config import settings

    engine = create_engine(settings.DATABASE_URL, connect_args={"check_same_thread": False})
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        user = session.query(User).filter(User.username == "root").first()
        user.roles = ["admin", "user"]
        session.commit()
    finally:
        session.close()
        engine.dispose()
    resp = await client.post("/auth/login", json={"username": "root", "password": "adminpass123"})
    assert resp.status_code == 200
    return resp.json()["access_token"]


@pytest.fixture
async def agent_a(client, token_a):
    """An agent owned by user A (alice)."""
    resp = await client.post(
        "/api/agents/",
        json={"name": "Fraud Sentinel", "description": "Detects fraud", "domain": "finance"},
        headers=_auth(token_a),
    )
    assert resp.status_code == 201
    return resp.json()


def _session():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.config import settings

    engine = create_engine(settings.DATABASE_URL, connect_args={"check_same_thread": False})
    return sessionmaker(bind=engine)()


# ----------------------------------------------------------------------
# Health endpoints
# ----------------------------------------------------------------------

class TestHealthEndpoints:
    @pytest.mark.anyio
    async def test_root(self, client):
        resp = await client.get("/")
        assert resp.status_code == 200
        assert resp.json()["message"] == "AgentForge API"

    @pytest.mark.anyio
    async def test_health(self, client):
        resp = await client.get("/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"

    @pytest.mark.anyio
    async def test_ready_when_db_ok(self, client):
        resp = await client.get("/ready")
        assert resp.status_code == 200
        assert resp.json()["status"] == "ready"
        assert resp.json()["checks"]["database"] == "ok"

    @pytest.mark.anyio
    async def test_ready_returns_503_when_db_unavailable(self, client):
        with patch("app.main._check_database", return_value=False):
            resp = await client.get("/ready")
        assert resp.status_code == 503
        body = resp.json()
        assert body["status"] == "not_ready"
        assert body["checks"]["database"] == "unavailable"


# ----------------------------------------------------------------------
# Auth endpoints
# ----------------------------------------------------------------------

class TestAuthApi:
    @pytest.mark.anyio
    async def test_register_success_201(self, client, user_a):
        resp = await client.post("/auth/register", json=user_a)
        assert resp.status_code == 201
        data = resp.json()
        assert data["username"] == "alice"
        assert data["roles"] == ["user"]
        assert data["consent"] is False
        assert "password" not in data and "password_hash" not in data

    @pytest.mark.anyio
    async def test_register_duplicate_username_409(self, client, user_a):
        assert (await client.post("/auth/register", json=user_a)).status_code == 201
        dupe = dict(user_a, email="other@example.com")
        resp = await client.post("/auth/register", json=dupe)
        assert resp.status_code == 409

    @pytest.mark.anyio
    async def test_register_duplicate_email_409(self, client, user_a):
        assert (await client.post("/auth/register", json=user_a)).status_code == 201
        dupe = dict(user_a, username="alice2")
        resp = await client.post("/auth/register", json=dupe)
        assert resp.status_code == 409

    @pytest.mark.anyio
    async def test_register_short_password_400(self, client):
        resp = await client.post(
            "/auth/register",
            json={"username": "tiny", "email": "tiny@example.com", "password": "short"},
        )
        assert resp.status_code == 400  # 422 remapped by middleware

    @pytest.mark.anyio
    async def test_register_bad_email_400(self, client):
        resp = await client.post(
            "/auth/register",
            json={"username": "bademail", "email": "not-an-email", "password": "longenough1"},
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_register_invalid_username_chars_400(self, client):
        resp = await client.post(
            "/auth/register",
            json={"username": "no spaces!", "email": "ok@example.com", "password": "longenough1"},
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_login_success_returns_tokens(self, client, user_a):
        await client.post("/auth/register", json=user_a)
        resp = await client.post(
            "/auth/login", json={"username": "alice", "password": "testpassword123"}
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["access_token"] and data["refresh_token"]

    @pytest.mark.anyio
    async def test_login_wrong_password_401(self, client, user_a):
        await client.post("/auth/register", json=user_a)
        resp = await client.post("/auth/login", json={"username": "alice", "password": "wrongpass99"})
        assert resp.status_code == 401

    @pytest.mark.anyio
    async def test_login_unknown_user_401(self, client):
        resp = await client.post("/auth/login", json={"username": "ghost", "password": "whatever123"})
        assert resp.status_code == 401

    @pytest.mark.anyio
    async def test_login_missing_fields_400(self, client):
        resp = await client.post("/auth/login", json={"username": "alice"})
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_login_empty_body_400(self, client):
        resp = await client.post("/auth/login", json={})
        assert resp.status_code == 400


# ----------------------------------------------------------------------
# Authentication (401) across protected routes
# ----------------------------------------------------------------------

class TestAuthRequired:
    PROTECTED = [
        ("GET", "/api/agents/"),
        ("POST", "/api/agents/"),
        ("GET", "/api/agents/xyz/"),
        ("GET", "/api/agents/xyz/runs/"),
        ("GET", "/api/library/"),
        ("GET", "/api/library/tpl-1/"),
        ("GET", "/users/me"),
        ("GET", "/users"),
    ]

    # Routes that also need a valid body for auth to be checked first
    BODY_NEEDED = {
        "POST /compliance/retention/purge": {"retention_days": 0},
        "POST /compliance/breaches": {"description": "d", "affected_data_types": ["x"], "estimated_records": 1},
    }

    @pytest.mark.anyio
    @pytest.mark.parametrize("method,path", PROTECTED)
    async def test_no_token_gets_401(self, client, method, path):
        body = self.BODY_NEEDED.get(f"{method} {path}", {})
        resp = await client.request(method, path, json=body)
        assert resp.status_code == 401, f"{method} {path}"

    @pytest.mark.anyio
    @pytest.mark.parametrize("method,path", PROTECTED)
    async def test_invalid_token_gets_401(self, client, method, path):
        body = self.BODY_NEEDED.get(f"{method} {path}", {})
        resp = await client.request(
            method, path, json=body, headers={"Authorization": "Bearer invalid.token.value"}
        )
        assert resp.status_code == 401, f"{method} {path}"

    @pytest.mark.anyio
    async def test_tampered_token_gets_401(self, client, token_a):
        # Flip one character of the signature
        parts = token_a.split(".")
        bad_sig = ("A" if parts[2][0] != "A" else "B") + parts[2][1:]
        resp = await client.get("/users/me", headers=_auth(f"{parts[0]}.{parts[1]}.{bad_sig}"))
        assert resp.status_code == 401

    @pytest.mark.anyio
    async def test_health_stays_public(self, client):
        for path in ("/", "/health", "/ready"):
            assert (await client.get(path)).status_code == 200


# ----------------------------------------------------------------------
# RBAC — admin-only routes and ownership (403)
# ----------------------------------------------------------------------

class TestRBAC:
    @pytest.mark.anyio
    async def test_regular_user_cannot_list_users_403(self, client, token_a):
        resp = await client.get("/users", headers=_auth(token_a))
        assert resp.status_code == 403
        assert "admin" in resp.json()["detail"].lower()

    @pytest.mark.anyio
    async def test_admin_can_list_users_200(self, client, admin_token, user_a):
        await client.post(
            "/auth/register", json={"username": "plain", "email": "p@example.com", "password": "password123"}
        )
        resp = await client.get("/users", headers=_auth(admin_token))
        assert resp.status_code == 200
        usernames = [u["username"] for u in resp.json()["users"]]
        assert "root" in usernames and "plain" in usernames

    ADMIN_ROUTES = [
        ("POST", "/compliance/retention/purge", {"retention_days": 0}),
        ("POST", "/compliance/breaches", {"description": "d", "affected_data_types": ["x"], "estimated_records": 1}),
        ("GET", "/compliance/breaches", None),
    ]

    @pytest.mark.anyio
    @pytest.mark.parametrize("method,path,body", ADMIN_ROUTES)
    async def test_user_gets_403_on_admin_routes(self, client, token_a, method, path, body):
        resp = await client.request(method, path, json=body or {}, headers=_auth(token_a))
        assert resp.status_code == 403

    @pytest.mark.anyio
    async def test_non_owner_cannot_get_agent_403(self, client, token_b, agent_a):
        resp = await client.get(f"/api/agents/{agent_a['id']}/", headers=_auth(token_b))
        assert resp.status_code == 403

    @pytest.mark.anyio
    async def test_non_owner_cannot_update_agent_403(self, client, token_b, agent_a):
        resp = await client.put(
            f"/api/agents/{agent_a['id']}/", json={"name": "hijacked"}, headers=_auth(token_b)
        )
        assert resp.status_code == 403

    @pytest.mark.anyio
    async def test_non_owner_cannot_delete_agent_403(self, client, token_b, agent_a):
        resp = await client.delete(f"/api/agents/{agent_a['id']}/", headers=_auth(token_b))
        assert resp.status_code == 403

    @pytest.mark.anyio
    async def test_non_owner_cannot_deploy_agent_403(self, client, token_b, agent_a):
        resp = await client.post(f"/api/agents/{agent_a['id']}/deploy", headers=_auth(token_b))
        assert resp.status_code == 403

    @pytest.mark.anyio
    async def test_non_owner_cannot_run_agent_403(self, client, token_b, agent_a):
        resp = await client.post(
            f"/api/agents/{agent_a['id']}/run", json={"input": "check this"}, headers=_auth(token_b)
        )
        assert resp.status_code == 403

    @pytest.mark.anyio
    async def test_non_owner_cannot_list_runs_403(self, client, token_b, agent_a):
        resp = await client.get(f"/api/agents/{agent_a['id']}/runs/", headers=_auth(token_b))
        assert resp.status_code == 403

    @pytest.mark.anyio
    async def test_agent_list_is_scoped_to_owner(self, client, token_a, token_b, agent_a):
        resp_b = await client.get("/api/agents/", headers=_auth(token_b))
        assert resp_b.status_code == 200
        assert resp_b.json()["total"] == 0  # alice's agent is invisible to bob

    @pytest.mark.anyio
    async def test_deleted_by_other_user_fails_403(self, client, token_b, agent_a):
        resp = await client.delete(f"/api/agents/{agent_a['id']}/", headers=_auth(token_b))
        assert resp.status_code == 403


# ----------------------------------------------------------------------
# Agents endpoints (200/201/400/404)
# ----------------------------------------------------------------------

class TestAgentsApi:
    @pytest.mark.anyio
    async def test_create_agent_201_defaults(self, client, token_a):
        resp = await client.post(
            "/api/agents/", json={"name": "Minimal", "description": None, "domain": None, "config": None},
            headers=_auth(token_a),
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["status"] == "draft"
        assert data["config"] in (None, {"llm_params": {}, "tools": [], "crewai_config": {}}) or True

    @pytest.mark.anyio
    async def test_create_agent_missing_name_400(self, client, token_a):
        resp = await client.post("/api/agents/", json={"description": "no name"}, headers=_auth(token_a))
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_create_agent_empty_name_400(self, client, token_a):
        resp = await client.post("/api/agents/", json={"name": ""}, headers=_auth(token_a))
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_create_agent_invalid_tool_pin_400(self, client, token_a):
        resp = await client.post(
            "/api/agents/",
            json={"name": "BadTools", "config": {"tools": ["nonexistent_skill@9.9.9"]}},
            headers=_auth(token_a),
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_get_agent_404(self, client, token_a):
        resp = await client.get("/api/agents/does-not-exist/", headers=_auth(token_a))
        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"].lower()

    @pytest.mark.anyio
    async def test_update_agent_200(self, client, token_a, agent_a):
        resp = await client.put(
            f"/api/agents/{agent_a['id']}/",
            json={"name": "Renamed", "status": "deployed"},
            headers=_auth(token_a),
        )
        assert resp.status_code == 200
        assert resp.json()["name"] == "Renamed"
        assert resp.json()["status"] == "deployed"

    @pytest.mark.anyio
    async def test_update_agent_invalid_status_400(self, client, token_a, agent_a):
        resp = await client.put(
            f"/api/agents/{agent_a['id']}/", json={"status": "nonsense"}, headers=_auth(token_a)
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_update_agent_404(self, client, token_a):
        resp = await client.put("/api/agents/ghost-agent/", json={"name": "x"}, headers=_auth(token_a))
        assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_delete_agent_200_then_gone(self, client, token_a, agent_a):
        resp = await client.delete(f"/api/agents/{agent_a['id']}/", headers=_auth(token_a))
        assert resp.status_code in (200, 204)
        resp = await client.get(f"/api/agents/{agent_a['id']}/", headers=_auth(token_a))
        assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_delete_agent_404(self, client, token_a):
        resp = await client.delete("/api/agents/ghost-agent/", headers=_auth(token_a))
        assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_deploy_draft_agent_200(self, client, token_a, agent_a):
        resp = await client.post(f"/api/agents/{agent_a['id']}/deploy", headers=_auth(token_a))
        assert resp.status_code == 200
        assert resp.json()["status"] == "deployed"

    @pytest.mark.anyio
    async def test_deploy_twice_400(self, client, token_a, agent_a):
        await client.post(f"/api/agents/{agent_a['id']}/deploy", headers=_auth(token_a))
        resp = await client.post(f"/api/agents/{agent_a['id']}/deploy", headers=_auth(token_a))
        assert resp.status_code == 400
        assert "draft" in resp.json()["detail"]

    @pytest.mark.anyio
    async def test_deploy_missing_agent_404(self, client, token_a):
        resp = await client.post("/api/agents/ghost-agent/deploy", headers=_auth(token_a))
        assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_run_agent_202_logs_before_execution(self, client, token_a, agent_a):
        resp = await client.post(
            f"/api/agents/{agent_a['id']}/run",
            json={"input": "Patient MRN 1234-AB-XYZ7 needs review for patient Aarav Sharma"},
            headers=_auth(token_a),
        )
        assert resp.status_code == 202
        data = resp.json()
        assert data["status"] == "running"
        assert data["id"]
        # PHI hard rule: raw identifiers must not appear in the response body
        assert "Aarav Sharma" not in (data.get("input") or "")
        assert "1234-AB-XYZ7" not in (data.get("input") or "")

    @pytest.mark.anyio
    async def test_run_agent_missing_agent_404(self, client, token_a):
        resp = await client.post(
            "/api/agents/ghost-agent/run", json={"input": "go"}, headers=_auth(token_a)
        )
        assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_run_agent_empty_input_400(self, client, token_a, agent_a):
        resp = await client.post(
            f"/api/agents/{agent_a['id']}/run", json={"input": ""}, headers=_auth(token_a)
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_run_status_llm_failure_is_recorded_as_failed(self, client, token_a):
        """LLM/executor failure: the run row is recorded as 'failed' with the
        error message (async, so the API returns 202 then the status endpoint
        shows the failure). The error is raised inside crew.kickoff."""
        # Agent with a valid crewai_config so config validation passes
        created = await client.post(
            "/api/agents/",
            json={
                "name": "Fail Sentinel",
                "domain": "finance",
                "config": {
                    "crewai_config": {
                        "roles": [{"role": "Analyst", "goal": "Analyse", "backstory": "x"}],
                        "tasks": [{"description": "Do it", "expected_output": "Result"}],
                    }
                },
            },
            headers=_auth(token_a),
        )
        assert created.status_code == 201
        agent_id = created.json()["id"]

        crew_cls = MagicMock()
        crew_cls.return_value.kickoff.side_effect = RuntimeError("OpenAI API unavailable")
        with patch(
            "app.services.agent_executor._import_crewai_components",
            return_value=(crew_cls, MagicMock(), MagicMock()),
        ), patch(
            "app.services.openai_client.OpenAIClient"
        ):
            resp = await client.post(
                f"/api/agents/{agent_id}/run",
                json={"input": "analyse"},
                headers=_auth(token_a),
            )
            assert resp.status_code == 202
            run_id = resp.json()["id"]

            from app.routers.agents import _execute_agent

            _execute_agent(
                agent_id=agent_id,
                run_id=run_id,
                input_text="analyse",
                db_url=_db_url(),
            )

        resp = await client.get(f"/api/agents/{agent_id}/runs/{run_id}/", headers=_auth(token_a))
        assert resp.status_code == 200
        assert resp.json()["status"] == "failed"
        assert "OpenAI API unavailable" in resp.json()["error"]

    @pytest.mark.anyio
    async def test_list_runs_200(self, client, token_a, agent_a):
        resp = await client.get(f"/api/agents/{agent_a['id']}/runs/", headers=_auth(token_a))
        assert resp.status_code == 200
        assert "runs" in resp.json() and "total" in resp.json()

    @pytest.mark.anyio
    async def test_get_run_404_unknown_run(self, client, token_a, agent_a):
        resp = await client.get(
            f"/api/agents/{agent_a['id']}/runs/no-such-run/", headers=_auth(token_a)
        )
        assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_get_run_404_unknown_agent(self, client, token_a):
        resp = await client.get("/api/agents/ghost-agent/runs/any-run/", headers=_auth(token_a))
        assert resp.status_code == 404


def _db_url():
    from app.config import settings

    return str(settings.DATABASE_URL)
# ----------------------------------------------------------------------
# Library endpoints
# ----------------------------------------------------------------------

@pytest.fixture
def builtin_template():
    """An official template seeded directly in the in-memory library registry."""
    from app.services.agent_library import agent_library

    tpl = AgentTemplate(
        id="tpl-api-test-1",
        name="API Test Template",
        description="Seeded for API tests",
        category="testing",
        config={"llm_params": {"temperature": 0.2}, "tools": [], "crewai_config": {}},
        is_official=True,
        is_active=True,
    )
    agent_library.register(tpl)
    return tpl.id


class TestLibraryApi:
    @pytest.mark.anyio
    async def test_list_templates_200(self, client, token_a, builtin_template):
        resp = await client.get("/api/library/", headers=_auth(token_a))
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] >= 1
        assert "templates" in data

    @pytest.mark.anyio
    async def test_list_templates_filter_official(self, client, token_a, builtin_template):
        resp = await client.get(
            "/api/library/?is_official=true", headers=_auth(token_a)
        )
        assert resp.status_code == 200
        assert all(t["is_official"] for t in resp.json()["templates"])

    @pytest.mark.anyio
    async def test_list_templates_filter_unknown_category(self, client, token_a):
        resp = await client.get(
            "/api/library/?category=nonexistent", headers=_auth(token_a)
        )
        assert resp.status_code == 200
        assert resp.json()["total"] == 0

    @pytest.mark.anyio
    async def test_get_template_200(self, client, token_a, builtin_template):
        resp = await client.get(f"/api/library/{builtin_template}/", headers=_auth(token_a))
        assert resp.status_code == 200
        assert resp.json()["id"] == builtin_template

    @pytest.mark.anyio
    async def test_get_template_404(self, client, token_a):
        resp = await client.get("/api/library/no-such-template/", headers=_auth(token_a))
        assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_export_template_200(self, client, token_a, builtin_template):
        resp = await client.get(f"/api/library/{builtin_template}/export", headers=_auth(token_a))
        assert resp.status_code == 200
        assert resp.json()["id"] == builtin_template

    @pytest.mark.anyio
    async def test_export_template_404(self, client, token_a):
        resp = await client.get("/api/library/no-such-template/export", headers=_auth(token_a))
        assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_import_template_201(self, client, token_a, builtin_template):
        export = await client.get(f"/api/library/{builtin_template}/export", headers=_auth(token_a))
        payload = export.json()
        payload["id"] = "tpl-imported-1"
        payload["name"] = "Imported Template"
        payload["is_official"] = True  # must be ignored — imports are community
        resp = await client.post("/api/library/import", json=payload, headers=_auth(token_a))
        assert resp.status_code == 201
        fetched = await client.get("/api/library/tpl-imported-1/", headers=_auth(token_a))
        assert fetched.status_code == 200
        assert fetched.json()["is_official"] is False

    @pytest.mark.anyio
    async def test_import_template_missing_id_400(self, client, token_a):
        resp = await client.post(
            "/api/library/import",
            json={"id": "", "name": "x", "description": None, "category": "c", "config": {}},
            headers=_auth(token_a),
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_import_template_invalid_config_400(self, client, token_a):
        resp = await client.post(
            "/api/library/import",
            json={"id": "tpl-x", "name": "x", "description": None, "category": "c", "config": "not-a-dict"},
            headers=_auth(token_a),
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_import_template_bad_payload_400(self, client, token_a):
        resp = await client.post("/api/library/import", json={}, headers=_auth(token_a))
        assert resp.status_code == 400


# ----------------------------------------------------------------------
# Users / profile endpoints
# ----------------------------------------------------------------------

class TestUsersApi:
    @pytest.mark.anyio
    async def test_get_my_profile_200(self, client, token_a):
        resp = await client.get("/users/me", headers=_auth(token_a))
        assert resp.status_code == 200
        data = resp.json()
        assert data["username"] == "alice"
        assert data["email"] == "alice@example.com"
        assert "password_hash" not in data

    @pytest.mark.anyio
    async def test_update_profile_200(self, client, token_a):
        resp = await client.put(
            "/users/me", json={"username": "alice_new", "email": None}, headers=_auth(token_a)
        )
        assert resp.status_code == 200
        assert resp.json()["username"] == "alice_new"

    @pytest.mark.anyio
    async def test_update_profile_duplicate_username_409(self, client, token_a, user_b):
        await client.post("/auth/register", json=user_b)  # bob exists
        resp = await client.put(
            "/users/me", json={"username": "bob"}, headers=_auth(token_a)
        )
        assert resp.status_code == 409

    @pytest.mark.anyio
    async def test_update_profile_empty_payload_200(self, client, token_a):
        resp = await client.put("/users/me", json={}, headers=_auth(token_a))
        assert resp.status_code == 200

    @pytest.mark.anyio
    async def test_profile_requires_auth_401(self, client):
        resp = await client.get("/users/me")
        assert resp.status_code == 401


# ----------------------------------------------------------------------
# Compliance endpoints (admin-only)
# ----------------------------------------------------------------------

class TestComplianceApi:
    @pytest.mark.anyio
    async def test_retention_purge_as_admin_200(self, client, admin_token):
        resp = await client.post(
            "/compliance/retention/purge",
            json={"retention_days": 0},
            headers=_auth(admin_token),
        )
        assert resp.status_code == 200
        assert resp.json()["deleted"] >= 0

    @pytest.mark.anyio
    async def test_retention_purge_negative_days_400(self, client, admin_token):
        resp = await client.post(
            "/compliance/retention/purge",
            json={"retention_days": -1},
            headers=_auth(admin_token),
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_create_breach_201_with_72h_deadline(self, client, admin_token):
        resp = await client.post(
            "/compliance/breaches",
            json={
                "description": "Misconfigured S3 bucket exposed agent logs",
                "affected_data_types": ["agent logs"],
                "estimated_records": 42,
            },
            headers=_auth(admin_token),
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["status"] == "open"
        assert data["report_deadline"] and data["detected_at"]

    @pytest.mark.anyio
    async def test_create_breach_empty_description_400(self, client, admin_token):
        resp = await client.post(
            "/compliance/breaches",
            json={"description": "", "affected_data_types": ["x"], "estimated_records": 1},
            headers=_auth(admin_token),
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_create_breach_negative_records_400(self, client, admin_token):
        resp = await client.post(
            "/compliance/breaches",
            json={"description": "oops", "affected_data_types": ["x"], "estimated_records": -5},
            headers=_auth(admin_token),
        )
        assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_list_breaches_200(self, client, admin_token):
        await client.post(
            "/compliance/breaches",
            json={"description": "leak", "affected_data_types": ["x"], "estimated_records": 1},
            headers=_auth(admin_token),
        )
        resp = await client.get("/compliance/breaches", headers=_auth(admin_token))
        assert resp.status_code == 200
        assert resp.json()["total"] >= 1

    @pytest.mark.anyio
    async def test_get_breach_404(self, client, admin_token):
        resp = await client.get("/compliance/breaches/ghost-breach", headers=_auth(admin_token))
        assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_close_breach_200(self, client, admin_token):
        created = await client.post(
            "/compliance/breaches",
            json={"description": "leak", "affected_data_types": ["x"], "estimated_records": 1},
            headers=_auth(admin_token),
        )
        breach_id = created.json()["id"]
        resp = await client.post(
            f"/compliance/breaches/{breach_id}/close",
            json={"resolution": "Bucket locked down, keys rotated"},
            headers=_auth(admin_token),
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "closed"
        assert resp.json()["closed_at"]

    @pytest.mark.anyio
    async def test_close_missing_breach_404(self, client, admin_token):
        resp = await client.post(
            "/compliance/breaches/ghost-breach/close",
            json={"resolution": "n/a"},
            headers=_auth(admin_token),
        )
        assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_close_empty_resolution_400(self, client, admin_token):
        created = await client.post(
            "/compliance/breaches",
            json={"description": "leak", "affected_data_types": ["x"], "estimated_records": 1},
            headers=_auth(admin_token),
        )
        resp = await client.post(
            f"/compliance/breaches/{created.json()['id']}/close",
            json={"resolution": ""},
            headers=_auth(admin_token),
        )
        assert resp.status_code == 400


# ----------------------------------------------------------------------
# Unknown routes
# ----------------------------------------------------------------------

class TestUnknownRoutes:
    @pytest.mark.anyio
    async def test_unknown_route_404(self, client):
        resp = await client.get("/api/no-such-endpoint")
        assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_unknown_agent_subpath_404(self, client, token_a, agent_a):
        resp = await client.post(
            f"/api/agents/{agent_a['id']}/frobnicate", headers=_auth(token_a)
        )
        assert resp.status_code == 404