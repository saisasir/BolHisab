"""Store-scoped inventory overview, low-stock alerts, movements, adjustments & stock arrivals."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app import store
from app.core.dependencies import StoreContext, get_db, get_store_context, require_roles
from app.repositories import inventory_repo
from app.schemas.inventory import (
    ReverseArrivalRequest,
    StockAdjustmentCreate,
    StockArrivalCreate,
)
from app.services import catalogue_service, inventory_service

router = APIRouter(prefix="/api/v1", tags=["inventory"])


@router.get("/inventory")
def get_inventory_overview(
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return inventory_service.inventory_overview(db, store_id=ctx.store_id)


@router.get("/inventory/low-stock")
def get_low_stock(
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    res = catalogue_service.list_products(
        db,
        store_id=ctx.store_id,
        status="active",
        stock_filter="low_stock",
        page=1,
        page_size=200,
    )
    return list(res["items"])


@router.get("/inventory/out-of-stock")
def get_out_of_stock(
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    res = catalogue_service.list_products(
        db,
        store_id=ctx.store_id,
        status="active",
        stock_filter="out_of_stock",
        page=1,
        page_size=200,
    )
    return list(res["items"])


@router.get("/inventory/movements")
def get_inventory_movements(
    product_id: int | None = Query(default=None),
    movement_type: str | None = Query(default=None),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=250),
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return inventory_service.list_movements(
        db,
        store_id=ctx.store_id,
        product_id=product_id,
        movement_type=movement_type,
        start_date=start_date,
        end_date=end_date,
        limit=limit,
    )


@router.post("/inventory/adjustments", status_code=201)
def create_inventory_adjustment(
    payload: StockAdjustmentCreate,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return inventory_service.record_adjustment(
            db,
            store_id=ctx.store_id,
            user_id=ctx.user_id,
            product_id=payload.product_id,
            movement_type=payload.movement_type,
            direction=payload.direction,
            quantity=payload.quantity,
            unit_id=payload.unit_id,
            reason=payload.reason,
            unit_cost=payload.unit_cost,
            now=store.now_ist(),
        )
    except (catalogue_service.ProductNotFound, catalogue_service.UnitNotFound) as exc:
        raise HTTPException(status_code=404, detail=f"Not found: {exc}") from None
    except (
        inventory_service.InsufficientStockError,
        inventory_service.InactiveProductError,
        catalogue_service.InvalidUnitConversionError,
        ValueError,
    ) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.get("/stock-arrivals")
def list_stock_arrivals(
    limit: int = Query(default=50, ge=1, le=200),
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    arrivals = inventory_repo.list_arrivals(db, ctx.store_id, limit=limit)
    return [inventory_service.serialize_arrival(db, ctx.store_id, a) for a in arrivals]


@router.post("/stock-arrivals", status_code=201)
def create_stock_arrival(
    payload: StockArrivalCreate,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        arrival, replayed = inventory_service.create_stock_arrival(
            db,
            store_id=ctx.store_id,
            user_id=ctx.user_id,
            payload=payload.model_dump(),
            now=store.now_ist(),
        )
        return {**arrival, "replayed": replayed}
    except inventory_service.ArrivalIdempotencyConflict as exc:
        raise HTTPException(
            status_code=409, detail=f"Idempotency conflict for key '{exc}'."
        ) from None
    except (catalogue_service.ProductNotFound, catalogue_service.UnitNotFound) as exc:
        raise HTTPException(status_code=404, detail=f"Reference not found: {exc}") from None
    except (
        inventory_service.InactiveProductError,
        catalogue_service.InvalidUnitConversionError,
        ValueError,
    ) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.get("/stock-arrivals/{arrival_id}")
def get_stock_arrival(
    arrival_id: int,
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    arrival = inventory_repo.get_arrival(db, ctx.store_id, arrival_id)
    if arrival is None:
        raise HTTPException(status_code=404, detail="Stock arrival not found.")
    return inventory_service.serialize_arrival(db, ctx.store_id, arrival)


@router.post("/stock-arrivals/{arrival_id}/reverse")
def reverse_stock_arrival(
    arrival_id: int,
    payload: ReverseArrivalRequest,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return inventory_service.reverse_stock_arrival(
            db,
            store_id=ctx.store_id,
            user_id=ctx.user_id,
            arrival_id=arrival_id,
            reason=payload.reason,
            now=store.now_ist(),
        )
    except inventory_service.ArrivalNotFound:
        raise HTTPException(status_code=404, detail="Stock arrival not found.") from None
    except (
        inventory_service.ArrivalAlreadyReversed,
        inventory_service.InsufficientStockError,
    ) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
