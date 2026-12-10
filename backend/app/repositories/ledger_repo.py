"""Store-scoped transaction, ledger entry, and idempotency key repository."""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import case, delete, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.models.household import HouseholdAccount
from app.models.ledger import Customer, IdempotencyKey, LedgerEntry, Transaction
from app.models.store import User


def get_idempotency_key(db: Session, store_id: int, key: str) -> IdempotencyKey | None:
    return db.execute(
        select(IdempotencyKey).where(
            IdempotencyKey.store_id == store_id,
            IdempotencyKey.key == key,
        )
    ).scalar_one_or_none()


def create_idempotency_key(
    db: Session,
    *,
    store_id: int,
    key: str,
    payload_hash: str,
    transaction_id: int,
    saved_at: str,
) -> IdempotencyKey:
    record = IdempotencyKey(
        store_id=store_id,
        key=key,
        payload_hash=payload_hash,
        transaction_id=transaction_id,
        saved_at=saved_at,
        undone=0,
    )
    db.add(record)
    db.flush()
    return record


def get_transaction(db: Session, store_id: int, tx_id: int) -> Transaction | None:
    return db.execute(
        select(Transaction).where(
            Transaction.store_id == store_id,
            Transaction.id == tx_id,
        )
    ).scalar_one_or_none()


def create_transaction_and_ledger(
    db: Session,
    *,
    store_id: int,
    customer_id: int | None,
    user_id: int | None,
    kind: str,
    amount_paise: int,
    note: str,
    created_at: str,
    reverses_tx_id: int | None = None,
    reverses_entry_id: int | None = None,
    entry_type: str | None = None,
    direction: str | None = None,
    household_id: int | None = None,
    purchased_by_customer_id: int | None = None,
    paid_by_customer_id: int | None = None,
    transaction_type: str | None = None,
    adjustment_direction: str | None = None,
    idempotency_key: str | None = None,
) -> tuple[Transaction, LedgerEntry]:
    resolved_tx_type = transaction_type or kind
    tx = Transaction(
        store_id=store_id,
        customer_id=customer_id,
        household_id=household_id,
        purchased_by_customer_id=purchased_by_customer_id,
        paid_by_customer_id=paid_by_customer_id,
        created_by_user_id=user_id,
        recorded_by_user_id=user_id,
        kind=kind,
        transaction_type=resolved_tx_type,
        adjustment_direction=adjustment_direction,
        amount_paise=amount_paise,
        note=note,
        reference_id="",
        idempotency_key=idempotency_key,
        is_reversed=False,
        reverses_tx_id=reverses_tx_id,
        created_at=created_at,
    )
    db.add(tx)
    db.flush()
    ref_id = f"TX-{tx.id:06d}"
    tx.reference_id = ref_id

    resolved_direction = direction or (
        "debit" if kind == "credit" else ("credit" if kind == "payment" else "expense")
    )
    entry = LedgerEntry(
        store_id=store_id,
        transaction_id=tx.id,
        customer_id=customer_id,
        household_id=household_id,
        purchased_by_customer_id=purchased_by_customer_id,
        paid_by_customer_id=paid_by_customer_id,
        entry_type=entry_type or resolved_tx_type,
        direction=resolved_direction,
        amount_paise=amount_paise,
        reverses_entry_id=reverses_entry_id,
        note=note,
        reference_id=ref_id,
        created_by_user_id=user_id,
        created_at=created_at,
    )
    db.add(entry)
    db.flush()
    return tx, entry


def get_primary_ledger_entry_for_tx(
    db: Session, store_id: int, tx_id: int
) -> LedgerEntry | None:
    return db.execute(
        select(LedgerEntry)
        .where(LedgerEntry.store_id == store_id, LedgerEntry.transaction_id == tx_id)
        .order_by(LedgerEntry.id)
        .limit(1)
    ).scalar_one_or_none()


def delete_transaction_within_undo(db: Session, store_id: int, tx_id: int) -> None:
    db.execute(
        delete(LedgerEntry).where(
            LedgerEntry.store_id == store_id,
            LedgerEntry.transaction_id == tx_id,
        )
    )
    db.execute(
        delete(Transaction).where(
            Transaction.store_id == store_id,
            Transaction.id == tx_id,
        )
    )


def mark_idempotency_undone(db: Session, store_id: int, tx_id: int) -> None:
    rows = db.execute(
        select(IdempotencyKey).where(
            IdempotencyKey.store_id == store_id,
            IdempotencyKey.transaction_id == tx_id,
        )
    ).scalars()
    for row in rows:
        row.undone = 1
        row.transaction_id = None


def _transaction_select_and_joins(store_id: int) -> Any:
    purchaser = aliased(Customer)
    payer = aliased(Customer)
    recorder = aliased(User)
    return (
        select(
            Transaction.id,
            Transaction.reference_id,
            Transaction.customer_id,
            Customer.name.label("customer_name"),
            Transaction.household_id,
            HouseholdAccount.household_name,
            Transaction.purchased_by_customer_id,
            purchaser.name.label("purchased_by_name"),
            Transaction.paid_by_customer_id,
            payer.name.label("paid_by_name"),
            Transaction.recorded_by_user_id,
            recorder.name.label("recorded_by_name"),
            Transaction.kind,
            Transaction.transaction_type,
            Transaction.adjustment_direction,
            Transaction.amount_paise,
            Transaction.note,
            Transaction.created_at,
            Transaction.is_reversed,
            Transaction.reverses_tx_id,
            Transaction.reversed_by_tx_id,
        )
        .outerjoin(
            Customer,
            (Customer.id == Transaction.customer_id) & (Customer.store_id == store_id),
        )
        .outerjoin(
            HouseholdAccount,
            (HouseholdAccount.id == Transaction.household_id)
            & (HouseholdAccount.store_id == store_id),
        )
        .outerjoin(
            purchaser,
            (purchaser.id == Transaction.purchased_by_customer_id)
            & (purchaser.store_id == store_id),
        )
        .outerjoin(
            payer,
            (payer.id == Transaction.paid_by_customer_id) & (payer.store_id == store_id),
        )
        .outerjoin(recorder, recorder.id == Transaction.recorded_by_user_id)
        .where(Transaction.store_id == store_id)
    )


def _row_to_tx_dict(r: Any) -> dict[str, Any]:
    return {
        "id": int(r["id"]),
        "reference_id": str(r["reference_id"] or f"TX-{int(r['id']):06d}"),
        "customer_id": int(r["customer_id"]) if r["customer_id"] is not None else None,
        "customer_name": str(r["customer_name"]) if r["customer_name"] is not None else None,
        "household_id": int(r["household_id"]) if r["household_id"] is not None else None,
        "household_name": (
            str(r["household_name"]) if r["household_name"] is not None else None
        ),
        "purchased_by_customer_id": (
            int(r["purchased_by_customer_id"])
            if r["purchased_by_customer_id"] is not None
            else None
        ),
        "purchased_by_name": (
            str(r["purchased_by_name"]) if r["purchased_by_name"] is not None else None
        ),
        "paid_by_customer_id": (
            int(r["paid_by_customer_id"]) if r["paid_by_customer_id"] is not None else None
        ),
        "paid_by_name": str(r["paid_by_name"]) if r["paid_by_name"] is not None else None,
        "recorded_by_user_id": (
            int(r["recorded_by_user_id"]) if r["recorded_by_user_id"] is not None else None
        ),
        "recorded_by_name": (
            str(r["recorded_by_name"]) if r["recorded_by_name"] is not None else None
        ),
        "kind": str(r["kind"]),
        "transaction_type": str(r["transaction_type"] or r["kind"]),
        "adjustment_direction": r["adjustment_direction"],
        "amount_paise": int(r["amount_paise"]),
        "note": str(r["note"] or ""),
        "created_at": str(r["created_at"]),
        "is_reversed": bool(r["is_reversed"]),
        "reverses_tx_id": r["reverses_tx_id"],
        "reversed_by_tx_id": r["reversed_by_tx_id"],
    }


def recent_transactions(db: Session, store_id: int, limit: int) -> list[dict[str, Any]]:
    stmt = _transaction_select_and_joins(store_id).order_by(Transaction.id.desc()).limit(limit)
    rows = db.execute(stmt).mappings().all()
    return [_row_to_tx_dict(r) for r in rows]


def list_statement_rows(
    db: Session,
    *,
    store_id: int,
    customer_id: int | None = None,
    household_id: int | None = None,
    include_actor_activity: bool = False,
) -> list[dict[str, Any]]:
    stmt = _transaction_select_and_joins(store_id)
    if household_id is not None:
        stmt = stmt.where(Transaction.household_id == household_id)
    elif customer_id is not None:
        if include_actor_activity:
            stmt = stmt.where(
                or_(
                    Transaction.customer_id == customer_id,
                    Transaction.purchased_by_customer_id == customer_id,
                    Transaction.paid_by_customer_id == customer_id,
                )
            )
        else:
            stmt = stmt.where(Transaction.customer_id == customer_id)

    rows = (
        db.execute(stmt.order_by(Transaction.created_at.asc(), Transaction.id.asc()))
        .mappings()
        .all()
    )
    return [_row_to_tx_dict(r) for r in rows]


def dashboard_paise(db: Session, store_id: int, today: date) -> dict[str, int]:
    day = today.isoformat()
    day_prefix = func.substr(Transaction.created_at, 1, 10)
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
        ).label("total_outstanding"),
        func.coalesce(
            func.sum(
                case(
                    (
                        (Transaction.kind == "payment") & (day_prefix == day),
                        Transaction.amount_paise,
                    ),
                    else_=0,
                )
            ),
            0,
        ).label("collected_today"),
        func.coalesce(
            func.sum(
                case(
                    (
                        (Transaction.kind == "credit") & (day_prefix == day),
                        Transaction.amount_paise,
                    ),
                    else_=0,
                )
            ),
            0,
        ).label("credit_today"),
        func.coalesce(
            func.sum(
                case(
                    (
                        (Transaction.kind == "expense")
                        & (day_prefix == day)
                        & (Transaction.is_reversed.is_(False))
                        & (Transaction.reverses_tx_id.is_(None)),
                        Transaction.amount_paise,
                    ),
                    else_=0,
                )
            ),
            0,
        ).label("expenses_today"),
    ).where(Transaction.store_id == store_id)
    row = db.execute(stmt).mappings().one()
    return {
        "total_outstanding": int(row["total_outstanding"]),
        "collected_today": int(row["collected_today"]),
        "credit_today": int(row["credit_today"]),
        "expenses_today": int(row["expenses_today"]),
    }
