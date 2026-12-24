from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.deps import any_user, get_session, get_settings_dep
from app.errors import ApiError
from app.models import User
from app.schemas import LoginRequest, TokenResponse, UserOut
from app.security import create_access_token, verify_password

router = APIRouter(tags=["auth"])
LOGGER = logging.getLogger("cri.auth")


@router.post("/auth/token", response_model=TokenResponse)
def login(
    body: LoginRequest,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
):
    user = session.scalars(select(User).where(User.username == body.username)).first()
    ok = verify_password(body.password, user.password_hash if user else None)
    if not ok or user is None or not user.active:
        LOGGER.warning("failed sign-in")
        raise ApiError(401, "INVALID_CREDENTIALS", "The username or password is incorrect.")
    token, expires = create_access_token(
        user.id, user.role, settings.jwt_secret, settings.access_token_minutes
    )
    return TokenResponse(access_token=token, expires_in=expires)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(any_user)):
    return user
