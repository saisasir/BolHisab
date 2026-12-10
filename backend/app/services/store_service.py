"""Multi-store management business logic."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.database import iso_ist, now_ist
from app.models.store import Store, User
from app.repositories import store_repo, user_repo
from app.schemas.store import (
    AddStoreMemberRequest,
    StoreCreate,
    StoreMemberResponse,
    StoreResponse,
    StoreUpdate,
)


class StoreNotFound(Exception):
    """Raised when the requested store does not exist."""


class StoreAccessDenied(Exception):
    """Raised when user is not a member of the target store."""


class StorePermissionDenied(Exception):
    """Raised when the user's role cannot mutate store settings."""


class MemberUserNotFound(Exception):
    """Raised when attempting to associate a nonexistent user email."""


class DuplicateStoreMembership(Exception):
    """Raised when the user is already a member of the store."""


def _to_response(store: Store, role: str) -> StoreResponse:
    return StoreResponse(
        id=store.id,
        name=store.name,
        owner_name=store.owner_name,
        phone=store.phone,
        address=store.address,
        gstin=store.gstin,
        upi_vpa=store.upi_vpa,
        default_display_language=store.default_display_language,
        default_voice_input_language=store.default_voice_input_language,
        default_voice_response_language=store.default_voice_response_language,
        role=role,  # type: ignore[arg-type]
        is_active=store.is_active,
    )


def list_accessible_stores(db: Session, user: User) -> list[StoreResponse]:
    rows = store_repo.list_accessible_stores(db, user.id)
    return [_to_response(store, role) for store, role in rows]


def create_store_for_user(db: Session, user: User, req: StoreCreate) -> StoreResponse:
    now_str = iso_ist(now_ist())
    store = store_repo.create_store(
        db,
        name=req.name,
        owner_name=req.owner_name.strip() or user.name,
        phone=req.phone.strip(),
        address=req.address.strip(),
        gstin=req.gstin.strip().upper(),
        upi_vpa=req.upi_vpa.strip(),
        default_display_language=req.default_display_language,
        default_voice_input_language=req.default_voice_input_language,
        default_voice_response_language=req.default_voice_response_language,
        created_at=now_str,
    )
    store_repo.add_membership(
        db,
        user_id=user.id,
        store_id=store.id,
        role="owner",
        created_at=now_str,
    )
    user.active_store_id = store.id
    db.flush()
    return _to_response(store, "owner")


def update_store_for_user(
    db: Session, user: User, store_id: int, req: StoreUpdate
) -> StoreResponse:
    store = store_repo.get_store(db, store_id)
    if store is None or not store.is_active:
        raise StoreNotFound(str(store_id))

    membership = store_repo.get_membership(db, user.id, store_id)
    if membership is None:
        raise StoreAccessDenied(str(store_id))

    profile_fields_sent = any(
        val is not None
        for val in (
            req.name,
            req.owner_name,
            req.phone,
            req.address,
            req.gstin,
            req.upi_vpa,
            req.default_display_language,
            req.default_voice_input_language,
            req.default_voice_response_language,
        )
    )
    if profile_fields_sent and membership.role != "owner":
        raise StorePermissionDenied("Only store owners can update store profile or defaults.")

    if req.name is not None:
        store.name = req.name.strip()
    if req.owner_name is not None:
        store.owner_name = req.owner_name.strip()
    if req.phone is not None:
        store.phone = req.phone.strip()
    if req.address is not None:
        store.address = req.address.strip()
    if req.gstin is not None:
        store.gstin = req.gstin.strip().upper()
    if req.upi_vpa is not None:
        store.upi_vpa = req.upi_vpa.strip()
    if req.default_display_language is not None:
        store.default_display_language = req.default_display_language
    if req.default_voice_input_language is not None:
        store.default_voice_input_language = req.default_voice_input_language
    if req.default_voice_response_language is not None:
        store.default_voice_response_language = req.default_voice_response_language

    if req.switch_to:
        user.active_store_id = store.id

    db.flush()
    return _to_response(store, membership.role)


def list_members_for_store(
    db: Session, user: User, store_id: int
) -> list[StoreMemberResponse]:
    store = store_repo.get_store(db, store_id)
    if store is None or not store.is_active:
        raise StoreNotFound(str(store_id))
    membership = store_repo.get_membership(db, user.id, store_id)
    if membership is None:
        raise StoreAccessDenied(str(store_id))
    rows = store_repo.list_store_members(db, store_id)
    return [
        StoreMemberResponse(
            user_id=member_user.id,
            name=member_user.name,
            email=member_user.email,
            role=m.role,  # type: ignore[arg-type]
            is_active=m.is_active,
        )
        for member_user, m in rows
    ]


def add_member_to_store(
    db: Session, owner: User, store_id: int, req: AddStoreMemberRequest
) -> StoreMemberResponse:
    store = store_repo.get_store(db, store_id)
    if store is None or not store.is_active:
        raise StoreNotFound(str(store_id))
    caller_membership = store_repo.get_membership(db, owner.id, store_id)
    if caller_membership is None:
        raise StoreAccessDenied(str(store_id))
    if caller_membership.role != "owner":
        raise StorePermissionDenied("Only store owners can manage store members.")

    target_user = user_repo.get_by_email(db, req.email)
    if target_user is None or not target_user.is_active:
        raise MemberUserNotFound(req.email)

    existing = store_repo.get_membership(db, target_user.id, store_id)
    if existing is not None:
        raise DuplicateStoreMembership(req.email)

    membership = store_repo.add_membership(
        db,
        user_id=target_user.id,
        store_id=store_id,
        role=req.role,
        created_at=iso_ist(now_ist()),
    )
    return StoreMemberResponse(
        user_id=target_user.id,
        name=target_user.name,
        email=target_user.email,
        role=membership.role,  # type: ignore[arg-type]
        is_active=membership.is_active,
    )
