"""Store-scoped customer management, duplicate confirmation, and alias service."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.core.database import iso_ist
from app.models.ledger import Customer
from app.repositories import customer_repo, household_repo, ledger_repo
from app.services import ledger_service
from app.services.ledger_service import CustomerNotFound


class DuplicateCustomerDetected(Exception):
    """Raised when customer creation matches an existing customer without confirmation."""

    def __init__(self, candidates: list[dict[str, Any]]) -> None:
        super().__init__("Potential duplicate customer found. Confirm to create a separate record.")
        self.candidates = candidates


def serialize_customer(
    db: Session, store_id: int, cust: Customer, *, include_aliases: bool = True
) -> dict[str, Any]:
    net_paise = customer_repo.balance_paise_for(db, store_id, cust.id)
    breakdown = ledger_service.balance_breakdown(net_paise)
    tx_count = customer_repo.transaction_count_for(db, store_id, cust.id)

    household_id: int | None = None
    household_name: str | None = None
    household_primary_customer_id: int | None = None
    household_role: str | None = None
    primary_hh = household_repo.get_household_by_primary_customer(db, store_id, cust.id)
    if primary_hh is not None:
        household_id = primary_hh.id
        household_name = primary_hh.household_name
        household_primary_customer_id = primary_hh.primary_customer_id
        household_role = "primary"
    else:
        memberships = household_repo.list_memberships_for_customer(db, store_id, cust.id)
        if memberships:
            member, hh = memberships[0]
            household_id = hh.id
            household_name = hh.household_name
            household_primary_customer_id = hh.primary_customer_id
            household_role = member.role

    aliases: list[dict[str, Any]] = []
    if include_aliases:
        aliases = [
            {
                "id": a.id,
                "customer_id": a.customer_id,
                "alias": a.alias,
                "locale": a.locale,
                "created_at": a.created_at,
            }
            for a in customer_repo.list_aliases_for_customer(db, store_id, cust.id)
        ]

    return {
        "id": cust.id,
        "store_id": cust.store_id,
        "customer_code": cust.customer_code,
        "name": cust.name,
        "phone": cust.phone,
        "alternate_phone": cust.alternate_phone,
        "address": cust.address,
        "notes": cust.notes,
        "account_type": cust.account_type,
        "status": cust.status,
        **breakdown,
        "transaction_count": tx_count,
        "household_id": household_id,
        "household_name": household_name,
        "household_primary_customer_id": household_primary_customer_id,
        "household_role": household_role,
        "aliases": aliases,
        "created_at": cust.created_at,
        "updated_at": cust.updated_at or cust.created_at,
    }


def list_customers_paginated(
    db: Session,
    *,
    store_id: int,
    q: str = "",
    status: str | None = "active",
    account_type: str | None = None,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    rows, total = customer_repo.search_customers(
        db,
        store_id,
        q=q,
        status=status,
        account_type=account_type,
        page=page,
        page_size=page_size,
    )
    return {
        "items": [serialize_customer(db, store_id, c, include_aliases=True) for c in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def create_customer_record(
    db: Session,
    *,
    store_id: int,
    name: str,
    phone: str = "",
    alternate_phone: str = "",
    address: str = "",
    notes: str = "",
    account_type: str = "individual",
    status: str = "active",
    aliases: list[str] | None = None,
    confirm_duplicate: bool = False,
    now: datetime,
) -> dict[str, Any]:
    if not confirm_duplicate:
        dups = customer_repo.find_duplicates(db, store_id, name=name, phone=phone)
        if dups:
            candidates = [serialize_customer(db, store_id, d, include_aliases=False) for d in dups]
            raise DuplicateCustomerDetected(candidates)

    now_str = iso_ist(now)
    cust = customer_repo.create_customer(
        db,
        store_id=store_id,
        name=name,
        phone=phone,
        alternate_phone=alternate_phone,
        address=address,
        notes=notes,
        account_type=account_type,
        status=status,
        created_at=now_str,
        updated_at=now_str,
    )
    for raw_alias in aliases or []:
        cleaned = raw_alias.strip()
        if cleaned:
            customer_repo.add_alias(
                db,
                store_id=store_id,
                customer_id=cust.id,
                alias=cleaned,
                created_at=now_str,
            )
    return serialize_customer(db, store_id, cust)


def get_customer_detail(db: Session, *, store_id: int, customer_id: int) -> dict[str, Any]:
    cust = customer_repo.get_by_id(db, store_id, customer_id)
    if cust is None:
        raise CustomerNotFound(str(customer_id))
    detail = serialize_customer(db, store_id, cust)
    activity_rows = ledger_repo.list_statement_rows(
        db, store_id=store_id, customer_id=customer_id, include_actor_activity=True
    )
    detail["recent_transactions"] = [
        {**r, "description": r["note"]} for r in reversed(activity_rows[-25:])
    ]
    return detail


def update_customer_record(
    db: Session,
    *,
    store_id: int,
    customer_id: int,
    updates: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    cust = customer_repo.get_by_id(db, store_id, customer_id)
    if cust is None:
        raise CustomerNotFound(str(customer_id))

    for field in (
        "name",
        "phone",
        "alternate_phone",
        "address",
        "notes",
        "account_type",
        "status",
    ):
        val = updates.get(field)
        if val is not None:
            setattr(cust, field, val.strip() if isinstance(val, str) else val)
    cust.updated_at = iso_ist(now)
    db.flush()
    return serialize_customer(db, store_id, cust)


def add_customer_alias(
    db: Session,
    *,
    store_id: int,
    customer_id: int,
    alias: str,
    locale: str,
    now: datetime,
) -> dict[str, Any]:
    cust = customer_repo.get_by_id(db, store_id, customer_id)
    if cust is None:
        raise CustomerNotFound(str(customer_id))
    record = customer_repo.add_alias(
        db,
        store_id=store_id,
        customer_id=customer_id,
        alias=alias,
        locale=locale,
        created_at=iso_ist(now),
    )
    return {
        "id": record.id,
        "customer_id": record.customer_id,
        "alias": record.alias,
        "locale": record.locale,
        "created_at": record.created_at,
    }


def remove_customer_alias(
    db: Session, *, store_id: int, customer_id: int, alias_id: int
) -> bool:
    cust = customer_repo.get_by_id(db, store_id, customer_id)
    if cust is None:
        raise CustomerNotFound(str(customer_id))
    return customer_repo.delete_alias(
        db, store_id=store_id, customer_id=customer_id, alias_id=alias_id
    )


def customer_statement(
    db: Session,
    *,
    store_id: int,
    customer_id: int,
    start_date: date | None = None,
    end_date: date | None = None,
) -> dict[str, Any]:
    cust = customer_repo.get_by_id(db, store_id, customer_id)
    if cust is None:
        raise CustomerNotFound(str(customer_id))
    stmt = ledger_service.build_statement(
        db,
        store_id=store_id,
        customer_id=customer_id,
        start_date=start_date,
        end_date=end_date,
    )
    return {
        "customer": serialize_customer(db, store_id, cust, include_aliases=False),
        **stmt,
    }
