"""
AgentForge — Authentication Manager

Handles JWT token generation, verification, and OAuth2 password flow.

Uses:
- `passlib[bcrypt]` for password hashing
- `python-jose[cryptography]` for JWT tokens
- `fastapi.security` for OAuth2 password flow integration
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from .config import settings
from .database import get_db

logger = logging.getLogger("agentforge.auth")

# OAuth2 password flow: client sends this endpoint URL to get tokens
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)


class AuthManager:
    """Central authentication manager: password hashing, JWT, and user lookup."""

    def __init__(
        self,
        secret_key: Optional[str] = None,
        algorithm: str = "HS256",
        access_token_expire_minutes: Optional[int] = None,
        refresh_token_expire_days: Optional[int] = None,
    ):
        self.secret_key = secret_key or settings.SECRET_KEY
        self.algorithm = algorithm
        self.access_token_expire_minutes = (
            access_token_expire_minutes
            if access_token_expire_minutes is not None
            else settings.ACCESS_TOKEN_EXPIRE_MINUTES
        )
        self.refresh_token_expire_days = (
            refresh_token_expire_days
            if refresh_token_expire_days is not None
            else settings.REFRESH_TOKEN_EXPIRE_DAYS
        )

    # ------------------------------------------------------------------
    # Password hashing
    # ------------------------------------------------------------------

    def hash_password(self, password: str) -> str:
        """Hash a plaintext password using bcrypt.

        Returns the salt+hash as a base64 string (e.g. '$2b$12$...').
        """
        salt = bcrypt.gensalt()
        return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")

    def verify_password(self, plain_password: str, hashed_password: str) -> bool:
        """Verify a plaintext password against its bcrypt hash."""
        return bcrypt.checkpw(
            plain_password.encode("utf-8"), hashed_password.encode("utf-8")
        )

    # ------------------------------------------------------------------
    # JWT token creation
    # ------------------------------------------------------------------

    def create_access_token(self, subject: str, extra: Optional[dict] = None) -> str:
        """Create a short-lived JWT access token.

        Args:
            subject: The user's primary key (string).
            extra: Additional claims to include in the payload.

        Returns:
            Encoded JWT string.
        """
        expire = datetime.now(timezone.utc) + timedelta(
            minutes=self.access_token_expire_minutes
        )
        payload = {
            "sub": subject,
            "exp": expire,
            "token_type": "access",
        }
        if extra:
            payload.update(extra)
        return jwt.encode(payload, self.secret_key, algorithm=self.algorithm)

    def create_refresh_token(self, subject: str) -> str:
        """Create a long-lived JWT refresh token.

        Args:
            subject: The user's primary key (string).

        Returns:
            Encoded JWT string.
        """
        expire = datetime.now(timezone.utc) + timedelta(
            days=self.refresh_token_expire_days
        )
        payload = {
            "sub": subject,
            "exp": expire,
            "token_type": "refresh",
        }
        return jwt.encode(payload, self.secret_key, algorithm=self.algorithm)

    # ------------------------------------------------------------------
    # JWT token verification
    # ------------------------------------------------------------------

    def decode_token(self, token: str) -> dict:
        """Decode and verify a JWT token.

        Returns:
            The token payload as a dict.

        Raises:
            HTTPException(401) on invalid or expired tokens.
        """
        try:
            payload = jwt.decode(
                token, self.secret_key, algorithms=[self.algorithm]
            )
        except JWTError as exc:
            logger.warning("Token decode failed: %s", exc)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired token",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if "sub" not in payload:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token payload",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return payload

    # ------------------------------------------------------------------
    # Dependency helpers
    # ------------------------------------------------------------------

    def get_current_user(
        self, db: Session, token: str = Depends(oauth2_scheme)
    ):
        """FastAPI dependency: return the current User from a JWT token.

        Raises HTTPException(401) if the token is invalid or the user
        is not found.
        """
        from .models.user import User  # noqa: F401

        payload = self.decode_token(token)
        user_id: str = payload["sub"]
        user = db.query(User).filter(User.id == user_id).first()
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return user

    def require_user(
        self, db: Session = Depends(get_db), token: str = Depends(oauth2_scheme)
    ) -> "User":
        """FastAPI dependency: return the current user if authenticated.

        Raises HTTPException(401) on invalid/missing token or if the user
        is not found or inactive. No role check — any authenticated user.
        """
        from .models.user import User  # noqa: F401

        if token is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Not authenticated",
                headers={"WWW-Authenticate": "Bearer"},
            )
        payload = self.decode_token(token)
        user_id: str = payload["sub"]
        user = db.query(User).filter(User.id == user_id).first()
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Inactive account",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return user

    def require_role(
        self, db: Session, role: str, token: str = Depends(oauth2_scheme)
    ) -> "User":
        """FastAPI dependency: return the current user only if they have the required role.

        Raises HTTPException(401) on invalid/missing token,
        HTTPException(403) on insufficient role.
        """
        from .models.user import User  # noqa: F401

        if token is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Not authenticated",
                headers={"WWW-Authenticate": "Bearer"},
            )
        payload = self.decode_token(token)
        user_id: str = payload["sub"]
        user = db.query(User).filter(User.id == user_id).first()
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Inactive account",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if not user.has_role(role):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{role}' is required to access this resource",
            )
        return user

    def require_admin(
        self, db: Session, token: str = Depends(oauth2_scheme)
    ) -> "User":
        """FastAPI dependency: return the current user only if they have admin role.

        Raises HTTPException(401) on invalid/missing token,
        HTTPException(403) on insufficient role.
        """
        return self.require_role(db, "admin", token)

    # ------------------------------------------------------------------
    # OAuth2 password flow (used by POST /auth/login)
    # ------------------------------------------------------------------

    async def authenticate(
        self,
        username: str,
        password: str,
        db: Session,
    ) -> dict:
        """Authenticate a user by username and password.

        Returns a dict with `access_token`, `refresh_token` and `token_type`
        on success. Raises HTTPException(401) on failure.
        """
        from .models.user import User  # noqa: F401

        user = db.query(User).filter(User.username == username).first()
        if user is None or not self.verify_password(password, user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Incorrect username or password",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User account is disabled",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return {
            "access_token": self.create_access_token(str(user.id)),
            "refresh_token": self.create_refresh_token(str(user.id)),
            "token_type": "bearer",
        }


# -----------------------------------------------------------------------
# Global instance (used by endpoints that don't need custom params)
# -----------------------------------------------------------------------

auth_manager = AuthManager()
