"""Pydantic schemas for customers, aliases, duplicate confirmation, and statements."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.services.voice_service import valid_customer_name


class CustomerCreate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    phone: str = Field(default="", max_length=30)
    alternate_phone: str = Field(default="", max_length=30)
    address: str = Field(default="", max_length=240)
    notes: str = Field(default="", max_length=400)
    account_type: Literal["individual", "household"] = "individual"
    status: Literal["active", "inactive"] = "active"
    aliases: list[str] = Field(default_factory=list, max_length=20)
    confirm_duplicate: bool = False

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str) -> str:
        stripped = value.strip()
        if not valid_customer_name(stripped):
            raise ValueError(
                "Customer name must be 1 to 60 letters, digits, spaces, '.', apostrophe or hyphen."
            )
        return stripped


class CustomerUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    phone: str | None = Field(default=None, max_length=30)
    alternate_phone: str | None = Field(default=None, max_length=30)
    address: str | None = Field(default=None, max_length=240)
    notes: str | None = Field(default=None, max_length=400)
    account_type: Literal["individual", "household"] | None = None
    status: Literal["active", "inactive"] | None = None

    @field_validator("name")
    @classmethod
    def _check_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not valid_customer_name(stripped):
            raise ValueError(
                "Customer name must be 1 to 60 letters, digits, spaces, '.', apostrophe or hyphen."
            )
        return stripped


class CustomerAliasCreate(BaseModel):
    alias: str = Field(min_length=1, max_length=80)
    locale: str = Field(default="en-IN", max_length=20)


class CustomerAliasOut(BaseModel):
    id: int
    customer_id: int
    alias: str
    locale: str
    created_at: str


class CustomerOutPhase2(BaseModel):
    id: int
    store_id: int
    customer_code: str
    name: str
    phone: str
    alternate_phone: str
    address: str
    notes: str
    account_type: str
    status: str
    balance_paise: int
    balance: float
    outstanding_paise: int
    outstanding: float
    advance_paise: int
    advance: float
    balance_status: Literal["due", "settled", "advance"]
    transaction_count: int = 0
    household_id: int | None = None
    household_name: str | None = None
    household_primary_customer_id: int | None = None
    household_role: str | None = None
    aliases: list[CustomerAliasOut] = Field(default_factory=list)
    created_at: str
    updated_at: str


class CustomerListOut(BaseModel):
    items: list[CustomerOutPhase2]
    total: int
    page: int
    page_size: int
