"""
Tests for profile endpoints: GET /api/users/me and PUT /api/users/me.

Verifies that the authenticated user can read and update their own profile.
"""

import pytest
from unittest.mock import MagicMock

from fastapi import HTTPException

from app.routers.users import get_my_profile, update_my_profile
from app.auth_manager import auth_manager
from app.schemas.auth import ProfileUpdateRequest


# -- Shared helpers --


def _make_mock_user(**kwargs):
    """Create a mock User with sensible defaults."""
    mock = MagicMock()
    mock.id = "u-1"
    mock.username = "alice"
    mock.email = "alice@example.com"
    mock.password_hash = auth_manager.hash_password("StrongPass123!")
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


# -- GET /api/users/me --


class TestGetMyProfile:
    def test_success(self):
        mock_db = MagicMock()
        mock_user = _make_mock_user()
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user
        token = _make_token()

        resp = get_my_profile(mock_db, token)
        data = _get_result(resp)

        assert data["id"] == "u-1"
        assert data["username"] == "alice"
        assert data["email"] == "alice@example.com"
        assert data["roles"] == ["user"]
        assert "password_hash" not in data
        assert "created_at" in data

    def test_user_not_found(self):
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = None
        token = _make_token("u-999")

        with pytest.raises(HTTPException) as exc:
            get_my_profile(mock_db, token)
        assert exc.value.status_code == 401

    def test_inactive_user(self):
        mock_db = MagicMock()
        mock_user = _make_mock_user(is_active=False)
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user
        token = _make_token()

        with pytest.raises(HTTPException) as exc:
            get_my_profile(mock_db, token)
        assert exc.value.status_code == 401

    def test_invalid_token(self):
        mock_db = MagicMock()

        with pytest.raises(HTTPException) as exc:
            get_my_profile(mock_db, "bad.token")
        assert exc.value.status_code == 401

    def test_admin_user_profile(self):
        mock_db = MagicMock()
        mock_user = _make_mock_user(username="admin-user", roles=["admin", "user"])
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user
        token = _make_token()

        resp = get_my_profile(mock_db, token)
        data = _get_result(resp)

        assert data["username"] == "admin-user"
        assert "admin" in data["roles"]

    def test_password_hash_not_exposed(self):
        mock_db = MagicMock()
        mock_user = _make_mock_user(password_hash="$2b$12$verysecret")
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user
        token = _make_token()

        resp = get_my_profile(mock_db, token)
        data = _get_result(resp)

        assert "password_hash" not in data
        assert "password" not in data


# -- PUT /api/users/me --


class TestUpdateMyProfile:
    def test_update_username(self):
        mock_db = MagicMock()
        mock_user = _make_mock_user()
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        token = _make_token()
        request = ProfileUpdateRequest(username="alice_new")

        resp = update_my_profile(request, mock_db, token)
        data = _get_result(resp)

        assert data["username"] == "alice_new"
        assert mock_user.username == "alice_new"

    def test_update_email(self):
        mock_db = MagicMock()
        mock_user = _make_mock_user()
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        token = _make_token()
        request = ProfileUpdateRequest(email="alice_new@example.com")

        resp = update_my_profile(request, mock_db, token)
        data = _get_result(resp)

        assert data["email"] == "alice_new@example.com"
        assert mock_user.email == "alice_new@example.com"

    def test_update_both(self):
        mock_db = MagicMock()
        mock_user = _make_mock_user()
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        token = _make_token()
        request = ProfileUpdateRequest(username="new_alice", email="new@example.com")

        resp = update_my_profile(request, mock_db, token)
        data = _get_result(resp)

        assert data["username"] == "new_alice"
        assert data["email"] == "new@example.com"

    def test_empty_update_no_change(self):
        mock_db = MagicMock()
        mock_user = _make_mock_user()
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        token = _make_token()
        request = ProfileUpdateRequest()

        resp = update_my_profile(request, mock_db, token)
        data = _get_result(resp)

        assert data["username"] == "alice"
        assert data["email"] == "alice@example.com"

    def test_user_not_found(self):
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = None
        token = _make_token("u-999")
        request = ProfileUpdateRequest(username="bob")

        with pytest.raises(HTTPException) as exc:
            update_my_profile(request, mock_db, token)
        assert exc.value.status_code == 401

    def test_inactive_user(self):
        mock_db = MagicMock()
        mock_user = _make_mock_user(is_active=False)
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user
        token = _make_token()
        request = ProfileUpdateRequest(username="bob")

        with pytest.raises(HTTPException) as exc:
            update_my_profile(request, mock_db, token)
        assert exc.value.status_code == 401

    def test_invalid_token(self):
        mock_db = MagicMock()
        request = ProfileUpdateRequest(username="bob")

        with pytest.raises(HTTPException) as exc:
            update_my_profile(request, mock_db, "bad.token")
        assert exc.value.status_code == 401

    def test_password_hash_not_in_response(self):
        mock_db = MagicMock()
        mock_user = _make_mock_user()
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user
        token = _make_token()
        request = ProfileUpdateRequest(username="new_alice")

        resp = update_my_profile(request, mock_db, token)
        data = _get_result(resp)

        assert "password_hash" not in data
        assert "password" not in data

    def test_cannot_change_roles(self):
        mock_db = MagicMock()
        mock_user = _make_mock_user()
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user
        token = _make_token()
        request = ProfileUpdateRequest(username="new_alice")

        resp = update_my_profile(request, mock_db, token)
        data = _get_result(resp)

        assert data["roles"] == ["user"]
        assert mock_user.roles == ["user"]

    def test_duplicate_email_gets_409(self):
        mock_db = MagicMock()
        mock_user = _make_mock_user()
        mock_db.query.return_value.filter.return_value.first.side_effect = [
            mock_user,          # first query: find current user
            MagicMock(email="taken@example.com"),  # second query: email taken
        ]
        token = _make_token()
        request = ProfileUpdateRequest(email="taken@example.com")

        with pytest.raises(HTTPException) as exc:
            update_my_profile(request, mock_db, token)
        assert exc.value.status_code == 409
        assert "email" in exc.value.detail.lower()

    def test_duplicate_username_gets_409(self):
        mock_db = MagicMock()
        mock_user = _make_mock_user()
        mock_db.query.return_value.filter.return_value.first.side_effect = [
            mock_user,          # first query: find current user
            MagicMock(username="bob"),  # second query: username taken
        ]
        token = _make_token()
        request = ProfileUpdateRequest(username="bob")

        with pytest.raises(HTTPException) as exc:
            update_my_profile(request, mock_db, token)
        assert exc.value.status_code == 409
        assert "username" in exc.value.detail.lower()

    def test_same_email_no_conflict(self):
        """Updating to the same email should not raise 409."""
        mock_db = MagicMock()
        mock_user = _make_mock_user(email="alice@example.com")
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user
        token = _make_token()
        request = ProfileUpdateRequest(email="alice@example.com")

        resp = update_my_profile(request, mock_db, token)
        data = _get_result(resp)
        assert data["email"] == "alice@example.com"