"""FastAPI request dependencies: DB sessions, JWT auth, RBAC, and StoreContext."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass

import jwt
from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.config import allow_legacy_compat
from app.core.database import session_scope
from app.core.security import decode_access_token
from app.i18n import resolve_locale, translate
from app.models.store import Store, User
from app.repositories import store_repo, user_repo


@dataclass(frozen=True)
class StoreContext:
    store: Store
    user: User | None
    role: str
    display_language: str
    voice_input_language: str
    voice_response_language: str

    @property
    def store_id(self) -> int:
        return self.store.id

    @property
    def user_id(self) -> int | None:
        return self.user.id if self.user is not None else None


def get_db() -> Iterator[Session]:
    with session_scope() as db:
        yield db


def _extract_bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return parts[1].strip() or None


def get_current_user(
    request: Request,
    authorization: str | None = Header(default=None),
    accept_language: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User:
    locale = resolve_locale(accept_language)
    token = _extract_bearer_token(authorization)
    if not token:
        raise HTTPException(
            status_code=401,
            detail=translate(locale, "error_unauthorized"),
        )
    try:
        payload = decode_access_token(token)
        user_id = int(payload["sub"])
        token_jti = str(payload["jti"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(
            status_code=401,
            detail=translate(locale, "error_unauthorized"),
        ) from None

    session_row = user_repo.get_session_by_jti(db, token_jti)
    if session_row is None or session_row.user_id != user_id or session_row.revoked_at is not None:
        raise HTTPException(
            status_code=401,
            detail=translate(locale, "error_unauthorized"),
        )

    user = user_repo.get_by_id(db, user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=401,
            detail=translate(locale, "error_unauthorized"),
        )
    request.state.token_jti = token_jti
    return user


def _resolve_store_for_user(
    db: Session,
    user: User,
    requested_store_id: int | None,
    locale: str,
) -> StoreContext:
    target_id = requested_store_id or user.active_store_id
    if target_id is None:
        stores = store_repo.list_accessible_stores(db, user.id)
        if not stores:
            raise HTTPException(
                status_code=403,
                detail=translate(locale, "error_store_access_denied"),
            )
        store, role = stores[0]
        user.active_store_id = store.id
    else:
        membership = store_repo.get_membership(db, user.id, target_id)
        if membership is None:
            raise HTTPException(
                status_code=403,
                detail=translate(locale, "error_store_access_denied"),
            )
        store_row = store_repo.get_store(db, target_id)
        if store_row is None or not store_row.is_active:
            raise HTTPException(
                status_code=404,
                detail=translate(locale, "error_store_not_found"),
            )
        store, role = store_row, membership.role

    return StoreContext(
        store=store,
        user=user,
        role=role,
        display_language=resolve_locale(user.display_language),
        voice_input_language=user.voice_input_language,
        voice_response_language=resolve_locale(user.voice_response_language),
    )


def get_store_context(
    x_store_id: int | None = Header(default=None, alias="X-Store-Id"),
    accept_language: str | None = Header(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StoreContext:
    locale = resolve_locale(accept_language or user.display_language)
    return _resolve_store_for_user(db, user, x_store_id, locale)


def require_roles(*allowed_roles: str) -> Callable[[StoreContext], StoreContext]:
    """Dependency enforcing store role permissions (owner, manager, cashier)."""

    def _checker(
        ctx: StoreContext = Depends(get_store_context),
        accept_language: str | None = Header(default=None),
    ) -> StoreContext:
        if ctx.role not in allowed_roles:
            locale = resolve_locale(accept_language or ctx.display_language)
            raise HTTPException(
                status_code=403,
                detail=translate(locale, "error_forbidden"),
            )
        return ctx

    return _checker


def get_compat_store_context(
    request: Request,
    authorization: str | None = Header(default=None),
    x_store_id: int | None = Header(default=None, alias="X-Store-Id"),
    accept_language: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> StoreContext:
    """Resolve StoreContext for legacy /api/* endpoints.

    - Authenticated requests validate JWT + X-Store-Id membership strictly.
    - Unauthenticated requests are forbidden from specifying X-Store-Id, and fall back
      to the default store (id=1) only when ALLOW_LEGACY_COMPAT is true.
    """
    _ = request
    locale = resolve_locale(accept_language)
    token = _extract_bearer_token(authorization)
    if token:
        user = get_current_user(
            request=request, authorization=authorization, accept_language=accept_language, db=db
        )
        return _resolve_store_for_user(db, user, x_store_id, locale)

    if x_store_id is not None or not allow_legacy_compat():
        raise HTTPException(
            status_code=401,
            detail=translate(locale, "error_unauthorized"),
        )

    store = store_repo.get_default_store(db)
    if store is None:
        raise HTTPException(status_code=404, detail=translate(locale, "error_store_not_found"))
    return StoreContext(
        store=store,
        user=None,
        role="owner",
        display_language=resolve_locale(accept_language or store.default_display_language),
        voice_input_language=store.default_voice_input_language,
        voice_response_language=resolve_locale(
            accept_language or store.default_voice_response_language
        ),
    )
