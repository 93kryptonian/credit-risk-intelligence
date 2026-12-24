"""FastAPI dependencies: settings, database session, model runtime, current user, roles."""

from __future__ import annotations

from typing import Iterator

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import Settings
from app.errors import ApiError
from app.models import ROLE_ADMIN, ROLE_ANALYST, User
from app.security import decode_access_token
from app.services.runtime import ModelRuntime

_bearer = HTTPBearer(auto_error=False)


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_session(request: Request) -> Iterator[Session]:
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


def get_runtime(request: Request) -> ModelRuntime:
    return request.app.state.runtime


def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> User:
    unauthenticated = ApiError(
        401, "UNAUTHENTICATED", "Please sign in.", headers={"WWW-Authenticate": "Bearer"}
    )
    if credentials is None:
        raise unauthenticated
    user_id = decode_access_token(credentials.credentials, settings.jwt_secret)
    user = session.get(User, user_id) if user_id else None
    if user is None or not user.active:
        raise unauthenticated
    return user


def require_roles(*roles: str):
    def checker(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise ApiError(403, "FORBIDDEN", "Your role does not allow this action.")
        return user

    return checker


analyst_only = require_roles(ROLE_ANALYST)
any_user = require_roles(ROLE_ANALYST, ROLE_ADMIN)
admin_only = require_roles(ROLE_ADMIN)
