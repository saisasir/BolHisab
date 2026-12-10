"""Store-scoped categories, units, products, packaging conversions, and aliases routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import store
from app.core.dependencies import StoreContext, get_db, get_store_context, require_roles
from app.schemas.inventory import (
    CategoryCreate,
    CategoryOut,
    CategoryUpdate,
    ProductAliasCreate,
    ProductAliasOut,
    ProductCreate,
    ProductUnitConversionIn,
    ProductUnitConversionOut,
    ProductUpdate,
    UnitCreate,
    UnitOut,
)
from app.services import catalogue_service

router = APIRouter(prefix="/api/v1", tags=["catalogue"])


class ProductsPageOut(BaseModel):
    items: list[dict[str, Any]]
    total: int
    page: int
    page_size: int


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------


@router.get("/categories", response_model=list[CategoryOut])
def list_categories(
    status: str | None = Query(default=None),
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return catalogue_service.list_categories(db, store_id=ctx.store_id, status=status)


@router.post("/categories", response_model=CategoryOut, status_code=201)
def create_category(
    payload: CategoryCreate,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return catalogue_service.create_category(
            db,
            store_id=ctx.store_id,
            name=payload.name,
            description=payload.description,
            parent_id=payload.parent_id,
            now=store.now_ist(),
        )
    except catalogue_service.DuplicateCategoryError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except catalogue_service.CategoryNotFound:
        raise HTTPException(status_code=404, detail="Parent category not found.") from None


@router.patch("/categories/{category_id}", response_model=CategoryOut)
def update_category(
    category_id: int,
    payload: CategoryUpdate,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return catalogue_service.update_category(
            db,
            store_id=ctx.store_id,
            category_id=category_id,
            updates=payload.model_dump(exclude_unset=True),
            now=store.now_ist(),
        )
    except catalogue_service.CategoryNotFound:
        raise HTTPException(status_code=404, detail="Category not found.") from None
    except (
        catalogue_service.DuplicateCategoryError,
        catalogue_service.CategoryHasActiveProducts,
    ) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


# ---------------------------------------------------------------------------
# Units
# ---------------------------------------------------------------------------


@router.get("/units", response_model=list[UnitOut])
def list_units(
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return catalogue_service.list_units(db, store_id=ctx.store_id, now=store.now_ist())


@router.post("/units", response_model=UnitOut, status_code=201)
def create_unit(
    payload: UnitCreate,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return catalogue_service.create_unit(
            db,
            store_id=ctx.store_id,
            name=payload.name,
            code=payload.code,
            unit_family=payload.unit_family,
            canonical_num=payload.canonical_num,
            canonical_den=payload.canonical_den,
            is_fractional_allowed=payload.is_fractional_allowed,
            now=store.now_ist(),
        )
    except catalogue_service.DuplicateUnitError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


# ---------------------------------------------------------------------------
# Products & Aliases
# ---------------------------------------------------------------------------


@router.get("/products", response_model=ProductsPageOut)
def list_products(
    q: str = Query(default=""),
    category_id: int | None = Query(default=None),
    status: str | None = Query(default=None),
    stock_filter: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return catalogue_service.list_products(
        db,
        store_id=ctx.store_id,
        q=q,
        category_id=category_id,
        status=status,
        stock_filter=stock_filter,
        page=page,
        page_size=page_size,
    )


@router.post("/products", status_code=201)
def create_product(
    payload: ProductCreate,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return catalogue_service.create_product(
            db,
            store_id=ctx.store_id,
            user_id=ctx.user_id,
            payload=payload.model_dump(),
            now=store.now_ist(),
        )
    except catalogue_service.DuplicateProductCodeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except (catalogue_service.UnitNotFound, catalogue_service.CategoryNotFound) as exc:
        raise HTTPException(status_code=404, detail=f"Reference not found: {exc}") from None
    except (catalogue_service.InvalidUnitConversionError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.get("/products/{product_id}")
def get_product(
    product_id: int,
    ctx: StoreContext = Depends(get_store_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return catalogue_service.get_product_detail(
            db, store_id=ctx.store_id, product_id=product_id
        )
    except catalogue_service.ProductNotFound:
        raise HTTPException(status_code=404, detail="Product not found.") from None


@router.patch("/products/{product_id}")
def update_product(
    product_id: int,
    payload: ProductUpdate,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return catalogue_service.update_product(
            db,
            store_id=ctx.store_id,
            product_id=product_id,
            updates=payload.model_dump(exclude_unset=True),
            now=store.now_ist(),
        )
    except catalogue_service.ProductNotFound:
        raise HTTPException(status_code=404, detail="Product not found.") from None
    except catalogue_service.CategoryNotFound:
        raise HTTPException(status_code=404, detail="Category not found.") from None
    except catalogue_service.DuplicateProductCodeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.post("/products/{product_id}/aliases", response_model=ProductAliasOut, status_code=201)
def create_product_alias(
    product_id: int,
    payload: ProductAliasCreate,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return catalogue_service.add_product_alias(
            db,
            store_id=ctx.store_id,
            product_id=product_id,
            alias=payload.alias,
            locale=payload.locale,
            now=store.now_ist(),
        )
    except catalogue_service.ProductNotFound:
        raise HTTPException(status_code=404, detail="Product not found.") from None


@router.delete("/products/{product_id}/aliases/{alias_id}")
def delete_product_alias(
    product_id: int,
    alias_id: int,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        deleted = catalogue_service.remove_product_alias(
            db, store_id=ctx.store_id, product_id=product_id, alias_id=alias_id
        )
    except catalogue_service.ProductNotFound:
        raise HTTPException(status_code=404, detail="Product not found.") from None
    if not deleted:
        raise HTTPException(status_code=404, detail="Alias not found.")
    return {"deleted": True, "alias_id": alias_id}


@router.post(
    "/products/{product_id}/conversions",
    response_model=ProductUnitConversionOut,
    status_code=201,
)
def add_product_conversion(
    product_id: int,
    payload: ProductUnitConversionIn,
    ctx: StoreContext = Depends(require_roles("owner", "manager")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return catalogue_service.add_product_conversion(
            db,
            store_id=ctx.store_id,
            product_id=product_id,
            unit_id=payload.unit_id,
            multiplier=payload.multiplier,
            now=store.now_ist(),
        )
    except (catalogue_service.ProductNotFound, catalogue_service.UnitNotFound):
        raise HTTPException(status_code=404, detail="Product or unit not found.") from None
    except catalogue_service.InvalidUnitConversionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


_ = Field
