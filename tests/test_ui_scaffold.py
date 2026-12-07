"""
P7-1 — Streamlit app scaffold tests.

Covers the REST client wrapper (ui/api_client.py) and the session-state
helpers (ui/session.py). No Streamlit runtime needed: the client uses
httpx directly and session helpers accept a plain dict, so tests stay
deterministic and offline (httpx.MockTransport).
"""

import json

import httpx
import pytest

from ui.api_client import (
    APIError,
    APIClient,
    AuthError,
    NotFoundError,
    ValidationError,
)

BASE_URL = "http://testserver"


def make_client(handler):
    """APIClient wired to a MockTransport so no network is touched."""
    transport = httpx.MockTransport(handler)
    return APIClient(base_url=BASE_URL, transport=transport)


def json_handler(payload, status=200):
    def handler(request):
        return httpx.Response(status, json=payload)

    return handler


# ---------------------------------------------------------------------------
# APIClient — basic requests, auth header, error mapping
# ---------------------------------------------------------------------------


class TestAPIClientRequests:
    def test_base_url_default_and_override(self, monkeypatch):
        monkeypatch.setenv("API_BASE_URL", "http://api:8000")
        client = APIClient()
        assert client.base_url == "http://api:8000"
        client2 = APIClient(base_url=BASE_URL)
        assert client2.base_url == BASE_URL

    def test_get_sends_token_as_bearer(self):
        seen = {}

        def handler(request):
            seen["auth"] = request.headers.get("Authorization")
            return httpx.Response(200, json={"ok": True})

        client = make_client(handler)
        result = client.get("/api/agents/", token="abc123")
        assert result == {"ok": True}
        assert seen["auth"] == "Bearer abc123"

    def test_get_without_token_has_no_auth_header(self):
        seen = {}

        def handler(request):
            seen["auth"] = request.headers.get("Authorization")
            return httpx.Response(200, json=[])

        client = make_client(handler)
        client.get("/api/agents/")
        assert seen["auth"] is None

    def test_post_sends_json_body(self):
        seen = {}

        def handler(request):
            seen["body"] = json.loads(request.content)
            return httpx.Response(201, json={"id": 1})

        client = make_client(handler)
        result = client.post("/api/agents/", {"name": "A"}, token="t")
        assert result == {"id": 1}
        assert seen["body"] == {"name": "A"}

    def test_set_token_is_used_by_later_calls(self):
        seen = {}

        def handler(request):
            seen["auth"] = request.headers.get("Authorization")
            return httpx.Response(200, json={})

        client = make_client(handler)
        client.set_token("tok")
        client.get("/api/agents/")
        assert seen["auth"] == "Bearer tok"

    def test_clear_token_removes_auth_header(self):
        seen = {}

        def handler(request):
            seen["auth"] = request.headers.get("Authorization")
            return httpx.Response(200, json={})

        client = make_client(handler)
        client.set_token("tok")
        client.clear_token()
        client.get("/api/agents/")
        assert seen["auth"] is None


class TestAPIClientErrorMapping:
    """LLD error codes: 401 auth, 403 forbidden, 404 not found, 400 validation."""

    def test_401_raises_auth_error(self):
        client = make_client(json_handler({"detail": "Invalid token"}, 401))
        with pytest.raises(AuthError):
            client.get("/api/agents/", token="bad")

    def test_403_raises_api_error(self):
        client = make_client(json_handler({"detail": "Forbidden"}, 403))
        with pytest.raises(APIError) as exc:
            client.get("/api/agents/")
        assert exc.value.status_code == 403

    def test_404_raises_not_found(self):
        client = make_client(json_handler({"detail": "Not found"}, 404))
        with pytest.raises(NotFoundError):
            client.get("/api/agents/999/")

    def test_400_raises_validation_error(self):
        client = make_client(json_handler({"detail": "Bad config"}, 400))
        with pytest.raises(ValidationError):
            client.post("/api/agents/", {"name": ""})

    def test_422_is_mapped_to_validation_error(self):
        client = make_client(json_handler({"detail": "field required"}, 422))
        with pytest.raises(ValidationError):
            client.post("/api/agents/", {})

    def test_500_raises_server_error(self):
        client = make_client(json_handler({"detail": "boom"}, 500))
        with pytest.raises(APIError) as exc:
            client.get("/api/agents/")
        assert exc.value.status_code == 500
        assert isinstance(exc.value, APIError)

    def test_error_message_from_detail_string(self):
        client = make_client(json_handler({"detail": "Agent not found"}, 404))
        with pytest.raises(NotFoundError, match="Agent not found"):
            client.get("/api/agents/1/")

    def test_error_message_from_detail_list(self):
        body = {"detail": [{"loc": ["body", "name"], "msg": "field required"}]}
        client = make_client(json_handler(body, 422))
        with pytest.raises(ValidationError) as exc:
            client.post("/api/agents/", {})
        assert "field required" in str(exc.value)

    def test_unparseable_error_body_still_raises(self):
        def handler(request):
            return httpx.Response(502, text="<html>bad gateway</html>")

        client = make_client(handler)
        with pytest.raises(APIError):
            client.get("/api/agents/")

    def test_connection_error_raises_api_error(self):
        def handler(request):
            raise httpx.ConnectError("refused")

        client = make_client(handler)
        with pytest.raises(APIError) as exc:
            client.get("/api/agents/")
        assert exc.value.status_code is None or exc.value.status_code >= 500

    def test_api_error_carries_status_and_detail(self):
        err = APIError("msg", status_code=418, detail={"x": 1})
        assert err.status_code == 418
        assert err.detail == {"x": 1}
        assert "msg" in str(err)


class TestAPIClientConvenienceMethods:
    """Thin wrappers used by the UI pages — correct paths and verbs."""

    def test_login_posts_credentials_and_returns_token(self):
        seen = {}

        def handler(request):
            seen["path"] = request.url.path
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json={"access_token": "t", "token_type": "bearer"})

        client = make_client(handler)
        result = client.login("alice", "secret")
        assert result["access_token"] == "t"
        assert seen["path"] == "/auth/login"
        assert seen["body"] == {"username": "alice", "password": "secret"}

    def test_register_posts_to_auth_register(self):
        seen = {}

        def handler(request):
            seen["path"] = request.url.path
            return httpx.Response(201, json={"id": 2})

        client = make_client(handler)
        client.register("bob", "bob@x.com", "pw123456")
        assert seen["path"] == "/auth/register"

    def test_get_me_uses_users_prefix(self):
        seen = {}

        def handler(request):
            seen["path"] = request.url.path
            return httpx.Response(200, json={"username": "alice"})

        client = make_client(handler)
        client.get_me(token="t")
        assert seen["path"] == "/users/me"

    def test_list_agents_hits_agents_prefix(self):
        seen = {}

        def handler(request):
            seen["path"] = request.url.path
            return httpx.Response(200, json={"items": [], "total": 0})

        client = make_client(handler)
        client.list_agents(token="t")
        assert seen["path"] == "/api/agents/"

    def test_list_library_hits_library_prefix(self):
        seen = {}

        def handler(request):
            seen["path"] = request.url.path
            return httpx.Response(200, json={"items": [], "total": 0})

        client = make_client(handler)
        client.list_templates(token="t")
        assert seen["path"] == "/api/library/"


class TestAPIClientNeverTouchesDatabase:
    """Hard rule: the UI reaches data only over REST — no DB imports."""

    def test_client_module_does_not_import_database_or_orm(self):
        import ast
        import pathlib

        ui_dir = pathlib.Path(__file__).resolve().parent.parent / "ui"
        client_files = [ui_dir / "api_client.py"]
        forbidden_modules = {
            "sqlalchemy", "psycopg2", "crewai",
            "app.database", "app.models", "app.services",
        }
        for file in client_files:
            tree = ast.parse(file.read_text(encoding="utf-8"))
            imported = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imported.add(node.module)
            for module in imported:
                root = module.split(".")[0]
                assert module not in forbidden_modules and root not in {
                    m.split(".")[0] for m in forbidden_modules
                }, f"{file.name} must not import {module}"


# ---------------------------------------------------------------------------
# Session state helpers (ui/session.py)
# ---------------------------------------------------------------------------


class TestSessionState:
    def test_init_sets_defaults(self):
        from ui.session import init_session_state

        state = init_session_state({})
        assert state["token"] is None
        assert state["user"] is None
        assert state["page"] == "Home"

    def test_init_does_not_overwrite_existing_values(self):
        from ui.session import init_session_state

        state = init_session_state({"token": "existing", "page": "Library"})
        assert state["token"] == "existing"
        assert state["page"] == "Library"

    def test_login_stores_token_and_user(self):
        from ui.session import login

        state = {}
        login(state, "tok", {"id": 1, "username": "alice"})
        assert state["token"] == "tok"
        assert state["user"]["username"] == "alice"

    def test_logout_clears_token_user_and_page(self):
        from ui.session import logout

        state = {"token": "t", "user": {"id": 1}, "page": "Agents"}
        logout(state)
        assert state["token"] is None
        assert state["user"] is None
        assert state["page"] == "Home"

    def test_is_authenticated(self):
        from ui.session import is_authenticated

        assert is_authenticated({"token": None}) is False
        assert is_authenticated({"token": "t"}) is True

    def test_has_role_admin_and_user(self):
        from ui.session import has_role

        admin = {"user": {"roles": ["admin", "user"]}}
        plain = {"user": {"roles": ["user"]}}
        guest = {"user": None}
        assert has_role(admin, "admin") is True
        assert has_role(plain, "admin") is False
        assert has_role(plain, "user") is True
        assert has_role(guest, "user") is False

    def test_has_role_handles_missing_user_key(self):
        from ui.session import has_role

        assert has_role({}, "admin") is False


# ---------------------------------------------------------------------------
# Navigation (ui/navigation.py)
# ---------------------------------------------------------------------------


class TestNavigation:
    def test_pages_include_core_and_placeholders(self):
        from ui.navigation import PAGES

        labels = [label for label, _, _ in PAGES]
        assert "Home" in labels
        assert "Agents" in labels
        assert "Library" in labels

    def test_admin_only_pages_hidden_for_plain_user(self):
        from ui.navigation import visible_pages

        state = {"user": {"roles": ["user"]}}
        labels = [label for label, _ in visible_pages(state)]
        assert "Admin" not in labels

    def test_admin_only_pages_visible_for_admin(self):
        from ui.navigation import visible_pages

        state = {"user": {"roles": ["admin"]}}
        labels = [label for label, _ in visible_pages(state)]
        assert "Admin" in labels

    def test_render_navigation_sets_page(self):
        """render_navigation reads the chosen label and stores it in state."""
        from ui.navigation import render_navigation, visible_pages

        state = {"user": {"roles": ["user"]}, "page": "Home"}
        options = [label for label, _ in visible_pages(state)]
        assert "Agents" in options  # Agents is reachable for plain users

        # Simulate the user picking "Agents" in the sidebar.
        render_navigation(state, select_radio=lambda l, o, index=0: o[o.index("Agents")])
        assert state["page"] == "Agents"

    def test_render_navigation_falls_back_when_page_not_visible(self):
        from ui.navigation import render_navigation

        state = {"user": {"roles": ["user"]}, "page": "Admin"}  # hidden page
        render_navigation(state, select_radio=lambda l, o, index=0: o[0])
        assert state["page"] == "Home"