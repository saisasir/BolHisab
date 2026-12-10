"""Store-scoped household account and family member management service."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.database import iso_ist
from app.models.household import HouseholdAccount, HouseholdMember
from app.repositories import customer_repo, household_repo
from app.services import ledger_service
from app.services.ledger_service import CustomerNotFound, HouseholdNotFound


class DuplicateMembershipError(Exception):
    """Raised when attempting to add a customer who is already in the household."""


class HouseholdMemberNotFound(Exception):
    """Raised when a household member is not found in the active store."""


class PrimaryMemberRemovalError(Exception):
    """Raised when attempting to remove the primary account holder from the household."""


def _serialize_member(member: HouseholdMember, cust: Any) -> dict[str, Any]:
    return {
        "id": member.id,
        "store_id": member.store_id,
        "household_id": member.household_id,
        "customer_id": member.customer_id,
        "customer_name": cust.name,
        "customer_code": cust.customer_code,
        "phone": cust.phone,
        "relationship": member.relationship,
        "role": member.role,
        "can_make_purchases": bool(member.can_make_purchases),
        "can_make_payments": bool(member.can_make_payments),
        "status": member.status,
        "created_at": member.created_at,
        "updated_at": member.updated_at or member.created_at,
    }


def serialize_household(
    db: Session, store_id: int, hh: HouseholdAccount, *, include_members: bool = True
) -> dict[str, Any]:
    primary = customer_repo.get_by_id(db, store_id, hh.primary_customer_id)
    bal_paise = household_repo.balance_paise_for_household(db, store_id, hh.id)
    breakdown = ledger_service.balance_breakdown(bal_paise)
    member_pairs = household_repo.list_members(db, store_id, hh.id, active_only=False)
    serialized_members = (
        [_serialize_member(m, c) for m, c in member_pairs] if include_members else []
    )
    active_count = sum(1 for m, _ in member_pairs if m.status == "active")
    return {
        "id": hh.id,
        "store_id": hh.store_id,
        "primary_customer_id": hh.primary_customer_id,
        "primary_customer_name": primary.name if primary else "",
        "primary_customer_code": primary.customer_code if primary else "",
        "household_name": hh.household_name,
        "notes": hh.notes,
        "status": hh.status,
        **breakdown,
        "member_count": active_count,
        "members": serialized_members,
        "created_at": hh.created_at,
        "updated_at": hh.updated_at or hh.created_at,
    }


def list_households(
    db: Session,
    *,
    store_id: int,
    q: str = "",
    status: str | None = "active",
) -> list[dict[str, Any]]:
    rows = household_repo.list_households(db, store_id, q=q, status=status)
    return [serialize_household(db, store_id, hh, include_members=True) for hh in rows]


def create_household_account(
    db: Session,
    *,
    store_id: int,
    primary_customer_id: int,
    household_name: str,
    notes: str = "",
    members: list[dict[str, Any]] | None = None,
    now: datetime,
) -> dict[str, Any]:
    primary = customer_repo.get_by_id(db, store_id, primary_customer_id)
    if primary is None:
        raise CustomerNotFound(str(primary_customer_id))

    existing_primary_hh = household_repo.get_household_by_primary_customer(
        db, store_id, primary_customer_id
    )
    if existing_primary_hh is not None:
        raise DuplicateMembershipError(
            f"Customer '{primary.name}' already owns household "
            f"'{existing_primary_hh.household_name}'."
        )

    now_str = iso_ist(now)
    hh = household_repo.create_household(
        db,
        store_id=store_id,
        primary_customer_id=primary_customer_id,
        household_name=household_name,
        notes=notes,
        created_at=now_str,
    )
    primary.account_type = "household"
    primary.updated_at = now_str

    household_repo.add_member(
        db,
        store_id=store_id,
        household_id=hh.id,
        customer_id=primary.id,
        relationship="primary",
        role="primary",
        can_make_purchases=True,
        can_make_payments=True,
        created_at=now_str,
    )

    seen_customers = {primary.id}
    for m in members or []:
        cid = int(m["customer_id"])
        if cid in seen_customers:
            raise DuplicateMembershipError(f"Duplicate household member customer_id={cid}.")
        cust = customer_repo.get_by_id(db, store_id, cid)
        if cust is None:
            raise CustomerNotFound(str(cid))
        seen_customers.add(cid)
        cust.account_type = "household"
        cust.updated_at = now_str
        household_repo.add_member(
            db,
            store_id=store_id,
            household_id=hh.id,
            customer_id=cid,
            relationship=str(m.get("relationship", "family")),
            role=str(m.get("role", "family_member")),
            can_make_purchases=bool(m.get("can_make_purchases", True)),
            can_make_payments=bool(m.get("can_make_payments", True)),
            created_at=now_str,
        )

    db.flush()
    return serialize_household(db, store_id, hh, include_members=True)


def get_household_detail(db: Session, *, store_id: int, household_id: int) -> dict[str, Any]:
    hh = household_repo.get_household(db, store_id, household_id)
    if hh is None:
        raise HouseholdNotFound(str(household_id))
    return serialize_household(db, store_id, hh, include_members=True)


def update_household_account(
    db: Session,
    *,
    store_id: int,
    household_id: int,
    updates: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    hh = household_repo.get_household(db, store_id, household_id)
    if hh is None:
        raise HouseholdNotFound(str(household_id))
    for field in ("household_name", "notes", "status"):
        val = updates.get(field)
        if val is not None:
            setattr(hh, field, val.strip() if isinstance(val, str) else val)
    hh.updated_at = iso_ist(now)
    db.flush()
    return serialize_household(db, store_id, hh, include_members=True)


def add_household_member(
    db: Session,
    *,
    store_id: int,
    household_id: int,
    customer_id: int,
    relationship: str,
    role: str,
    can_make_purchases: bool,
    can_make_payments: bool,
    now: datetime,
) -> dict[str, Any]:
    hh = household_repo.get_household(db, store_id, household_id)
    if hh is None:
        raise HouseholdNotFound(str(household_id))
    cust = customer_repo.get_by_id(db, store_id, customer_id)
    if cust is None:
        raise CustomerNotFound(str(customer_id))

    existing = household_repo.get_member_by_customer(db, store_id, household_id, customer_id)
    now_str = iso_ist(now)
    if existing is not None:
        if existing.status == "active":
            raise DuplicateMembershipError(
                f"Customer '{cust.name}' is already an active member of '{hh.household_name}'."
            )
        existing.status = "active"
        existing.relationship = relationship.strip() or existing.relationship
        existing.role = role
        existing.can_make_purchases = can_make_purchases
        existing.can_make_payments = can_make_payments
        existing.updated_at = now_str
        cust.account_type = "household"
        cust.updated_at = now_str
        db.flush()
        return _serialize_member(existing, cust)

    member = household_repo.add_member(
        db,
        store_id=store_id,
        household_id=household_id,
        customer_id=customer_id,
        relationship=relationship,
        role=role,
        can_make_purchases=can_make_purchases,
        can_make_payments=can_make_payments,
        created_at=now_str,
    )
    cust.account_type = "household"
    cust.updated_at = now_str
    db.flush()
    return _serialize_member(member, cust)


def update_household_member(
    db: Session,
    *,
    store_id: int,
    household_id: int,
    member_id: int,
    updates: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    hh = household_repo.get_household(db, store_id, household_id)
    if hh is None:
        raise HouseholdNotFound(str(household_id))
    member = household_repo.get_member(db, store_id, household_id, member_id)
    if member is None:
        raise HouseholdMemberNotFound(str(member_id))
    cust = customer_repo.get_by_id(db, store_id, member.customer_id)
    if cust is None:
        raise CustomerNotFound(str(member.customer_id))

    for field in ("relationship", "role", "can_make_purchases", "can_make_payments", "status"):
        val = updates.get(field)
        if val is not None:
            setattr(member, field, val.strip() if isinstance(val, str) else val)
    member.updated_at = iso_ist(now)
    db.flush()
    return _serialize_member(member, cust)


def deactivate_household_member(
    db: Session,
    *,
    store_id: int,
    household_id: int,
    member_id: int,
    now: datetime,
) -> dict[str, Any]:
    """Soft-deactivate membership so historical ledger entries and attributions remain intact."""
    hh = household_repo.get_household(db, store_id, household_id)
    if hh is None:
        raise HouseholdNotFound(str(household_id))
    member = household_repo.get_member(db, store_id, household_id, member_id)
    if member is None:
        raise HouseholdMemberNotFound(str(member_id))
    if member.customer_id == hh.primary_customer_id or member.role == "primary":
        raise PrimaryMemberRemovalError(
            "Cannot remove the primary account holder from their household."
        )
    cust = customer_repo.get_by_id(db, store_id, member.customer_id)
    if cust is None:
        raise CustomerNotFound(str(member.customer_id))

    member.status = "inactive"
    member.can_make_purchases = False
    member.can_make_payments = False
    member.updated_at = iso_ist(now)
    db.flush()
    return _serialize_member(member, cust)


def household_statement(
    db: Session,
    *,
    store_id: int,
    household_id: int,
    start_date: date | None = None,
    end_date: date | None = None,
) -> dict[str, Any]:
    hh = household_repo.get_household(db, store_id, household_id)
    if hh is None:
        raise HouseholdNotFound(str(household_id))
    stmt = ledger_service.build_statement(
        db,
        store_id=store_id,
        household_id=household_id,
        start_date=start_date,
        end_date=end_date,
    )
    return {
        "household": serialize_household(db, store_id, hh, include_members=True),
        **stmt,
    }
