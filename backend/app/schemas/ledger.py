"""Customer, transaction, dashboard, and command interpretation schemas."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.services.voice_service import valid_customer_name

IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")


class InterpretRequest(BaseModel):
    text: str = Field(min_length=2, max_length=500)
    input_language: str | None = None
    response_language: str | None = None


class TransactionCreate(BaseModel):
    kind: Literal["credit", "payment", "expense"]
    amount: Decimal = Field(gt=0, le=10000000)
    customer: str | None = None
    customer_id: int | None = Field(default=None, gt=0)
    household_id: int | None = Field(default=None, gt=0)
    purchased_by_customer_id: int | None = Field(default=None, gt=0)
    paid_by_customer_id: int | None = Field(default=None, gt=0)
    transaction_type: (
        Literal["credit", "payment", "expense", "adjustment"] | None
    ) = None
    adjustment_direction: Literal["debit", "credit"] | None = None
    note: str = Field(default="", max_length=200)
    description: str | None = Field(default=None, max_length=200)
    idempotency_key: str | None = None
    response_language: str | None = None

    @field_validator("customer")
    @classmethod
    def _check_customer(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not valid_customer_name(stripped):
            raise ValueError(
                "Customer name must be 1 to 60 letters, digits, spaces, '.', apostrophe or hyphen."
            )
        return stripped

    @field_validator("idempotency_key")
    @classmethod
    def _check_key(cls, value: str | None) -> str | None:
        if value is not None and not IDEMPOTENCY_KEY_RE.match(value):
            raise ValueError("idempotency_key must be 8 to 64 letters, digits or hyphens.")
        return value

    @model_validator(mode="after")
    def _check_kind_and_customer(self) -> TransactionCreate:
        if self.kind == "expense" and (self.customer or self.customer_id or self.household_id):
            raise ValueError("An expense cannot have a customer or household.")
        if (
            self.kind in ("credit", "payment")
            and not self.customer
            and self.customer_id is None
            and self.household_id is None
        ):
            raise ValueError("A credit or payment needs a customer or household.")
        if self.transaction_type == "adjustment" and self.adjustment_direction not in (
            "debit",
            "credit",
        ):
            raise ValueError("An adjustment requires adjustment_direction ('debit' or 'credit').")
        return self

    def resolved_note(self) -> str:
        if self.description is not None and self.description.strip():
            return self.description.strip()[:200]
        return self.note.strip()[:200]


class CustomerOut(BaseModel):
    id: int
    name: str
    phone: str
    balance: float


class TransactionOut(BaseModel):
    id: int
    customer_id: int | None
    customer_name: str | None
    kind: str
    amount: float
    note: str
    created_at: str
    is_reversed: bool = False


class DashboardOut(BaseModel):
    total_outstanding: float
    collected_today: float
    credit_today: float
    expenses_today: float
