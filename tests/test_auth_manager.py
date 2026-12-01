"""
Tests for the AuthManager — JWT token generation, verification, OAuth2 password flow.
"""

import os
import time

import pytest
from unittest.mock import MagicMock

from fastapi import HTTPException

from app.auth_manager import AuthManager
from app.config import settings


@pytest.fixture
def auth_manager():
    """AuthManager with test secret key."""
    return AuthManager(
        secret_key="test-secret-key-for-testing-only",
        algorithm="HS256",
        access_token_expire_minutes=30,
        refresh_token_expire_days=7,
    )


# -- Password hashing --


class TestPasswordHashing:
    def test_hash_and_verify(self, auth_manager):
        """Hashing a password and verifying it returns True."""
        pw = "SuperS3cret!"
        hashed = auth_manager.hash_password(pw)
        assert auth_manager.verify_password(pw, hashed)

    def test_verify_wrong_password(self, auth_manager):
        """Verifying the wrong password returns False."""
        hashed = auth_manager.hash_password("correct-password")
        assert not auth_manager.verify_password("wrong-password", hashed)

    def test_hashes_are_different(self, auth_manager):
        """Two hashes of the same password differ (bcrypt salt)."""
        pw = "same-password"
        h1 = auth_manager.hash_password(pw)
        h2 = auth_manager.hash_password(pw)
        assert h1 != h2
        assert auth_manager.verify_password(pw, h1)
        assert auth_manager.verify_password(pw, h2)

    def test_empty_password(self, auth_manager):
        """Empty password can be hashed and verified."""
        hashed = auth_manager.hash_password("")
        assert auth_manager.verify_password("", hashed)
        assert not auth_manager.verify_password("x", hashed)


# -- JWT token creation and decoding --


class TestAccessToken:
    def test_create_and_decode(self, auth_manager):
        """Create an access token, decode it, and verify the subject."""
        token = auth_manager.create_access_token("user-123")
        payload = auth_manager.decode_token(token)
        assert payload["sub"] == "user-123"
        assert payload["token_type"] == "access"

    def test_decode_invalid_token(self, auth_manager):
        """Decoding garbage raises HTTPException(401)."""
        with pytest.raises(HTTPException) as exc:
            auth_manager.decode_token("not.a.token")
        assert exc.value.status_code == 401

    def test_decode_token_wrong_secret(self, auth_manager):
        """A token signed with a different key fails to decode."""
        other_manager = AuthManager(
            secret_key="other-key", algorithm="HS256"
        )
        token = other_manager.create_access_token("user-123")
        with pytest.raises(HTTPException) as exc:
            auth_manager.decode_token(token)
        assert exc.value.status_code == 401

    def test_decode_expired_token(self, auth_manager):
        """An expired access token raises HTTPException(401)."""
        fast_manager = AuthManager(
            secret_key="test-secret-key-for-testing-only",
            algorithm="HS256",
            access_token_expire_minutes=0,
            refresh_token_expire_days=7,
        )
        token = fast_manager.create_access_token("user-123")
        time.sleep(1)
        with pytest.raises(HTTPException) as exc:
            fast_manager.decode_token(token)
        assert exc.value.status_code == 401

    def test_create_with_extra_claims(self, auth_manager):
        """Extra claims are included in the token payload."""
        token = auth_manager.create_access_token("user-123", extra={"role": "admin"})
        payload = auth_manager.decode_token(token)
        assert payload["sub"] == "user-123"
        assert payload["role"] == "admin"
        assert payload["token_type"] == "access"


class TestRefreshToken:
    def test_create_and_decode_refresh_token(self, auth_manager):
        """Create a refresh token, decode it, and verify the subject."""
        token = auth_manager.create_refresh_token("user-123")
        payload = auth_manager.decode_token(token)
        assert payload["sub"] == "user-123"
        assert payload["token_type"] == "refresh"


# -- get_current_user (dependency) — mocked DB, no SQLite ARRAY needed --


class TestGetCurrentUser:
    def test_success(self, auth_manager):
        """Valid token for an existing user returns that user."""
        mock_db = MagicMock()
        mock_user = MagicMock()
        mock_user.id = "user-42"
        mock_user.username = "alice"
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        token = auth_manager.create_access_token("user-42")
        result = auth_manager.get_current_user(mock_db, token)

        assert result.id == "user-42"
        assert result.username == "alice"

    def test_user_not_found(self, auth_manager):
        """Valid token but no matching user raises HTTPException(401)."""
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = None

        token = auth_manager.create_access_token("nonexistent")
        with pytest.raises(HTTPException) as exc:
            auth_manager.get_current_user(mock_db, token)
        assert exc.value.status_code == 401

    def test_invalid_token(self, auth_manager):
        """Invalid token raises HTTPException(401)."""
        mock_db = MagicMock()
        with pytest.raises(HTTPException) as exc:
            auth_manager.get_current_user(mock_db, "garbage.token.here")
        assert exc.value.status_code == 401
        # DB query should never be called for an invalid token
        mock_db.query.assert_not_called()

    def test_empty_token(self, auth_manager):
        """An empty string token raises HTTPException(401)."""
        mock_db = MagicMock()
        with pytest.raises(HTTPException) as exc:
            auth_manager.get_current_user(mock_db, "")
        assert exc.value.status_code == 401


# -- authenticate (OAuth2 password flow) --


class TestAuthenticate:
    @pytest.mark.anyio
    async def test_success(self, auth_manager):
        """Valid credentials return access + refresh tokens."""
        mock_db = MagicMock()
        mock_user = MagicMock()
        mock_user.id = "u-1"
        mock_user.username = "bob"
        mock_user.is_active = True

        pw_hash = auth_manager.hash_password("correct")
        mock_user.password_hash = pw_hash

        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        result = await auth_manager.authenticate("bob", "correct", mock_db)

        assert "access_token" in result
        assert "refresh_token" in result
        assert result["token_type"] == "bearer"

    @pytest.mark.anyio
    async def test_wrong_password(self, auth_manager):
        """Wrong password raises HTTPException(401)."""
        mock_db = MagicMock()
        mock_user = MagicMock()
        mock_user.password_hash = auth_manager.hash_password("correct")
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        with pytest.raises(HTTPException) as exc:
            await auth_manager.authenticate("bob", "wrong", mock_db)
        assert exc.value.status_code == 401

    @pytest.mark.anyio
    async def test_user_not_found(self, auth_manager):
        """Non-existent username raises HTTPException(401)."""
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = None

        with pytest.raises(HTTPException) as exc:
            await auth_manager.authenticate("nobody", "pass", mock_db)
        assert exc.value.status_code == 401

    @pytest.mark.anyio
    async def test_inactive_user(self, auth_manager):
        """Inactive user raises HTTPException(401)."""
        mock_db = MagicMock()
        mock_user = MagicMock()
        mock_user.password_hash = auth_manager.hash_password("secret")
        mock_user.is_active = False
        mock_db.query.return_value.filter.return_value.first.return_value = mock_user

        with pytest.raises(HTTPException) as exc:
            await auth_manager.authenticate("bob", "secret", mock_db)
        assert exc.value.status_code == 401
