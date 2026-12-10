"""Pydantic schemas for categories, units, products, aliases, stock movements, and arrivals."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")

MovementType = Literal[
    "opening_stock",
    "stock_in",
    "stock_adjustment_in",
    "stock_adjustment_out",
    "damaged_stock",
    "lost_stock",
    "stock_correction",
]


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=240)
    parent_id: int | None = Field(default=None, gt=0)


class CategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=240)
    parent_id: int | None = Field(default=None, gt=0)
    status: Literal["active", "inactive"] | None = None


class CategoryOut(BaseModel):
    id: int
    store_id: int
    parent_id: int | None
    parent_name: str | None = None
    name: str
    description: str
    status: str
    active_product_count: int = 0
    created_at: str
    updated_at: str


class UnitCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    code: str = Field(min_length=1, max_length=20)
    unit_family: Literal["count", "weight", "volume", "pack", "custom"] = "custom"
    canonical_num: int = Field(default=0, ge=0)
    canonical_den: int = Field(default=1, gt=0)
    is_fractional_allowed: bool = True


class UnitOut(BaseModel):
    id: int
    store_id: int
    name: str
    code: str
    unit_family: str
    canonical_num: int
    canonical_den: int
    is_fractional_allowed: bool
    status: str
    created_at: str


class ProductUnitConversionIn(BaseModel):
    unit_id: int = Field(gt=0)
    multiplier: Decimal = Field(gt=0, le=1000000)


class ProductUnitConversionOut(BaseModel):
    id: int
    product_id: int
    unit_id: int
    unit_name: str
    unit_code: str
    multiplier: float
    multiplier_milli: int


class ProductAliasCreate(BaseModel):
    alias: str = Field(min_length=1, max_length=100)
    locale: str = Field(default="en-IN", max_length=20)


class ProductAliasOut(BaseModel):
    id: int
    product_id: int
    alias: str
    locale: str
    created_at: str


class ProductCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=400)
    category_id: int | None = Field(default=None, gt=0)
    brand: str = Field(default="", max_length=80)
    primary_unit_id: int = Field(gt=0)
    purchase_price: Decimal = Field(default=Decimal("0"), ge=0, le=10000000)
    selling_price: Decimal = Field(default=Decimal("0"), ge=0, le=10000000)
    opening_stock: Decimal = Field(default=Decimal("0"), ge=0, le=10000000)
    opening_stock_unit_id: int | None = Field(default=None, gt=0)
    reorder_level: Decimal = Field(default=Decimal("0"), ge=0, le=10000000)
    barcode: str | None = Field(default=None, max_length=64)
    sku: str | None = Field(default=None, max_length=64)
    status: Literal["active", "inactive"] = "active"
    aliases: list[str] = Field(default_factory=list, max_length=30)
    unit_conversions: list[ProductUnitConversionIn] = Field(default_factory=list, max_length=20)

    @field_validator("barcode", "sku")
    @classmethod
    def _clean_optional_code(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=400)
    category_id: int | None = Field(default=None, gt=0)
    brand: str | None = Field(default=None, max_length=80)
    purchase_price: Decimal | None = Field(default=None, ge=0, le=10000000)
    selling_price: Decimal | None = Field(default=None, ge=0, le=10000000)
    reorder_level: Decimal | None = Field(default=None, ge=0, le=10000000)
    barcode: str | None = Field(default=None, max_length=64)
    sku: str | None = Field(default=None, max_length=64)
    status: Literal["active", "inactive"] | None = None

    @field_validator("barcode", "sku")
    @classmethod
    def _clean_optional_code(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        return cleaned or None


class StockAdjustmentCreate(BaseModel):
    product_id: int = Field(gt=0)
    movement_type: MovementType
    direction: Literal["in", "out"] | None = None
    quantity: Decimal = Field(gt=0, le=10000000)
    unit_id: int | None = Field(default=None, gt=0)
    reason: str = Field(min_length=2, max_length=240)
    unit_cost: Decimal | None = Field(default=None, ge=0, le=10000000)

    @model_validator(mode="after")
    def _check_direction(self) -> StockAdjustmentCreate:
        if self.movement_type == "stock_correction" and self.direction not in ("in", "out"):
            raise ValueError("stock_correction requires explicit direction ('in' or 'out').")
        return self


class StockArrivalItemIn(BaseModel):
    product_id: int = Field(gt=0)
    quantity: Decimal = Field(gt=0, le=10000000)
    unit_id: int | None = Field(default=None, gt=0)
    purchase_price: Decimal = Field(ge=0, le=10000000)


class StockArrivalCreate(BaseModel):
    supplier_reference: str = Field(default="", max_length=120)
    invoice_number: str = Field(default="", max_length=64)
    arrival_date: str | None = Field(default=None, max_length=20)
    notes: str = Field(default="", max_length=400)
    idempotency_key: str | None = None
    items: list[StockArrivalItemIn] = Field(min_length=1, max_length=100)

    @field_validator("idempotency_key")
    @classmethod
    def _check_key(cls, value: str | None) -> str | None:
        if value is not None and not IDEMPOTENCY_KEY_RE.match(value):
            raise ValueError("idempotency_key must be 8 to 64 letters, digits or hyphens.")
        return value


class ReverseArrivalRequest(BaseModel):
    reason: str = Field(default="Arrival cancelled", min_length=2, max_length=240)
