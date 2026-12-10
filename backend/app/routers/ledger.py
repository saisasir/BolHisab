"""Store-scoped ledger, dashboard, summary, and command interpretation routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import store
from app.core.dependencies import StoreContext, get_db, get_store_context, require_roles
from app.core.money import normalise_amount, paise_to_decimal
from app.i18n import resolve_locale, translate
from app.repositories import customer_repo
from app.schemas.ledger import InterpretRequest, TransactionCreate
from app.services import catalogue_service, ledger_service
from app.services.voice_service import (
    BalanceQuery,
    Clarify,
    Draft,
    InventoryDraft,
    LowStockQuery,
    RangeError,
    ReturnDraft,
    SaleDraft,
    StockQuery,
    SummaryQuery,
    _format_inventory_draft_message,
    _format_return_draft_message,
    _format_sale_draft_message,
    draft_message,
    interpret_with_entities,
)

router = APIRouter(prefix="/api/v1", tags=["ledger"])


class ReverseRequest(BaseModel):
    reason: str = Field(default="Manual reversal", max_length=150)


def handle_list_customers(ctx: StoreContext, db: Session) -> list[dict[str, Any]]:
    return ledger_service.list_customers(db, ctx.store_id)


def handle_list_transactions(ctx: StoreContext, db: Session, limit: int) -> list[dict[str, Any]]:
    clamped = min(max(limit, 1), 100)
    return ledger_service.recent_transactions(db, ctx.store_id, clamped)


def handle_dashboard(ctx: StoreContext, db: Session) -> dict[str, float]:
    return ledger_service.dashboard(db, ctx.store_id, store.today_ist())


def handle_summary(ctx: StoreContext, db: Session) -> dict[str, Any]:
    return ledger_service.summary_payload(
        db, ctx.store_id, store.today_ist(), response_language=ctx.voice_response_language
    )


def handle_interpret(
    ctx: StoreContext, req: InterpretRequest, db: Session
) -> dict[str, Any]:
    _ = store.known_customer_names(db, ctx.store_id)
    input_lang = req.input_language or ctx.voice_input_language
    response_lang = resolve_locale(req.response_language or ctx.voice_response_language)
    result = interpret_with_entities(
        db,
        ctx.store_id,
        req.text,
        today=store.today_ist(),
        input_language=input_lang,
        response_language=response_lang,
    )

    if isinstance(result, Draft):
        payload: dict[str, Any] = {
            "action": "transaction",
            "kind": result.kind,
            "amount": float(result.amount),
            "customer": result.customer,
            "customer_id": result.customer_id,
            "household_id": result.household_id,
            "household_name": result.household_name,
            "purchased_by_customer_id": result.purchased_by_customer_id,
            "purchased_by_name": result.purchased_by_name,
            "paid_by_customer_id": result.paid_by_customer_id,
            "paid_by_name": result.paid_by_name,
            "customer_is_new": result.customer_is_new,
            "note": result.note,
            "description": result.note,
            "message": draft_message(result, response_language=response_lang),
            "response_language": response_lang,
            "requires_confirmation": True,
            "transcript": req.text,
        }
        if result.customer_id is not None:
            current = paise_to_decimal(
                customer_repo.balance_paise_for(db, ctx.store_id, result.customer_id)
            )
            payload["current_balance"] = float(current)
            if result.kind == "credit":
                payload["new_balance"] = float(current + result.amount)
            elif result.kind == "payment":
                payload["new_balance"] = float(current - result.amount)
        elif result.customer and not result.customer_is_new:
            current = ledger_service.balance_for_name(db, ctx.store_id, result.customer)
            payload["current_balance"] = float(current)
            if result.kind == "credit":
                payload["new_balance"] = float(current + result.amount)
            elif result.kind == "payment":
                payload["new_balance"] = float(current - result.amount)
        return payload

    if isinstance(result, BalanceQuery):
        return {
            "action": "balance",
            "response_language": response_lang,
            "customers": [
                {
                    "name": name,
                    "balance": float(ledger_service.balance_for_name(db, ctx.store_id, name)),
                }
                for name in result.customers
            ],
        }

    if isinstance(result, SummaryQuery):
        return {
            "action": "summary",
            "response_language": response_lang,
            **ledger_service.summary_payload(
                db, ctx.store_id, store.today_ist(), response_language=response_lang
            ),
        }

    if isinstance(result, RangeError):
        raise HTTPException(status_code=422, detail=result.message)

    if isinstance(result, ReturnDraft):
        return {
            "action": "return_draft",
            "sale_id": result.sale_id,
            "sale_reference_id": result.sale_reference_id,
            "customer_id": result.customer_id,
            "customer_name": result.customer_name,
            "items": [
                {
                    "sale_item_id": i.sale_item_id,
                    "product_id": i.product_id,
                    "product_name": i.product_name,
                    "product_code": i.product_code,
                    "unit_id": i.unit_id,
                    "unit_code": i.unit_code,
                    "unit_name": i.unit_name,
                    "quantity": float(i.quantity),
                    "max_returnable_quantity": float(i.max_returnable_quantity),
                    "return_condition": i.return_condition,
                    "estimated_refund": float(i.estimated_refund),
                }
                for i in result.items
            ],
            "outcome": result.outcome,
            "estimated_total_refund": float(result.estimated_total_refund),
            "notes": result.notes,
            "message": _format_return_draft_message(result),
            "requires_confirmation": True,
            "transcript": req.text,
            "response_language": response_lang,
        }

    if isinstance(result, SaleDraft):
        return {
            "action": "sale_draft",
            "items": [
                {
                    "product_id": i.product_id,
                    "product_name": i.product_name,
                    "product_code": i.product_code,
                    "quantity": float(i.quantity),
                    "unit_id": i.unit_id,
                    "unit_code": i.unit_code,
                    "unit_name": i.unit_name,
                    "selling_price": float(i.selling_price),
                    "primary_unit_code": i.primary_unit_code,
                    "line_discount": float(i.line_discount),
                    "line_total": float(i.line_total),
                }
                for i in result.items
            ],
            "customer_id": result.customer_id,
            "customer_name": result.customer_name,
            "household_id": result.household_id,
            "household_name": result.household_name,
            "purchased_by_customer_id": result.purchased_by_customer_id,
            "purchased_by_name": result.purchased_by_name,
            "paid_by_customer_id": result.paid_by_customer_id,
            "paid_by_name": result.paid_by_name,
            "payments": [
                {
                    "method": p.method,
                    "amount": float(p.amount),
                    "reference_no": p.reference_no,
                }
                for p in result.payments
            ],
            "discount": float(result.discount),
            "estimated_total": float(result.estimated_total),
            "estimated_credit": float(result.estimated_credit),
            "notes": result.notes,
            "message": _format_sale_draft_message(result),
            "requires_confirmation": True,
            "transcript": req.text,
            "response_language": response_lang,
        }

    if isinstance(result, InventoryDraft):
        return {
            "action": "inventory_draft",
            "operation": result.operation,
            "movement_type": result.movement_type,
            "direction": result.direction,
            "product_id": result.product_id,
            "product_name": result.product_name,
            "product_code": result.product_code,
            "quantity": float(result.quantity),
            "unit_id": result.unit_id,
            "unit_code": result.unit_code,
            "unit_name": result.unit_name,
            "purchase_price": float(result.purchase_price),
            "current_stock": result.current_stock,
            "primary_unit_code": result.primary_unit_code,
            "reason": result.reason,
            "message": _format_inventory_draft_message(result, response_lang),
            "requires_confirmation": True,
            "transcript": req.text,
            "response_language": response_lang,
        }

    if isinstance(result, StockQuery):
        first = result.products[0]
        msg = translate(
            response_lang,
            "stock_single",
            product=first["name"],
            qty=first["current_stock"],
            unit=first["unit_code"],
        )
        return {
            "action": "stock_query",
            "products": result.products,
            "message": msg,
            "response_language": response_lang,
        }

    if isinstance(result, LowStockQuery):
        low = catalogue_service.list_products(
            db,
            store_id=ctx.store_id,
            status="active",
            stock_filter="low_stock",
            page=1,
            page_size=50,
        )["items"]
        msg = translate(response_lang, "low_stock_summary", count=len(low))
        return {
            "action": "low_stock",
            "products": low,
            "message": msg,
            "response_language": response_lang,
        }

    assert isinstance(result, Clarify)
    return {
        "action": "clarify",
        "message": result.message,
        "options": result.options,
        "candidates": result.candidates,
        "response_language": response_lang,
    }


def handle_create_transaction(
    ctx: StoreContext, tx: TransactionCreate, db: Session
) -> dict[str, Any]:
    if tx.transaction_type == "adjustment" and ctx.role not in ("owner", "manager"):
        raise HTTPException(
            status_code=403,
            detail="Only owner or manager roles may post balance adjustments.",
        )

    amount = normalise_amount(tx.amount)
    resolved_note = tx.resolved_note()
    request = ledger_service.SaveRequest(
        kind=tx.kind,
        amount=amount,
        customer=tx.customer,
        note=resolved_note,
        customer_id=tx.customer_id,
        household_id=tx.household_id,
        purchased_by_customer_id=tx.purchased_by_customer_id,
        paid_by_customer_id=tx.paid_by_customer_id,
        transaction_type=tx.transaction_type,
        adjustment_direction=tx.adjustment_direction,
    )
    digest = ledger_service.payload_hash(
        tx.kind,
        tx.customer,
        amount,
        resolved_note,
        customer_id=tx.customer_id,
        household_id=tx.household_id,
        purchased_by_customer_id=tx.purchased_by_customer_id,
        paid_by_customer_id=tx.paid_by_customer_id,
        transaction_type=tx.transaction_type,
    )
    response_lang = resolve_locale(tx.response_language or ctx.voice_response_language)
    try:
        saved = ledger_service.save_transaction(
            db,
            store_id=ctx.store_id,
            user_id=ctx.user_id,
            req=request,
            key=tx.idempotency_key,
            payload_hash_value=digest,
            now=store.now_ist(),
            response_language=response_lang,
        )
    except ledger_service.IdempotencyConflict:
        raise HTTPException(
            status_code=409,
            detail=translate(ctx.display_language, "error_idempotency_conflict"),
        ) from None
    except ledger_service.KeyAlreadyUndone:
        raise HTTPException(
            status_code=409,
            detail=translate(ctx.display_language, "error_key_undone"),
        ) from None
    except (ledger_service.CustomerNotFound, ledger_service.HouseholdNotFound) as exc:
        raise HTTPException(status_code=404, detail=f"Account not found: {exc}") from None
    except ledger_service.MemberPermissionDenied as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from None
    except customer_repo.AmbiguousCustomerMatch as exc:
        raise HTTPException(
            status_code=409,
            detail=f"Multiple customers match '{exc.name}'. Select the exact customer ID.",
        ) from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    return {
        "id": saved.transaction_id,
        "reference_id": saved.reference_id,
        "kind": saved.kind,
        "transaction_type": saved.transaction_type,
        "amount": float(saved.amount),
        "customer": saved.customer,
        "customer_id": saved.customer_id,
        "household_id": saved.household_id,
        "purchased_by_customer_id": saved.purchased_by_customer_id,
        "paid_by_customer_id": saved.paid_by_customer_id,
        "balance": float(saved.balance) if saved.balance is not None else None,
        "outstanding": float(saved.outstanding) if saved.outstanding is not None else None,
        "advance": float(saved.advance) if saved.advance is not None else None,
        "message": saved.message,
        "response_language": response_lang,
        "created_at": saved.created_at,
        "replayed": saved.replayed,
    }


def handle_undo_transaction(
    ctx: StoreContext, transaction_id: int, db: Session
) -> dict[str, Any]:
    try:
        undone = ledger_service.undo_transaction(
            db,
            store_id=ctx.store_id,
            tx_id=transaction_id,
            now=store.now_ist(),
        )
    except ledger_service.TransactionNotFound:
        raise HTTPException(
            status_code=404,
            detail=translate(ctx.display_language, "error_tx_not_found"),
        ) from None
    except ledger_service.AlreadyReversed:
        raise HTTPException(
            status_code=409,
            detail=translate(ctx.display_language, "error_already_reversed"),
        ) from None
    except ledger_service.UndoWindowExpired:
        raise HTTPException(
            status_code=409,
            detail=translate(ctx.display_language, "error_undo_expired"),
        ) from None
    return {
        "deleted_id": undone.deleted_id,
        "customer": undone.customer,
        "balance": float(undone.balance) if undone.balance is not None else None,
    }


@router.get("/transactions")
def get_transactions(
    limit: int = 20,
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return handle_list_transactions(ctx, db, limit)


@router.get("/dashboard")
def get_dashboard(
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, float]:
    return handle_dashboard(ctx, db)


@router.get("/summary")
def get_summary(
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return handle_summary(ctx, db)


@router.post("/interpret")
def interpret_command(
    req: InterpretRequest,
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return handle_interpret(ctx, req, db)


@router.post("/transactions")
def create_transaction(
    tx: TransactionCreate,
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return handle_create_transaction(ctx, tx, db)


@router.delete("/transactions/{transaction_id}")
def undo_transaction(
    transaction_id: int,
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return handle_undo_transaction(ctx, transaction_id, db)


@router.post("/transactions/{transaction_id}/reverse")
def reverse_transaction(
    transaction_id: int,
    req: ReverseRequest,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        res = ledger_service.reverse_transaction(
            db,
            store_id=ctx.store_id,
            user_id=ctx.user_id,
            tx_id=transaction_id,
            reason=req.reason,
            now=store.now_ist(),
        )
    except ledger_service.TransactionNotFound:
        raise HTTPException(
            status_code=404,
            detail=translate(ctx.display_language, "error_tx_not_found"),
        ) from None
    except ledger_service.AlreadyReversed:
        raise HTTPException(
            status_code=409,
            detail=translate(ctx.display_language, "error_already_reversed"),
        ) from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    return {
        "original_id": res.original_id,
        "reversal_id": res.reversal_id,
        "customer": res.customer,
        "balance": float(res.balance) if res.balance is not None else None,
    }
