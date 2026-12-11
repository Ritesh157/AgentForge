"""
AgentForge — Auth Router

Routes:
  POST /auth/register  — register a new user
  POST /auth/login     — authenticate and receive JWT tokens
"""

import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..auth_manager import auth_manager
from ..config import settings
from ..database import get_db
from ..models.user import User
from ..schemas.auth import (
    LoginRequest,
    RegisterRequest,
    RegisterResponse,
    TokenResponse,
)
from ..services.audit import record_audit

logger = logging.getLogger("agentforge.auth")

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=RegisterResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user",
)
async def register(request: RegisterRequest, db: Session = Depends(get_db)):
    """Create a new user account.

    - Hashes the password with bcrypt.
    - Assigns the `user` role by default.
    - Returns the new user's profile (without the password hash).
    - Returns 409 if username or email already exists.
    """
    # Check for duplicates
    existing_user = db.query(User).filter(User.username == request.username).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Username '{request.username}' already exists",
        )

    existing_email = db.query(User).filter(User.email == request.email).first()
    if existing_email:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Email '{request.email}' already exists",
        )

    # Create user. DPDP Act 2025 (P8-4): consent defaults to False; when
    # the registrant grants it, record the timestamp.
    now = datetime.now(timezone.utc)
    user = User(
        id=str(uuid.uuid4()),
        username=request.username,
        email=request.email,
        password_hash=auth_manager.hash_password(request.password),
        roles=["user"],
        is_active=True,
        created_at=now,
        consent=bool(request.consent),
        consent_given_at=now if request.consent else None,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    logger.info("User registered: %s (%s)", user.username, user.email)

    record_audit(
        db,
        user_id=user.id,
        action="user.register",
        details={"username": user.username},
    )
    if user.consent:
        record_audit(
            db,
            user_id=user.id,
            action="user.consent.grant",
            details={"source": "register"},
        )

    return RegisterResponse(
        id=user.id,
        username=user.username,
        email=user.email,
        roles=user.roles,
        created_at=user.created_at.isoformat(),
        consent=user.consent,
        consent_given_at=user.consent_given_at.isoformat()
        if user.consent_given_at
        else None,
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Authenticate and receive JWT tokens",
)
async def login(request: LoginRequest, db: Session = Depends(get_db)):
    """Authenticate a user by username and password.

    Returns `access_token` and `refresh_token` on success.
    Returns 401 if credentials are invalid or the account is disabled.
    """
    tokens = await auth_manager.authenticate(
        username=request.username,
        password=request.password,
        db=db,
    )

    # Audit (P8-1): record the login. Look up the user id for the audit
    # entry; a failed lookup must never break the login response.
    try:
        auth_user = (
            db.query(User).filter(User.username == request.username).first()
        )
        if auth_user is not None:
            record_audit(
                db,
                user_id=auth_user.id,
                action="user.login",
                details={"username": auth_user.username},
            )
    except Exception:
        logger.exception("Audit write failed during login for user %s", request.username)

    return TokenResponse(**tokens)
