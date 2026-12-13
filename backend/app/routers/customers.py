"""Store-scoped customer directory, duplicate detection, alias, and statement routes."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import store
from app.core.dependencies import StoreContext, get_db, get_store_context
from app.schemas.customer import (
    CustomerAliasCreate,
    CustomerAliasOut,
    CustomerCreate,
    CustomerOutPhase2,
    CustomerUpdate,
)
from app.services import customer_service, reminder_service
from app.services.ledger_service import CustomerNotFound

router = APIRouter(prefix="/api/v1/customers", tags=["customers"])


@router.get("")
def list_customers_v1(
    response: Response,
    q: str = Query(default=""),
    status: str | None = Query(default=None),
    account_type: str | None = Query(default=None),
    page: int | None = Query(default=None, ge=1),
    page_size: int | None = Query(default=None, ge=1, le=200),
    paginated: bool = Query(default=False),
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> Any:
    """List customers with search/filtering; returns paginated envelope if requested, else list."""
    use_pagination = paginated or page is not None or page_size is not None
    resolved_page = page or 1
    resolved_size = page_size or 25
    result = customer_service.list_customers_paginated(
        db,
        store_id=ctx.store_id,
        q=q,
        status=status if use_pagination or status is not None else "all",
        account_type=account_type,
        page=resolved_page if use_pagination else 1,
        page_size=resolved_size if use_pagination else 1000,
    )
    response.headers["X-Total-Count"] = str(result["total"])
    if use_pagination:
        return result
    return result["items"]


@router.post("", status_code=201)
def create_customer(
    payload: CustomerCreate,
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> Any:
    try:
        return customer_service.create_customer_record(
            db,
            store_id=ctx.store_id,
            name=payload.name,
            phone=payload.phone,
            alternate_phone=payload.alternate_phone,
            address=payload.address,
            notes=payload.notes,
            account_type=payload.account_type,
            status=payload.status,
            aliases=payload.aliases,
            confirm_duplicate=payload.confirm_duplicate,
            now=store.now_ist(),
        )
    except customer_service.DuplicateCustomerDetected as exc:
        return JSONResponse(
            status_code=409,
            content={
                "detail": str(exc),
                "code": "duplicate_customer",
                "duplicates": exc.candidates,
            },
        )


@router.get("/dues")
def customers_due(
    days: int = Query(default=7, ge=0, le=365),
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return reminder_service.list_due(db, store_id=ctx.store_id, today=store.today_ist(), days=days)


@router.get("/{customer_id}")
def get_customer(
    customer_id: int,
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return customer_service.get_customer_detail(
            db, store_id=ctx.store_id, customer_id=customer_id
        )
    except CustomerNotFound:
        raise HTTPException(
            status_code=404, detail="Customer not found in the active store."
        ) from None


@router.patch("/{customer_id}", response_model=CustomerOutPhase2)
def update_customer(
    customer_id: int,
    payload: CustomerUpdate,
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return customer_service.update_customer_record(
            db,
            store_id=ctx.store_id,
            customer_id=customer_id,
            updates=payload.model_dump(exclude_unset=True),
            now=store.now_ist(),
        )
    except CustomerNotFound:
        raise HTTPException(
            status_code=404, detail="Customer not found in the active store."
        ) from None


@router.post("/{customer_id}/aliases", response_model=CustomerAliasOut, status_code=201)
def create_customer_alias(
    customer_id: int,
    payload: CustomerAliasCreate,
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return customer_service.add_customer_alias(
            db,
            store_id=ctx.store_id,
            customer_id=customer_id,
            alias=payload.alias,
            locale=payload.locale,
            now=store.now_ist(),
        )
    except CustomerNotFound:
        raise HTTPException(
            status_code=404, detail="Customer not found in the active store."
        ) from None


@router.delete("/{customer_id}/aliases/{alias_id}")
def delete_customer_alias(
    customer_id: int,
    alias_id: int,
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        deleted = customer_service.remove_customer_alias(
            db, store_id=ctx.store_id, customer_id=customer_id, alias_id=alias_id
        )
    except CustomerNotFound:
        raise HTTPException(
            status_code=404, detail="Customer not found in the active store."
        ) from None
    if not deleted:
        raise HTTPException(status_code=404, detail="Alias not found for this customer.")
    return {"deleted": True, "alias_id": alias_id}


@router.get("/{customer_id}/ledger")
def get_customer_ledger(
    customer_id: int,
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return customer_service.customer_statement(
            db,
            store_id=ctx.store_id,
            customer_id=customer_id,
            start_date=start_date,
            end_date=end_date,
        )
    except CustomerNotFound:
        raise HTTPException(
            status_code=404, detail="Customer not found in the active store."
        ) from None


@router.get("/{customer_id}/statement")
def get_customer_statement(
    customer_id: int,
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return customer_service.customer_statement(
            db,
            store_id=ctx.store_id,
            customer_id=customer_id,
            start_date=start_date,
            end_date=end_date,
        )
    except CustomerNotFound:
        raise HTTPException(
            status_code=404, detail="Customer not found in the active store."
        ) from None


class ReminderRequest(BaseModel):
    language: str = "en"


@router.post("/{customer_id}/reminder")
def customer_reminder(
    customer_id: int,
    payload: ReminderRequest,
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return reminder_service.build_reminder(
            db, store_id=ctx.store_id, customer_id=customer_id, language=payload.language
        )
    except CustomerNotFound:
        raise HTTPException(
            status_code=404, detail="Customer not found in the active store."
        ) from None
    except reminder_service.NothingDue:
        raise HTTPException(status_code=409, detail="This customer has nothing due.") from None
