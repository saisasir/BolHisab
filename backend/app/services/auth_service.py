"""Authentication and user language-preference business logic."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.config import (
    DEFAULT_DISPLAY_LANGUAGE,
    DEFAULT_VOICE_INPUT_LANGUAGE,
    DEFAULT_VOICE_RESPONSE_LANGUAGE,
    default_store_name,
)
from app.core.database import iso_ist, now_ist
from app.core.security import create_access_token, hash_password, verify_password
from app.models.store import Store, User
from app.repositories import store_repo, user_repo
from app.schemas.auth import (
    AuthResponse,
    LoginRequest,
    PreferencesUpdate,
    RegisterRequest,
    StoreMembershipSummary,
    UserResponse,
)


class EmailAlreadyExists(Exception):
    """Raised when registering with an already-used email."""


class InvalidCredentials(Exception):
    """Raised on bad email/password login."""


def build_user_response(db: Session, user: User) -> UserResponse:
    accessible = store_repo.list_accessible_stores(db, user.id)
    stores = [
        StoreMembershipSummary(
            store_id=store.id,
            store_name=store.name,
            role=role,  # type: ignore[arg-type]
        )
        for store, role in accessible
    ]
    active_store_id = user.active_store_id
    if active_store_id is None and stores:
        active_store_id = stores[0].store_id
        user.active_store_id = active_store_id
    return UserResponse(
        id=user.id,
        name=user.name,
        email=user.email,
        phone=user.phone,
        display_language=user.display_language,
        voice_input_language=user.voice_input_language,
        voice_response_language=user.voice_response_language,
        active_store_id=active_store_id,
        stores=stores,
    )


def register_user(db: Session, req: RegisterRequest) -> AuthResponse:
    if user_repo.get_by_email(db, req.email) is not None:
        raise EmailAlreadyExists(req.email)

    now_str = iso_ist(now_ist())
    is_first_user = user_repo.count_users(db) == 0

    store: Store | None = None
    if is_first_user:
        default_store = store_repo.get_default_store(db)
        if default_store is not None and not store_repo.store_has_members(db, default_store.id):
            store = default_store
            store.owner_name = req.name
            if req.store_name and req.store_name.strip():
                store.name = req.store_name.strip()

    if store is None:
        store = store_repo.create_store(
            db,
            name=(req.store_name or f"{req.name}'s Store").strip() or default_store_name(),
            owner_name=req.name,
            phone=req.phone,
            address="",
            gstin="",
            upi_vpa="",
            default_display_language=DEFAULT_DISPLAY_LANGUAGE,
            default_voice_input_language=DEFAULT_VOICE_INPUT_LANGUAGE,
            default_voice_response_language=DEFAULT_VOICE_RESPONSE_LANGUAGE,
            created_at=now_str,
        )

    user = user_repo.create_user(
        db,
        name=req.name,
        email=req.email,
        phone=req.phone,
        password_hash=hash_password(req.password),
        display_language=store.default_display_language,
        voice_input_language=store.default_voice_input_language,
        voice_response_language=store.default_voice_response_language,
        active_store_id=store.id,
        created_at=now_str,
    )
    store_repo.add_membership(
        db,
        user_id=user.id,
        store_id=store.id,
        role="owner",
        created_at=now_str,
    )
    token, jti, expires_at = create_access_token(user.id, user.email)
    user_repo.create_session(
        db,
        jti=jti,
        user_id=user.id,
        expires_at=iso_ist(expires_at),
        created_at=now_str,
    )
    return AuthResponse(access_token=token, user=build_user_response(db, user))


def login_user(db: Session, req: LoginRequest) -> AuthResponse:
    user = user_repo.get_by_email(db, req.email)
    if user is None or not user.is_active or not verify_password(req.password, user.password_hash):
        raise InvalidCredentials("Invalid email or password.")

    accessible = store_repo.list_accessible_stores(db, user.id)
    accessible_ids = {store.id for store, _ in accessible}
    if user.active_store_id not in accessible_ids:
        user.active_store_id = accessible[0][0].id if accessible else None

    token, jti, expires_at = create_access_token(user.id, user.email)
    user_repo.create_session(
        db,
        jti=jti,
        user_id=user.id,
        expires_at=iso_ist(expires_at),
        created_at=iso_ist(now_ist()),
    )
    return AuthResponse(access_token=token, user=build_user_response(db, user))


def logout_session(db: Session, jti: str | None) -> None:
    if jti:
        user_repo.revoke_session_by_jti(db, jti, iso_ist(now_ist()))


def update_preferences(db: Session, user: User, req: PreferencesUpdate) -> UserResponse:
    if req.display_language is not None:
        user.display_language = req.display_language
    if req.voice_input_language is not None:
        user.voice_input_language = req.voice_input_language
    if req.voice_response_language is not None:
        user.voice_response_language = req.voice_response_language
    db.flush()
    return build_user_response(db, user)
