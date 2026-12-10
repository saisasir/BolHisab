"""Store-scoped POS billing, checkout, credit collection, reversal, and refund services."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.database import iso_ist
from app.core.money import normalise_amount, paise_to_decimal, paise_to_float, to_paise
from app.core.quantity import (
    calculate_line_cost_paise,
    milli_to_float,
    normalise_qty,
    to_milli,
)
from app.models.inventory import Product
from app.models.ledger import Customer
from app.models.sales import Sale, SaleItem, SalePayment, SaleRefund
from app.models.store import Store, User
from app.repositories import customer_repo, household_repo, inventory_repo, ledger_repo, sales_repo
from app.schemas.sales import (
    ReturnConditionIn,
    SaleCreate,
    SalePaymentCollectionIn,
    SaleRefundRequest,
    SaleReverseRequest,
)
from app.services import catalogue_service, inventory_service, ledger_service
from app.services.ledger_service import (
    CustomerNotFound,
    HouseholdNotFound,
    MemberPermissionDenied,
    SaveRequest,
)

MAX_DISCOUNT_PERCENT = 20


class SaleNotFound(Exception):
    """Raised when a sale does not exist in the active store."""


class PaymentNotFound(Exception):
    """Raised when a sale payment does not exist in the active store."""


class RefundNotFound(Exception):
    """Raised when a refund record does not exist in the active store."""


class SaleIdempotencyConflict(Exception):
    """Raised when an idempotency key is reused with a different payload."""


class SaleAlreadyReversed(Exception):
    """Raised when attempting to reverse or mutate an already reversed sale."""


class SaleAlreadyPartiallyReturned(Exception):
    """Raised when attempting full-sale reversal after one or more partial returns exist."""


class SaleReturnNotFound(Exception):
    """Raised when a sale return record does not exist in the active store."""


class RefundStateConflict(Exception):
    """Raised when a refund transition or state violates lifecycle rules."""


class PermissionDeniedError(Exception):
    """Raised when the user's store role forbids discount, price override, or reversal."""


class SaleValidationError(Exception):
    """Raised for domain validation failures (stock, amounts, payment allocation)."""


def _acquire_write_lock(db: Session) -> None:
    """Acquire an explicit SQLite BEGIN IMMEDIATE lock before sale/stock reads or writes."""
    bind = db.get_bind()
    if bind.dialect.name != "sqlite":
        return
    if db.dirty or db.new or db.deleted or db.in_transaction():
        db.commit()
    db.execute(text("BEGIN IMMEDIATE"))


def _require_service_role(role: str, allowed: tuple[str, ...], action_desc: str) -> None:
    if role not in allowed:
        raise PermissionDeniedError(
            f"Role '{role or 'unknown'}' is not permitted to {action_desc}."
        )


def _canonical_hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _create_payload_hash(payload: SaleCreate) -> str:
    data: dict[str, Any] = {
        "customer_id": payload.customer_id,
        "household_id": payload.household_id,
        "purchased_by_customer_id": payload.purchased_by_customer_id,
        "paid_by_customer_id": payload.paid_by_customer_id,
        "discount": str(normalise_amount(payload.discount)),
        "notes": payload.notes.strip(),
        "items": [
            {
                "product_id": i.product_id,
                "quantity": str(normalise_qty(i.quantity)),
                "unit_id": i.unit_id,
                "unit_selling_price": (
                    str(normalise_amount(i.unit_selling_price))
                    if i.unit_selling_price is not None
                    else None
                ),
                "line_discount": str(normalise_amount(i.line_discount)),
            }
            for i in payload.items
        ],
        "payments": [
            {
                "method": p.method,
                "amount": str(normalise_amount(p.amount)),
                "reference_no": (p.reference_no or "").strip() or None,
            }
            for p in payload.payments
        ],
    }
    if payload.advance_allocations:
        data["advance_allocations"] = [
            {
                "source_sale_id": a.source_sale_id,
                "amount": str(normalise_amount(a.amount)),
            }
            for a in payload.advance_allocations
        ]
    return _canonical_hash(data)


def _collection_payload_hash(sale_id: int, payload: SalePaymentCollectionIn) -> str:
    return _canonical_hash(
        {
            "sale_id": sale_id,
            "method": payload.method,
            "amount": str(normalise_amount(payload.amount)),
            "paid_by_customer_id": payload.paid_by_customer_id,
            "reference_no": (payload.reference_no or "").strip() or None,
        }
    )


def _reverse_payload_hash(sale_id: int, payload: SaleReverseRequest) -> str:
    return _canonical_hash(
        {
            "sale_id": sale_id,
            "reason": payload.reason.strip(),
            "outcome": payload.outcome,
            "collection_refund_method": payload.collection_refund_method,
            "return_conditions": sorted(
                [
                    {
                        "sale_item_id": rc.sale_item_id,
                        "condition": rc.condition,
                        "reason": rc.reason.strip(),
                    }
                    for rc in payload.return_conditions
                ],
                key=lambda x: int(x["sale_item_id"]),
            ),
        }
    )


def _refund_payload_hash(sale_id: int, payload: SaleRefundRequest, resolved_method: str) -> str:
    return _canonical_hash(
        {
            "sale_id": sale_id,
            "payment_id": payload.payment_id,
            "amount": str(normalise_amount(payload.amount)),
            "method": resolved_method,
            "reason": payload.reason.strip(),
        }
    )


def _resolve_sale_attribution(
    db: Session,
    *,
    store_id: int,
    customer_id: int | None,
    household_id: int | None,
    purchased_by_customer_id: int | None,
    paid_by_customer_id: int | None,
) -> tuple[int | None, int | None, int | None, int | None]:
    """Validate store-scoped customer, household, purchaser, and payer attribution."""
    resolved_cust_id = customer_id
    resolved_hh_id = household_id

    if resolved_hh_id is not None:
        hh = household_repo.get_household(db, store_id, resolved_hh_id)
        if hh is None or hh.status != "active":
            raise HouseholdNotFound(str(resolved_hh_id))
        primary = customer_repo.get_by_id(db, store_id, hh.primary_customer_id)
        if primary is None:
            raise CustomerNotFound(str(hh.primary_customer_id))
        if primary.status != "active":
            raise SaleValidationError(
                f"Primary account holder '{primary.name}' is inactive. Reactivate first."
            )
        if resolved_cust_id is not None and resolved_cust_id != primary.id:
            raise SaleValidationError(
                "Account customer_id must match the household's primary account holder."
            )
        resolved_cust_id = primary.id
    elif resolved_cust_id is not None:
        cust = customer_repo.get_by_id(db, store_id, resolved_cust_id)
        if cust is None:
            raise CustomerNotFound(str(resolved_cust_id))
        if cust.status != "active":
            raise SaleValidationError(
                f"Customer '{cust.name}' is inactive. Reactivate the account first."
            )
        if cust.account_type == "household":
            hh = household_repo.get_household_by_primary_customer(db, store_id, cust.id)
            if hh is not None and hh.status == "active":
                resolved_hh_id = hh.id

    if purchased_by_customer_id is not None:
        purchaser = customer_repo.get_by_id(db, store_id, purchased_by_customer_id)
        if purchaser is None:
            raise CustomerNotFound(str(purchased_by_customer_id))
        if purchaser.status != "active":
            raise MemberPermissionDenied(f"Customer '{purchaser.name}' is inactive.")
        if resolved_hh_id is not None:
            member = household_repo.get_member_by_customer(
                db, store_id, resolved_hh_id, purchased_by_customer_id
            )
            if member is None or member.status != "active" or not member.can_make_purchases:
                raise MemberPermissionDenied(
                    f"Customer '{purchaser.name}' is not authorized to purchase for this household."
                )

    if paid_by_customer_id is not None:
        payer = customer_repo.get_by_id(db, store_id, paid_by_customer_id)
        if payer is None:
            raise CustomerNotFound(str(paid_by_customer_id))
        if payer.status != "active":
            raise MemberPermissionDenied(f"Customer '{payer.name}' is inactive.")
        if resolved_hh_id is not None:
            member = household_repo.get_member_by_customer(
                db, store_id, resolved_hh_id, paid_by_customer_id
            )
            if member is None or member.status != "active" or not member.can_make_payments:
                raise MemberPermissionDenied(
                    f"Customer '{payer.name}' is not authorized to pay for this household."
                )

    return resolved_cust_id, resolved_hh_id, purchased_by_customer_id, paid_by_customer_id


def _lookup_names(
    db: Session,
    store_id: int,
    *,
    customer_id: int | None,
    household_id: int | None,
    purchased_by_id: int | None,
    paid_by_id: int | None,
    user_id: int | None,
) -> dict[str, str | None]:
    cust_ids = {
        cid for cid in (customer_id, purchased_by_id, paid_by_id) if cid is not None
    }
    cust_map: dict[int, str] = {}
    if cust_ids:
        rows = db.execute(
            select(Customer.id, Customer.name).where(
                Customer.store_id == store_id, Customer.id.in_(cust_ids)
            )
        ).all()
        cust_map = {int(r[0]): str(r[1]) for r in rows}

    hh_name: str | None = None
    if household_id is not None:
        hh = household_repo.get_household(db, store_id, household_id)
        hh_name = hh.household_name if hh else None

    user_name: str | None = None
    if user_id is not None:
        u = db.execute(select(User.name).where(User.id == user_id)).scalar_one_or_none()
        user_name = str(u) if u else None

    return {
        "customer_name": cust_map.get(customer_id) if customer_id else None,
        "household_name": hh_name,
        "purchased_by_name": cust_map.get(purchased_by_id) if purchased_by_id else None,
        "paid_by_name": cust_map.get(paid_by_id) if paid_by_id else None,
        "recorded_by_name": user_name,
    }


def serialize_payment(
    db: Session, store_id: int, payment: SalePayment
) -> dict[str, Any]:
    if payment.payment_type in ("initial", "collection"):
        reserved = sales_repo.sum_reserved_refunds_paise(db, store_id, payment.id)
        processed = sales_repo.sum_processed_refunds_paise(db, store_id, payment.id)
        available = max(0, payment.amount_paise - reserved)
    else:
        reserved = 0
        processed = 0
        available = 0
    return {
        "id": payment.id,
        "store_id": payment.store_id,
        "sale_id": payment.sale_id,
        "payment_type": payment.payment_type,
        "method": payment.method,
        "amount_paise": payment.amount_paise,
        "amount": paise_to_float(payment.amount_paise),
        "reference_no": payment.reference_no,
        "original_payment_id": payment.original_payment_id,
        "ledger_transaction_id": payment.ledger_transaction_id,
        "idempotency_key": payment.idempotency_key,
        "reserved_refund_paise": reserved,
        "processed_refund_paise": processed,
        "available_refundable_paise": available,
        "available_refundable": paise_to_float(available),
        "recorded_by_user_id": payment.recorded_by_user_id,
        "created_at": payment.created_at,
    }


def serialize_refund(refund: SaleRefund) -> dict[str, Any]:
    return {
        "id": refund.id,
        "store_id": refund.store_id,
        "sale_id": refund.sale_id,
        "payment_id": refund.payment_id,
        "audit_payment_id": refund.audit_payment_id,
        "sale_return_id": refund.sale_return_id,
        "method": refund.method,
        "source_payment_method": refund.source_payment_method,
        "consumes_retained_advance": bool(refund.consumes_retained_advance),
        "amount_paise": refund.amount_paise,
        "amount": paise_to_float(refund.amount_paise),
        "reason": refund.reason,
        "status": refund.status,
        "failure_reason": refund.failure_reason,
        "initiated_by_user_id": refund.initiated_by_user_id,
        "processed_by_user_id": refund.processed_by_user_id,
        "processed_at": refund.processed_at,
        "created_at": refund.created_at,
        "updated_at": refund.updated_at,
    }


def serialize_sale(db: Session, store_id: int, sale: Sale) -> dict[str, Any]:
    names = _lookup_names(
        db,
        store_id,
        customer_id=sale.customer_id,
        household_id=sale.household_id,
        purchased_by_id=sale.purchased_by_customer_id,
        paid_by_id=sale.paid_by_customer_id,
        user_id=sale.recorded_by_user_id,
    )
    items_raw = sales_repo.list_sale_items(db, store_id, sale.id)
    payments_raw = sales_repo.list_sale_payments(db, store_id, sale.id)
    refunds_raw = sales_repo.list_sale_refunds(db, store_id, sale.id)
    returns_raw = sales_repo.list_sale_returns(db, store_id, sale.id)
    return_items_raw = sales_repo.list_sale_return_items(db, store_id, sale.id)
    allocs_in_raw = sales_repo.list_advance_allocations_for_dest(db, store_id, sale.id)
    allocs_out_raw = sales_repo.list_advance_allocations_for_source(db, store_id, sale.id)

    returned_qty_by_item: dict[int, int] = defaultdict(int)
    for ri in return_items_raw:
        returned_qty_by_item[ri.sale_item_id] += ri.quantity_milli

    items_out = [
        {
            "id": item.id,
            "product_id": item.product_id,
            "unit_id": item.unit_id,
            "unit_code": unit.code if unit else "",
            "product_name_snapshot": item.product_name_snapshot,
            "product_code_snapshot": item.product_code_snapshot,
            "unit_name_snapshot": item.unit_name_snapshot,
            "quantity_milli": item.quantity_milli,
            "quantity": milli_to_float(item.quantity_milli),
            "quantity_base_milli": item.quantity_base_milli,
            "quantity_base": milli_to_float(item.quantity_base_milli),
            "returned_quantity_milli": returned_qty_by_item[item.id],
            "returned_quantity": milli_to_float(returned_qty_by_item[item.id]),
            "remaining_quantity_milli": max(0, item.quantity_milli - returned_qty_by_item[item.id]),
            "remaining_quantity": milli_to_float(
                max(0, item.quantity_milli - returned_qty_by_item[item.id])
            ),
            "unit_selling_price_paise": item.unit_selling_price_paise,
            "unit_selling_price": paise_to_float(item.unit_selling_price_paise),
            "unit_purchase_price_paise": item.unit_purchase_price_paise,
            "line_discount_paise": item.line_discount_paise,
            "line_discount": paise_to_float(item.line_discount_paise),
            "line_total_paise": item.line_total_paise,
            "line_total": paise_to_float(item.line_total_paise),
            "stock_movement_id": item.stock_movement_id,
            "stock_movement_reference": mov.reference_id if mov else None,
        }
        for item, unit, mov in items_raw
    ]

    payments_out = [serialize_payment(db, store_id, p) for p in payments_raw]
    refunds_out = [serialize_refund(r) for r in refunds_raw]

    gross_initial_paise = sum(
        p.amount_paise for p in payments_raw if p.payment_type == "initial"
    )
    gross_collection_paise = sum(
        p.amount_paise for p in payments_raw if p.payment_type == "collection"
    )
    completed_refunds_paise = sum(
        -p.amount_paise for p in payments_raw if p.payment_type == "refund_audit"
    )
    pending_refunds_paise = sum(r.amount_paise for r in refunds_raw if r.status == "pending")
    failed_refunds_paise = sum(r.amount_paise for r in refunds_raw if r.status == "failed")
    cancelled_refunds_paise = sum(r.amount_paise for r in refunds_raw if r.status == "cancelled")
    net_completed_payments_paise = sum(p.amount_paise for p in payments_raw)

    reversal_ref: str | None = None
    if sale.reversed_by_sale_id is not None:
        rev_sale = sales_repo.get_sale(db, store_id, sale.reversed_by_sale_id)
        reversal_ref = rev_sale.reference_id if rev_sale else None

    net_pos = sale.net_credit_position_paise
    outstanding_paise = sale.outstanding_credit_paise
    advance_paise = sale.sale_advance_paise
    total_rem_milli = sum(
        max(0, item.quantity_milli - returned_qty_by_item[item.id]) for item, _u, _m in items_raw
    )
    total_ret_milli = sum(returned_qty_by_item[item.id] for item, _u, _m in items_raw)
    return_state = (
        "none"
        if total_ret_milli == 0
        else (
            "fully_returned"
            if total_rem_milli == 0 and sale.returned_total_paise >= sale.total_paise
            else "partially_returned"
        )
    )
    from app.services import partial_returns_service

    returns_out = [
        partial_returns_service.serialize_sale_return(db, store_id, r) for r in returns_raw
    ]
    allocs_in_out = [
        partial_returns_service.serialize_advance_allocation(a) for a in allocs_in_raw
    ]
    allocs_out_out = [
        partial_returns_service.serialize_advance_allocation(a) for a in allocs_out_raw
    ]

    return {
        "id": sale.id,
        "reference_id": sale.reference_id,
        "store_id": sale.store_id,
        "customer_id": sale.customer_id,
        "customer_name": names["customer_name"],
        "household_id": sale.household_id,
        "household_name": names["household_name"],
        "purchased_by_customer_id": sale.purchased_by_customer_id,
        "purchased_by_name": names["purchased_by_name"],
        "paid_by_customer_id": sale.paid_by_customer_id,
        "paid_by_name": names["paid_by_name"],
        "status": sale.status,
        "is_reversed": bool(sale.is_reversed),
        "reverses_sale_id": sale.reverses_sale_id,
        "reversed_by_sale_id": sale.reversed_by_sale_id,
        "reversed_by_reference_id": reversal_ref,
        "reversal_outcome": sale.reversal_outcome,
        "subtotal_paise": sale.subtotal_paise,
        "subtotal": paise_to_float(sale.subtotal_paise),
        "discount_paise": sale.discount_paise,
        "discount": paise_to_float(sale.discount_paise),
        "tax_paise": sale.tax_paise,
        "tax": paise_to_float(sale.tax_paise),
        "total_paise": sale.total_paise,
        "total": paise_to_float(sale.total_paise),
        "initial_paid_paise": sale.initial_paid_paise,
        "initial_paid": paise_to_float(sale.initial_paid_paise),
        "original_credit_paise": sale.original_credit_paise,
        "original_credit": paise_to_float(sale.original_credit_paise),
        "credit_collected_paise": sale.credit_collected_paise,
        "credit_collected": paise_to_float(sale.credit_collected_paise),
        "credit_reversed_paise": sale.credit_reversed_paise,
        "credit_reversed": paise_to_float(sale.credit_reversed_paise),
        "credit_retained_advance_paise": sale.credit_retained_advance_paise,
        "credit_retained_advance": paise_to_float(sale.credit_retained_advance_paise),
        "credit_refunded_paise": sale.credit_refunded_paise,
        "credit_refunded": paise_to_float(sale.credit_refunded_paise),
        "returned_total_paise": sale.returned_total_paise,
        "returned_total": paise_to_float(sale.returned_total_paise),
        "advance_applied_paise": sale.advance_applied_paise,
        "advance_applied": paise_to_float(sale.advance_applied_paise),
        "has_returns": len(returns_raw) > 0,
        "return_count": len(returns_raw),
        "return_state": return_state,
        "has_pending_refund": pending_refunds_paise > 0,
        "has_failed_refund": failed_refunds_paise > 0,
        "net_credit_position_paise": net_pos,
        "outstanding_credit_paise": outstanding_paise,
        "outstanding_credit": paise_to_float(outstanding_paise),
        "sale_advance_paise": advance_paise,
        "sale_advance": paise_to_float(advance_paise),
        "credit_transaction_id": sale.credit_transaction_id,
        "notes": sale.notes,
        "recorded_by_user_id": sale.recorded_by_user_id,
        "recorded_by_name": names["recorded_by_name"],
        "created_at": sale.created_at,
        "updated_at": sale.updated_at,
        "payment_summary": {
            "gross_initial_paise": gross_initial_paise,
            "gross_initial": paise_to_float(gross_initial_paise),
            "gross_collection_paise": gross_collection_paise,
            "gross_collection": paise_to_float(gross_collection_paise),
            "completed_refunds_paise": completed_refunds_paise,
            "completed_refunds": paise_to_float(completed_refunds_paise),
            "pending_refunds_paise": pending_refunds_paise,
            "pending_refunds": paise_to_float(pending_refunds_paise),
            "failed_refunds_paise": failed_refunds_paise,
            "failed_refunds": paise_to_float(failed_refunds_paise),
            "cancelled_refunds_paise": cancelled_refunds_paise,
            "cancelled_refunds": paise_to_float(cancelled_refunds_paise),
            "net_completed_payments_paise": net_completed_payments_paise,
            "net_completed_payments": paise_to_float(net_completed_payments_paise),
        },
        "items": items_out,
        "payments": payments_out,
        "refunds": refunds_out,
        "returns": returns_out,
        "advance_allocations_in": allocs_in_out,
        "advance_allocations_out": allocs_out_out,
    }


def _serialize_sale_list_row(row: dict[str, Any]) -> dict[str, Any]:
    sale: Sale = row["sale"]
    return {
        "id": sale.id,
        "reference_id": sale.reference_id,
        "customer_id": sale.customer_id,
        "customer_name": row["customer_name"],
        "household_id": sale.household_id,
        "household_name": row["household_name"],
        "status": sale.status,
        "is_reversed": bool(sale.is_reversed),
        "reversal_outcome": sale.reversal_outcome,
        "subtotal_paise": sale.subtotal_paise,
        "discount_paise": sale.discount_paise,
        "tax_paise": sale.tax_paise,
        "total_paise": sale.total_paise,
        "total": paise_to_float(sale.total_paise),
        "initial_paid_paise": sale.initial_paid_paise,
        "initial_paid": paise_to_float(sale.initial_paid_paise),
        "original_credit_paise": sale.original_credit_paise,
        "original_credit": paise_to_float(sale.original_credit_paise),
        "credit_collected_paise": sale.credit_collected_paise,
        "credit_collected": paise_to_float(sale.credit_collected_paise),
        "credit_reversed_paise": sale.credit_reversed_paise,
        "credit_reversed": paise_to_float(sale.credit_reversed_paise),
        "credit_retained_advance_paise": sale.credit_retained_advance_paise,
        "credit_retained_advance": paise_to_float(sale.credit_retained_advance_paise),
        "credit_refunded_paise": sale.credit_refunded_paise,
        "credit_refunded": paise_to_float(sale.credit_refunded_paise),
        "returned_total_paise": sale.returned_total_paise,
        "returned_total": paise_to_float(sale.returned_total_paise),
        "advance_applied_paise": sale.advance_applied_paise,
        "advance_applied": paise_to_float(sale.advance_applied_paise),
        "has_returns": sale.returned_total_paise > 0,
        "outstanding_credit_paise": sale.outstanding_credit_paise,
        "outstanding_credit": paise_to_float(sale.outstanding_credit_paise),
        "sale_advance_paise": sale.sale_advance_paise,
        "sale_advance": paise_to_float(sale.sale_advance_paise),
        "net_completed_payments_paise": int(row["net_completed_payments_paise"]),
        "net_completed_payments": paise_to_float(int(row["net_completed_payments_paise"])),
        "recorded_by_user_id": sale.recorded_by_user_id,
        "recorded_by_name": row["recorded_by_name"],
        "created_at": sale.created_at,
    }


def list_sales(
    db: Session,
    *,
    store_id: int,
    q: str = "",
    customer_id: int | None = None,
    household_id: int | None = None,
    status: str | None = None,
    payment_method: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    min_amount: Decimal | None = None,
    max_amount: Decimal | None = None,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    rows, total = sales_repo.list_sales(
        db,
        store_id,
        q=q,
        customer_id=customer_id,
        household_id=household_id,
        status=status,
        payment_method=payment_method,
        start_date=start_date,
        end_date=end_date,
        min_amount_paise=to_paise(min_amount) if min_amount is not None else None,
        max_amount_paise=to_paise(max_amount) if max_amount is not None else None,
        page=page,
        page_size=page_size,
    )
    return {
        "items": [_serialize_sale_list_row(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def get_sale_detail(db: Session, *, store_id: int, sale_id: int) -> dict[str, Any]:
    sale = sales_repo.get_sale(db, store_id, sale_id)
    if sale is None:
        raise SaleNotFound(str(sale_id))
    return serialize_sale(db, store_id, sale)


def get_sale_receipt(db: Session, *, store_id: int, sale_id: int) -> dict[str, Any]:
    sale = sales_repo.get_sale(db, store_id, sale_id)
    if sale is None:
        raise SaleNotFound(str(sale_id))
    store_row = db.execute(select(Store).where(Store.id == store_id)).scalar_one_or_none()
    if store_row is None:
        raise SaleNotFound(str(sale_id))
    return {
        "store": {
            "id": store_row.id,
            "name": store_row.name,
            "owner_name": store_row.owner_name,
            "phone": store_row.phone,
            "address": store_row.address,
            "gstin": store_row.gstin,
            "upi_vpa": store_row.upi_vpa,
        },
        "sale": serialize_sale(db, store_id, sale),
    }


def create_sale(
    db: Session,
    *,
    store_id: int,
    user_id: int | None,
    role: str,
    payload: SaleCreate,
    now: datetime,
) -> tuple[dict[str, Any], bool]:
    """Atomically create a POS sale, deduct inventory, record initial payments, and post credit."""
    digest = _create_payload_hash(payload)
    _acquire_write_lock(db)

    if payload.idempotency_key:
        prior = sales_repo.get_sale_by_idempotency_key(db, store_id, payload.idempotency_key)
        if prior is not None:
            if prior.payload_hash != digest:
                raise SaleIdempotencyConflict(payload.idempotency_key)
            return serialize_sale(db, store_id, prior), True

    bill_discount_paise = to_paise(payload.discount)
    if bill_discount_paise > 0 and role not in ("owner", "manager"):
        raise PermissionDeniedError("Only owners and managers may apply bill-level discounts.")
    if any(to_paise(i.line_discount) > 0 for i in payload.items) and role not in (
        "owner",
        "manager",
    ):
        raise PermissionDeniedError("Only owners and managers may apply line-level discounts.")
    if any(i.unit_selling_price is not None for i in payload.items) and role != "owner":
        raise PermissionDeniedError("Only owners may override product selling prices.")

    # Resolve customer/household attribution read-only before acquiring any locks.
    resolved_cust_id, resolved_hh_id, purchased_by_id, paid_by_id = _resolve_sale_attribution(
        db,
        store_id=store_id,
        customer_id=payload.customer_id,
        household_id=payload.household_id,
        purchased_by_customer_id=payload.purchased_by_customer_id,
        paid_by_customer_id=payload.paid_by_customer_id,
    )

    # Frozen lock order: Customer -> Sale (asc source IDs) -> SaleRefund (asc) -> Product (asc).
    if resolved_cust_id is not None:
        sales_repo.get_customer_for_update(db, store_id, resolved_cust_id)

    prelocked_sources: dict[int, Sale] = {}
    prelocked_refunds_by_sale: dict[int, list[SaleRefund]] = {}
    if payload.advance_allocations:
        if resolved_cust_id is None:
            raise SaleValidationError(
                "A customer or household account is required when applying advance allocations."
            )
        adv_source_ids = [a.source_sale_id for a in payload.advance_allocations]
        if len(set(adv_source_ids)) != len(adv_source_ids):
            raise SaleValidationError("Duplicate source_sale_id in advance_allocations.")
        sorted_adv_ids = sorted(adv_source_ids)
        prelocked_sources = sales_repo.get_sales_by_ids(
            db, store_id, sorted_adv_ids, for_update=True
        )
        prelocked_refunds_by_sale = {
            sid: sales_repo.list_sale_refunds_locked(db, store_id, sid, for_update=True)
            for sid in sorted_adv_ids
        }

    product_ids = sorted({i.product_id for i in payload.items})
    products_by_id = sales_repo.get_products_by_ids(
        db, store_id, product_ids, for_update=True
    )

    required_by_product: dict[int, int] = defaultdict(int)
    resolved_lines: list[dict[str, Any]] = []
    subtotal_paise = 0
    total_gross_paise = 0
    total_line_discount_paise = 0

    for item in payload.items:
        prod = products_by_id.get(item.product_id)
        if prod is None:
            raise catalogue_service.ProductNotFound(str(item.product_id))
        if prod.status != "active":
            raise inventory_service.InactiveProductError(
                f"Product '{prod.name}' is inactive and cannot be billed."
            )

        qty_milli = to_milli(item.quantity)
        used_unit_id = item.unit_id or prod.primary_unit_id
        base_milli, used_unit, _ = catalogue_service.convert_to_primary_milli(
            db,
            store_id=store_id,
            product=prod,
            quantity_milli=qty_milli,
            from_unit_id=used_unit_id,
        )
        required_by_product[prod.id] += base_milli

        if item.unit_selling_price is not None:
            unit_sell_paise = to_paise(item.unit_selling_price)
            line_gross_paise = calculate_line_cost_paise(qty_milli, unit_sell_paise)
            min_line_cost_paise = calculate_line_cost_paise(base_milli, prod.purchase_price_paise)
            if (
                used_unit.id == prod.primary_unit_id and unit_sell_paise < prod.purchase_price_paise
            ) or line_gross_paise < min_line_cost_paise:
                raise SaleValidationError(
                    f"Overridden price for '{prod.name}' cannot be below purchase price."
                )
        else:
            # Round once at the line-total boundary from exact base-unit ratio to avoid
            # intermediate sub-paise rounding drift on alternate units (e.g., 1.5 paise/g).
            line_gross_paise = calculate_line_cost_paise(base_milli, prod.selling_price_paise)
            unit_sell_paise = (
                int(
                    (
                        Decimal(prod.selling_price_paise) * Decimal(base_milli) / Decimal(qty_milli)
                    ).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
                )
                if used_unit.id != prod.primary_unit_id and qty_milli > 0
                else prod.selling_price_paise
            )
        line_disc_paise = to_paise(item.line_discount)
        if line_disc_paise > line_gross_paise:
            raise SaleValidationError(
                f"Line discount for '{prod.name}' cannot exceed line total."
            )
        line_total_paise = line_gross_paise - line_disc_paise
        total_gross_paise += line_gross_paise
        total_line_discount_paise += line_disc_paise
        subtotal_paise += line_total_paise

        resolved_lines.append(
            {
                "product": prod,
                "unit": used_unit,
                "qty_milli": qty_milli,
                "base_milli": base_milli,
                "unit_sell_paise": unit_sell_paise,
                "line_discount_paise": line_disc_paise,
                "line_total_paise": line_total_paise,
            }
        )

    for pid, required_milli in required_by_product.items():
        available_milli = inventory_repo.sum_product_movements_milli(db, store_id, pid)
        if available_milli < required_milli:
            p_name = products_by_id[pid].name
            raise inventory_service.InsufficientStockError(
                f"Insufficient stock for '{p_name}': available {milli_to_float(available_milli)}, "
                f"requested {milli_to_float(required_milli)}."
            )

    if bill_discount_paise > subtotal_paise:
        raise SaleValidationError("Bill discount cannot exceed subtotal.")
    max_total_discount_paise = (total_gross_paise * MAX_DISCOUNT_PERCENT) // 100
    if (total_line_discount_paise + bill_discount_paise) > max_total_discount_paise:
        raise SaleValidationError(
            f"Combined discounts cannot exceed {MAX_DISCOUNT_PERCENT}% of gross total."
        )

    tax_paise = 0
    total_paise = subtotal_paise - bill_discount_paise + tax_paise
    initial_paid_paise = sum(to_paise(p.amount) for p in payload.payments)
    original_credit_paise = total_paise - initial_paid_paise
    if original_credit_paise < 0:
        raise SaleValidationError("Initial payments cannot exceed total bill amount.")

    if original_credit_paise > 0 and resolved_cust_id is None and resolved_hh_id is None:
        raise SaleValidationError("A customer or household account is required for credit sales.")

    now_str = iso_ist(now)
    sale = Sale(
        store_id=store_id,
        reference_id="",
        customer_id=resolved_cust_id,
        household_id=resolved_hh_id,
        purchased_by_customer_id=purchased_by_id,
        paid_by_customer_id=paid_by_id,
        status="posted",
        subtotal_paise=subtotal_paise,
        discount_paise=bill_discount_paise,
        tax_paise=tax_paise,
        total_paise=total_paise,
        initial_paid_paise=initial_paid_paise,
        original_credit_paise=original_credit_paise,
        credit_collected_paise=0,
        credit_reversed_paise=0,
        credit_retained_advance_paise=0,
        credit_refunded_paise=0,
        credit_transaction_id=None,
        is_reversed=False,
        idempotency_key=payload.idempotency_key,
        payload_hash=digest,
        notes=payload.notes.strip()[:400],
        recorded_by_user_id=user_id,
        created_at=now_str,
        updated_at=now_str,
    )
    db.add(sale)
    db.flush()
    sale.reference_id = f"SAL-{sale.id:06d}"

    for line in resolved_lines:
        line_prod: Product = line["product"]
        unit = line["unit"]
        mov = inventory_repo.create_stock_movement(
            db,
            store_id=store_id,
            product_id=line_prod.id,
            movement_type="sale_stock_out",
            direction="out",
            quantity_milli=line["qty_milli"],
            unit_id=unit.id,
            quantity_base_milli=line["base_milli"],
            unit_cost_paise=line_prod.purchase_price_paise,
            stock_arrival_id=None,
            reverses_movement_id=None,
            reason=f"POS sale {sale.reference_id}",
            recorded_by_user_id=user_id,
            created_at=now_str,
        )
        sale_item = SaleItem(
            store_id=store_id,
            sale_id=sale.id,
            product_id=line_prod.id,
            unit_id=unit.id,
            quantity_milli=line["qty_milli"],
            quantity_base_milli=line["base_milli"],
            unit_selling_price_paise=line["unit_sell_paise"],
            unit_purchase_price_paise=line_prod.purchase_price_paise,
            line_discount_paise=line["line_discount_paise"],
            line_total_paise=line["line_total_paise"],
            product_name_snapshot=line_prod.name,
            product_code_snapshot=line_prod.product_code,
            unit_name_snapshot=unit.name,
            stock_movement_id=mov.id,
        )
        db.add(sale_item)

    for pid in required_by_product:
        p = products_by_id[pid]
        p.current_stock_milli = inventory_repo.sum_product_movements_milli(db, store_id, pid)
        p.updated_at = now_str

    for pay in payload.payments:
        pay_row = SalePayment(
            store_id=store_id,
            sale_id=sale.id,
            payment_type="initial",
            method=pay.method,
            amount_paise=to_paise(pay.amount),
            reference_no=(pay.reference_no or "").strip() or None,
            original_payment_id=None,
            ledger_transaction_id=None,
            idempotency_key=None,
            recorded_by_user_id=user_id,
            created_at=now_str,
        )
        db.add(pay_row)

    if original_credit_paise > 0:
        credit_res = ledger_service.save_transaction(
            db,
            store_id=store_id,
            user_id=user_id,
            req=SaveRequest(
                kind="credit",
                amount=paise_to_decimal(original_credit_paise),
                customer=None,
                note=f"POS sale {sale.reference_id}",
                customer_id=resolved_cust_id,
                household_id=resolved_hh_id,
                purchased_by_customer_id=purchased_by_id,
                paid_by_customer_id=paid_by_id,
            ),
            key=None,
            payload_hash_value=digest,
            now=now,
        )
        sale.credit_transaction_id = credit_res.transaction_id

    if payload.advance_allocations:
        if resolved_cust_id is None:
            raise SaleValidationError(
                "A customer or household account is required when applying advance allocations."
            )
        from app.services import partial_returns_service

        partial_returns_service.apply_advance_allocations_in_tx(
            db,
            store_id=store_id,
            customer_id=resolved_cust_id,
            dest_sale=sale,
            allocations=payload.advance_allocations,
            user_id=user_id,
            idempotency_key=None,
            payload_hash_value=digest,
            now=now,
            prelocked_sources=prelocked_sources,
            prelocked_refunds_by_sale=prelocked_refunds_by_sale,
            locks_already_acquired=True,
        )

    db.flush()
    return serialize_sale(db, store_id, sale), False


def collect_sale_credit(
    db: Session,
    *,
    store_id: int,
    user_id: int | None,
    role: str = "",
    sale_id: int,
    payload: SalePaymentCollectionIn,
    now: datetime,
) -> tuple[dict[str, Any], bool]:
    """Collect a payment against a posted sale's remaining credit balance."""
    _require_service_role(role, ("owner", "manager", "cashier"), "collect sale credit")
    digest = _collection_payload_hash(sale_id, payload)
    _acquire_write_lock(db)

    if payload.idempotency_key:
        scoped_key = f"salepay:{sale_id}:{payload.idempotency_key}"
        idem_row = ledger_repo.get_idempotency_key(db, store_id, scoped_key)
        if idem_row is not None:
            if idem_row.payload_hash != digest:
                raise SaleIdempotencyConflict(payload.idempotency_key)
            existing_pay = sales_repo.get_payment_by_idempotency_key(
                db, store_id, sale_id, payload.idempotency_key
            )
            sale_obj = sales_repo.get_sale(db, store_id, sale_id)
            if existing_pay is not None and sale_obj is not None:
                return (
                    {
                        "payment": serialize_payment(db, store_id, existing_pay),
                        "sale": serialize_sale(db, store_id, sale_obj),
                    },
                    True,
                )

    sale = sales_repo.get_sale(db, store_id, sale_id, for_update=True)
    if sale is None or sale.reverses_sale_id is not None:
        raise SaleNotFound(str(sale_id))
    if sale.status != "posted" or sale.is_reversed:
        raise SaleAlreadyReversed(
            f"Sale {sale.reference_id} is reversed and cannot accept credit payments."
        )

    outstanding = sale.outstanding_credit_paise
    amount_paise = to_paise(payload.amount)
    if amount_paise <= 0:
        raise SaleValidationError("Collection amount must be greater than zero.")
    if amount_paise > outstanding:
        raise SaleValidationError(
            f"Collection amount exceeds sale outstanding credit ({paise_to_decimal(outstanding)})."
        )

    effective_paid_by = payload.paid_by_customer_id
    if effective_paid_by is not None:
        _resolve_sale_attribution(
            db,
            store_id=store_id,
            customer_id=sale.customer_id,
            household_id=sale.household_id,
            purchased_by_customer_id=None,
            paid_by_customer_id=effective_paid_by,
        )

    ledger_res = ledger_service.save_transaction(
        db,
        store_id=store_id,
        user_id=user_id,
        req=SaveRequest(
            kind="payment",
            amount=payload.amount,
            customer=None,
            note=f"Credit collection for {sale.reference_id}",
            customer_id=sale.customer_id,
            household_id=sale.household_id,
            paid_by_customer_id=effective_paid_by or sale.paid_by_customer_id,
        ),
        key=None,
        payload_hash_value=digest,
        now=now,
    )

    now_str = iso_ist(now)
    payment = SalePayment(
        store_id=store_id,
        sale_id=sale.id,
        payment_type="collection",
        method=payload.method,
        amount_paise=amount_paise,
        reference_no=(payload.reference_no or "").strip() or None,
        original_payment_id=None,
        ledger_transaction_id=ledger_res.transaction_id,
        idempotency_key=payload.idempotency_key,
        recorded_by_user_id=user_id,
        created_at=now_str,
    )
    db.add(payment)
    db.flush()

    if payload.idempotency_key:
        ledger_repo.create_idempotency_key(
            db,
            store_id=store_id,
            key=f"salepay:{sale_id}:{payload.idempotency_key}",
            payload_hash=digest,
            transaction_id=payment.id,
            saved_at=now_str,
        )

    sale.credit_collected_paise += amount_paise
    sale.updated_at = now_str
    db.flush()

    return (
        {
            "payment": serialize_payment(db, store_id, payment),
            "sale": serialize_sale(db, store_id, sale),
        },
        False,
    )


def _finalize_refund_processed(
    db: Session,
    *,
    store_id: int,
    user_id: int | None,
    sale: Sale,
    source_payment: SalePayment,
    refund: SaleRefund,
    now: datetime,
) -> SalePayment:
    """Create negative refund_audit payment and reverse collection ledger tx when applicable."""
    now_str = iso_ist(now)
    rev_tx_id: int | None = None

    if source_payment.payment_type == "collection":
        if source_payment.ledger_transaction_id is not None:
            orig_tx = ledger_repo.get_transaction(
                db, store_id, source_payment.ledger_transaction_id
            )
            if (
                orig_tx is not None
                and not orig_tx.is_reversed
                and refund.amount_paise == source_payment.amount_paise
            ):
                rev_res = ledger_service.reverse_transaction(
                    db,
                    store_id=store_id,
                    user_id=user_id,
                    tx_id=source_payment.ledger_transaction_id,
                    reason=f"Refund for {sale.reference_id}: {refund.reason}",
                    now=now,
                )
                rev_tx_id = rev_res.reversal_id
            else:
                orig_entry = (
                    ledger_repo.get_primary_ledger_entry_for_tx(db, store_id, orig_tx.id)
                    if orig_tx is not None
                    else None
                )
                rev_tx_id = ledger_service.post_partial_sale_adjustment(
                    db,
                    store_id=store_id,
                    customer_id=sale.customer_id,
                    user_id=user_id,
                    kind="credit",
                    transaction_type="payment_reversal",
                    entry_type="reversal",
                    direction="debit",
                    amount_paise=refund.amount_paise,
                    note=f"Refund for {sale.reference_id}: {refund.reason}",
                    now=now,
                    household_id=sale.household_id,
                    purchased_by_customer_id=sale.purchased_by_customer_id,
                    paid_by_customer_id=sale.paid_by_customer_id,
                    reverses_entry_id=orig_entry.id if orig_entry else None,
                )
        sale.credit_refunded_paise += refund.amount_paise
        if sale.credit_retained_advance_paise > 0:
            sale.credit_retained_advance_paise = max(
                0, sale.credit_retained_advance_paise - refund.amount_paise
            )
    elif refund.consumes_retained_advance and sale.customer_id is not None:
        rev_tx_id = ledger_service.post_partial_sale_adjustment(
            db,
            store_id=store_id,
            customer_id=sale.customer_id,
            user_id=user_id,
            kind="credit",
            transaction_type="payment_reversal",
            entry_type="reversal",
            direction="debit",
            amount_paise=refund.amount_paise,
            note=f"Advance refund for {sale.reference_id}: {refund.reason}",
            now=now,
            household_id=sale.household_id,
            purchased_by_customer_id=sale.purchased_by_customer_id,
            paid_by_customer_id=sale.paid_by_customer_id,
        )
        sale.credit_retained_advance_paise = max(
            0, sale.credit_retained_advance_paise - refund.amount_paise
        )

    audit_pay = SalePayment(
        store_id=store_id,
        sale_id=sale.id,
        payment_type="refund_audit",
        method=refund.method,
        amount_paise=-refund.amount_paise,
        reference_no=f"REF-{refund.id:06d}",
        original_payment_id=source_payment.id,
        ledger_transaction_id=rev_tx_id,
        idempotency_key=None,
        recorded_by_user_id=user_id,
        created_at=now_str,
    )
    db.add(audit_pay)
    db.flush()

    refund.status = "processed"
    refund.audit_payment_id = audit_pay.id
    refund.processed_by_user_id = user_id
    refund.processed_at = now_str
    refund.updated_at = now_str
    sale.updated_at = now_str
    db.flush()
    return audit_pay


def _create_refund_for_payment(
    db: Session,
    *,
    store_id: int,
    user_id: int | None,
    sale: Sale,
    source_payment: SalePayment,
    method: str,
    amount_paise: int,
    reason: str,
    idempotency_key: str | None,
    payload_hash_value: str | None,
    now: datetime,
    sale_return_id: int | None = None,
    source_payment_method: str | None = None,
    consumes_retained_advance: bool = False,
) -> SaleRefund:
    now_str = iso_ist(now)
    refund = SaleRefund(
        store_id=store_id,
        sale_id=sale.id,
        payment_id=source_payment.id,
        audit_payment_id=None,
        sale_return_id=sale_return_id,
        method=method,
        source_payment_method=source_payment_method or source_payment.method,
        consumes_retained_advance=consumes_retained_advance,
        amount_paise=amount_paise,
        reason=reason.strip()[:240],
        status="pending",
        failure_reason=None,
        idempotency_key=idempotency_key,
        payload_hash=payload_hash_value,
        initiated_by_user_id=user_id,
        processed_by_user_id=None,
        processed_at=None,
        created_at=now_str,
        updated_at=now_str,
    )
    db.add(refund)
    db.flush()

    if method == "cash":
        _finalize_refund_processed(
            db,
            store_id=store_id,
            user_id=user_id,
            sale=sale,
            source_payment=source_payment,
            refund=refund,
            now=now,
        )
    return refund


def reverse_sale(
    db: Session,
    *,
    store_id: int,
    user_id: int | None,
    role: str = "",
    sale_id: int,
    payload: SaleReverseRequest,
    now: datetime,
) -> tuple[dict[str, Any], bool]:
    """Atomically execute a full sale reversal with explicit outcome and return conditions."""
    _require_service_role(role, ("owner", "manager"), "reverse a sale")
    digest = _reverse_payload_hash(sale_id, payload)
    _acquire_write_lock(db)

    if payload.idempotency_key:
        scoped_key = f"salerev:{payload.idempotency_key}"
        idem_row = ledger_repo.get_idempotency_key(db, store_id, scoped_key)
        if idem_row is not None:
            if idem_row.payload_hash != digest:
                raise SaleIdempotencyConflict(payload.idempotency_key)
            existing_sale = sales_repo.get_sale(db, store_id, sale_id)
            if existing_sale is not None:
                return serialize_sale(db, store_id, existing_sale), True

    sale = sales_repo.get_sale(db, store_id, sale_id, for_update=True)
    if sale is None or sale.reverses_sale_id is not None:
        raise SaleNotFound(str(sale_id))
    if sale.status != "posted" or sale.is_reversed:
        raise SaleAlreadyReversed(f"Sale {sale.reference_id} has already been reversed.")
    if sales_repo.count_sale_returns(db, store_id, sale.id) > 0:
        raise SaleAlreadyPartiallyReturned(
            f"Sale {sale.reference_id} already has partial returns; return remaining items "
            "via partial returns."
        )

    item_rows = sales_repo.list_sale_items(db, store_id, sale.id)
    sale_item_ids = {item.id for item, _unit, _mov in item_rows}
    cond_map: dict[int, ReturnConditionIn] = {}
    for rc in payload.return_conditions:
        if rc.sale_item_id not in sale_item_ids:
            raise SaleValidationError(
                f"sale_item_id {rc.sale_item_id} does not belong to sale {sale.reference_id}."
            )
        if rc.sale_item_id in cond_map:
            raise SaleValidationError(
                f"Duplicate return_condition for sale_item_id {rc.sale_item_id}."
            )
        cond_map[rc.sale_item_id] = rc

    collected_payments = sales_repo.list_sale_payments(
        db, store_id, sale.id, payment_type="collection"
    )
    initial_payments = sales_repo.list_sale_payments(
        db, store_id, sale.id, payment_type="initial"
    )

    if payload.outcome == "advance":
        refunds_all = sales_repo.list_sale_refunds(db, store_id, sale.id)
        coll_ids = {p.id for p in collected_payments}
        active_coll_refunds = [
            r for r in refunds_all if r.payment_id in coll_ids and r.status in ("pending", "failed")
        ]
        if active_coll_refunds:
            raise RefundStateConflict(
                "Cancel pending/failed collection refunds before reversing with outcome 'advance'."
            )

    now_str = iso_ist(now)
    touched_product_ids = sorted({item.product_id for item, _u, _m in item_rows})
    products_by_id = sales_repo.get_products_by_ids(
        db, store_id, touched_product_ids, for_update=True
    )

    # 1. Restore / write off stock per return_condition using paired movements
    for item, _unit, _mov in item_rows:
        rc = cond_map.get(
            item.id, ReturnConditionIn(sale_item_id=item.id, condition="resalable", reason="")
        )
        base_reason = f"Reversal of {sale.reference_id}: {payload.reason}"
        in_mov = inventory_repo.create_stock_movement(
            db,
            store_id=store_id,
            product_id=item.product_id,
            movement_type="sale_reversal_stock_in",
            direction="in",
            quantity_milli=item.quantity_milli,
            unit_id=item.unit_id,
            quantity_base_milli=item.quantity_base_milli,
            unit_cost_paise=item.unit_purchase_price_paise,
            stock_arrival_id=None,
            reverses_movement_id=item.stock_movement_id,
            reason=base_reason,
            return_condition=rc.condition,
            recorded_by_user_id=user_id,
            created_at=now_str,
        )
        if rc.condition != "resalable":
            out_type = (
                "damaged_stock"
                if rc.condition == "damaged"
                else ("lost_stock" if rc.condition == "expired" else "stock_adjustment_out")
            )
            cond_note = rc.reason.strip() or f"Returned {rc.condition} ({sale.reference_id})"
            inventory_repo.create_stock_movement(
                db,
                store_id=store_id,
                product_id=item.product_id,
                movement_type=out_type,
                direction="out",
                quantity_milli=item.quantity_milli,
                unit_id=item.unit_id,
                quantity_base_milli=item.quantity_base_milli,
                unit_cost_paise=item.unit_purchase_price_paise,
                stock_arrival_id=None,
                reverses_movement_id=in_mov.id,
                reason=cond_note,
                return_condition=rc.condition,
                recorded_by_user_id=user_id,
                created_at=now_str,
            )

    # 2. Reverse original credit ledger entry (creates credit_reversal)
    if sale.original_credit_paise > 0 and sale.credit_transaction_id is not None:
        ledger_service.reverse_transaction(
            db,
            store_id=store_id,
            user_id=user_id,
            tx_id=sale.credit_transaction_id,
            reason=f"Reversal of {sale.reference_id}: {payload.reason}",
            now=now,
        )
        sale.credit_reversed_paise = sale.original_credit_paise

    # 3. Collection handling according to explicit outcome ("advance" vs "refund")
    if payload.outcome == "advance":
        sale.credit_retained_advance_paise = (
            sale.credit_collected_paise - sale.credit_refunded_paise
        )
    else:
        sale.credit_retained_advance_paise = 0
        for coll_pay in collected_payments:
            reserved = sales_repo.sum_reserved_refunds_paise(db, store_id, coll_pay.id)
            available = coll_pay.amount_paise - reserved
            if available == 0:
                continue
            if available != coll_pay.amount_paise:
                raise RefundStateConflict(
                    f"Collection payment #{coll_pay.id} has partial refund reservation; "
                    "resolve first."
                )
            method = payload.collection_refund_method or coll_pay.method
            _create_refund_for_payment(
                db,
                store_id=store_id,
                user_id=user_id,
                sale=sale,
                source_payment=coll_pay,
                method=method,
                amount_paise=coll_pay.amount_paise,
                reason=f"Sale reversal ({sale.reference_id}): {payload.reason}",
                idempotency_key=None,
                payload_hash_value=None,
                now=now,
            )

    # 4. Initial actual payments -> create SaleRefund rows
    for init_pay in initial_payments:
        reserved = sales_repo.sum_reserved_refunds_paise(db, store_id, init_pay.id)
        available = init_pay.amount_paise - reserved
        if available > 0:
            _create_refund_for_payment(
                db,
                store_id=store_id,
                user_id=user_id,
                sale=sale,
                source_payment=init_pay,
                method=init_pay.method,
                amount_paise=available,
                reason=f"Sale reversal ({sale.reference_id}): {payload.reason}",
                idempotency_key=None,
                payload_hash_value=None,
                now=now,
            )

    # 5. Reversal counter-entry Sale audit record & original sale update
    rev_sale = Sale(
        store_id=store_id,
        reference_id="",
        customer_id=sale.customer_id,
        household_id=sale.household_id,
        purchased_by_customer_id=sale.purchased_by_customer_id,
        paid_by_customer_id=sale.paid_by_customer_id,
        status="reversed",
        subtotal_paise=0,
        discount_paise=0,
        tax_paise=0,
        total_paise=0,
        initial_paid_paise=0,
        original_credit_paise=0,
        credit_collected_paise=0,
        credit_reversed_paise=0,
        credit_retained_advance_paise=0,
        credit_refunded_paise=0,
        credit_transaction_id=None,
        is_reversed=True,
        reverses_sale_id=sale.id,
        reversed_by_sale_id=None,
        reversal_outcome=payload.outcome,
        idempotency_key=None,
        payload_hash=None,
        notes=f"Reversal of {sale.reference_id}: {payload.reason}".strip()[:400],
        recorded_by_user_id=user_id,
        created_at=now_str,
        updated_at=now_str,
    )
    db.add(rev_sale)
    db.flush()
    rev_sale.reference_id = f"SAL-REV-{rev_sale.id:06d}"

    sale.status = "reversed"
    sale.is_reversed = True
    sale.reversed_by_sale_id = rev_sale.id
    sale.reversal_outcome = payload.outcome
    sale.updated_at = now_str

    for pid in touched_product_ids:
        prod = products_by_id.get(pid)
        if prod is not None:
            prod.current_stock_milli = inventory_repo.sum_product_movements_milli(db, store_id, pid)
            prod.updated_at = now_str

    if payload.idempotency_key:
        ledger_repo.create_idempotency_key(
            db,
            store_id=store_id,
            key=f"salerev:{payload.idempotency_key}",
            payload_hash=digest,
            transaction_id=rev_sale.id,
            saved_at=now_str,
        )

    db.flush()
    return serialize_sale(db, store_id, sale), False


def refund_sale_payment(
    db: Session,
    *,
    store_id: int,
    user_id: int | None,
    role: str = "",
    sale_id: int,
    payload: SaleRefundRequest,
    now: datetime,
) -> tuple[dict[str, Any], bool]:
    """Create a standalone refund request for an initial or collection payment."""
    _require_service_role(role, ("owner", "manager"), "issue a refund")
    _acquire_write_lock(db)

    sale = sales_repo.get_sale(db, store_id, sale_id, for_update=True)
    if sale is None or sale.reverses_sale_id is not None:
        raise SaleNotFound(str(sale_id))

    source_payment = sales_repo.get_payment(
        db, store_id, sale_id, payload.payment_id, for_update=True
    )
    if source_payment is None:
        raise PaymentNotFound(str(payload.payment_id))
    if source_payment.payment_type not in ("initial", "collection"):
        raise SaleValidationError("Only initial or collection payments can be refunded.")

    resolved_method = payload.method or source_payment.method
    digest = _refund_payload_hash(sale_id, payload, resolved_method)

    if payload.idempotency_key:
        prior = sales_repo.get_refund_by_idempotency_key(db, store_id, payload.idempotency_key)
        if prior is not None:
            if prior.payload_hash != digest:
                raise SaleIdempotencyConflict(payload.idempotency_key)
            return (
                {
                    "refund": serialize_refund(prior),
                    "sale": serialize_sale(db, store_id, sale),
                },
                True,
            )

    amount_paise = to_paise(payload.amount)
    reserved = sales_repo.sum_reserved_refunds_paise(db, store_id, source_payment.id)
    available = source_payment.amount_paise - reserved
    if amount_paise <= 0 or amount_paise > available:
        raise SaleValidationError(
            f"Refund amount exceeds available refundable amount ({paise_to_decimal(available)})."
        )

    consumes_ret_adv = False
    if source_payment.payment_type == "collection":
        if sale.is_reversed and sale.reversal_outcome == "advance":
            raise RefundStateConflict(
                "Collection was retained as customer advance on reversal and cannot be "
                "refunded here."
            )
        if sale.returned_total_paise == 0 and amount_paise != source_payment.amount_paise:
            raise SaleValidationError(
                "Refunding a collection payment in Phase 4 requires its full payment amount."
            )
        # If this collection was previously retained (on outcome='advance' after cancelled refund),
        # move it back out of retained advance while the new refund is in-flight/processed.
        if (
            sale.is_reversed
            and sale.reversal_outcome == "refund"
            and resolved_method != "cash"
            and sale.credit_retained_advance_paise > 0
        ):
            sale.credit_retained_advance_paise = max(
                0, sale.credit_retained_advance_paise - amount_paise
            )
    elif sale.returned_total_paise > 0 and sale.customer_id is not None:
        # Guard against double-spending retained initial-payment advance already allocated out
        allocs_out = sales_repo.list_advance_allocations_for_source(db, store_id, sale.id)
        consumed_out = sum(a.remaining_applied_paise for a in allocs_out)
        if consumed_out > 0 and amount_paise > sale.credit_retained_advance_paise:
            raise RefundStateConflict(
                "Retained advance from this sale has already been allocated to another sale."
            )
        if sale.credit_retained_advance_paise >= amount_paise:
            consumes_ret_adv = True

    refund = _create_refund_for_payment(
        db,
        store_id=store_id,
        user_id=user_id,
        sale=sale,
        source_payment=source_payment,
        method=resolved_method,
        amount_paise=amount_paise,
        reason=payload.reason,
        idempotency_key=payload.idempotency_key,
        payload_hash_value=digest,
        now=now,
        consumes_retained_advance=consumes_ret_adv,
    )
    return (
        {
            "refund": serialize_refund(refund),
            "sale": serialize_sale(db, store_id, sale),
        },
        False,
    )


def confirm_sale_refund(
    db: Session,
    *,
    store_id: int,
    user_id: int | None,
    role: str = "",
    sale_id: int,
    refund_id: int,
    now: datetime,
) -> dict[str, Any]:
    """Confirm a pending UPI/card refund as processed atomically."""
    _require_service_role(role, ("owner", "manager"), "confirm a refund")
    _acquire_write_lock(db)
    sale = sales_repo.get_sale(db, store_id, sale_id, for_update=True)
    if sale is None or sale.reverses_sale_id is not None:
        raise SaleNotFound(str(sale_id))
    refund = sales_repo.get_refund(db, store_id, sale_id, refund_id, for_update=True)
    if refund is None:
        raise RefundNotFound(str(refund_id))
    if refund.status != "pending":
        raise RefundStateConflict(
            f"Refund #{refund.id} cannot be confirmed from status '{refund.status}'."
        )
    source_payment = sales_repo.get_payment(
        db, store_id, sale_id, refund.payment_id, for_update=True
    )
    if source_payment is None:
        raise PaymentNotFound(str(refund.payment_id))

    _finalize_refund_processed(
        db,
        store_id=store_id,
        user_id=user_id,
        sale=sale,
        source_payment=source_payment,
        refund=refund,
        now=now,
    )
    return {
        "refund": serialize_refund(refund),
        "sale": serialize_sale(db, store_id, sale),
    }


def fail_sale_refund(
    db: Session,
    *,
    store_id: int,
    role: str = "",
    sale_id: int,
    refund_id: int,
    failure_reason: str,
    now: datetime,
) -> dict[str, Any]:
    _require_service_role(role, ("owner", "manager"), "mark a refund as failed")
    _acquire_write_lock(db)
    sale = sales_repo.get_sale(db, store_id, sale_id, for_update=True)
    if sale is None or sale.reverses_sale_id is not None:
        raise SaleNotFound(str(sale_id))
    refund = sales_repo.get_refund(db, store_id, sale_id, refund_id, for_update=True)
    if refund is None:
        raise RefundNotFound(str(refund_id))
    if refund.status != "pending":
        raise RefundStateConflict(
            f"Refund #{refund.id} cannot be marked failed from status '{refund.status}'."
        )
    now_str = iso_ist(now)
    refund.status = "failed"
    refund.failure_reason = failure_reason.strip()[:240]
    refund.updated_at = now_str
    db.flush()
    return {
        "refund": serialize_refund(refund),
        "sale": serialize_sale(db, store_id, sale),
    }


def retry_sale_refund(
    db: Session,
    *,
    store_id: int,
    role: str = "",
    sale_id: int,
    refund_id: int,
    now: datetime,
) -> dict[str, Any]:
    _require_service_role(role, ("owner", "manager"), "retry a failed refund")
    _acquire_write_lock(db)
    sale = sales_repo.get_sale(db, store_id, sale_id, for_update=True)
    if sale is None or sale.reverses_sale_id is not None:
        raise SaleNotFound(str(sale_id))
    refund = sales_repo.get_refund(db, store_id, sale_id, refund_id, for_update=True)
    if refund is None:
        raise RefundNotFound(str(refund_id))
    if refund.status != "failed":
        raise RefundStateConflict(
            f"Only failed refunds can be retried (current status: '{refund.status}')."
        )
    now_str = iso_ist(now)
    refund.status = "pending"
    refund.failure_reason = None
    refund.updated_at = now_str
    db.flush()
    return {
        "refund": serialize_refund(refund),
        "sale": serialize_sale(db, store_id, sale),
    }


def cancel_sale_refund(
    db: Session,
    *,
    store_id: int,
    role: str = "",
    sale_id: int,
    refund_id: int,
    reason: str,
    now: datetime,
) -> dict[str, Any]:
    """Cancel pending/failed refund, releasing cap & preserving advance on reversed collections."""
    _require_service_role(role, ("owner", "manager"), "cancel a refund")
    _acquire_write_lock(db)
    sale = sales_repo.get_sale(db, store_id, sale_id, for_update=True)
    if sale is None or sale.reverses_sale_id is not None:
        raise SaleNotFound(str(sale_id))
    refund = sales_repo.get_refund(db, store_id, sale_id, refund_id, for_update=True)
    if refund is None:
        raise RefundNotFound(str(refund_id))
    if refund.status not in ("pending", "failed"):
        raise RefundStateConflict(
            f"Refund #{refund.id} cannot be cancelled from status '{refund.status}'."
        )
    source_payment = sales_repo.get_payment(
        db, store_id, sale_id, refund.payment_id, for_update=True
    )
    if source_payment is None:
        raise PaymentNotFound(str(refund.payment_id))

    now_str = iso_ist(now)
    refund.status = "cancelled"
    refund.failure_reason = reason.strip()[:240]
    refund.updated_at = now_str

    # Reversed or partial-return cancelled collection refund keeps customer advance on ledger,
    # strictly capped so repeated cancel/re-issue cycles cannot double-count retained advance.
    if source_payment.payment_type == "collection" and (
        (sale.is_reversed and sale.reversal_outcome == "refund")
        or refund.sale_return_id is not None
    ):
        allocs_out = sales_repo.list_advance_allocations_for_source(db, store_id, sale.id)
        allocated_out = sum(a.remaining_applied_paise for a in allocs_out)
        max_retainable = max(
            0, sale.credit_collected_paise - sale.credit_refunded_paise - allocated_out
        )
        sale.credit_retained_advance_paise = min(
            max_retainable, sale.credit_retained_advance_paise + refund.amount_paise
        )
        sale.updated_at = now_str

    db.flush()
    return {
        "refund": serialize_refund(refund),
        "sale": serialize_sale(db, store_id, sale),
    }
