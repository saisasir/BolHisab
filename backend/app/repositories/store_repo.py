"""Store and membership repository."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.store import Store, StoreMembership, User


def get_store(db: Session, store_id: int) -> Store | None:
    return db.execute(select(Store).where(Store.id == store_id)).scalar_one_or_none()


def get_default_store(db: Session) -> Store | None:
    return db.execute(select(Store).order_by(Store.id).limit(1)).scalar_one_or_none()


def create_store(
    db: Session,
    *,
    name: str,
    owner_name: str,
    phone: str,
    address: str,
    gstin: str,
    upi_vpa: str,
    default_display_language: str,
    default_voice_input_language: str,
    default_voice_response_language: str,
    created_at: str,
) -> Store:
    store = Store(
        name=name,
        owner_name=owner_name,
        phone=phone,
        address=address,
        gstin=gstin,
        upi_vpa=upi_vpa,
        default_display_language=default_display_language,
        default_voice_input_language=default_voice_input_language,
        default_voice_response_language=default_voice_response_language,
        settings_json="{}",
        is_active=True,
        created_at=created_at,
    )
    db.add(store)
    db.flush()
    return store


def get_membership(db: Session, user_id: int, store_id: int) -> StoreMembership | None:
    return db.execute(
        select(StoreMembership).where(
            StoreMembership.user_id == user_id,
            StoreMembership.store_id == store_id,
            StoreMembership.is_active.is_(True),
        )
    ).scalar_one_or_none()


def list_accessible_stores(db: Session, user_id: int) -> list[tuple[Store, str]]:
    rows = db.execute(
        select(Store, StoreMembership.role)
        .join(StoreMembership, StoreMembership.store_id == Store.id)
        .where(
            StoreMembership.user_id == user_id,
            StoreMembership.is_active.is_(True),
            Store.is_active.is_(True),
        )
        .order_by(Store.id)
    ).all()
    return [(row[0], str(row[1])) for row in rows]


def add_membership(
    db: Session,
    *,
    user_id: int,
    store_id: int,
    role: str,
    created_at: str,
) -> StoreMembership:
    membership = StoreMembership(
        user_id=user_id,
        store_id=store_id,
        role=role,
        is_active=True,
        created_at=created_at,
    )
    db.add(membership)
    db.flush()
    return membership


def store_has_members(db: Session, store_id: int) -> bool:
    count = db.execute(
        select(func.count())
        .select_from(StoreMembership)
        .where(StoreMembership.store_id == store_id, StoreMembership.is_active.is_(True))
    ).scalar_one()
    return int(count) > 0


def list_store_members(db: Session, store_id: int) -> list[tuple[User, StoreMembership]]:
    rows = db.execute(
        select(User, StoreMembership)
        .join(StoreMembership, StoreMembership.user_id == User.id)
        .where(StoreMembership.store_id == store_id, StoreMembership.is_active.is_(True))
        .order_by(StoreMembership.id)
    ).all()
    return [(row[0], row[1]) for row in rows]
