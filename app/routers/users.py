"""
AgentForge — Users Router

Endpoints for profile read/update:
- GET  /users/me    — read own profile
- PUT  /users/me    — update own profile
"""

import logging
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.auth_manager import auth_manager, oauth2_scheme
from app.database import get_db
from app.models.user import User
from app.schemas.auth import ProfileResponse, ProfileUpdateRequest, UserListResponse
from app.services.audit import record_audit

logger = logging.getLogger("agentforge.api")

router = APIRouter(prefix="/users", tags=["users"])


def _load_user(db: Session, token: str, message="Could not validate credentials") -> User:
    """Decode token, load user from DB; raise 401 on failure or inactive."""
    if token is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=message,
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = auth_manager.decode_token(token)
    user_id: str = payload["sub"]
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=message,
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Inactive account",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def _user_to_response(user: User) -> ProfileResponse:
    """Convert a User model to a ProfileResponse (no password_hash)."""
    return ProfileResponse(
        id=str(user.id),
        username=user.username,
        email=user.email,
        roles=list(user.roles) if hasattr(user.roles, "__iter__") else user.roles,
        created_at=user.created_at.isoformat() if user.created_at else "",
        consent=bool(user.consent),
        consent_given_at=user.consent_given_at.isoformat()
        if user.consent_given_at
        else None,
    )


@router.get("/me", response_model=ProfileResponse)
def get_my_profile(
    db: Session = Depends(get_db),
    token: str = Depends(oauth2_scheme),
) -> ProfileResponse:
    """Return the authenticated user's profile."""
    user = _load_user(db, token)
    return _user_to_response(user)


@router.put("/me", response_model=ProfileResponse)
def update_my_profile(
    request: ProfileUpdateRequest,
    db: Session = Depends(get_db),
    token: str = Depends(oauth2_scheme),
) -> ProfileResponse:
    """Update the authenticated user's profile (username, email)."""
    user = _load_user(db, token)

    if request.username is not None and request.username != user.username:
        # Check uniqueness
        existing = (
            db.query(User).filter(User.username == request.username).first()
        )
        if existing and existing.id != user.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Username already taken",
            )
        user.username = request.username

    if request.email is not None and request.email != user.email:
        # Check uniqueness
        existing = db.query(User).filter(User.email == request.email).first()
        if existing and existing.id != user.id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Email already taken",
            )
        user.email = request.email

    # DPDP Act 2025 (P8-4): consent grant / withdrawal.
    if request.consent is not None and bool(request.consent) != bool(user.consent):
        if request.consent:
            user.consent = True
            user.consent_given_at = datetime.now(timezone.utc)
            audit_action = "user.consent.grant"
        else:
            user.consent = False
            user.consent_given_at = None  # withdrawal clears the timestamp
            audit_action = "user.consent.withdraw"
        db.commit()
        db.refresh(user)
        record_audit(
            db,
            user_id=user.id,
            action=audit_action,
            details={"source": "profile"},
        )

    db.commit()
    db.refresh(user)
    logger.info("Profile updated for user %s", user.id)
    return _user_to_response(user)


@router.get("", response_model=UserListResponse)
def list_users(
    db: Session = Depends(get_db),
    token: str = Depends(oauth2_scheme),
) -> UserListResponse:
    """Return all registered users. Admin only."""
    current_user = auth_manager.require_admin(db, token)
    all_users = db.query(User).all()
    return UserListResponse(
        users=[_user_to_response(u) for u in all_users],
        total=len(all_users),
    )