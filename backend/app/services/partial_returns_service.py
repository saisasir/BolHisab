"""Store-scoped partial returns, mixed return conditions, and advance allocations."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.core.database import iso_ist
from app.core.money import normalise_amount, paise_to_decimal, paise_to_float, to_paise
from app.core.quantity import milli_to_float, normalise_qty, to_milli
from app.models.sales import (
    AdvanceAllocation,
    AdvanceAllocationReversal,
    Sale,
    SaleItem,
    SalePayment,
    SaleRefund,
    SaleReturn,
    SaleReturnItem,
)
from app.repositories import customer_repo, inventory_repo, ledger_repo, sales_repo
from app.schemas.sales import AdvanceAllocationIn, ApplyAdvanceRequest, SaleReturnCreate
from app.services import ledger_service, sales_service


def _q_round(num: int, numer: int, denom: int) -> int:
    if denom <= 0 or num == 0 or numer == 0:
        return 0
    return int(
        ((Decimal(num) * Decimal(numer)) / Decimal(denom)).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )


def _return_payload_hash(sale_id: int, payload: SaleReturnCreate) -> str:
    return sales_service._canonical_hash(
        {
            "sale_id": sale_id,
            "reason": payload.reason.strip(),
            "outcome": payload.outcome,
            "refund_method": payload.refund_method,
            "items": sorted(
                [
                    {
                        "sale_item_id": i.sale_item_id,
                        "quantity": str(normalise_qty(i.quantity)),
                        "condition": i.condition,
                        "reason": i.reason.strip(),
                    }
                    for i in payload.items
                ],
                key=lambda x: (int(x["sale_item_id"]), str(x["condition"])),
            ),
        }
    )


def _apply_advance_payload_hash(sale_id: int, payload: ApplyAdvanceRequest) -> str:
    return sales_service._canonical_hash(
        {
            "sale_id": sale_id,
            "allocations": sorted(
                [
                    {
                        "source_sale_id": a.source_sale_id,
                        "amount": str(normalise_amount(a.amount)),
                    }
                    for a in payload.allocations
                ],
                key=lambda x: int(x["source_sale_id"]),
            ),
        }
    )


def serialize_return_item(item: SaleReturnItem) -> dict[str, Any]:
    return {
        "id": item.id,
        "sale_return_id": item.sale_return_id,
        "sale_id": item.sale_id,
        "sale_item_id": item.sale_item_id,
        "product_id": item.product_id,
        "unit_id": item.unit_id,
        "quantity_milli": item.quantity_milli,
        "quantity": milli_to_float(item.quantity_milli),
        "quantity_base_milli": item.quantity_base_milli,
        "quantity_base": milli_to_float(item.quantity_base_milli),
        "return_condition": item.return_condition,
        "condition_reason": item.condition_reason,
        "gross_amount_paise": item.gross_amount_paise,
        "gross_amount": paise_to_float(item.gross_amount_paise),
        "line_discount_share_paise": item.line_discount_share_paise,
        "line_discount_share": paise_to_float(item.line_discount_share_paise),
        "bill_discount_share_paise": item.bill_discount_share_paise,
        "bill_discount_share": paise_to_float(item.bill_discount_share_paise),
        "net_return_paise": item.net_return_paise,
        "net_return": paise_to_float(item.net_return_paise),
        "stock_movement_id": item.stock_movement_id,
        "writeoff_movement_id": item.writeoff_movement_id,
    }


def serialize_sale_return(
    db: Session, store_id: int, ret: SaleReturn
) -> dict[str, Any]:
    items = sales_repo.list_return_items_for_return(db, store_id, ret.id)
    return {
        "id": ret.id,
        "store_id": ret.store_id,
        "sale_id": ret.sale_id,
        "reference_id": ret.reference_id,
        "reason": ret.reason,
        "outcome": ret.outcome,
        "refund_method": ret.refund_method,
        "returned_subtotal_paise": ret.returned_subtotal_paise,
        "returned_subtotal": paise_to_float(ret.returned_subtotal_paise),
        "bill_discount_share_paise": ret.bill_discount_share_paise,
        "bill_discount_share": paise_to_float(ret.bill_discount_share_paise),
        "returned_total_paise": ret.returned_total_paise,
        "returned_total": paise_to_float(ret.returned_total_paise),
        "credit_reduced_paise": ret.credit_reduced_paise,
        "credit_reduced": paise_to_float(ret.credit_reduced_paise),
        "advance_restored_paise": ret.advance_restored_paise,
        "advance_restored": paise_to_float(ret.advance_restored_paise),
        "advance_retained_paise": ret.advance_retained_paise,
        "advance_retained": paise_to_float(ret.advance_retained_paise),
        "refund_amount_paise": ret.refund_amount_paise,
        "refund_amount": paise_to_float(ret.refund_amount_paise),
        "credit_adjustment_tx_id": ret.credit_adjustment_tx_id,
        "advance_adjustment_tx_id": ret.advance_adjustment_tx_id,
        "recorded_by_user_id": ret.recorded_by_user_id,
        "created_at": ret.created_at,
        "updated_at": ret.updated_at,
        "items": [serialize_return_item(i) for i in items],
    }


def serialize_advance_allocation(alloc: AdvanceAllocation) -> dict[str, Any]:
    return {
        "id": alloc.id,
        "store_id": alloc.store_id,
        "customer_id": alloc.customer_id,
        "source_sale_id": alloc.source_sale_id,
        "dest_sale_id": alloc.dest_sale_id,
        "applied_paise": alloc.applied_paise,
        "applied": paise_to_float(alloc.applied_paise),
        "reversed_paise": alloc.reversed_paise,
        "reversed": paise_to_float(alloc.reversed_paise),
        "remaining_applied_paise": alloc.remaining_applied_paise,
        "remaining_applied": paise_to_float(alloc.remaining_applied_paise),
        "status": alloc.status,
        "recorded_by_user_id": alloc.recorded_by_user_id,
        "created_at": alloc.created_at,
        "updated_at": alloc.updated_at,
    }


def get_customer_spendable_advance(
    db: Session, *, store_id: int, customer_id: int
) -> dict[str, Any]:
    cust = customer_repo.get_by_id(db, store_id, customer_id)
    if cust is None:
        raise ledger_service.CustomerNotFound(str(customer_id))
    raw_bal, pending_hold, spendable = ledger_service.get_available_spendable_advance_paise(
        db, store_id, customer_id
    )
    retained_sales = sales_repo.list_retained_advance_sales_for_customer(db, store_id, customer_id)
    total_retained_paise = sum(s.credit_retained_advance_paise for s in retained_sales)
    retained_sale_ids = {s.id for s in retained_sales}
    retained_hold_paise = 0
    for sid in retained_sale_ids:
        for ref in sales_repo.list_sale_refunds(db, store_id, sid):
            if ref.consumes_retained_advance and ref.status in ("pending", "failed"):
                retained_hold_paise += ref.amount_paise
    spendable_retained = max(0, total_retained_paise - retained_hold_paise)
    sources = [
        {
            "sale_id": s.id,
            "reference_id": s.reference_id,
            "credit_retained_advance_paise": s.credit_retained_advance_paise,
            "credit_retained_advance": paise_to_float(s.credit_retained_advance_paise),
        }
        for s in retained_sales
    ]
    return {
        "customer_id": customer_id,
        "customer_name": cust.name,
        "raw_balance_paise": raw_bal,
        "raw_balance": paise_to_float(raw_bal),
        "pending_refund_hold_paise": pending_hold,
        "pending_refund_hold": paise_to_float(pending_hold),
        "available_spendable_advance_paise": spendable_retained,
        "available_spendable_advance": paise_to_float(spendable_retained),
        "sources": sources,
    }


def apply_advance_allocations_in_tx(
    db: Session,
    *,
    store_id: int,
    customer_id: int,
    dest_sale: Sale,
    allocations: list[AdvanceAllocationIn],
    user_id: int | None,
    idempotency_key: str | None,
    payload_hash_value: str | None,
    now: datetime,
    prelocked_sources: dict[int, Sale] | None = None,
    prelocked_refunds_by_sale: dict[int, list[SaleRefund]] | None = None,
    locks_already_acquired: bool = False,
) -> list[AdvanceAllocation]:
    """Validate and apply advance allocations inside an active locked transaction.

    Frozen lock order:
      Customer -> Sale (ascending ID) -> SaleRefund (ascending source Sale ID, ascending ID).
    Callers that also lock Product rows (e.g. create_sale) acquire Customer, Sale, and
    SaleRefund locks before Product locks and pass ``locks_already_acquired=True``.
    """
    if not allocations:
        return []

    source_ids = [a.source_sale_id for a in allocations]
    if dest_sale.id in source_ids:
        raise sales_service.SaleValidationError(
            "Cannot apply a sale's own retained advance to itself."
        )
    if len(set(source_ids)) != len(source_ids):
        raise sales_service.SaleValidationError(
            "Duplicate source_sale_id in advance_allocations."
        )

    sorted_source_ids = sorted(source_ids)
    if locks_already_acquired and prelocked_sources is not None:
        source_map = prelocked_sources
        refunds_by_sale = prelocked_refunds_by_sale or {}
    else:
        sales_repo.get_customer_for_update(db, store_id, customer_id)
        sale_ids_to_lock = sorted({*sorted_source_ids, *([dest_sale.id] if dest_sale.id else [])})
        locked_sales = sales_repo.get_sales_by_ids(db, store_id, sale_ids_to_lock, for_update=True)
        source_map = locked_sales
        refunds_by_sale = {
            sid: sales_repo.list_sale_refunds_locked(db, store_id, sid, for_update=True)
            for sid in sorted_source_ids
        }

    for sid in sorted_source_ids:
        if sid not in source_map:
            raise sales_service.SaleNotFound(str(sid))

    req_pairs: list[tuple[Sale, int]] = []
    total_req_paise = 0
    for a in allocations:
        amt = to_paise(a.amount)
        if amt <= 0:
            raise sales_service.SaleValidationError("Advance allocation amount must be positive.")
        src = source_map[a.source_sale_id]
        if src.customer_id != customer_id:
            raise sales_service.SaleValidationError(
                f"Source sale {src.reference_id} does not belong to customer #{customer_id}."
            )
        src_refunds = refunds_by_sale.get(src.id)
        if src_refunds is None:
            src_refunds = sales_repo.list_sale_refunds_locked(
                db, store_id, src.id, for_update=not locks_already_acquired
            )
        src_pending_hold = sum(
            r.amount_paise
            for r in src_refunds
            if r.consumes_retained_advance and r.status in ("pending", "failed")
        )
        src_spendable = max(0, src.credit_retained_advance_paise - src_pending_hold)
        if amt > src_spendable:
            raise sales_service.SaleValidationError(
                f"Requested advance ({paise_to_decimal(amt)}) exceeds spendable retained advance "
                f"on {src.reference_id} ({paise_to_decimal(src_spendable)}; "
                f"pending refund hold: {paise_to_decimal(src_pending_hold)})."
            )
        req_pairs.append((src, amt))
        total_req_paise += amt

    if total_req_paise > dest_sale.outstanding_credit_paise:
        raise sales_service.SaleValidationError(
            f"Advance allocation exceeds sale outstanding credit "
            f"({paise_to_decimal(dest_sale.outstanding_credit_paise)})."
        )

    now_str = iso_ist(now)
    created: list[AdvanceAllocation] = []
    for idx, (src, amt) in enumerate(req_pairs):
        row = AdvanceAllocation(
            store_id=store_id,
            customer_id=customer_id,
            source_sale_id=src.id,
            dest_sale_id=dest_sale.id,
            applied_paise=amt,
            reversed_paise=0,
            status="active",
            idempotency_key=idempotency_key if idx == 0 else None,
            payload_hash=payload_hash_value if idx == 0 else None,
            recorded_by_user_id=user_id,
            created_at=now_str,
            updated_at=now_str,
        )
        db.add(row)
        src.credit_retained_advance_paise -= amt
        src.updated_at = now_str
        dest_sale.advance_applied_paise += amt
        created.append(row)

    dest_sale.updated_at = now_str
    db.flush()
    return created


def apply_advance_to_sale(
    db: Session,
    *,
    store_id: int,
    user_id: int | None,
    role: str,
    sale_id: int,
    payload: ApplyAdvanceRequest,
    now: datetime,
) -> tuple[dict[str, Any], bool]:
    sales_service._require_service_role(
        role, ("owner", "manager", "cashier"), "apply customer advance to a sale"
    )
    digest = _apply_advance_payload_hash(sale_id, payload)
    sales_service._acquire_write_lock(db)

    if payload.idempotency_key:
        scoped_key = f"advalloc:{sale_id}:{payload.idempotency_key}"
        idem_row = ledger_repo.get_idempotency_key(db, store_id, scoped_key)
        if idem_row is not None:
            if idem_row.payload_hash != digest:
                raise sales_service.SaleIdempotencyConflict(payload.idempotency_key)
            existing_sale = sales_repo.get_sale(db, store_id, sale_id)
            if existing_sale is not None and existing_sale.customer_id is not None:
                allocs = sales_repo.list_advance_allocations_for_dest(db, store_id, sale_id)
                _, _, spendable = ledger_service.get_available_spendable_advance_paise(
                    db, store_id, existing_sale.customer_id
                )
                return (
                    {
                        "allocations": [serialize_advance_allocation(a) for a in allocs],
                        "sale": sales_service.serialize_sale(db, store_id, existing_sale),
                        "available_spendable_advance_paise": spendable,
                    },
                    True,
                )

    # Read-only pre-check to discover customer & source sales before acquiring locks.
    dest_ro = sales_repo.get_sale(db, store_id, sale_id, for_update=False)
    if dest_ro is None or dest_ro.reverses_sale_id is not None:
        raise sales_service.SaleNotFound(str(sale_id))
    if dest_ro.customer_id is None:
        raise sales_service.SaleValidationError(
            "Cannot apply advance to a walk-in sale without a customer account."
        )
    source_ids = [a.source_sale_id for a in payload.allocations]
    if sale_id in source_ids:
        raise sales_service.SaleValidationError(
            "Cannot apply a sale's own retained advance to itself."
        )
    if len(set(source_ids)) != len(source_ids):
        raise sales_service.SaleValidationError(
            "Duplicate source_sale_id in advance_allocations."
        )

    # Frozen lock order: Customer -> Sale (ascending ID) -> SaleRefund (ascending ID).
    sales_repo.get_customer_for_update(db, store_id, dest_ro.customer_id)
    all_sale_ids = sorted({sale_id, *source_ids})
    locked_sales = sales_repo.get_sales_by_ids(db, store_id, all_sale_ids, for_update=True)
    dest_sale = locked_sales.get(sale_id)
    if dest_sale is None or dest_sale.reverses_sale_id is not None:
        raise sales_service.SaleNotFound(str(sale_id))
    if dest_sale.status != "posted" or dest_sale.is_reversed:
        raise sales_service.SaleAlreadyReversed(
            f"Sale {dest_sale.reference_id} is reversed and cannot accept advance allocation."
        )
    if dest_sale.customer_id is None:
        raise sales_service.SaleValidationError(
            "Cannot apply advance to a walk-in sale without a customer account."
        )
    refunds_by_sale = {
        sid: sales_repo.list_sale_refunds_locked(db, store_id, sid, for_update=True)
        for sid in sorted(source_ids)
    }

    created = apply_advance_allocations_in_tx(
        db,
        store_id=store_id,
        customer_id=dest_sale.customer_id,
        dest_sale=dest_sale,
        allocations=payload.allocations,
        user_id=user_id,
        idempotency_key=None,
        payload_hash_value=digest,
        now=now,
        prelocked_sources=locked_sales,
        prelocked_refunds_by_sale=refunds_by_sale,
        locks_already_acquired=True,
    )

    if payload.idempotency_key:
        ledger_repo.create_idempotency_key(
            db,
            store_id=store_id,
            key=f"advalloc:{sale_id}:{payload.idempotency_key}",
            payload_hash=digest,
            transaction_id=created[0].id,
            saved_at=iso_ist(now),
        )

    _, _, spendable = ledger_service.get_available_spendable_advance_paise(
        db, store_id, dest_sale.customer_id
    )
    return (
        {
            "allocations": [serialize_advance_allocation(a) for a in created],
            "sale": sales_service.serialize_sale(db, store_id, dest_sale),
            "available_spendable_advance_paise": spendable,
        },
        False,
    )


def get_return_eligibility(db: Session, *, store_id: int, sale_id: int) -> dict[str, Any]:
    sale = sales_repo.get_sale(db, store_id, sale_id)
    if sale is None or sale.reverses_sale_id is not None:
        raise sales_service.SaleNotFound(str(sale_id))

    items_raw = sales_repo.list_sale_items(db, store_id, sale.id)
    ret_items = sales_repo.list_sale_return_items(db, store_id, sale.id)
    payments = sales_repo.list_sale_payments(db, store_id, sale.id)
    refunds = sales_repo.list_sale_refunds(db, store_id, sale.id)

    returned_by_item: dict[int, int] = defaultdict(int)
    for ri in ret_items:
        returned_by_item[ri.sale_item_id] += ri.quantity_milli

    refundable_remaining = 0
    for p in payments:
        if p.payment_type in ("initial", "collection"):
            reserved = sales_repo.sum_reserved_refunds_paise(db, store_id, p.id)
            refundable_remaining += max(0, p.amount_paise - reserved)

    out_items: list[dict[str, Any]] = []
    total_rem_milli = 0
    for item, unit, _mov in items_raw:
        ret_milli = returned_by_item[item.id]
        rem_milli = max(0, item.quantity_milli - ret_milli)
        total_rem_milli += rem_milli
        out_items.append(
            {
                "sale_item_id": item.id,
                "product_id": item.product_id,
                "product_name": item.product_name_snapshot,
                "product_code": item.product_code_snapshot,
                "unit_id": item.unit_id,
                "unit_code": unit.code if unit else "",
                "sold_quantity_milli": item.quantity_milli,
                "sold_quantity": milli_to_float(item.quantity_milli),
                "returned_quantity_milli": ret_milli,
                "returned_quantity": milli_to_float(ret_milli),
                "remaining_quantity_milli": rem_milli,
                "remaining_quantity": milli_to_float(rem_milli),
                "line_discount_paise": item.line_discount_paise,
                "line_total_paise": item.line_total_paise,
                "line_total": paise_to_float(item.line_total_paise),
            }
        )

    has_pending_refund = any(r.status == "pending" for r in refunds)
    has_failed_refund = any(r.status == "failed" for r in refunds)
    can_return = True
    block_reason: str | None = None
    if sale.status != "posted" or sale.is_reversed:
        can_return = False
        block_reason = "Sale has already been reversed."
    elif total_rem_milli <= 0:
        can_return = False
        block_reason = "All items on this sale have already been returned."

    return_state = (
        "none"
        if sum(returned_by_item.values()) == 0
        else (
            "fully_returned"
            if total_rem_milli == 0 and sale.returned_total_paise >= sale.total_paise
            else "partially_returned"
        )
    )

    return {
        "sale_id": sale.id,
        "reference_id": sale.reference_id,
        "can_return": can_return,
        "block_reason": block_reason,
        "return_state": return_state,
        "has_pending_refund": has_pending_refund,
        "has_failed_refund": has_failed_refund,
        "outstanding_credit_paise": sale.outstanding_credit_paise,
        "outstanding_credit": paise_to_float(sale.outstanding_credit_paise),
        "advance_applied_paise": sale.advance_applied_paise,
        "advance_applied": paise_to_float(sale.advance_applied_paise),
        "refundable_remaining_paise": refundable_remaining,
        "refundable_remaining": paise_to_float(refundable_remaining),
        "items": out_items,
    }


def list_sale_returns(db: Session, *, store_id: int, sale_id: int) -> list[dict[str, Any]]:
    sale = sales_repo.get_sale(db, store_id, sale_id)
    if sale is None or sale.reverses_sale_id is not None:
        raise sales_service.SaleNotFound(str(sale_id))
    return [
        serialize_sale_return(db, store_id, r)
        for r in sales_repo.list_sale_returns(db, store_id, sale_id)
    ]


def get_sale_return(
    db: Session, *, store_id: int, sale_id: int, return_id: int
) -> dict[str, Any]:
    ret = sales_repo.get_sale_return(db, store_id, sale_id, return_id)
    if ret is None:
        raise sales_service.SaleReturnNotFound(str(return_id))
    return serialize_sale_return(db, store_id, ret)


def create_partial_return(
    db: Session,
    *,
    store_id: int,
    user_id: int | None,
    role: str,
    sale_id: int,
    payload: SaleReturnCreate,
    now: datetime,
) -> tuple[dict[str, Any], bool]:
    """Atomically create a partial return with mixed conditions, proration & settlement."""
    sales_service._require_service_role(role, ("owner", "manager"), "create a partial return")
    digest = _return_payload_hash(sale_id, payload)
    sales_service._acquire_write_lock(db)

    if payload.idempotency_key:
        scoped_key = f"saleret:{payload.idempotency_key}"
        idem_row = ledger_repo.get_idempotency_key(db, store_id, scoped_key)
        if idem_row is not None:
            if idem_row.payload_hash != digest:
                raise sales_service.SaleIdempotencyConflict(payload.idempotency_key)
            existing_ret = (
                sales_repo.get_sale_return(db, store_id, sale_id, idem_row.transaction_id)
                if idem_row.transaction_id
                else None
            )
            sale_obj = sales_repo.get_sale(db, store_id, sale_id)
            if existing_ret is not None and sale_obj is not None:
                refunds_linked = [
                    sales_service.serialize_refund(r)
                    for r in sales_repo.list_sale_refunds(db, store_id, sale_id)
                    if r.sale_return_id == existing_ret.id
                ]
                return (
                    {
                        "return": serialize_sale_return(db, store_id, existing_ret),
                        "refunds": refunds_linked,
                        "sale": sales_service.serialize_sale(db, store_id, sale_obj),
                    },
                    True,
                )

    # Read-only discovery before locking so all locks follow the frozen order:
    # Customer -> Sale (asc) -> AdvanceAllocation (asc) -> SaleItem (asc) ->
    # SalePayment (asc) -> SaleRefund (asc) -> Product (asc).
    sale_ro = sales_repo.get_sale(db, store_id, sale_id, for_update=False)
    if sale_ro is None or sale_ro.reverses_sale_id is not None:
        raise sales_service.SaleNotFound(str(sale_id))
    allocs_ro = sales_repo.list_advance_allocations_for_dest(
        db, store_id, sale_id, for_update=False
    )
    pre_src_sale_ids = sorted({a.source_sale_id for a in allocs_ro})

    if sale_ro.customer_id is not None:
        sales_repo.get_customer_for_update(db, store_id, sale_ro.customer_id)

    all_sale_ids = sorted({sale_id, *pre_src_sale_ids})
    locked_sales = sales_repo.get_sales_by_ids(db, store_id, all_sale_ids, for_update=True)
    sale = locked_sales.get(sale_id)
    if sale is None or sale.reverses_sale_id is not None:
        raise sales_service.SaleNotFound(str(sale_id))
    if sale.status != "posted" or sale.is_reversed:
        raise sales_service.SaleAlreadyReversed(
            f"Sale {sale.reference_id} is reversed and cannot accept returns."
        )

    allocs_in = sales_repo.list_advance_allocations_for_dest(db, store_id, sale.id, for_update=True)
    sale_items = sales_repo.list_sale_items_locked(db, store_id, sale.id, for_update=True)
    items_by_id: dict[int, SaleItem] = {it.id: it for it in sale_items}
    payments = sales_repo.list_sale_payments_locked(db, store_id, sale.id, for_update=True)
    refunds_existing = sales_repo.list_sale_refunds_locked(db, store_id, sale.id, for_update=True)

    prior_returns = sales_repo.list_sale_returns(db, store_id, sale.id)
    prior_ret_items = sales_repo.list_sale_return_items(db, store_id, sale.id)

    # Validate duplicate (sale_item_id, condition) and build per-item batch groups
    seen_pairs: set[tuple[int, str]] = set()
    grouped_inputs: dict[int, list[tuple[Any, int]]] = defaultdict(list)
    for row in payload.items:
        if row.sale_item_id not in items_by_id:
            raise sales_service.SaleValidationError(
                f"sale_item_id {row.sale_item_id} does not belong to sale {sale.reference_id}."
            )
        pair = (row.sale_item_id, row.condition)
        if pair in seen_pairs:
            raise sales_service.SaleValidationError(
                f"Duplicate return condition '{row.condition}' for sale_item_id {row.sale_item_id}."
            )
        seen_pairs.add(pair)
        qty_milli = to_milli(row.quantity)
        if qty_milli <= 0:
            raise sales_service.SaleValidationError("Return quantity must be greater than zero.")
        grouped_inputs[row.sale_item_id].append((row, qty_milli))

    # Previous cumulative totals per sale_item_id and for the sale
    prev_qty_by_item: dict[int, int] = defaultdict(int)
    prev_gross_by_item: dict[int, int] = defaultdict(int)
    prev_net_by_item: dict[int, int] = defaultdict(int)
    for ri in prior_ret_items:
        prev_qty_by_item[ri.sale_item_id] += ri.quantity_milli
        prev_gross_by_item[ri.sale_item_id] += ri.gross_amount_paise
        prev_net_by_item[ri.sale_item_id] += ri.gross_amount_paise - ri.line_discount_share_paise

    prev_ret_sub = sum(r.returned_subtotal_paise for r in prior_returns)
    prev_ret_bill_disc = sum(r.bill_discount_share_paise for r in prior_returns)

    # Lock touched products deterministically
    touched_pids = sorted({items_by_id[sid].product_id for sid in grouped_inputs})
    products_by_id = sales_repo.get_products_by_ids(db, store_id, touched_pids, for_update=True)

    # Compute exact cumulative-remainder amounts per (sale_item_id, condition)
    prepared_lines: list[dict[str, Any]] = []
    for sale_item_id in sorted(grouped_inputs.keys()):
        sale_item = items_by_id[sale_item_id]
        batch_rows = grouped_inputs[sale_item_id]
        batch_qty = sum(q for _, q in batch_rows)
        prev_qty = prev_qty_by_item[sale_item_id]
        if prev_qty + batch_qty > sale_item.quantity_milli:
            rem = sale_item.quantity_milli - prev_qty
            raise sales_service.SaleValidationError(
                f"Return quantity exceeds remaining for '{sale_item.product_name_snapshot}' "
                f"(remaining: {milli_to_float(rem)})."
            )

        cum_qty = prev_qty + batch_qty
        item_gross = sale_item.line_total_paise + sale_item.line_discount_paise
        cum_gross = _q_round(item_gross, cum_qty, sale_item.quantity_milli)
        batch_gross = cum_gross - prev_gross_by_item[sale_item_id]

        cum_net_item = _q_round(sale_item.line_total_paise, cum_qty, sale_item.quantity_milli)
        batch_net_item = cum_net_item - prev_net_by_item[sale_item_id]

        # Proportional cumulative base_milli
        prev_base = sum(
            ri.quantity_base_milli for ri in prior_ret_items if ri.sale_item_id == sale_item_id
        )
        cum_base = _q_round(sale_item.quantity_base_milli, cum_qty, sale_item.quantity_milli)
        batch_base = cum_base - prev_base

        # Allocate batch_gross, batch_net_item, batch_base across condition rows of this item
        running_q = 0
        running_g = 0
        running_n = 0
        running_b = 0
        for row_in, q_milli in batch_rows:
            running_q += q_milli
            cg = _q_round(batch_gross, running_q, batch_qty)
            cn = _q_round(batch_net_item, running_q, batch_qty)
            cb = _q_round(batch_base, running_q, batch_qty)
            row_gross = cg - running_g
            row_net_item = cn - running_n
            row_base = max(1, cb - running_b)
            running_g = cg
            running_n = cn
            running_b = cb
            prepared_lines.append(
                {
                    "sale_item": sale_item,
                    "row_in": row_in,
                    "qty_milli": q_milli,
                    "base_milli": row_base,
                    "gross_paise": row_gross,
                    "line_disc_share_paise": max(0, row_gross - row_net_item),
                    "net_item_paise": row_net_item,
                }
            )

    returned_subtotal_paise = sum(pl["net_item_paise"] for pl in prepared_lines)
    cum_ret_sub = prev_ret_sub + returned_subtotal_paise
    cum_bill_disc = (
        _q_round(sale.discount_paise, cum_ret_sub, sale.subtotal_paise)
        if sale.subtotal_paise > 0
        else 0
    )
    bill_discount_share_paise = cum_bill_disc - prev_ret_bill_disc
    returned_total_paise = returned_subtotal_paise - bill_discount_share_paise
    if returned_total_paise <= 0:
        raise sales_service.SaleValidationError("Returned total must be greater than zero.")

    # Allocate bill_discount_share_paise across prepared_lines via cumulative remainder
    run_net_sub = 0
    run_bdisc = 0
    for pl in prepared_lines:
        run_net_sub += pl["net_item_paise"]
        cbdisc = (
            _q_round(bill_discount_share_paise, run_net_sub, returned_subtotal_paise)
            if returned_subtotal_paise > 0
            else 0
        )
        row_bdisc = cbdisc - run_bdisc
        run_bdisc = cbdisc
        pl["bill_disc_share_paise"] = row_bdisc
        pl["net_return_paise"] = pl["net_item_paise"] - row_bdisc

    # Determine settlement split: unpaid credit first, then excess
    outstanding = sale.outstanding_credit_paise
    credit_reduced_paise = min(returned_total_paise, outstanding)
    excess = returned_total_paise - credit_reduced_paise

    if payload.outcome == "credit_adjust" and excess > 0:
        raise sales_service.SaleValidationError(
            f"Return total ({paise_to_decimal(returned_total_paise)}) exceeds outstanding credit "
            f"({paise_to_decimal(outstanding)}); use outcome 'refund' or 'advance'."
        )
    if payload.outcome == "advance":
        if sale.customer_id is None:
            raise sales_service.SaleValidationError(
                "Walk-in sales cannot retain customer advance; choose outcome 'refund'."
            )
        coll_ids = {p.id for p in payments if p.payment_type == "collection"}
        if any(
            r.payment_id in coll_ids and r.status in ("pending", "failed")
            for r in refunds_existing
        ):
            raise sales_service.RefundStateConflict(
                "Cancel pending/failed collection refunds before retaining advance."
            )

    # Sort refundable payments collection-first, oldest-first
    coll_payments = [p for p in payments if p.payment_type == "collection"]
    init_payments = [p for p in payments if p.payment_type == "initial"]
    ordered_payments = [*coll_payments, *init_payments]
    pay_avail: list[tuple[SalePayment, int]] = []
    total_pay_avail = 0
    for p in ordered_payments:
        reserved = sales_repo.sum_reserved_refunds_paise(db, store_id, p.id)
        avail = max(0, p.amount_paise - reserved)
        if avail > 0:
            pay_avail.append((p, avail))
            total_pay_avail += avail

    total_adv_applied_rem = sum(a.remaining_applied_paise for a in allocs_in)
    if payload.outcome == "refund" and excess > (total_pay_avail + total_adv_applied_rem):
        raise sales_service.SaleValidationError(
            f"Refundable capacity ({paise_to_decimal(total_pay_avail + total_adv_applied_rem)}) "
            f"is insufficient for excess ({paise_to_decimal(excess)})."
        )
    if payload.outcome == "advance" and excess > (total_pay_avail + total_adv_applied_rem):
        raise sales_service.SaleValidationError(
            "Return excess exceeds settled payment and applied advance capacity."
        )

    now_str = iso_ist(now)
    sale_ret = SaleReturn(
        store_id=store_id,
        sale_id=sale.id,
        reference_id="",
        reason=payload.reason.strip()[:240],
        outcome=payload.outcome,
        refund_method=payload.refund_method,
        returned_subtotal_paise=returned_subtotal_paise,
        bill_discount_share_paise=bill_discount_share_paise,
        returned_total_paise=returned_total_paise,
        credit_reduced_paise=credit_reduced_paise,
        advance_restored_paise=0,
        advance_retained_paise=0,
        refund_amount_paise=0,
        credit_adjustment_tx_id=None,
        advance_adjustment_tx_id=None,
        idempotency_key=payload.idempotency_key,
        payload_hash=digest,
        recorded_by_user_id=user_id,
        created_at=now_str,
        updated_at=now_str,
    )
    db.add(sale_ret)
    db.flush()
    sale_ret.reference_id = f"RET-{sale_ret.id:06d}"

    # 1. Create stock movements & SaleReturnItem rows
    for pl in prepared_lines:
        s_item: SaleItem = pl["sale_item"]
        row_in = pl["row_in"]
        base_reason = (
            f"Partial return {sale_ret.reference_id} ({sale.reference_id}): {payload.reason}"
        )
        in_mov = inventory_repo.create_stock_movement(
            db,
            store_id=store_id,
            product_id=s_item.product_id,
            movement_type="sale_partial_return_stock_in",
            direction="in",
            quantity_milli=pl["qty_milli"],
            unit_id=s_item.unit_id,
            quantity_base_milli=pl["base_milli"],
            unit_cost_paise=s_item.unit_purchase_price_paise,
            stock_arrival_id=None,
            reverses_movement_id=s_item.stock_movement_id,
            reason=base_reason,
            return_condition=row_in.condition,
            recorded_by_user_id=user_id,
            created_at=now_str,
        )
        writeoff_id: int | None = None
        if row_in.condition != "resalable":
            out_type = (
                "damaged_stock"
                if row_in.condition == "damaged"
                else ("lost_stock" if row_in.condition == "expired" else "stock_adjustment_out")
            )
            cond_note = (
                row_in.reason.strip()
                or f"Returned {row_in.condition} ({sale_ret.reference_id})"
            )
            out_mov = inventory_repo.create_stock_movement(
                db,
                store_id=store_id,
                product_id=s_item.product_id,
                movement_type=out_type,
                direction="out",
                quantity_milli=pl["qty_milli"],
                unit_id=s_item.unit_id,
                quantity_base_milli=pl["base_milli"],
                unit_cost_paise=s_item.unit_purchase_price_paise,
                stock_arrival_id=None,
                reverses_movement_id=in_mov.id,
                reason=cond_note,
                return_condition=row_in.condition,
                recorded_by_user_id=user_id,
                created_at=now_str,
            )
            writeoff_id = out_mov.id

        db.add(
            SaleReturnItem(
                store_id=store_id,
                sale_return_id=sale_ret.id,
                sale_id=sale.id,
                sale_item_id=s_item.id,
                product_id=s_item.product_id,
                unit_id=s_item.unit_id,
                quantity_milli=pl["qty_milli"],
                quantity_base_milli=pl["base_milli"],
                return_condition=row_in.condition,
                condition_reason=row_in.reason.strip()[:240],
                gross_amount_paise=pl["gross_paise"],
                line_discount_share_paise=pl["line_disc_share_paise"],
                bill_discount_share_paise=pl["bill_disc_share_paise"],
                net_return_paise=pl["net_return_paise"],
                stock_movement_id=in_mov.id,
                writeoff_movement_id=writeoff_id,
            )
        )

    for pid in touched_pids:
        prod = products_by_id.get(pid)
        if prod is not None:
            prod.current_stock_milli = inventory_repo.sum_product_movements_milli(db, store_id, pid)
            prod.updated_at = now_str

    # 2. Reduce unpaid customer credit first
    if credit_reduced_paise > 0:
        tx_id = ledger_service.post_partial_sale_adjustment(
            db,
            store_id=store_id,
            customer_id=sale.customer_id,
            user_id=user_id,
            kind="payment",
            transaction_type="credit_reversal",
            entry_type="reversal",
            direction="credit",
            amount_paise=credit_reduced_paise,
            note=f"Return {sale_ret.reference_id} on {sale.reference_id}",
            now=now,
            household_id=sale.household_id,
            purchased_by_customer_id=sale.purchased_by_customer_id,
            paid_by_customer_id=sale.paid_by_customer_id,
        )
        sale_ret.credit_adjustment_tx_id = tx_id
        sale.credit_reversed_paise += credit_reduced_paise

    # 3. Settle excess (payments first, then advance allocation restoration)
    created_refunds: list[SaleRefund] = []
    if excess > 0:
        rem = excess
        if payload.outcome == "refund":
            coll_reversed_now = 0
            for src_pay, avail in pay_avail:
                if rem <= 0:
                    break
                take = min(rem, avail)
                rem -= take
                sale_ret.refund_amount_paise += take
                if src_pay.payment_type == "collection":
                    coll_reversed_now += take
                method = payload.refund_method or src_pay.method
                ref = sales_service._create_refund_for_payment(
                    db,
                    store_id=store_id,
                    user_id=user_id,
                    sale=sale,
                    source_payment=src_pay,
                    method=method,
                    amount_paise=take,
                    reason=(
                        f"Return {sale_ret.reference_id} ({sale.reference_id}): "
                        f"{payload.reason}"
                    ),
                    idempotency_key=None,
                    payload_hash_value=None,
                    now=now,
                    sale_return_id=sale_ret.id,
                    source_payment_method=src_pay.method,
                )
                created_refunds.append(ref)

            if coll_reversed_now > 0:
                adv_tx = ledger_service.post_partial_sale_adjustment(
                    db,
                    store_id=store_id,
                    customer_id=sale.customer_id,
                    user_id=user_id,
                    kind="payment",
                    transaction_type="credit_reversal",
                    entry_type="reversal",
                    direction="credit",
                    amount_paise=coll_reversed_now,
                    note=f"Collection-backed return {sale_ret.reference_id} on {sale.reference_id}",
                    now=now,
                    household_id=sale.household_id,
                    purchased_by_customer_id=sale.purchased_by_customer_id,
                    paid_by_customer_id=sale.paid_by_customer_id,
                )
                sale_ret.advance_adjustment_tx_id = adv_tx
                sale.credit_reversed_paise += coll_reversed_now
        else:
            # outcome == "advance": retain excess from payments first, then restore allocs
            coll_ret = 0
            init_ret = 0
            for src_pay, avail in pay_avail:
                if rem <= 0:
                    break
                take = min(rem, avail)
                rem -= take
                if src_pay.payment_type == "collection":
                    coll_ret += take
                else:
                    init_ret += take

            if coll_ret > 0:
                ledger_service.post_partial_sale_adjustment(
                    db,
                    store_id=store_id,
                    customer_id=sale.customer_id,
                    user_id=user_id,
                    kind="payment",
                    transaction_type="credit_reversal",
                    entry_type="reversal",
                    direction="credit",
                    amount_paise=coll_ret,
                    note=(
                        f"Retained collection advance {sale_ret.reference_id} "
                        f"on {sale.reference_id}"
                    ),
                    now=now,
                    household_id=sale.household_id,
                    purchased_by_customer_id=sale.purchased_by_customer_id,
                    paid_by_customer_id=sale.paid_by_customer_id,
                )
                sale.credit_reversed_paise += coll_ret
                sale.credit_retained_advance_paise += coll_ret
                sale_ret.advance_retained_paise += coll_ret

            if init_ret > 0:
                adv_tx = ledger_service.post_partial_sale_adjustment(
                    db,
                    store_id=store_id,
                    customer_id=sale.customer_id,
                    user_id=user_id,
                    kind="payment",
                    transaction_type="adjustment",
                    entry_type="adjustment",
                    direction="credit",
                    amount_paise=init_ret,
                    note=f"Retained payment advance {sale_ret.reference_id} on {sale.reference_id}",
                    now=now,
                    household_id=sale.household_id,
                    purchased_by_customer_id=sale.purchased_by_customer_id,
                    paid_by_customer_id=sale.paid_by_customer_id,
                )
                sale_ret.advance_adjustment_tx_id = adv_tx
                sale.credit_retained_advance_paise += init_ret
                sale_ret.advance_retained_paise += init_ret

        # Reverse AdvanceAllocations if excess remains after sale's own payments
        if rem > 0 and allocs_in:
            src_sales = locked_sales
            for alloc in allocs_in:
                if rem <= 0:
                    break
                alloc_rem = alloc.remaining_applied_paise
                if alloc_rem <= 0:
                    continue
                restore = min(rem, alloc_rem)
                rem -= restore
                rev_tx = ledger_service.post_partial_sale_adjustment(
                    db,
                    store_id=store_id,
                    customer_id=sale.customer_id,
                    user_id=user_id,
                    kind="payment",
                    transaction_type="credit_reversal",
                    entry_type="reversal",
                    direction="credit",
                    amount_paise=restore,
                    note=f"Restore advance ({sale_ret.reference_id}) from {sale.reference_id}",
                    now=now,
                    household_id=sale.household_id,
                    purchased_by_customer_id=sale.purchased_by_customer_id,
                    paid_by_customer_id=sale.paid_by_customer_id,
                )
                alloc.reversed_paise += restore
                alloc.status = (
                    "fully_reversed"
                    if alloc.reversed_paise == alloc.applied_paise
                    else "partially_reversed"
                )
                alloc.updated_at = now_str
                db.add(
                    AdvanceAllocationReversal(
                        store_id=store_id,
                        advance_allocation_id=alloc.id,
                        sale_return_id=sale_ret.id,
                        source_sale_id=alloc.source_sale_id,
                        dest_sale_id=sale.id,
                        amount_paise=restore,
                        ledger_transaction_id=rev_tx,
                        reason=payload.reason.strip()[:240],
                        idempotency_key=None,
                        recorded_by_user_id=user_id,
                        created_at=now_str,
                    )
                )
                src_sale = src_sales[alloc.source_sale_id]
                src_sale.credit_retained_advance_paise += restore
                src_sale.updated_at = now_str
                sale.advance_applied_paise -= restore
                sale.credit_reversed_paise += restore
                sale_ret.advance_restored_paise += restore

    sale.returned_total_paise += returned_total_paise
    sale.updated_at = now_str

    if payload.idempotency_key:
        ledger_repo.create_idempotency_key(
            db,
            store_id=store_id,
            key=f"saleret:{payload.idempotency_key}",
            payload_hash=digest,
            transaction_id=sale_ret.id,
            saved_at=now_str,
        )

    db.flush()
    return (
        {
            "return": serialize_sale_return(db, store_id, sale_ret),
            "refunds": [sales_service.serialize_refund(r) for r in created_refunds],
            "sale": sales_service.serialize_sale(db, store_id, sale),
        },
        False,
    )
