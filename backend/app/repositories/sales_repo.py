"""Store-scoped repository for POS sales, items, payments, and refund records."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.household import HouseholdAccount
from app.models.inventory import Product, StockMovement, Unit
from app.models.ledger import Customer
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
from app.models.store import User


def _is_postgres(db: Session) -> bool:
    return db.get_bind().dialect.name == "postgresql"


def get_products_by_ids(
    db: Session, store_id: int, product_ids: list[int], *, for_update: bool = False
) -> dict[int, Product]:
    if not product_ids:
        return {}
    stmt = (
        select(Product)
        .where(Product.store_id == store_id, Product.id.in_(sorted(set(product_ids))))
        .order_by(Product.id)
    )
    if for_update and _is_postgres(db):
        stmt = stmt.with_for_update(nowait=True)
    rows = db.execute(stmt).scalars().all()
    return {p.id: p for p in rows}


def get_sale(
    db: Session, store_id: int, sale_id: int, *, for_update: bool = False
) -> Sale | None:
    stmt = select(Sale).where(Sale.store_id == store_id, Sale.id == sale_id)
    if for_update and _is_postgres(db):
        stmt = stmt.with_for_update(nowait=True)
    return db.execute(stmt).scalar_one_or_none()


def get_sale_by_idempotency_key(db: Session, store_id: int, key: str) -> Sale | None:
    return db.execute(
        select(Sale).where(Sale.store_id == store_id, Sale.idempotency_key == key)
    ).scalar_one_or_none()


def list_sale_items(
    db: Session, store_id: int, sale_id: int
) -> list[tuple[SaleItem, Unit | None, StockMovement | None]]:
    rows = db.execute(
        select(SaleItem, Unit, StockMovement)
        .outerjoin(Unit, Unit.id == SaleItem.unit_id)
        .outerjoin(StockMovement, StockMovement.id == SaleItem.stock_movement_id)
        .where(SaleItem.store_id == store_id, SaleItem.sale_id == sale_id)
        .order_by(SaleItem.id)
    ).all()
    return [(item, unit, mov) for item, unit, mov in rows]


def list_sale_payments(
    db: Session,
    store_id: int,
    sale_id: int,
    *,
    payment_type: str | None = None,
) -> list[SalePayment]:
    stmt = select(SalePayment).where(
        SalePayment.store_id == store_id,
        SalePayment.sale_id == sale_id,
    )
    if payment_type is not None:
        stmt = stmt.where(SalePayment.payment_type == payment_type)
    return list(db.execute(stmt.order_by(SalePayment.id)).scalars())


def get_payment(
    db: Session, store_id: int, sale_id: int, payment_id: int, *, for_update: bool = False
) -> SalePayment | None:
    stmt = select(SalePayment).where(
        SalePayment.store_id == store_id,
        SalePayment.sale_id == sale_id,
        SalePayment.id == payment_id,
    )
    if for_update and _is_postgres(db):
        stmt = stmt.with_for_update(nowait=True)
    return db.execute(stmt).scalar_one_or_none()


def get_payment_by_idempotency_key(
    db: Session, store_id: int, sale_id: int, key: str
) -> SalePayment | None:
    return db.execute(
        select(SalePayment).where(
            SalePayment.store_id == store_id,
            SalePayment.sale_id == sale_id,
            SalePayment.idempotency_key == key,
        )
    ).scalar_one_or_none()


def list_sale_refunds(db: Session, store_id: int, sale_id: int) -> list[SaleRefund]:
    return list(
        db.execute(
            select(SaleRefund)
            .where(SaleRefund.store_id == store_id, SaleRefund.sale_id == sale_id)
            .order_by(SaleRefund.id)
        ).scalars()
    )


def get_refund(
    db: Session, store_id: int, sale_id: int, refund_id: int, *, for_update: bool = False
) -> SaleRefund | None:
    stmt = select(SaleRefund).where(
        SaleRefund.store_id == store_id,
        SaleRefund.sale_id == sale_id,
        SaleRefund.id == refund_id,
    )
    if for_update and _is_postgres(db):
        stmt = stmt.with_for_update(nowait=True)
    return db.execute(stmt).scalar_one_or_none()


def get_refund_by_idempotency_key(
    db: Session, store_id: int, key: str
) -> SaleRefund | None:
    return db.execute(
        select(SaleRefund).where(
            SaleRefund.store_id == store_id,
            SaleRefund.idempotency_key == key,
        )
    ).scalar_one_or_none()


def sum_reserved_refunds_paise(db: Session, store_id: int, payment_id: int) -> int:
    """Sum refunds in pending, processed, or failed states (status != 'cancelled')."""
    return int(
        db.execute(
            select(func.coalesce(func.sum(SaleRefund.amount_paise), 0)).where(
                SaleRefund.store_id == store_id,
                SaleRefund.payment_id == payment_id,
                SaleRefund.status != "cancelled",
            )
        ).scalar_one()
    )


def sum_processed_refunds_paise(db: Session, store_id: int, payment_id: int) -> int:
    return int(
        db.execute(
            select(func.coalesce(func.sum(SaleRefund.amount_paise), 0)).where(
                SaleRefund.store_id == store_id,
                SaleRefund.payment_id == payment_id,
                SaleRefund.status == "processed",
            )
        ).scalar_one()
    )


def get_customer_for_update(db: Session, store_id: int, customer_id: int) -> Customer | None:
    stmt = select(Customer).where(Customer.store_id == store_id, Customer.id == customer_id)
    if _is_postgres(db):
        stmt = stmt.with_for_update(nowait=True)
    return db.execute(stmt).scalar_one_or_none()


def get_sales_by_ids(
    db: Session, store_id: int, sale_ids: list[int], *, for_update: bool = False
) -> dict[int, Sale]:
    if not sale_ids:
        return {}
    stmt = (
        select(Sale)
        .where(Sale.store_id == store_id, Sale.id.in_(sorted(set(sale_ids))))
        .order_by(Sale.id)
    )
    if for_update and _is_postgres(db):
        stmt = stmt.with_for_update(nowait=True)
    return {s.id: s for s in db.execute(stmt).scalars()}


def list_sale_items_locked(
    db: Session, store_id: int, sale_id: int, *, for_update: bool = False
) -> list[SaleItem]:
    stmt = (
        select(SaleItem)
        .where(SaleItem.store_id == store_id, SaleItem.sale_id == sale_id)
        .order_by(SaleItem.id)
    )
    if for_update and _is_postgres(db):
        stmt = stmt.with_for_update(nowait=True)
    return list(db.execute(stmt).scalars())


def list_sale_payments_locked(
    db: Session, store_id: int, sale_id: int, *, for_update: bool = False
) -> list[SalePayment]:
    stmt = (
        select(SalePayment)
        .where(SalePayment.store_id == store_id, SalePayment.sale_id == sale_id)
        .order_by(SalePayment.id)
    )
    if for_update and _is_postgres(db):
        stmt = stmt.with_for_update(nowait=True)
    return list(db.execute(stmt).scalars())


def list_sale_refunds_locked(
    db: Session, store_id: int, sale_id: int, *, for_update: bool = False
) -> list[SaleRefund]:
    stmt = (
        select(SaleRefund)
        .where(SaleRefund.store_id == store_id, SaleRefund.sale_id == sale_id)
        .order_by(SaleRefund.id)
    )
    if for_update and _is_postgres(db):
        stmt = stmt.with_for_update(nowait=True)
    return list(db.execute(stmt).scalars())


def count_sale_returns(db: Session, store_id: int, sale_id: int) -> int:
    return int(
        db.execute(
            select(func.count(SaleReturn.id)).where(
                SaleReturn.store_id == store_id,
                SaleReturn.sale_id == sale_id,
            )
        ).scalar_one()
    )


def list_sale_returns(db: Session, store_id: int, sale_id: int) -> list[SaleReturn]:
    return list(
        db.execute(
            select(SaleReturn)
            .where(SaleReturn.store_id == store_id, SaleReturn.sale_id == sale_id)
            .order_by(SaleReturn.id)
        ).scalars()
    )


def get_sale_return(
    db: Session, store_id: int, sale_id: int, return_id: int
) -> SaleReturn | None:
    return db.execute(
        select(SaleReturn).where(
            SaleReturn.store_id == store_id,
            SaleReturn.sale_id == sale_id,
            SaleReturn.id == return_id,
        )
    ).scalar_one_or_none()


def get_sale_return_by_idem(db: Session, store_id: int, key: str) -> SaleReturn | None:
    return db.execute(
        select(SaleReturn).where(
            SaleReturn.store_id == store_id,
            SaleReturn.idempotency_key == key,
        )
    ).scalar_one_or_none()


def list_sale_return_items(db: Session, store_id: int, sale_id: int) -> list[SaleReturnItem]:
    return list(
        db.execute(
            select(SaleReturnItem)
            .where(SaleReturnItem.store_id == store_id, SaleReturnItem.sale_id == sale_id)
            .order_by(SaleReturnItem.id)
        ).scalars()
    )


def list_return_items_for_return(
    db: Session, store_id: int, sale_return_id: int
) -> list[SaleReturnItem]:
    return list(
        db.execute(
            select(SaleReturnItem)
            .where(
                SaleReturnItem.store_id == store_id,
                SaleReturnItem.sale_return_id == sale_return_id,
            )
            .order_by(SaleReturnItem.id)
        ).scalars()
    )


def list_advance_allocations_for_dest(
    db: Session, store_id: int, dest_sale_id: int, *, for_update: bool = False
) -> list[AdvanceAllocation]:
    stmt = (
        select(AdvanceAllocation)
        .where(
            AdvanceAllocation.store_id == store_id,
            AdvanceAllocation.dest_sale_id == dest_sale_id,
        )
        .order_by(AdvanceAllocation.id)
    )
    if for_update and _is_postgres(db):
        stmt = stmt.with_for_update(nowait=True)
    return list(db.execute(stmt).scalars())


def list_advance_allocations_for_source(
    db: Session, store_id: int, source_sale_id: int
) -> list[AdvanceAllocation]:
    return list(
        db.execute(
            select(AdvanceAllocation)
            .where(
                AdvanceAllocation.store_id == store_id,
                AdvanceAllocation.source_sale_id == source_sale_id,
            )
            .order_by(AdvanceAllocation.id)
        ).scalars()
    )


def list_advance_allocation_reversals_for_sale(
    db: Session, store_id: int, sale_id: int
) -> list[AdvanceAllocationReversal]:
    return list(
        db.execute(
            select(AdvanceAllocationReversal)
            .where(
                AdvanceAllocationReversal.store_id == store_id,
                or_(
                    AdvanceAllocationReversal.source_sale_id == sale_id,
                    AdvanceAllocationReversal.dest_sale_id == sale_id,
                ),
            )
            .order_by(AdvanceAllocationReversal.id)
        ).scalars()
    )


def get_advance_allocation_by_idem(
    db: Session, store_id: int, key: str
) -> AdvanceAllocation | None:
    return db.execute(
        select(AdvanceAllocation).where(
            AdvanceAllocation.store_id == store_id,
            AdvanceAllocation.idempotency_key == key,
        )
    ).scalar_one_or_none()


def list_retained_advance_sales_for_customer(
    db: Session, store_id: int, customer_id: int
) -> list[Sale]:
    return list(
        db.execute(
            select(Sale)
            .where(
                Sale.store_id == store_id,
                Sale.customer_id == customer_id,
                Sale.reverses_sale_id.is_(None),
                Sale.credit_retained_advance_paise > 0,
            )
            .order_by(Sale.id)
        ).scalars()
    )


def sum_pending_refund_holds_for_customer(
    db: Session, store_id: int, customer_id: int
) -> int:
    """Sum pending/failed refunds that temporarily sit as negative customer ledger advance."""
    return int(
        db.execute(
            select(func.coalesce(func.sum(SaleRefund.amount_paise), 0))
            .join(Sale, Sale.id == SaleRefund.sale_id)
            .join(SalePayment, SalePayment.id == SaleRefund.payment_id)
            .where(
                SaleRefund.store_id == store_id,
                Sale.customer_id == customer_id,
                SaleRefund.status.in_(("pending", "failed")),
                or_(
                    SalePayment.payment_type == "collection",
                    SaleRefund.consumes_retained_advance.is_(True),
                ),
            )
        ).scalar_one()
    )


def list_sales(
    db: Session,
    store_id: int,
    *,
    q: str = "",
    customer_id: int | None = None,
    household_id: int | None = None,
    status: str | None = None,
    payment_method: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    min_amount_paise: int | None = None,
    max_amount_paise: int | None = None,
    page: int = 1,
    page_size: int = 25,
) -> tuple[list[dict[str, Any]], int]:
    stmt = (
        select(
            Sale,
            Customer.name.label("customer_name"),
            HouseholdAccount.household_name.label("household_name"),
            User.name.label("recorded_by_name"),
        )
        .outerjoin(Customer, Customer.id == Sale.customer_id)
        .outerjoin(HouseholdAccount, HouseholdAccount.id == Sale.household_id)
        .outerjoin(User, User.id == Sale.recorded_by_user_id)
        .where(Sale.store_id == store_id, Sale.reverses_sale_id.is_(None))
    )
    count_stmt = (
        select(func.count(Sale.id))
        .outerjoin(Customer, Customer.id == Sale.customer_id)
        .outerjoin(HouseholdAccount, HouseholdAccount.id == Sale.household_id)
        .where(Sale.store_id == store_id, Sale.reverses_sale_id.is_(None))
    )

    cleaned_q = q.strip().lower()
    if cleaned_q:
        like_pat = f"%{cleaned_q}%"
        search_cond = or_(
            func.lower(Sale.reference_id).like(like_pat),
            func.lower(Sale.notes).like(like_pat),
            func.lower(func.coalesce(Customer.name, "")).like(like_pat),
            func.lower(func.coalesce(HouseholdAccount.household_name, "")).like(like_pat),
        )
        stmt = stmt.where(search_cond)
        count_stmt = count_stmt.where(search_cond)

    if customer_id is not None:
        stmt = stmt.where(
            or_(
                Sale.customer_id == customer_id,
                Sale.purchased_by_customer_id == customer_id,
                Sale.paid_by_customer_id == customer_id,
            )
        )
        count_stmt = count_stmt.where(
            or_(
                Sale.customer_id == customer_id,
                Sale.purchased_by_customer_id == customer_id,
                Sale.paid_by_customer_id == customer_id,
            )
        )

    if household_id is not None:
        stmt = stmt.where(Sale.household_id == household_id)
        count_stmt = count_stmt.where(Sale.household_id == household_id)

    if status and status != "all":
        stmt = stmt.where(Sale.status == status)
        count_stmt = count_stmt.where(Sale.status == status)

    if payment_method and payment_method != "all":
        if payment_method == "credit":
            cond = Sale.original_credit_paise > 0
        else:
            subq = select(SalePayment.sale_id).where(
                SalePayment.store_id == store_id,
                SalePayment.payment_type.in_(("initial", "collection")),
                SalePayment.method == payment_method,
            )
            cond = Sale.id.in_(subq)
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    if start_date:
        stmt = stmt.where(func.substr(Sale.created_at, 1, 10) >= start_date)
        count_stmt = count_stmt.where(func.substr(Sale.created_at, 1, 10) >= start_date)
    if end_date:
        stmt = stmt.where(func.substr(Sale.created_at, 1, 10) <= end_date)
        count_stmt = count_stmt.where(func.substr(Sale.created_at, 1, 10) <= end_date)
    if min_amount_paise is not None:
        stmt = stmt.where(Sale.total_paise >= min_amount_paise)
        count_stmt = count_stmt.where(Sale.total_paise >= min_amount_paise)
    if max_amount_paise is not None:
        stmt = stmt.where(Sale.total_paise <= max_amount_paise)
        count_stmt = count_stmt.where(Sale.total_paise <= max_amount_paise)

    total = int(db.execute(count_stmt).scalar_one())
    offset = max(page - 1, 0) * page_size
    rows = db.execute(stmt.order_by(Sale.id.desc()).offset(offset).limit(page_size)).all()
    sale_ids = [sale.id for sale, _cn, _hn, _rn in rows]
    net_map: dict[int, int] = {}
    if sale_ids:
        net_rows = db.execute(
            select(
                SalePayment.sale_id,
                func.coalesce(func.sum(SalePayment.amount_paise), 0),
            )
            .where(SalePayment.store_id == store_id, SalePayment.sale_id.in_(sale_ids))
            .group_by(SalePayment.sale_id)
        ).all()
        net_map = {int(sid): int(amt) for sid, amt in net_rows}
    result: list[dict[str, Any]] = []
    for sale, cust_name, hh_name, rec_name in rows:
        fallback_net = (
            sale.initial_paid_paise
            + sale.credit_collected_paise
            - sale.credit_refunded_paise
        )
        result.append(
            {
                "sale": sale,
                "customer_name": cust_name,
                "household_name": hh_name,
                "recorded_by_name": rec_name,
                "net_completed_payments_paise": net_map.get(sale.id, fallback_net),
            }
        )
    return result, total
