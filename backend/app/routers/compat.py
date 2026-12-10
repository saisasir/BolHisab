"""Backward-compatible legacy /api/* endpoints delegating to shared ledger handlers."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.dependencies import StoreContext, get_compat_store_context, get_db
from app.routers.ledger import (
    handle_create_transaction,
    handle_dashboard,
    handle_interpret,
    handle_list_customers,
    handle_list_transactions,
    handle_summary,
    handle_undo_transaction,
)
from app.schemas.ledger import InterpretRequest, TransactionCreate

router = APIRouter(prefix="/api", tags=["legacy-compat"])


@router.get("/customers")
def compat_get_customers(
    ctx: StoreContext = Depends(get_compat_store_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return handle_list_customers(ctx, db)


@router.get("/transactions")
def compat_get_transactions(
    limit: int = 20,
    ctx: StoreContext = Depends(get_compat_store_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return handle_list_transactions(ctx, db, limit)


@router.get("/dashboard")
def compat_dashboard(
    ctx: StoreContext = Depends(get_compat_store_context),
    db: Session = Depends(get_db),
) -> dict[str, float]:
    return handle_dashboard(ctx, db)


@router.get("/summary")
def compat_summary(
    ctx: StoreContext = Depends(get_compat_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return handle_summary(ctx, db)


@router.post("/interpret")
def compat_interpret(
    req: InterpretRequest,
    ctx: StoreContext = Depends(get_compat_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return handle_interpret(ctx, req, db)


@router.post("/transactions")
def compat_create_transaction(
    tx: TransactionCreate,
    ctx: StoreContext = Depends(get_compat_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return handle_create_transaction(ctx, tx, db)


@router.delete("/transactions/{transaction_id}")
def compat_undo_transaction(
    transaction_id: int,
    ctx: StoreContext = Depends(get_compat_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return handle_undo_transaction(ctx, transaction_id, db)
