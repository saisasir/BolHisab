"""Multi-store management routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user, get_db
from app.i18n import resolve_locale, translate
from app.models.store import User
from app.schemas.store import (
    AddStoreMemberRequest,
    StoreCreate,
    StoreMemberResponse,
    StoreResponse,
    StoreUpdate,
)
from app.services import store_service

router = APIRouter(prefix="/api/v1/stores", tags=["stores"])


@router.get("", response_model=list[StoreResponse])
def list_stores(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[StoreResponse]:
    return store_service.list_accessible_stores(db, user)


@router.post("", response_model=StoreResponse)
def create_store(
    req: StoreCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StoreResponse:
    return store_service.create_store_for_user(db, user, req)


@router.patch("/{store_id}", response_model=StoreResponse)
def update_store(
    store_id: int,
    req: StoreUpdate,
    accept_language: str | None = Header(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StoreResponse:
    locale = resolve_locale(accept_language or user.display_language)
    try:
        return store_service.update_store_for_user(db, user, store_id, req)
    except store_service.StoreNotFound:
        raise HTTPException(
            status_code=404,
            detail=translate(locale, "error_store_not_found"),
        ) from None
    except store_service.StoreAccessDenied:
        raise HTTPException(
            status_code=403,
            detail=translate(locale, "error_store_access_denied"),
        ) from None
    except store_service.StorePermissionDenied:
        raise HTTPException(
            status_code=403,
            detail=translate(locale, "error_forbidden"),
        ) from None


@router.get("/{store_id}/members", response_model=list[StoreMemberResponse])
def list_members(
    store_id: int,
    accept_language: str | None = Header(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[StoreMemberResponse]:
    locale = resolve_locale(accept_language or user.display_language)
    try:
        return store_service.list_members_for_store(db, user, store_id)
    except store_service.StoreNotFound:
        raise HTTPException(
            status_code=404, detail=translate(locale, "error_store_not_found")
        ) from None
    except store_service.StoreAccessDenied:
        raise HTTPException(
            status_code=403, detail=translate(locale, "error_store_access_denied")
        ) from None


@router.post("/{store_id}/members", response_model=StoreMemberResponse)
def add_member(
    store_id: int,
    req: AddStoreMemberRequest,
    accept_language: str | None = Header(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StoreMemberResponse:
    locale = resolve_locale(accept_language or user.display_language)
    try:
        return store_service.add_member_to_store(db, user, store_id, req)
    except store_service.StoreNotFound:
        raise HTTPException(
            status_code=404, detail=translate(locale, "error_store_not_found")
        ) from None
    except store_service.StoreAccessDenied:
        raise HTTPException(
            status_code=403, detail=translate(locale, "error_store_access_denied")
        ) from None
    except store_service.StorePermissionDenied:
        raise HTTPException(
            status_code=403, detail=translate(locale, "error_forbidden")
        ) from None
    except store_service.MemberUserNotFound:
        raise HTTPException(status_code=404, detail="User not found.") from None
    except store_service.DuplicateStoreMembership:
        raise HTTPException(status_code=409, detail="User is already a store member.") from None
