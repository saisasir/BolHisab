"""Store-scoped ledger business logic: integer paise saves, 30s undo, reversals, summaries."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import UNDO_WINDOW
from app.core.database import iso_ist, parse_stored_ist
from app.core.money import (
    format_rupees_paise,
    normalise_amount,
    paise_to_decimal,
    paise_to_float,
    to_paise,
)
from app.i18n import resolve_locale, translate
from app.repositories import customer_repo, household_repo, ledger_repo


class IdempotencyConflict(Exception):
    """The same idempotency key was sent with a different payload."""


class KeyAlreadyUndone(Exception):
    """The idempotency key belongs to a transaction that was undone."""


class TransactionNotFound(Exception):
    """No transaction with this id exists in the active store."""


class UndoWindowExpired(Exception):
    """The transaction is older than the 30 second undo window."""


class AlreadyReversed(Exception):
    """The transaction has already been reversed."""


class CustomerNotFound(Exception):
    """No matching customer exists in the active store."""


class HouseholdNotFound(Exception):
    """No matching household exists in the active store."""


class MemberPermissionDenied(Exception):
    """Household member is not authorized or inactive for this operation."""


@dataclass(frozen=True)
class SaveRequest:
    kind: str
    amount: Decimal
    customer: str | None
    note: str
    customer_id: int | None = None
    household_id: int | None = None
    purchased_by_customer_id: int | None = None
    paid_by_customer_id: int | None = None
    transaction_type: str | None = None
    adjustment_direction: str | None = None


@dataclass(frozen=True)
class SaveResult:
    transaction_id: int
    reference_id: str
    kind: str
    transaction_type: str
    amount: Decimal
    customer: str | None
    customer_id: int | None
    household_id: int | None
    purchased_by_customer_id: int | None
    paid_by_customer_id: int | None
    balance: Decimal | None
    outstanding: Decimal | None
    advance: Decimal | None
    created_at: str
    replayed: bool
    customer_is_new: bool
    message: str


@dataclass(frozen=True)
class UndoResult:
    deleted_id: int
    customer: str | None
    balance: Decimal | None


@dataclass(frozen=True)
class ReversalResult:
    original_id: int
    reversal_id: int
    customer: str | None
    balance: Decimal | None


def balance_breakdown(net_balance_paise: int) -> dict[str, Any]:
    outstanding_paise = max(0, net_balance_paise)
    advance_paise = max(0, -net_balance_paise)
    if net_balance_paise > 0:
        status = "due"
    elif net_balance_paise < 0:
        status = "advance"
    else:
        status = "settled"
    return {
        "balance_paise": net_balance_paise,
        "balance": paise_to_float(net_balance_paise),
        "outstanding_paise": outstanding_paise,
        "outstanding": paise_to_float(outstanding_paise),
        "advance_paise": advance_paise,
        "advance": paise_to_float(advance_paise),
        "balance_status": status,
    }


def payload_hash(
    kind: str,
    customer: str | None,
    amount: Decimal | float | str,
    note: str,
    *,
    customer_id: int | None = None,
    household_id: int | None = None,
    purchased_by_customer_id: int | None = None,
    paid_by_customer_id: int | None = None,
    transaction_type: str | None = None,
) -> str:
    data: dict[str, Any] = {
        "kind": kind,
        "customer": (customer or "").strip().lower(),
        "amount": str(normalise_amount(amount)),
        "note": note,
    }
    if any(
        val is not None
        for val in (
            customer_id,
            household_id,
            purchased_by_customer_id,
            paid_by_customer_id,
            transaction_type,
        )
    ):
        data["customer_id"] = customer_id
        data["household_id"] = household_id
        data["purchased_by_customer_id"] = purchased_by_customer_id
        data["paid_by_customer_id"] = paid_by_customer_id
        data["transaction_type"] = transaction_type
    canonical = json.dumps(
        data,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def list_customers(db: Session, store_id: int) -> list[dict[str, Any]]:
    rows = customer_repo.list_customers_with_balances(db, store_id)
    return [
        {
            "id": r["id"],
            "name": r["name"],
            "phone": r["phone"],
            "balance": paise_to_float(int(r["balance_paise"])),
        }
        for r in rows
    ]


def balance_for_name(db: Session, store_id: int, name: str) -> Decimal:
    customer = customer_repo.get_by_name_ci(db, store_id, name)
    if customer is None:
        return Decimal("0.00")
    return paise_to_decimal(customer_repo.balance_paise_for(db, store_id, customer.id))


def recent_transactions(db: Session, store_id: int, limit: int) -> list[dict[str, Any]]:
    rows = ledger_repo.recent_transactions(db, store_id, limit)
    return [
        {
            "id": r["id"],
            "reference_id": r["reference_id"],
            "customer_id": r["customer_id"],
            "customer_name": r["customer_name"],
            "household_id": r["household_id"],
            "household_name": r["household_name"],
            "purchased_by_customer_id": r["purchased_by_customer_id"],
            "purchased_by_name": r["purchased_by_name"],
            "paid_by_customer_id": r["paid_by_customer_id"],
            "paid_by_name": r["paid_by_name"],
            "recorded_by_user_id": r["recorded_by_user_id"],
            "recorded_by_name": r["recorded_by_name"],
            "kind": r["kind"],
            "transaction_type": r["transaction_type"],
            "amount": paise_to_float(int(r["amount_paise"])),
            "amount_paise": int(r["amount_paise"]),
            "note": r["note"],
            "description": r["note"],
            "created_at": r["created_at"],
            "is_reversed": r["is_reversed"],
        }
        for r in rows
    ]


def dashboard(db: Session, store_id: int, today: date) -> dict[str, float]:
    totals = ledger_repo.dashboard_paise(db, store_id, today)
    return {k: paise_to_float(v) for k, v in totals.items()}


def summary_payload(
    db: Session,
    store_id: int,
    today: date,
    response_language: str | None = None,
) -> dict[str, Any]:
    data = dashboard(db, store_id, today)
    locale = resolve_locale(response_language)
    message = translate(
        locale,
        "summary_message",
        collected_today=f"{data['collected_today']:.0f}",
        credit_today=f"{data['credit_today']:.0f}",
        expenses_today=f"{data['expenses_today']:.0f}",
    )
    return {"date": today.isoformat(), **data, "message": message}


def _saved_message(
    *,
    kind: str,
    amount_paise: int,
    customer: str | None,
    replayed: bool,
    response_language: str | None,
) -> str:
    locale = resolve_locale(response_language)
    if replayed:
        return translate(locale, "saved_replayed")
    formatted = format_rupees_paise(amount_paise)
    if formatted.endswith(".00"):
        formatted = formatted[:-3]
    if kind == "expense":
        return translate(locale, "saved_expense", amount=formatted)
    if kind == "payment":
        return translate(locale, "saved_payment", amount=formatted, customer=customer or "")
    return translate(locale, "saved_credit", amount=formatted, customer=customer or "")


def save_transaction(
    db: Session,
    *,
    store_id: int,
    user_id: int | None,
    req: SaveRequest,
    key: str | None,
    payload_hash_value: str,
    now: datetime,
    response_language: str | None = None,
) -> SaveResult:
    amount_paise = to_paise(req.amount)
    if amount_paise <= 0:
        raise ValueError("Transaction amount must be greater than zero.")

    resolved_tx_type = req.transaction_type or req.kind
    if resolved_tx_type == "adjustment":
        if req.adjustment_direction not in ("debit", "credit"):
            raise ValueError("Adjustment direction must be 'debit' or 'credit'.")
        resolved_kind = "credit" if req.adjustment_direction == "debit" else "payment"
        entry_dir = req.adjustment_direction
    else:
        resolved_kind = req.kind
        entry_dir = (
            "debit"
            if resolved_kind == "credit"
            else ("credit" if resolved_kind == "payment" else "expense")
        )

    customer_name = req.customer.strip() if req.customer else None
    if resolved_kind == "expense" and (
        customer_name or req.customer_id is not None or req.household_id is not None
    ):
        raise ValueError("An expense cannot have a customer or household.")
    if (
        resolved_kind in ("credit", "payment")
        and not customer_name
        and req.customer_id is None
        and req.household_id is None
    ):
        raise ValueError("A credit or payment needs a customer or household.")

    if key is not None:
        prior = ledger_repo.get_idempotency_key(db, store_id, key)
        if prior is not None:
            if prior.payload_hash != payload_hash_value:
                raise IdempotencyConflict(key)
            if prior.undone:
                raise KeyAlreadyUndone(key)
            if prior.transaction_id is None:
                raise TransactionNotFound(key)
            stored = ledger_repo.get_transaction(db, store_id, prior.transaction_id)
            if stored is None:
                raise TransactionNotFound(key)
            bal_paise = (
                customer_repo.balance_paise_for(db, store_id, stored.customer_id)
                if stored.customer_id is not None
                else None
            )
            replay_name = customer_name
            if replay_name is None and stored.customer_id is not None:
                c = customer_repo.get_by_id(db, store_id, stored.customer_id)
                replay_name = c.name if c is not None else None
            return SaveResult(
                transaction_id=stored.id,
                reference_id=stored.reference_id or f"TX-{stored.id:06d}",
                kind=stored.kind,
                transaction_type=stored.transaction_type or stored.kind,
                amount=paise_to_decimal(stored.amount_paise),
                customer=replay_name,
                customer_id=stored.customer_id,
                household_id=stored.household_id,
                purchased_by_customer_id=stored.purchased_by_customer_id,
                paid_by_customer_id=stored.paid_by_customer_id,
                balance=paise_to_decimal(bal_paise) if bal_paise is not None else None,
                outstanding=(
                    paise_to_decimal(max(0, bal_paise)) if bal_paise is not None else None
                ),
                advance=(
                    paise_to_decimal(max(0, -bal_paise)) if bal_paise is not None else None
                ),
                created_at=stored.created_at,
                replayed=True,
                customer_is_new=False,
                message=_saved_message(
                    kind=stored.kind,
                    amount_paise=stored.amount_paise,
                    customer=replay_name,
                    replayed=True,
                    response_language=response_language,
                ),
            )

    customer_id: int | None = None
    household_id: int | None = req.household_id
    purchased_by_customer_id: int | None = req.purchased_by_customer_id
    paid_by_customer_id: int | None = req.paid_by_customer_id
    customer_is_new = False
    created_at = iso_ist(now)

    if household_id is not None:
        hh = household_repo.get_household(db, store_id, household_id)
        if hh is None or hh.status != "active":
            raise HouseholdNotFound(str(household_id))
        primary = customer_repo.get_by_id(db, store_id, hh.primary_customer_id)
        if primary is None:
            raise CustomerNotFound(str(hh.primary_customer_id))
        if primary.status != "active":
            raise ValueError(
                f"Primary account holder '{primary.name}' is inactive. Reactivate first."
            )
        if req.customer_id is not None and req.customer_id != primary.id:
            raise ValueError(
                "Account customer_id must match the household's primary account holder."
            )
        customer_id = primary.id
        customer_name = primary.name
    elif req.customer_id is not None:
        existing = customer_repo.get_by_id(db, store_id, req.customer_id)
        if existing is None:
            raise CustomerNotFound(str(req.customer_id))
        if existing.status != "active":
            raise ValueError(
                f"Customer '{existing.name}' is inactive. Reactivate the account first."
            )
        customer_id = existing.id
        customer_name = existing.name
        if existing.account_type == "household":
            hh = household_repo.get_household_by_primary_customer(db, store_id, existing.id)
            if hh is not None:
                household_id = hh.id
    elif customer_name:
        existing = customer_repo.get_by_name_ci(db, store_id, customer_name)
        if existing is not None:
            if existing.status != "active":
                raise ValueError(
                    f"Customer '{existing.name}' is inactive. Reactivate the account first."
                )
            customer_id = existing.id
            customer_name = existing.name
            if existing.account_type == "household":
                hh = household_repo.get_household_by_primary_customer(db, store_id, existing.id)
                if hh is not None:
                    household_id = hh.id
        else:
            created = customer_repo.create_customer(
                db, store_id=store_id, name=customer_name, created_at=created_at
            )
            customer_id = created.id
            customer_is_new = True

    if purchased_by_customer_id is not None:
        actor = customer_repo.get_by_id(db, store_id, purchased_by_customer_id)
        if actor is None:
            raise CustomerNotFound(str(purchased_by_customer_id))
        if actor.status != "active":
            raise MemberPermissionDenied(f"Customer '{actor.name}' is inactive.")
        if household_id is not None:
            member = household_repo.get_member_by_customer(
                db, store_id, household_id, purchased_by_customer_id
            )
            if member is None or member.status != "active" or not member.can_make_purchases:
                raise MemberPermissionDenied(
                    f"Customer '{actor.name}' is not authorized to purchase for this household."
                )

    if paid_by_customer_id is not None:
        payer = customer_repo.get_by_id(db, store_id, paid_by_customer_id)
        if payer is None:
            raise CustomerNotFound(str(paid_by_customer_id))
        if payer.status != "active":
            raise MemberPermissionDenied(f"Customer '{payer.name}' is inactive.")
        if household_id is not None:
            member = household_repo.get_member_by_customer(
                db, store_id, household_id, paid_by_customer_id
            )
            if member is None or member.status != "active" or not member.can_make_payments:
                raise MemberPermissionDenied(
                    f"Customer '{payer.name}' is not authorized to pay for this household."
                )

    tx, _entry = ledger_repo.create_transaction_and_ledger(
        db,
        store_id=store_id,
        customer_id=customer_id,
        user_id=user_id,
        kind=resolved_kind,
        transaction_type=resolved_tx_type,
        adjustment_direction=req.adjustment_direction,
        amount_paise=amount_paise,
        note=req.note,
        created_at=created_at,
        household_id=household_id,
        purchased_by_customer_id=purchased_by_customer_id,
        paid_by_customer_id=paid_by_customer_id,
        entry_type="adjustment" if resolved_tx_type == "adjustment" else resolved_kind,
        direction=entry_dir,
        idempotency_key=key,
    )
    if key is not None:
        ledger_repo.create_idempotency_key(
            db,
            store_id=store_id,
            key=key,
            payload_hash=payload_hash_value,
            transaction_id=tx.id,
            saved_at=created_at,
        )

    bal_paise = (
        customer_repo.balance_paise_for(db, store_id, customer_id)
        if customer_id is not None
        else None
    )
    return SaveResult(
        transaction_id=tx.id,
        reference_id=tx.reference_id or f"TX-{tx.id:06d}",
        kind=resolved_kind,
        transaction_type=resolved_tx_type,
        amount=paise_to_decimal(amount_paise),
        customer=customer_name,
        customer_id=customer_id,
        household_id=household_id,
        purchased_by_customer_id=purchased_by_customer_id,
        paid_by_customer_id=paid_by_customer_id,
        balance=paise_to_decimal(bal_paise) if bal_paise is not None else None,
        outstanding=paise_to_decimal(max(0, bal_paise)) if bal_paise is not None else None,
        advance=paise_to_decimal(max(0, -bal_paise)) if bal_paise is not None else None,
        created_at=created_at,
        replayed=False,
        customer_is_new=customer_is_new,
        message=_saved_message(
            kind=resolved_kind,
            amount_paise=amount_paise,
            customer=customer_name,
            replayed=False,
            response_language=response_language,
        ),
    )


def undo_transaction(
    db: Session,
    *,
    store_id: int,
    tx_id: int,
    now: datetime,
) -> UndoResult:
    tx = ledger_repo.get_transaction(db, store_id, tx_id)
    if tx is None:
        raise TransactionNotFound(str(tx_id))
    if tx.is_reversed or tx.reverses_tx_id is not None:
        raise AlreadyReversed(str(tx_id))
    if now - parse_stored_ist(tx.created_at) > UNDO_WINDOW:
        raise UndoWindowExpired(str(tx_id))

    customer_id = tx.customer_id
    customer_name: str | None = None
    if customer_id is not None:
        from sqlalchemy import select

        from app.models.ledger import Customer

        cust = db.execute(select(Customer).where(Customer.id == customer_id)).scalar_one_or_none()
        if cust is not None:
            customer_name = cust.name

    ledger_repo.mark_idempotency_undone(db, store_id, tx_id)
    ledger_repo.delete_transaction_within_undo(db, store_id, tx_id)
    bal = (
        paise_to_decimal(customer_repo.balance_paise_for(db, store_id, customer_id))
        if customer_id is not None
        else None
    )
    return UndoResult(deleted_id=tx_id, customer=customer_name, balance=bal)


def reverse_transaction(
    db: Session,
    *,
    store_id: int,
    user_id: int | None,
    tx_id: int,
    reason: str,
    now: datetime,
) -> ReversalResult:
    """Append-only reversal for finalized transactions (credit, payment, or expense)."""
    tx = ledger_repo.get_transaction(db, store_id, tx_id)
    if tx is None:
        raise TransactionNotFound(str(tx_id))
    if tx.is_reversed or tx.reverses_tx_id is not None:
        raise AlreadyReversed(str(tx_id))

    orig_entry = ledger_repo.get_primary_ledger_entry_for_tx(db, store_id, tx.id)
    orig_entry_id = orig_entry.id if orig_entry is not None else None

    if tx.kind == "credit":
        rev_kind = "payment"
        rev_tx_type = "credit_reversal"
        entry_type = "reversal"
        direction = "credit"
    elif tx.kind == "payment":
        rev_kind = "credit"
        rev_tx_type = "payment_reversal"
        entry_type = "reversal"
        direction = "debit"
    else:
        rev_kind = "expense"
        rev_tx_type = "expense_reversal"
        entry_type = "expense_reversal"
        direction = "reversal"

    note = f"Reversal of #{tx.id}: {reason}".strip()[:200]
    rev_tx, _ = ledger_repo.create_transaction_and_ledger(
        db,
        store_id=store_id,
        customer_id=tx.customer_id,
        user_id=user_id,
        kind=rev_kind,
        transaction_type=rev_tx_type,
        amount_paise=tx.amount_paise,
        note=note,
        created_at=iso_ist(now),
        reverses_tx_id=tx.id,
        reverses_entry_id=orig_entry_id,
        entry_type=entry_type,
        direction=direction,
        household_id=tx.household_id,
        purchased_by_customer_id=tx.purchased_by_customer_id,
        paid_by_customer_id=tx.paid_by_customer_id,
    )
    tx.is_reversed = True
    tx.reversed_by_tx_id = rev_tx.id
    db.flush()

    customer_name: str | None = None
    bal: Decimal | None = None
    if tx.customer_id is not None:
        from sqlalchemy import select

        from app.models.ledger import Customer

        cust = db.execute(
            select(Customer).where(Customer.id == tx.customer_id)
        ).scalar_one_or_none()
        if cust is not None:
            customer_name = cust.name
        bal = paise_to_decimal(customer_repo.balance_paise_for(db, store_id, tx.customer_id))

    return ReversalResult(
        original_id=tx.id,
        reversal_id=rev_tx.id,
        customer=customer_name,
        balance=bal,
    )


def post_partial_sale_adjustment(
    db: Session,
    *,
    store_id: int,
    customer_id: int | None,
    user_id: int | None,
    kind: str,
    transaction_type: str,
    entry_type: str,
    direction: str,
    amount_paise: int,
    note: str,
    now: datetime,
    household_id: int | None = None,
    purchased_by_customer_id: int | None = None,
    paid_by_customer_id: int | None = None,
    reverses_entry_id: int | None = None,
) -> int:
    """Append a partial sale credit/payment/advance ledger entry without closing original tx."""
    tx, _entry = ledger_repo.create_transaction_and_ledger(
        db,
        store_id=store_id,
        customer_id=customer_id,
        user_id=user_id,
        kind=kind,
        transaction_type=transaction_type,
        amount_paise=amount_paise,
        note=note.strip()[:200],
        created_at=iso_ist(now),
        reverses_tx_id=None,
        reverses_entry_id=reverses_entry_id,
        entry_type=entry_type,
        direction=direction,
        household_id=household_id,
        purchased_by_customer_id=purchased_by_customer_id,
        paid_by_customer_id=paid_by_customer_id,
    )
    db.flush()
    return tx.id


def get_available_spendable_advance_paise(
    db: Session, store_id: int, customer_id: int
) -> tuple[int, int, int]:
    """Return (raw_balance_paise, pending_refund_hold_paise, available_spendable_advance_paise)."""
    from app.repositories import sales_repo

    raw_balance = customer_repo.balance_paise_for(db, store_id, customer_id)
    raw_advance = max(0, -raw_balance)
    pending_hold = sales_repo.sum_pending_refund_holds_for_customer(db, store_id, customer_id)
    spendable = max(0, raw_advance - pending_hold)
    return raw_balance, pending_hold, spendable


def _signed_delta_paise(row: dict[str, Any]) -> int:
    kind = str(row["kind"])
    amt = int(row["amount_paise"])
    if kind == "credit":
        return amt
    if kind == "payment":
        return -amt
    return 0


def build_statement(
    db: Session,
    *,
    store_id: int,
    customer_id: int | None = None,
    household_id: int | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> dict[str, Any]:
    """Compute opening, running, and closing balances deterministically in integer paise."""
    rows = ledger_repo.list_statement_rows(
        db,
        store_id=store_id,
        customer_id=customer_id,
        household_id=household_id,
        include_actor_activity=False,
    )
    start_str = start_date.isoformat() if start_date is not None else None
    end_str = end_date.isoformat() if end_date is not None else None

    opening_paise = 0
    running_paise = 0
    total_purchases_paise = 0
    total_payments_paise = 0
    total_reversals_paise = 0
    total_adjustments_paise = 0
    entries: list[dict[str, Any]] = []

    for r in rows:
        tx_day = str(r["created_at"])[:10]
        delta = _signed_delta_paise(r)
        if start_str is not None and tx_day < start_str:
            opening_paise += delta
            running_paise += delta
            continue
        if end_str is not None and tx_day > end_str:
            continue

        running_paise += delta
        tx_type = str(r["transaction_type"])
        amt = int(r["amount_paise"])
        if tx_type == "credit":
            total_purchases_paise += amt
        elif tx_type == "payment":
            total_payments_paise += amt
        elif tx_type.endswith("_reversal"):
            total_reversals_paise += amt
        elif tx_type == "adjustment":
            total_adjustments_paise += delta

        entries.append(
            {
                **r,
                "amount": paise_to_float(amt),
                "description": r["note"],
                "signed_amount_paise": delta,
                "signed_amount": paise_to_float(delta),
                "running_balance_paise": running_paise,
                "running_balance": paise_to_float(running_paise),
            }
        )

    closing_paise = running_paise
    closing_breakdown = balance_breakdown(closing_paise)
    return {
        "start_date": start_str,
        "end_date": end_str,
        "opening_balance_paise": opening_paise,
        "opening_balance": paise_to_float(opening_paise),
        "closing_balance_paise": closing_paise,
        "closing_balance": paise_to_float(closing_paise),
        **closing_breakdown,
        "total_purchases_paise": total_purchases_paise,
        "total_purchases": paise_to_float(total_purchases_paise),
        "total_payments_paise": total_payments_paise,
        "total_payments": paise_to_float(total_payments_paise),
        "total_reversals_paise": total_reversals_paise,
        "total_reversals": paise_to_float(total_reversals_paise),
        "total_adjustments_paise": total_adjustments_paise,
        "total_adjustments": paise_to_float(total_adjustments_paise),
        "entry_count": len(entries),
        "entries": entries,
    }
