"""Store-scoped customer and customer-alias repository."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.models.household import CustomerAlias
from app.models.ledger import Customer, Transaction

_DIGITS_RE = re.compile(r"\D+")


class AmbiguousCustomerMatch(Exception):
    """Multiple distinct customers matched the provided name within the store."""

    def __init__(self, name: str, matches: list[Customer]) -> None:
        super().__init__(f"Multiple customers match '{name}'.")
        self.name = name
        self.matches = matches


def normalize_phone_digits(phone: str) -> str:
    digits = _DIGITS_RE.sub("", phone or "")
    if len(digits) > 10 and digits.startswith("91"):
        return digits[-10:]
    return digits


def known_names(db: Session, store_id: int) -> list[str]:
    rows = db.execute(
        select(Customer.name)
        .where(Customer.store_id == store_id, Customer.status == "active")
        .order_by(Customer.name)
    ).scalars()
    return [str(name) for name in rows]


def get_by_id(db: Session, store_id: int, customer_id: int) -> Customer | None:
    return db.execute(
        select(Customer).where(
            Customer.store_id == store_id,
            Customer.id == customer_id,
        )
    ).scalar_one_or_none()


def get_by_code_ci(db: Session, store_id: int, code: str) -> Customer | None:
    return db.execute(
        select(Customer).where(
            Customer.store_id == store_id,
            func.lower(Customer.customer_code) == code.strip().lower(),
        )
    ).scalar_one_or_none()


def list_by_name_ci(db: Session, store_id: int, name: str) -> list[Customer]:
    return list(
        db.execute(
            select(Customer)
            .where(
                Customer.store_id == store_id,
                func.lower(Customer.name) == name.strip().lower(),
            )
            .order_by(Customer.id)
        ).scalars()
    )


def get_by_name_ci(db: Session, store_id: int, name: str) -> Customer | None:
    matches = list_by_name_ci(db, store_id, name)
    if not matches:
        return None
    if len(matches) > 1:
        active = [c for c in matches if c.status == "active"]
        if len(active) == 1:
            return active[0]
        raise AmbiguousCustomerMatch(name, active or matches)
    return matches[0]


def next_customer_code(db: Session, store_id: int) -> str:
    existing = set(
        db.execute(
            select(func.lower(Customer.customer_code)).where(Customer.store_id == store_id)
        ).scalars()
    )
    seq = len(existing) + 1
    while f"cust-{seq:04d}" in existing:
        seq += 1
    return f"CUST-{seq:04d}"


def find_duplicates(
    db: Session,
    store_id: int,
    *,
    name: str,
    phone: str = "",
) -> list[Customer]:
    norm_phone = normalize_phone_digits(phone)
    candidates = list(
        db.execute(
            select(Customer).where(Customer.store_id == store_id).order_by(Customer.id)
        ).scalars()
    )
    matches: list[Customer] = []
    target_lower = name.strip().lower()
    for cust in candidates:
        name_hit = bool(target_lower) and cust.name.strip().lower() == target_lower
        phone_hit = False
        if norm_phone:
            c_phone = normalize_phone_digits(cust.phone)
            c_alt = normalize_phone_digits(cust.alternate_phone)
            phone_hit = norm_phone in {c_phone, c_alt} - {""}
        if name_hit or phone_hit:
            matches.append(cust)
    return matches


def create_customer(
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
    customer_code: str | None = None,
    created_at: str = "",
    updated_at: str = "",
) -> Customer:
    code = customer_code or next_customer_code(db, store_id)
    customer = Customer(
        store_id=store_id,
        customer_code=code,
        name=name.strip(),
        phone=phone.strip(),
        alternate_phone=alternate_phone.strip(),
        address=address.strip(),
        notes=notes.strip(),
        account_type=account_type,
        status=status,
        created_at=created_at,
        updated_at=updated_at or created_at,
    )
    db.add(customer)
    db.flush()
    return customer


def list_customers_with_balances(db: Session, store_id: int) -> list[dict[str, Any]]:
    balance_expr = func.coalesce(
        func.sum(
            case(
                (Transaction.kind == "credit", Transaction.amount_paise),
                (Transaction.kind == "payment", -Transaction.amount_paise),
                else_=0,
            )
        ),
        0,
    ).label("balance_paise")

    stmt = (
        select(
            Customer.id,
            Customer.customer_code,
            Customer.name,
            Customer.phone,
            Customer.account_type,
            Customer.status,
            balance_expr,
        )
        .outerjoin(
            Transaction,
            (Transaction.customer_id == Customer.id) & (Transaction.store_id == store_id),
        )
        .where(Customer.store_id == store_id)
        .group_by(Customer.id)
        .order_by(Customer.name, Customer.id)
    )
    rows = db.execute(stmt).mappings().all()
    return [
        {
            "id": int(r["id"]),
            "customer_code": str(r["customer_code"] or ""),
            "name": str(r["name"]),
            "phone": str(r["phone"] or ""),
            "account_type": str(r["account_type"] or "individual"),
            "status": str(r["status"] or "active"),
            "balance_paise": int(r["balance_paise"]),
        }
        for r in rows
    ]


def search_customers(
    db: Session,
    store_id: int,
    *,
    q: str = "",
    status: str | None = None,
    account_type: str | None = None,
    page: int = 1,
    page_size: int = 25,
) -> tuple[list[Customer], int]:
    stmt = select(Customer).where(Customer.store_id == store_id)
    if status and status != "all":
        stmt = stmt.where(Customer.status == status)
    if account_type and account_type != "all":
        stmt = stmt.where(Customer.account_type == account_type)

    cleaned = q.strip()
    if cleaned:
        like_pat = f"%{cleaned.lower()}%"
        alias_subq = select(CustomerAlias.customer_id).where(
            CustomerAlias.store_id == store_id,
            func.lower(CustomerAlias.alias).like(like_pat),
        )
        stmt = stmt.where(
            or_(
                func.lower(Customer.name).like(like_pat),
                func.lower(Customer.customer_code).like(like_pat),
                func.lower(Customer.phone).like(like_pat),
                func.lower(Customer.alternate_phone).like(like_pat),
                Customer.id.in_(alias_subq),
            )
        )

    total = int(
        db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    )
    rows = list(
        db.execute(
            stmt.order_by(Customer.name, Customer.id)
            .offset(max(0, (page - 1) * page_size))
            .limit(page_size)
        ).scalars()
    )
    return rows, total


def balance_paise_for(db: Session, store_id: int, customer_id: int) -> int:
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
    ).where(Transaction.store_id == store_id, Transaction.customer_id == customer_id)
    return int(db.execute(stmt).scalar_one())


def last_payment_and_first_credit(
    db: Session, store_id: int
) -> dict[int, tuple[str | None, str | None]]:
    """Per customer: (latest payment timestamp, earliest credit timestamp)."""
    stmt = (
        select(
            Transaction.customer_id,
            func.max(case((Transaction.kind == "payment", Transaction.created_at))),
            func.min(case((Transaction.kind == "credit", Transaction.created_at))),
        )
        .where(Transaction.store_id == store_id, Transaction.customer_id.is_not(None))
        .group_by(Transaction.customer_id)
    )
    return {int(cid): (last_pay, first_credit) for cid, last_pay, first_credit in db.execute(stmt)}


def transaction_count_for(db: Session, store_id: int, customer_id: int) -> int:
    return int(
        db.execute(
            select(func.count(Transaction.id)).where(
                Transaction.store_id == store_id,
                or_(
                    Transaction.customer_id == customer_id,
                    Transaction.purchased_by_customer_id == customer_id,
                    Transaction.paid_by_customer_id == customer_id,
                ),
            )
        ).scalar_one()
    )


def list_aliases_for_customer(
    db: Session, store_id: int, customer_id: int
) -> list[CustomerAlias]:
    return list(
        db.execute(
            select(CustomerAlias)
            .where(
                CustomerAlias.store_id == store_id,
                CustomerAlias.customer_id == customer_id,
            )
            .order_by(CustomerAlias.id)
        ).scalars()
    )


def list_all_store_aliases(db: Session, store_id: int) -> list[tuple[CustomerAlias, Customer]]:
    rows = db.execute(
        select(CustomerAlias, Customer)
        .join(Customer, Customer.id == CustomerAlias.customer_id)
        .where(CustomerAlias.store_id == store_id, Customer.store_id == store_id)
        .order_by(CustomerAlias.id)
    ).all()
    return [(alias_row, cust_row) for alias_row, cust_row in rows]


def add_alias(
    db: Session,
    *,
    store_id: int,
    customer_id: int,
    alias: str,
    locale: str = "en-IN",
    created_at: str = "",
) -> CustomerAlias:
    cleaned = " ".join(alias.strip().split())
    existing = db.execute(
        select(CustomerAlias).where(
            CustomerAlias.store_id == store_id,
            CustomerAlias.customer_id == customer_id,
            func.lower(CustomerAlias.alias) == cleaned.lower(),
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    record = CustomerAlias(
        store_id=store_id,
        customer_id=customer_id,
        alias=cleaned,
        locale=locale,
        created_at=created_at,
    )
    db.add(record)
    db.flush()
    return record


def delete_alias(
    db: Session, *, store_id: int, customer_id: int, alias_id: int
) -> bool:
    row = db.execute(
        select(CustomerAlias).where(
            CustomerAlias.id == alias_id,
            CustomerAlias.store_id == store_id,
            CustomerAlias.customer_id == customer_id,
        )
    ).scalar_one_or_none()
    if row is None:
        return False
    db.delete(row)
    db.flush()
    return True
