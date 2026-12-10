"""Store-scoped household account and household member repository."""

from __future__ import annotations

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.models.household import HouseholdAccount, HouseholdMember
from app.models.ledger import Customer, Transaction


def get_household(db: Session, store_id: int, household_id: int) -> HouseholdAccount | None:
    return db.execute(
        select(HouseholdAccount).where(
            HouseholdAccount.store_id == store_id,
            HouseholdAccount.id == household_id,
        )
    ).scalar_one_or_none()


def get_household_by_primary_customer(
    db: Session, store_id: int, customer_id: int
) -> HouseholdAccount | None:
    return db.execute(
        select(HouseholdAccount).where(
            HouseholdAccount.store_id == store_id,
            HouseholdAccount.primary_customer_id == customer_id,
            HouseholdAccount.status == "active",
        )
    ).scalar_one_or_none()


def list_households(
    db: Session,
    store_id: int,
    *,
    q: str = "",
    status: str | None = None,
) -> list[HouseholdAccount]:
    stmt = select(HouseholdAccount).where(HouseholdAccount.store_id == store_id)
    if status and status != "all":
        stmt = stmt.where(HouseholdAccount.status == status)
    if q.strip():
        like_pat = f"%{q.strip().lower()}%"
        stmt = stmt.where(func.lower(HouseholdAccount.household_name).like(like_pat))
    return list(
        db.execute(stmt.order_by(HouseholdAccount.household_name, HouseholdAccount.id)).scalars()
    )


def create_household(
    db: Session,
    *,
    store_id: int,
    primary_customer_id: int,
    household_name: str,
    notes: str,
    created_at: str,
) -> HouseholdAccount:
    hh = HouseholdAccount(
        store_id=store_id,
        primary_customer_id=primary_customer_id,
        household_name=household_name.strip(),
        notes=notes.strip(),
        status="active",
        created_at=created_at,
        updated_at=created_at,
    )
    db.add(hh)
    db.flush()
    return hh


def list_members(
    db: Session, store_id: int, household_id: int, *, active_only: bool = False
) -> list[tuple[HouseholdMember, Customer]]:
    stmt = (
        select(HouseholdMember, Customer)
        .join(Customer, Customer.id == HouseholdMember.customer_id)
        .where(
            HouseholdMember.store_id == store_id,
            HouseholdMember.household_id == household_id,
            Customer.store_id == store_id,
        )
    )
    if active_only:
        stmt = stmt.where(HouseholdMember.status == "active")
    rows = db.execute(stmt.order_by(HouseholdMember.id)).all()
    return [(m, c) for m, c in rows]


def get_member(
    db: Session, store_id: int, household_id: int, member_id: int
) -> HouseholdMember | None:
    return db.execute(
        select(HouseholdMember).where(
            HouseholdMember.store_id == store_id,
            HouseholdMember.household_id == household_id,
            HouseholdMember.id == member_id,
        )
    ).scalar_one_or_none()


def get_member_by_customer(
    db: Session, store_id: int, household_id: int, customer_id: int
) -> HouseholdMember | None:
    return db.execute(
        select(HouseholdMember).where(
            HouseholdMember.store_id == store_id,
            HouseholdMember.household_id == household_id,
            HouseholdMember.customer_id == customer_id,
        )
    ).scalar_one_or_none()


def list_memberships_for_customer(
    db: Session, store_id: int, customer_id: int, *, active_only: bool = True
) -> list[tuple[HouseholdMember, HouseholdAccount]]:
    stmt = (
        select(HouseholdMember, HouseholdAccount)
        .join(HouseholdAccount, HouseholdAccount.id == HouseholdMember.household_id)
        .where(
            HouseholdMember.store_id == store_id,
            HouseholdMember.customer_id == customer_id,
            HouseholdAccount.store_id == store_id,
        )
    )
    if active_only:
        stmt = stmt.where(
            HouseholdMember.status == "active",
            HouseholdAccount.status == "active",
        )
    rows = db.execute(stmt.order_by(HouseholdMember.id)).all()
    return [(m, hh) for m, hh in rows]


def add_member(
    db: Session,
    *,
    store_id: int,
    household_id: int,
    customer_id: int,
    relationship: str,
    role: str,
    can_make_purchases: bool,
    can_make_payments: bool,
    created_at: str,
) -> HouseholdMember:
    member = HouseholdMember(
        store_id=store_id,
        household_id=household_id,
        customer_id=customer_id,
        relationship=relationship.strip() or "family",
        role=role,
        can_make_purchases=can_make_purchases,
        can_make_payments=can_make_payments,
        status="active",
        created_at=created_at,
        updated_at=created_at,
    )
    db.add(member)
    db.flush()
    return member


def balance_paise_for_household(db: Session, store_id: int, household_id: int) -> int:
    stmt = select(
        func.coalesce(
            func.sum(
                case(
                    (Transaction.kind == "credit", Transaction.amount_paise),
                    (Transaction.kind == "payment", -Transaction.amount_paise),
                    else_=0,
                )
            ),
            0,
        )
    ).where(Transaction.store_id == store_id, Transaction.household_id == household_id)
    return int(db.execute(stmt).scalar_one())
