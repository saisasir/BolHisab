"""Store-scoped household accounts, family members, and household statement routes."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app import store
from app.core.dependencies import StoreContext, get_db, get_store_context, require_roles
from app.schemas.household import (
    HouseholdCreate,
    HouseholdMemberCreate,
    HouseholdMemberOut,
    HouseholdMemberUpdate,
    HouseholdOut,
    HouseholdUpdate,
)
from app.services import household_service
from app.services.ledger_service import CustomerNotFound, HouseholdNotFound

router = APIRouter(prefix="/api/v1/households", tags=["households"])


@router.get("", response_model=list[HouseholdOut])
def list_households(
    q: str = Query(default=""),
    status: str | None = Query(default="active"),
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return household_service.list_households(db, store_id=ctx.store_id, q=q, status=status)


@router.post("", response_model=HouseholdOut, status_code=201)
def create_household(
    payload: HouseholdCreate,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return household_service.create_household_account(
            db,
            store_id=ctx.store_id,
            primary_customer_id=payload.primary_customer_id,
            household_name=payload.household_name,
            notes=payload.notes,
            members=[m.model_dump() for m in payload.members],
            now=store.now_ist(),
        )
    except CustomerNotFound:
        raise HTTPException(
            status_code=404, detail="Customer not found in the active store."
        ) from None
    except household_service.DuplicateMembershipError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.get("/{household_id}", response_model=HouseholdOut)
def get_household(
    household_id: int,
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return household_service.get_household_detail(
            db, store_id=ctx.store_id, household_id=household_id
        )
    except HouseholdNotFound:
        raise HTTPException(
            status_code=404, detail="Household not found in the active store."
        ) from None


@router.patch("/{household_id}", response_model=HouseholdOut)
def update_household(
    household_id: int,
    payload: HouseholdUpdate,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return household_service.update_household_account(
            db,
            store_id=ctx.store_id,
            household_id=household_id,
            updates=payload.model_dump(exclude_unset=True),
            now=store.now_ist(),
        )
    except HouseholdNotFound:
        raise HTTPException(
            status_code=404, detail="Household not found in the active store."
        ) from None


@router.post("/{household_id}/members", response_model=HouseholdMemberOut, status_code=201)
def add_household_member(
    household_id: int,
    payload: HouseholdMemberCreate,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return household_service.add_household_member(
            db,
            store_id=ctx.store_id,
            household_id=household_id,
            customer_id=payload.customer_id,
            relationship=payload.relationship,
            role=payload.role,
            can_make_purchases=payload.can_make_purchases,
            can_make_payments=payload.can_make_payments,
            now=store.now_ist(),
        )
    except (HouseholdNotFound, CustomerNotFound):
        raise HTTPException(
            status_code=404, detail="Household or customer not found in the active store."
        ) from None
    except household_service.DuplicateMembershipError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.patch("/{household_id}/members/{member_id}", response_model=HouseholdMemberOut)
def update_household_member(
    household_id: int,
    member_id: int,
    payload: HouseholdMemberUpdate,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return household_service.update_household_member(
            db,
            store_id=ctx.store_id,
            household_id=household_id,
            member_id=member_id,
            updates=payload.model_dump(exclude_unset=True),
            now=store.now_ist(),
        )
    except (HouseholdNotFound, household_service.HouseholdMemberNotFound):
        raise HTTPException(
            status_code=404, detail="Household member not found in the active store."
        ) from None


@router.delete("/{household_id}/members/{member_id}", response_model=HouseholdMemberOut)
def remove_household_member(
    household_id: int,
    member_id: int,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Deactivate a member without deleting historical financial records."""
    try:
        return household_service.deactivate_household_member(
            db,
            store_id=ctx.store_id,
            household_id=household_id,
            member_id=member_id,
            now=store.now_ist(),
        )
    except (HouseholdNotFound, household_service.HouseholdMemberNotFound):
        raise HTTPException(
            status_code=404, detail="Household member not found in the active store."
        ) from None
    except household_service.PrimaryMemberRemovalError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.get("/{household_id}/ledger")
def get_household_ledger(
    household_id: int,
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return household_service.household_statement(
            db,
            store_id=ctx.store_id,
            household_id=household_id,
            start_date=start_date,
            end_date=end_date,
        )
    except HouseholdNotFound:
        raise HTTPException(
            status_code=404, detail="Household not found in the active store."
        ) from None


@router.get("/{household_id}/statement")
def get_household_statement(
    household_id: int,
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return household_service.household_statement(
            db,
            store_id=ctx.store_id,
            household_id=household_id,
            start_date=start_date,
            end_date=end_date,
        )
    except HouseholdNotFound:
        raise HTTPException(
            status_code=404, detail="Household not found in the active store."
        ) from None
