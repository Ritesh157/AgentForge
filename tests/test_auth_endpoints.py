"""
Tests for the auth endpoints: POST /auth/register and POST /auth/login.

Calls the FastAPI endpoint functions directly with mocked DB sessions
(avoids SQLite/PostgreSQL ARRAY incompatibility).
"""

import pytest
from unittest.mock import MagicMock

from fastapi import HTTPException

from app.routers.auth import register, login
from app.auth_manager import auth_manager
from app.schemas.auth import RegisterRequest, LoginRequest


# -- Schema validation --


class TestRegisterRequestSchema:
    def test_valid_request(self):
        from pydantic import ValidationError
        req = RegisterRequest(
            username="alice",
            email="alice@example.com",
            password="StrongPass123!",
        )
        assert req.username == "alice"

    def test_short_username(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            RegisterRequest(
                username="ab",
                email="x@x.com",
                password="StrongPass123!",
            )

    def test_invalid_username_chars(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            RegisterRequest(
                username="alice@example",
                email="alice@example.com",
                password="StrongPass123!",
            )

    def test_weak_password(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            RegisterRequest(
                username="alice",
                email="alice@example.com",
                password="short",
            )

    def test_invalid_email(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            RegisterRequest(
                username="alice",
                email="not-an-email",
                password="StrongPass123!",
            )

    def test_missing_fields(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            RegisterRequest.model_validate_json('{"username": "alice"}')

    def test_empty_body(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            RegisterRequest.model_validate_json('{}')


class TestLoginRequestSchema:
    def test_valid_request(self):
        req = LoginRequest(username="alice", password="StrongPass123!")
        assert req.username == "alice"

    def test_missing_password(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            LoginRequest(username="alice")

    def test_empty_body(self):
        from pydantic import ValidationError
        with pytest.raises(ValidationError):
            LoginRequest.model_validate_json('{}')


def _get_result(resp):
    """Extract result dict from endpoint return value (Pydantic model or response)."""
    if hasattr(resp, "model_dump"):
        return resp.model_dump()
    elif hasattr(resp, "body"):
        return resp.body
    elif hasattr(resp, "dict"):
        return resp.dict()
    return resp


# -- POST /auth/register (endpoint logic) --


class TestRegisterEndpoint:
    @pytest.mark.anyio
    async def test_success(self):
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = None

        resp = await register(RegisterRequest(
            username="alice",
            email="alice@example.com",
            password="StrongPass123!",
        ), db=mock_db)

        data = _get_result(resp)
        assert data["username"] == "alice"
        assert data["email"] == "alice@example.com"
        assert "id" in data
        assert "password_hash" not in data
        assert "user" in data["roles"]

    @pytest.mark.anyio
    async def test_duplicate_username(self):
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = MagicMock(username="bob")

        with pytest.raises(HTTPException) as exc:
            await register(RegisterRequest(
                username="bob",
                email="bob2@example.com",
                password="StrongPass123!",
            ), db=mock_db)
        assert exc.value.status_code == 409
        assert "username" in exc.value.detail.lower()

    @pytest.mark.anyio
    async def test_duplicate_email(self):
        mock_db = MagicMock()
        # First call (username check) -> None; second (email check) -> existing
        mock_db.query.return_value.filter.return_value.first.side_effect = [
            None,
            MagicMock(email="charlie@example.com"),
        ]

        with pytest.raises(HTTPException) as exc:
            await register(RegisterRequest(
                username="charlie2",
                email="charlie@example.com",
                password="StrongPass123!",
            ), db=mock_db)
        assert exc.value.status_code == 409
        assert "email" in exc.value.detail.lower()

    @pytest.mark.anyio
    async def test_default_role_is_user(self):
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = None

        resp = await register(RegisterRequest(
            username="grace",
            email="grace@example.com",
            password="StrongPass123!",
        ), db=mock_db)
        data = _get_result(resp)
        assert "user" in data["roles"]

    @pytest.mark.anyio
    async def test_password_is_hashed(self):
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = None

        await register(RegisterRequest(
            username="hash-test",
            email="hash@example.com",
            password="MySecret123",
        ), db=mock_db)

        # The first add should be the User, later adds are audit logs
        first_add = mock_db.add.call_args_list[0][0][0]
        from app.models.user import User as UserModel
        assert isinstance(first_add, UserModel)
        assert first_add.password_hash != "MySecret123"
        assert first_add.password_hash.startswith("$2")
        assert auth_manager.verify_password("MySecret123", first_add.password_hash)


# -- POST /auth/login (endpoint logic) --


class TestLoginEndpoint:
    @pytest.mark.anyio
    async def test_success(self):
        mock_db = MagicMock()
        mock_user = MagicMock()
        mock_user.id = "u-1"
        mock_user.username = "alice"
        mock_user.is_active = True
        mock_user.password_hash = auth_manager.hash_password("StrongPass123!")
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        resp = await login(LoginRequest(
            username="alice",
            password="StrongPass123!",
        ), db=mock_db)

        data = _get_result(resp)
        assert "access_token" in data
        assert "refresh_token" in data
        assert data["token_type"] == "bearer"

    @pytest.mark.anyio
    async def test_wrong_password(self):
        mock_db = MagicMock()
        mock_user = MagicMock()
        mock_user.password_hash = auth_manager.hash_password("correct")
        mock_user.is_active = True
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        with pytest.raises(HTTPException) as exc:
            await login(LoginRequest(
                username="alice",
                password="WrongPass999!",
            ), db=mock_db)
        assert exc.value.status_code == 401

    @pytest.mark.anyio
    async def test_unknown_user(self):
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = None

        with pytest.raises(HTTPException) as exc:
            await login(LoginRequest(
                username="nobody",
                password="StrongPass123!",
            ), db=mock_db)
        assert exc.value.status_code == 401

    @pytest.mark.anyio
    async def test_inactive_user(self):
        mock_db = MagicMock()
        mock_user = MagicMock()
        mock_user.password_hash = auth_manager.hash_password("StrongPass123!")
        mock_user.is_active = False
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        with pytest.raises(HTTPException) as exc:
            await login(LoginRequest(
                username="alice",
                password="StrongPass123!",
            ), db=mock_db)
        assert exc.value.status_code == 401
        assert "disabled" in exc.value.detail.lower()

    @pytest.mark.anyio
    async def test_token_is_valid_jwt(self):
        mock_db = MagicMock()
        mock_user = MagicMock()
        mock_user.id = "u-jwt"
        mock_user.username = "jwt-user"
        mock_user.is_active = True
        mock_user.password_hash = auth_manager.hash_password("StrongPass123!")
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        resp = await login(LoginRequest(
            username="jwt-user",
            password="StrongPass123!",
        ), db=mock_db)

        data = _get_result(resp)
        assert isinstance(data["access_token"], str)
        assert len(data["access_token"]) > 0
        assert isinstance(data["refresh_token"], str)
        assert len(data["refresh_token"]) > 0

    @pytest.mark.anyio
    async def test_token_contains_user_id(self):
        mock_db = MagicMock()
        mock_user = MagicMock()
        mock_user.id = "u-verify"
        mock_user.username = "verify-user"
        mock_user.is_active = True
        mock_user.password_hash = auth_manager.hash_password("StrongPass123!")
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        resp = await login(LoginRequest(
            username="verify-user",
            password="StrongPass123!",
        ), db=mock_db)

        data = _get_result(resp)
        payload = auth_manager.decode_token(data["access_token"])
        assert payload["sub"] == "u-verify"
        assert payload["token_type"] == "access"
