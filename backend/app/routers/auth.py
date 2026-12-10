"""Authentication and user language preference routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, get_db
from app.i18n import resolve_locale, translate
from app.models.store import User
from app.schemas.auth import (
    AuthResponse,
    LoginRequest,
    PreferencesUpdate,
    RegisterRequest,
    UserResponse,
)
from app.services import auth_service

router = APIRouter(prefix="/api/v1", tags=["auth"])


@router.post("/auth/register", response_model=AuthResponse)
def register(
    req: RegisterRequest,
    accept_language: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> AuthResponse:
    locale = resolve_locale(accept_language)
    try:
        return auth_service.register_user(db, req)
    except auth_service.EmailAlreadyExists:
        raise HTTPException(
            status_code=409,
            detail=translate(locale, "error_email_exists"),
        ) from None


@router.post("/auth/login", response_model=AuthResponse)
def login(
    req: LoginRequest,
    accept_language: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> AuthResponse:
    locale = resolve_locale(accept_language)
    try:
        return auth_service.login_user(db, req)
    except auth_service.InvalidCredentials:
        raise HTTPException(
            status_code=401,
            detail=translate(locale, "error_invalid_credentials"),
        ) from None


@router.post("/auth/logout")
def logout(
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    _ = user
    auth_service.logout_session(db, getattr(request.state, "token_jti", None))
    return {"status": "ok"}


@router.get("/auth/me", response_model=UserResponse)
def me(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserResponse:
    return auth_service.build_user_response(db, user)


@router.patch("/users/me/preferences", response_model=UserResponse)
def update_my_preferences(
    req: PreferencesUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserResponse:
    return auth_service.update_preferences(db, user, req)
