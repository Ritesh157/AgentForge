"""
Tests for RBAC middleware: require_role() and require_admin() methods.

Verifies that role enforcement works on protected routes:
- Users with the required role get access
- Users without the required role get 403 Forbidden
- Unauthenticated requests get 401 Unauthorized
- Admins have access to admin-only routes
"""

import pytest
from unittest.mock import MagicMock

from fastapi import HTTPException

auth_manager = None


def _get_am():
    global auth_manager
    if auth_manager is None:
        from app.auth_manager import auth_manager as am
        auth_manager = am
    return auth_manager


class TestRequireRole:
    def test_user_with_role_passes(self):
        am = _get_am()
        mock_db = MagicMock()
        mock_user = MagicMock()
        mock_user.id = "u-1"
        mock_user.username = "alice"
        mock_user.is_active = True
        mock_user.has_role.return_value = True
        token = am.create_access_token("u-1")
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        result = am.require_role(mock_db, "admin", token)
        assert result.id == "u-1"
        assert result.username == "alice"

    def test_user_without_role_gets_403(self):
        am = _get_am()
        mock_db = MagicMock()
        mock_user = MagicMock()
        mock_user.id = "u-2"
        mock_user.username = "bob"
        mock_user.is_active = True
        mock_user.has_role.return_value = False
        token = am.create_access_token("u-2")
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        with pytest.raises(HTTPException) as exc:
            am.require_role(mock_db, "admin", token)
        assert exc.value.status_code == 403

    def test_empty_roles_list_gets_403(self):
        am = _get_am()
        mock_db = MagicMock()
        mock_user = MagicMock()
        mock_user.id = "u-3"
        mock_user.username = "nobody"
        mock_user.is_active = True
        mock_user.has_role.return_value = False
        token = am.create_access_token("u-3")
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        with pytest.raises(HTTPException) as exc:
            am.require_role(mock_db, "admin", token)
        assert exc.value.status_code == 403

    def test_invalid_token_gets_401(self):
        am = _get_am()
        mock_db = MagicMock()

        with pytest.raises(HTTPException) as exc:
            am.require_role(mock_db, "admin", "invalid.token.value")
        assert exc.value.status_code == 401

    def test_user_not_found_gets_401(self):
        am = _get_am()
        mock_db = MagicMock()
        token = am.create_access_token("u-999")
        mock_db.query.return_value.filter.return_value.first.return_value = None

        with pytest.raises(HTTPException) as exc:
            am.require_role(mock_db, "admin", token)
        assert exc.value.status_code == 401

    def test_inactive_user_gets_401(self):
        am = _get_am()
        mock_db = MagicMock()
        mock_user = MagicMock()
        mock_user.id = "u-4"
        mock_user.is_active = False
        token = am.create_access_token("u-4")
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        with pytest.raises(HTTPException) as exc:
            am.require_role(mock_db, "admin", token)
        assert exc.value.status_code == 401

    def test_forbidden_error_message(self):
        am = _get_am()
        mock_db = MagicMock()
        mock_user = MagicMock()
        mock_user.id = "u-5"
        mock_user.is_active = True
        mock_user.has_role.return_value = False
        token = am.create_access_token("u-5")
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        with pytest.raises(HTTPException) as exc:
            am.require_role(mock_db, "admin", token)
        assert "admin" in exc.value.detail.lower()

    def test_has_role_called_with_correct_role(self):
        am = _get_am()
        mock_db = MagicMock()
        mock_user = MagicMock()
        mock_user.id = "u-6"
        mock_user.is_active = True
        mock_user.has_role.return_value = True
        token = am.create_access_token("u-6")
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        am.require_role(mock_db, "editor", token)
        mock_user.has_role.assert_called_once_with("editor")


class TestRequireAdmin:
    def test_admin_user_passes(self):
        am = _get_am()
        mock_db = MagicMock()
        mock_user = MagicMock()
        mock_user.id = "u-10"
        mock_user.username = "alice"
        mock_user.is_active = True
        mock_user.has_role.return_value = True
        token = am.create_access_token("u-10")
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        result = am.require_admin(mock_db, token)
        assert result.id == "u-10"

    def test_regular_user_gets_403(self):
        am = _get_am()
        mock_db = MagicMock()
        mock_user = MagicMock()
        mock_user.id = "u-11"
        mock_user.is_active = True
        mock_user.has_role.return_value = False
        token = am.create_access_token("u-11")
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        with pytest.raises(HTTPException) as exc:
            am.require_admin(mock_db, token)
        assert exc.value.status_code == 403

    def test_invalid_token_gets_401(self):
        am = _get_am()
        mock_db = MagicMock()

        with pytest.raises(HTTPException) as exc:
            am.require_admin(mock_db, "bad.token")
        assert exc.value.status_code == 401

    def test_admin_only_role_passes(self):
        am = _get_am()
        mock_db = MagicMock()
        mock_user = MagicMock()
        mock_user.id = "u-12"
        mock_user.username = "superadmin"
        mock_user.is_active = True
        mock_user.has_role.return_value = True
        token = am.create_access_token("u-12")
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        result = am.require_admin(mock_db, token)
        assert result.username == "superadmin"