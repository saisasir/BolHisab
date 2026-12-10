"""User repository."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.store import StoreMembership, User, UserSession


def count_users(db: Session) -> int:
    return int(db.execute(select(func.count()).select_from(User)).scalar_one())


def get_by_id(db: Session, user_id: int) -> User | None:
    return db.execute(select(User).where(User.id == user_id)).scalar_one_or_none()


def get_by_email(db: Session, email: str) -> User | None:
    return db.execute(
        select(User).where(func.lower(User.email) == email.strip().lower())
    ).scalar_one_or_none()


def create_user(
    db: Session,
    *,
    name: str,
    email: str,
    phone: str,
    password_hash: str,
    display_language: str,
    voice_input_language: str,
    voice_response_language: str,
    active_store_id: int | None,
    created_at: str,
) -> User:
    user = User(
        name=name,
        email=email.strip().lower(),
        phone=phone,
        password_hash=password_hash,
        display_language=display_language,
        voice_input_language=voice_input_language,
        voice_response_language=voice_response_language,
        active_store_id=active_store_id,
        is_active=True,
        created_at=created_at,
    )
    db.add(user)
    db.flush()
    return user


def list_memberships_for_user(db: Session, user_id: int) -> list[StoreMembership]:
    return list(
        db.execute(
            select(StoreMembership)
            .where(StoreMembership.user_id == user_id, StoreMembership.is_active.is_(True))
            .order_by(StoreMembership.store_id)
        ).scalars()
    )


def create_session(
    db: Session,
    *,
    jti: str,
    user_id: int,
    expires_at: str,
    created_at: str,
) -> UserSession:
    session_row = UserSession(
        jti=jti,
        user_id=user_id,
        expires_at=expires_at,
        revoked_at=None,
        created_at=created_at,
    )
    db.add(session_row)
    db.flush()
    return session_row


def get_session_by_jti(db: Session, jti: str) -> UserSession | None:
    return db.execute(select(UserSession).where(UserSession.jti == jti)).scalar_one_or_none()


def revoke_session_by_jti(db: Session, jti: str, revoked_at: str) -> bool:
    session_row = get_session_by_jti(db, jti)
    if session_row is None:
        return False
    if session_row.revoked_at is None:
        session_row.revoked_at = revoked_at
        db.flush()
    return True
