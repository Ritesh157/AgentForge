"""
P7-2 — Login / register flow and role-aware navigation tests.

Covers the auth page logic (ui/pages/auth.py): client-side validation that
mirrors the backend schemas, login / register / logout flows through a
mocked REST client (httpx.MockTransport — no network, deterministic), and
role-aware navigation gating in ui/navigation.py.
"""

import httpx
import pytest

from ui.api_client import APIClient

BASE_URL = "http://testserver"

PROFILE = {
    "id": "u-1",
    "username": "alice",
    "email": "alice@example.com",
    "roles": ["user"],
    "created_at": "2026-12-08T00:00:00+00:00",
}

ADMIN_PROFILE = dict(PROFILE, username="root", roles=["admin", "user"])


def make_client(handler):
    """APIClient wired to a MockTransport so no network is touched."""
    return APIClient(base_url=BASE_URL, transport=httpx.MockTransport(handler))


def auth_handler(login_result=None, register_status=201, register_body=None,
                 profile=None):
    """Handler answering /auth/login, /auth/register and /users/me."""
    profile = profile or PROFILE

    def handler(request):
        path = request.url.path
        if path == "/auth/login":
            if login_result is None:
                return httpx.Response(
                    200,
                    json={"access_token": "tok-123", "refresh_token": "ref-123",
                          "token_type": "bearer"},
                )
            return httpx.Response(login_result[0], json=login_result[1])
        if path == "/auth/register":
            return httpx.Response(register_status, json=register_body or {"id": "u-1"})
        if path == "/users/me":
            return httpx.Response(200, json=profile)
        return httpx.Response(404, json={"detail": "not found"})

    return handler


# ---------------------------------------------------------------------------
# Client-side validation (mirrors app/schemas/auth.py rules)
# ---------------------------------------------------------------------------


class TestValidateLogin:
    def test_valid_credentials_have_no_errors(self):
        from ui.pages.auth import validate_login

        assert validate_login("alice", "testpassword123") == []

    def test_empty_username_and_password(self):
        from ui.pages.auth import validate_login

        errors = validate_login("", "")
        assert len(errors) == 2

    def test_missing_password_only(self):
        from ui.pages.auth import validate_login

        errors = validate_login("alice", "")
        assert len(errors) == 1
        assert "password" in errors[0].lower()

    def test_whitespace_is_not_a_value(self):
        from ui.pages.auth import validate_login

        assert validate_login("   ", "pw-not-real") != []


class TestValidateRegister:
    def test_valid_input_has_no_errors(self):
        from ui.pages.auth import validate_register

        assert validate_register("alice", "alice@example.com", "testpassword123") == []

    def test_all_empty_fields(self):
        from ui.pages.auth import validate_register

        assert len(validate_register("", "", "")) == 3

    def test_username_too_short(self):
        from ui.pages.auth import validate_register

        errors = validate_register("al", "alice@example.com", "testpassword123")
        assert any("username" in e.lower() for e in errors)

    def test_username_invalid_characters(self):
        from ui.pages.auth import validate_register

        errors = validate_register("al ice!", "alice@example.com", "testpassword123")
        assert any("username" in e.lower() for e in errors)

    def test_username_boundary_lengths(self):
        from ui.pages.auth import validate_register

        ok = validate_register("abc", "a@b.co", "testpassword123")
        assert ok == []
        long_name = "a" * 50
        assert validate_register(long_name, "a@b.co", "testpassword123") == []
        too_long = "a" * 51
        assert validate_register(too_long, "a@b.co", "testpassword123") != []

    def test_invalid_email_formats(self):
        from ui.pages.auth import validate_register

        for email in ("not-an-email", "a@b", "@b.co", "a b@c.co"):
            errors = validate_register("alice", email, "testpassword123")
            assert any("email" in e.lower() for e in errors), email

    def test_password_too_short(self):
        from ui.pages.auth import validate_register

        errors = validate_register("alice", "alice@example.com", "short1")
        assert any("password" in e.lower() for e in errors)

    def test_password_boundary_length_8(self):
        from ui.pages.auth import validate_register

        assert validate_register("alice", "alice@example.com", "pw-not-re") == []


# ---------------------------------------------------------------------------
# Login flow
# ---------------------------------------------------------------------------


class TestLoginFlow:
    def test_successful_login_stores_token_and_profile(self):
        from ui.pages.auth import login_user
        from ui.session import has_role, is_authenticated

        client = make_client(auth_handler())
        state = {}
        ok, user = login_user(state, client, "alice", "testpassword123")
        assert ok is True
        assert is_authenticated(state)
        assert state["token"] == "tok-123"
        assert user["username"] == "alice"
        assert has_role(state, "user")

    def test_wrong_credentials_returns_failure_without_state_change(self):
        from ui.pages.auth import login_user
        from ui.session import is_authenticated

        handler = auth_handler(login_result=(401, {"detail": "Invalid credentials"}))
        client = make_client(handler)
        state = {}
        ok, error = login_user(state, client, "alice", "wrong-password")
        assert ok is False
        assert "Invalid credentials" in error
        assert not is_authenticated(state)
        assert state.get("token") is None

    def test_login_validation_failure_never_calls_the_api(self):
        from ui.pages.auth import login_user

        calls = []

        def handler(request):
            calls.append(request.url.path)
            return httpx.Response(200, json={})

        client = make_client(handler)
        ok, error = login_user({}, client, "", "")
        assert ok is False
        assert error  # some error message
        assert calls == []

    def test_server_failure_returns_failure(self):
        from ui.pages.auth import login_user

        handler = auth_handler(login_result=(503, {"detail": "LLM down"}))
        client = make_client(handler)
        ok, error = login_user({}, client, "alice", "testpassword123")
        assert ok is False
        assert error


# ---------------------------------------------------------------------------
# Register flow (register then auto-login)
# ---------------------------------------------------------------------------


class TestRegisterFlow:
    def test_successful_register_auto_logs_in(self):
        from ui.pages.auth import register_user
        from ui.session import is_authenticated

        client = make_client(auth_handler())
        state = {}
        ok, result = register_user(
            state, client, "alice", "alice@example.com", "testpassword123"
        )
        assert ok is True
        assert is_authenticated(state)
        assert result["username"] == "alice"
        assert state["user"]["roles"] == ["user"]

    def test_duplicate_username_returns_conflict_error(self):
        from ui.pages.auth import register_user
        from ui.session import is_authenticated

        handler = auth_handler(
            register_status=409,
            register_body={"detail": "Username 'alice' already exists"},
        )
        client = make_client(handler)
        state = {}
        ok, error = register_user(
            state, client, "alice", "alice@example.com", "testpassword123"
        )
        assert ok is False
        assert "already exists" in error
        assert not is_authenticated(state)

    def test_invalid_input_returns_errors_without_api_call(self):
        from ui.pages.auth import register_user

        calls = []

        def handler(request):
            calls.append(request.url.path)
            return httpx.Response(200, json={})

        client = make_client(handler)
        ok, error = register_user({}, client, "al", "bad", "short1")
        assert ok is False
        assert isinstance(error, list) and len(error) == 3
        assert calls == []


# ---------------------------------------------------------------------------
# Logout + role-aware navigation gating
# ---------------------------------------------------------------------------


class TestLogoutAndGating:
    def test_logout_user_clears_state(self):
        from ui.pages.auth import logout_user
        from ui.session import is_authenticated

        state = {"token": "t", "user": PROFILE, "page": "Agents"}
        logout_user(state)
        assert not is_authenticated(state)
        assert state["page"] == "Home"

    def test_guest_sees_no_admin_page(self):
        from ui.navigation import visible_pages

        state = {"token": None, "user": None}
        labels = [label for label, _ in visible_pages(state)]
        assert "Admin" not in labels

    def test_admin_sees_admin_page_after_login(self):
        from ui.navigation import visible_pages
        from ui.pages.auth import login_user

        client = make_client(auth_handler(profile=ADMIN_PROFILE))
        state = {}
        login_user(state, client, "root", "testpassword123")
        labels = [label for label, _ in visible_pages(state)]
        assert "Admin" in labels