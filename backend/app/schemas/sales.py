"""Pydantic request and response schemas for Phase 4 POS billing and sales."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Literal

from pydantic import AliasChoices, BaseModel, Field, field_validator, model_validator

IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

PaymentMethod = Literal["cash", "upi", "card"]
ReversalOutcome = Literal["advance", "refund"]
ReturnOutcome = Literal["credit_adjust", "advance", "refund"]
ReturnCondition = Literal["resalable", "damaged", "expired", "sample"]


def _validate_idempotency_key(value: str | None) -> str | None:
    if value is not None and not IDEMPOTENCY_KEY_RE.match(value):
        raise ValueError("idempotency_key must be 8 to 64 letters, digits, underscores or hyphens.")
    return value


class SalePaymentIn(BaseModel):
    method: PaymentMethod
    amount: Decimal = Field(gt=0, le=10000000)
    reference_no: str | None = Field(default=None, max_length=64)


class SaleItemIn(BaseModel):
    product_id: int = Field(gt=0)
    quantity: Decimal = Field(gt=0, le=10000000)
    unit_id: int | None = Field(default=None, gt=0)
    unit_selling_price: Decimal | None = Field(default=None, ge=0, le=10000000)
    line_discount: Decimal = Field(default=Decimal("0"), ge=0, le=10000000)


class AdvanceAllocationIn(BaseModel):
    source_sale_id: int = Field(gt=0)
    amount: Decimal = Field(gt=0, le=10000000)


class SaleCreate(BaseModel):
    customer_id: int | None = Field(default=None, gt=0)
    household_id: int | None = Field(default=None, gt=0)
    purchased_by_customer_id: int | None = Field(default=None, gt=0)
    paid_by_customer_id: int | None = Field(default=None, gt=0)
    items: list[SaleItemIn] = Field(min_length=1, max_length=100)
    discount: Decimal = Field(default=Decimal("0"), ge=0, le=10000000)
    idempotency_key: str | None = None
    notes: str = Field(default="", max_length=400)
    payments: list[SalePaymentIn] = Field(default_factory=list, max_length=20)
    advance_allocations: list[AdvanceAllocationIn] = Field(default_factory=list, max_length=20)

    @field_validator("idempotency_key")
    @classmethod
    def _check_key(cls, value: str | None) -> str | None:
        return _validate_idempotency_key(value)

    @model_validator(mode="after")
    def _validate_structure(self) -> SaleCreate:
        _ = sum((p.amount for p in self.payments), Decimal("0"))
        return self


class SalePaymentCollectionIn(BaseModel):
    method: PaymentMethod
    amount: Decimal = Field(gt=0, le=10000000)
    paid_by_customer_id: int | None = Field(default=None, gt=0)
    reference_no: str | None = Field(default=None, max_length=64)
    idempotency_key: str | None = None

    @field_validator("idempotency_key")
    @classmethod
    def _check_key(cls, value: str | None) -> str | None:
        return _validate_idempotency_key(value)


class ReturnConditionIn(BaseModel):
    sale_item_id: int = Field(gt=0)
    condition: ReturnCondition = "resalable"
    reason: str = Field(default="", max_length=240)

    @model_validator(mode="after")
    def _require_loss_reason(self) -> ReturnConditionIn:
        if self.condition in ("damaged", "expired") and not self.reason.strip():
            raise ValueError("Reason is required when return condition is damaged or expired.")
        return self


class SaleReverseRequest(BaseModel):
    reason: str = Field(min_length=2, max_length=240)
    outcome: ReversalOutcome = "advance"
    collection_refund_method: PaymentMethod | None = None
    return_conditions: list[ReturnConditionIn] = Field(default_factory=list)
    idempotency_key: str | None = None

    @field_validator("idempotency_key")
    @classmethod
    def _check_key(cls, value: str | None) -> str | None:
        return _validate_idempotency_key(value)


class SaleRefundRequest(BaseModel):
    payment_id: int = Field(gt=0)
    amount: Decimal = Field(gt=0, le=10000000)
    method: PaymentMethod | None = None
    reason: str = Field(min_length=2, max_length=240)
    idempotency_key: str | None = None

    @field_validator("idempotency_key")
    @classmethod
    def _check_key(cls, value: str | None) -> str | None:
        return _validate_idempotency_key(value)


class SaleRefundFailRequest(BaseModel):
    failure_reason: str = Field(min_length=2, max_length=240)


class SaleRefundCancelRequest(BaseModel):
    reason: str = Field(min_length=2, max_length=240)


class SaleReturnItemIn(BaseModel):
    sale_item_id: int = Field(gt=0)
    quantity: Decimal = Field(gt=0, le=10000000)
    condition: ReturnCondition = Field(
        default="resalable",
        validation_alias=AliasChoices("condition", "return_condition"),
    )
    reason: str = Field(
        default="",
        max_length=240,
        validation_alias=AliasChoices("reason", "condition_reason"),
    )

    @model_validator(mode="after")
    def _require_loss_reason(self) -> SaleReturnItemIn:
        if self.condition in ("damaged", "expired") and not self.reason.strip():
            raise ValueError("Reason is required when return condition is damaged or expired.")
        return self


class SaleReturnCreate(BaseModel):
    reason: str = Field(min_length=2, max_length=240)
    outcome: ReturnOutcome = "refund"
    refund_method: PaymentMethod | None = None
    items: list[SaleReturnItemIn] = Field(min_length=1, max_length=100)
    idempotency_key: str | None = None

    @field_validator("idempotency_key")
    @classmethod
    def _check_key(cls, value: str | None) -> str | None:
        return _validate_idempotency_key(value)


class ApplyAdvanceRequest(BaseModel):
    allocations: list[AdvanceAllocationIn] = Field(min_length=1, max_length=20)
    idempotency_key: str | None = None

    @field_validator("idempotency_key")
    @classmethod
    def _check_key(cls, value: str | None) -> str | None:
        return _validate_idempotency_key(value)
