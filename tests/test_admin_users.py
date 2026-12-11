"""
Tests for the admin-only user list endpoint: GET /api/users/.

Verifies:
- Admin users can list all users
- Non-admin users get 403 Forbidden
- Unauthenticated requests get 401 Unauthorized
- Response excludes password_hash
- Empty user list returns 200 with empty array
"""

import pytest
from unittest.mock import MagicMock

from fastapi import HTTPException

from app.routers.users import list_users
from app.auth_manager import auth_manager


# -- Shared helpers --


def _make_mock_user(**kwargs):
    """Create a mock User with sensible defaults."""
    mock = MagicMock()
    mock.id = "u-1"
    mock.username = "alice"
    mock.email = "alice@example.com"
    mock.password_hash = auth_manager.hash_password("testpassw0rd")
    mock.roles = ["user"]
    mock.is_active = True
    mock.created_at = MagicMock(isoformat=lambda: "2024-01-01T00:00:00+00:00")
    # DPDP Act 2025 (P8-4): consent fields default to "no consent".
    mock.consent = False
    mock.consent_given_at = None
    for k, v in kwargs.items():
        setattr(mock, k, v)
    return mock


def _make_token(user_id="u-1"):
    return auth_manager.create_access_token(user_id)


def _get_result(resp):
    if hasattr(resp, "model_dump"):
        return resp.model_dump()
    elif hasattr(resp, "dict"):
        return resp.dict()
    return resp


# -- GET /api/users/ --


class TestListUsersAdmin:
    def test_admin_can_list_users(self):
        """Admin user can retrieve all users."""
        mock_db = MagicMock()
        mock_admin = _make_mock_user(id="u-admin", username="admin-user", roles=["admin", "user"])
        mock_alice = _make_mock_user(id="u-1", username="alice", roles=["user"])
        mock_bob = _make_mock_user(id="u-2", username="bob", roles=["user"])

        # First query: load admin user from token
        # Second query: list all users
        mock_db.query.return_value.filter.return_value.first.return_value = mock_admin
        mock_db.query.return_value.all.return_value = [mock_admin, mock_alice, mock_bob]

        token = _make_token("u-admin")
        resp = list_users(mock_db, token)
        data = _get_result(resp)

        assert "users" in data
        assert len(data["users"]) == 3
        assert data["users"][0]["username"] == "admin-user"
        assert data["users"][1]["username"] == "alice"
        assert data["users"][2]["username"] == "bob"

    def test_admin_list_response_has_total(self):
        """Response includes total count."""
        mock_db = MagicMock()
        mock_admin = _make_mock_user(id="u-admin", username="admin-user", roles=["admin", "user"])
        mock_alice = _make_mock_user(id="u-1", username="alice", roles=["user"])

        mock_db.query.return_value.filter.return_value.first.return_value = mock_admin
        mock_db.query.return_value.all.return_value = [mock_admin, mock_alice]

        token = _make_token("u-admin")
        resp = list_users(mock_db, token)
        data = _get_result(resp)

        assert data["total"] == 2

    def test_admin_list_excludes_password_hash(self):
        """No password_hash in the response."""
        mock_db = MagicMock()
        mock_admin = _make_mock_user(id="u-admin", username="admin-user", roles=["admin", "user"])

        mock_db.query.return_value.filter.return_value.first.return_value = mock_admin
        mock_db.query.return_value.all.return_value = [mock_admin]

        token = _make_token("u-admin")
        resp = list_users(mock_db, token)
        data = _get_result(resp)

        for user in data["users"]:
            assert "password_hash" not in user
            assert "password" not in user

    def test_empty_user_list(self):
        """Empty DB returns 200 with empty list."""
        mock_db = MagicMock()
        mock_admin = _make_mock_user(id="u-admin", username="admin-user", roles=["admin", "user"])

        mock_db.query.return_value.filter.return_value.first.return_value = mock_admin
        mock_db.query.return_value.all.return_value = []

        token = _make_token("u-admin")
        resp = list_users(mock_db, token)
        data = _get_result(resp)

        assert data["users"] == []
        assert data["total"] == 0


class TestListUsersNonAdmin:
    def test_regular_user_gets_403(self):
        """Non-admin user gets 403 Forbidden."""
        mock_db = MagicMock()
        mock_user = _make_mock_user(id="u-1", username="alice", roles=["user"])
        mock_user.has_role.return_value = False

        mock_db.query.return_value.filter.return_value.first.return_value = mock_user
        token = _make_token("u-1")

        with pytest.raises(HTTPException) as exc:
            list_users(mock_db, token)
        assert exc.value.status_code == 403

    def test_empty_roles_gets_403(self):
        """User with no roles gets 403 Forbidden."""
        mock_db = MagicMock()
        mock_user = _make_mock_user(id="u-3", username="nobody", roles=[])
        mock_user.has_role.return_value = False

        mock_db.query.return_value.filter.return_value.first.return_value = mock_user
        token = _make_token("u-3")

        with pytest.raises(HTTPException) as exc:
            list_users(mock_db, token)
        assert exc.value.status_code == 403


class TestListUsersAuth:
    def test_invalid_token_gets_401(self):
        """Invalid token gets 401 Unauthorized."""
        mock_db = MagicMock()

        with pytest.raises(HTTPException) as exc:
            list_users(mock_db, "bad.token.here")
        assert exc.value.status_code == 401

    def test_user_not_found_gets_401(self):
        """Token for non-existent user gets 401."""
        mock_db = MagicMock()
        token = _make_token("u-999")
        mock_db.query.return_value.filter.return_value.first.return_value = None

        with pytest.raises(HTTPException) as exc:
            list_users(mock_db, token)
        assert exc.value.status_code == 401

    def test_inactive_user_gets_401(self):
        """Inactive admin gets 401."""
        mock_db = MagicMock()
        mock_user = _make_mock_user(id="u-admin", roles=["admin"], is_active=False)
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user
        token = _make_token("u-admin")

        with pytest.raises(HTTPException) as exc:
            list_users(mock_db, token)
        assert exc.value.status_code == 401


class TestListUsersResponseShape:
    def test_response_contains_id_and_roles(self):
        """Each user in the list has id, username, email, roles, created_at."""
        mock_db = MagicMock()
        mock_admin = _make_mock_user(id="u-admin", username="admin-user", roles=["admin", "user"])

        mock_db.query.return_value.filter.return_value.first.return_value = mock_admin
        mock_db.query.return_value.all.return_value = [mock_admin]

        token = _make_token("u-admin")
        resp = list_users(mock_db, token)
        data = _get_result(resp)

        user_entry = data["users"][0]
        assert user_entry["id"] == "u-admin"
        assert user_entry["username"] == "admin-user"
        assert user_entry["email"] == "alice@example.com"  # mock default email
        assert "admin" in user_entry["roles"]
        assert "created_at" in user_entry

    def test_response_includes_all_user_fields(self):
        """All registered users are returned with correct fields."""
        mock_db = MagicMock()
        mock_admin = _make_mock_user(id="u-admin", username="admin-user", roles=["admin", "user"])
        mock_alice = _make_mock_user(
            id="u-1",
            username="alice",
            email="alice@example.com",
            roles=["user"],
        )
        mock_bob = _make_mock_user(
            id="u-2",
            username="bob",
            email="bob@example.com",
            roles=["user"],
            is_active=False,
        )

        mock_db.query.return_value.filter.return_value.first.return_value = mock_admin
        mock_db.query.return_value.all.return_value = [mock_admin, mock_alice, mock_bob]

        token = _make_token("u-admin")
        resp = list_users(mock_db, token)
        data = _get_result(resp)

        assert len(data["users"]) == 3
        # Inactive users are still listed (admin can see them)
        usernames = [u["username"] for u in data["users"]]
        assert "alice" in usernames
        assert "bob" in usernames
