"""Store-scoped POS sales, payments, credit collection, reversal, returns & refund API routes."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session

from app import store
from app.core.dependencies import StoreContext, get_db, get_store_context, require_roles
from app.schemas.sales import (
    ApplyAdvanceRequest,
    SaleCreate,
    SalePaymentCollectionIn,
    SaleRefundCancelRequest,
    SaleRefundFailRequest,
    SaleRefundRequest,
    SaleReturnCreate,
    SaleReverseRequest,
)
from app.services import (
    catalogue_service,
    inventory_service,
    ledger_service,
    partial_returns_service,
    sales_service,
)

router = APIRouter(prefix="/api/v1", tags=["sales"])


def _raise_mapped_error(exc: Exception) -> None:
    if isinstance(
        exc,
        (
            sales_service.SaleNotFound,
            sales_service.SaleReturnNotFound,
            sales_service.PaymentNotFound,
            sales_service.RefundNotFound,
            catalogue_service.ProductNotFound,
            catalogue_service.UnitNotFound,
            ledger_service.CustomerNotFound,
            ledger_service.HouseholdNotFound,
        ),
    ):
        raise HTTPException(status_code=404, detail=f"Not found: {exc}") from None
    if isinstance(
        exc,
        (
            sales_service.PermissionDeniedError,
            ledger_service.MemberPermissionDenied,
        ),
    ):
        raise HTTPException(status_code=403, detail=str(exc)) from None
    if isinstance(
        exc,
        (
            sales_service.SaleIdempotencyConflict,
            sales_service.SaleAlreadyReversed,
            sales_service.SaleAlreadyPartiallyReturned,
            sales_service.RefundStateConflict,
            ledger_service.AlreadyReversed,
        ),
    ):
        raise HTTPException(status_code=409, detail=str(exc)) from None
    if isinstance(
        exc,
        (
            sales_service.SaleValidationError,
            inventory_service.InsufficientStockError,
            inventory_service.InactiveProductError,
            catalogue_service.InvalidUnitConversionError,
            ValueError,
        ),
    ):
        raise HTTPException(status_code=422, detail=str(exc)) from None
    raise exc


@router.get("/sales")
def list_sales(
    q: str = Query(default=""),
    customer_id: int | None = Query(default=None, gt=0),
    household_id: int | None = Query(default=None, gt=0),
    status: str | None = Query(default=None),
    payment_method: str | None = Query(default=None),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    min_amount: Decimal | None = Query(default=None, ge=0),
    max_amount: Decimal | None = Query(default=None, ge=0),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return sales_service.list_sales(
        db,
        store_id=ctx.store_id,
        q=q,
        customer_id=customer_id,
        household_id=household_id,
        status=status,
        payment_method=payment_method,
        start_date=start_date,
        end_date=end_date,
        min_amount=min_amount,
        max_amount=max_amount,
        page=page,
        page_size=page_size,
    )


@router.post("/sales", status_code=201)
def create_sale(
    payload: SaleCreate,
    ctx: StoreContext = Depends(require_roles("owner", "manager", "cashier")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        sale, replayed = sales_service.create_sale(
            db,
            store_id=ctx.store_id,
            user_id=ctx.user_id,
            role=ctx.role,
            payload=payload,
            now=store.now_ist(),
        )
        return {**sale, "replayed": replayed}
    except Exception as exc:
        _raise_mapped_error(exc)
        raise  # pragma: no cover


@router.get("/sales/{sale_id}")
def get_sale_detail(
    sale_id: int,
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return sales_service.get_sale_detail(db, store_id=ctx.store_id, sale_id=sale_id)
    except Exception as exc:
        _raise_mapped_error(exc)
        raise  # pragma: no cover


@router.get("/sales/{sale_id}/receipt")
def get_sale_receipt(
    sale_id: int,
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return sales_service.get_sale_receipt(db, store_id=ctx.store_id, sale_id=sale_id)
    except Exception as exc:
        _raise_mapped_error(exc)
        raise  # pragma: no cover


@router.post("/sales/{sale_id}/payments", status_code=201)
def collect_sale_credit(
    sale_id: int,
    payload: SalePaymentCollectionIn,
    ctx: StoreContext = Depends(require_roles("owner", "manager", "cashier")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        res, replayed = sales_service.collect_sale_credit(
            db,
            store_id=ctx.store_id,
            user_id=ctx.user_id,
            role=ctx.role,
            sale_id=sale_id,
            payload=payload,
            now=store.now_ist(),
        )
        return {**res, "replayed": replayed}
    except Exception as exc:
        _raise_mapped_error(exc)
        raise  # pragma: no cover


@router.post("/sales/{sale_id}/reverse")
def reverse_sale(
    sale_id: int,
    payload: SaleReverseRequest,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        res, replayed = sales_service.reverse_sale(
            db,
            store_id=ctx.store_id,
            user_id=ctx.user_id,
            role=ctx.role,
            sale_id=sale_id,
            payload=payload,
            now=store.now_ist(),
        )
        return {**res, "replayed": replayed}
    except Exception as exc:
        _raise_mapped_error(exc)
        raise  # pragma: no cover


@router.post("/sales/{sale_id}/refund", status_code=201)
def refund_sale_payment(
    sale_id: int,
    payload: SaleRefundRequest,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        res, replayed = sales_service.refund_sale_payment(
            db,
            store_id=ctx.store_id,
            user_id=ctx.user_id,
            role=ctx.role,
            sale_id=sale_id,
            payload=payload,
            now=store.now_ist(),
        )
        return {**res, "replayed": replayed}
    except Exception as exc:
        _raise_mapped_error(exc)
        raise  # pragma: no cover


@router.post("/sales/{sale_id}/refunds/{refund_id}/confirm")
def confirm_sale_refund(
    sale_id: int,
    refund_id: int,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return sales_service.confirm_sale_refund(
            db,
            store_id=ctx.store_id,
            user_id=ctx.user_id,
            role=ctx.role,
            sale_id=sale_id,
            refund_id=refund_id,
            now=store.now_ist(),
        )
    except Exception as exc:
        _raise_mapped_error(exc)
        raise  # pragma: no cover


@router.post("/sales/{sale_id}/refunds/{refund_id}/fail")
def fail_sale_refund(
    sale_id: int,
    refund_id: int,
    payload: SaleRefundFailRequest,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return sales_service.fail_sale_refund(
            db,
            store_id=ctx.store_id,
            role=ctx.role,
            sale_id=sale_id,
            refund_id=refund_id,
            failure_reason=payload.failure_reason,
            now=store.now_ist(),
        )
    except Exception as exc:
        _raise_mapped_error(exc)
        raise  # pragma: no cover


@router.post("/sales/{sale_id}/refunds/{refund_id}/retry")
def retry_sale_refund(
    sale_id: int,
    refund_id: int,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return sales_service.retry_sale_refund(
            db,
            store_id=ctx.store_id,
            role=ctx.role,
            sale_id=sale_id,
            refund_id=refund_id,
            now=store.now_ist(),
        )
    except Exception as exc:
        _raise_mapped_error(exc)
        raise  # pragma: no cover


@router.post("/sales/{sale_id}/refunds/{refund_id}/cancel")
def cancel_sale_refund(
    sale_id: int,
    refund_id: int,
    payload: SaleRefundCancelRequest,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return sales_service.cancel_sale_refund(
            db,
            store_id=ctx.store_id,
            role=ctx.role,
            sale_id=sale_id,
            refund_id=refund_id,
            reason=payload.reason,
            now=store.now_ist(),
        )
    except Exception as exc:
        _raise_mapped_error(exc)
        raise  # pragma: no cover


@router.get("/sales/{sale_id}/return-eligibility")
def get_return_eligibility(
    sale_id: int,
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return partial_returns_service.get_return_eligibility(
            db, store_id=ctx.store_id, sale_id=sale_id
        )
    except Exception as exc:
        _raise_mapped_error(exc)
        raise  # pragma: no cover


@router.get("/sales/{sale_id}/returns")
def list_sale_returns(
    sale_id: int,
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    try:
        return partial_returns_service.list_sale_returns(
            db, store_id=ctx.store_id, sale_id=sale_id
        )
    except Exception as exc:
        _raise_mapped_error(exc)
        raise  # pragma: no cover


@router.get("/sales/{sale_id}/returns/{return_id}")
def get_sale_return(
    sale_id: int,
    return_id: int,
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return partial_returns_service.get_sale_return(
            db, store_id=ctx.store_id, sale_id=sale_id, return_id=return_id
        )
    except Exception as exc:
        _raise_mapped_error(exc)
        raise  # pragma: no cover


@router.post("/sales/{sale_id}/returns", status_code=201)
def create_partial_return(
    sale_id: int,
    payload: SaleReturnCreate,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if idempotency_key and not payload.idempotency_key:
        payload = payload.model_copy(update={"idempotency_key": idempotency_key})
    try:
        res, replayed = partial_returns_service.create_partial_return(
            db,
            store_id=ctx.store_id,
            user_id=ctx.user_id,
            role=ctx.role,
            sale_id=sale_id,
            payload=payload,
            now=store.now_ist(),
        )
        return {**res, "replayed": replayed}
    except Exception as exc:
        _raise_mapped_error(exc)
        raise  # pragma: no cover


@router.post("/sales/{sale_id}/apply-advance")
def apply_advance_to_sale(
    sale_id: int,
    payload: ApplyAdvanceRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: StoreContext = Depends(require_roles("owner", "manager", "cashier")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if idempotency_key and not payload.idempotency_key:
        payload = payload.model_copy(update={"idempotency_key": idempotency_key})
    try:
        res, replayed = partial_returns_service.apply_advance_to_sale(
            db,
            store_id=ctx.store_id,
            user_id=ctx.user_id,
            role=ctx.role,
            sale_id=sale_id,
            payload=payload,
            now=store.now_ist(),
        )
        return {**res, "replayed": replayed}
    except Exception as exc:
        _raise_mapped_error(exc)
        raise  # pragma: no cover


@router.get("/customers/{customer_id}/spendable-advance")
def get_customer_spendable_advance(
    customer_id: int,
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return partial_returns_service.get_customer_spendable_advance(
            db, store_id=ctx.store_id, customer_id=customer_id
        )
    except Exception as exc:
        _raise_mapped_error(exc)
        raise  # pragma: no cover
