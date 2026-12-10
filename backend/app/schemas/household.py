"""Pydantic schemas for household accounts and family members."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

HouseholdRole = Literal["primary", "family_member", "authorized_purchaser", "authorized_payer"]
HouseholdStatus = Literal["active", "inactive"]


class HouseholdMemberCreate(BaseModel):
    customer_id: int = Field(gt=0)
    relationship: str = Field(default="family", min_length=1, max_length=40)
    role: HouseholdRole = "family_member"
    can_make_purchases: bool = True
    can_make_payments: bool = True


class HouseholdMemberUpdate(BaseModel):
    relationship: str | None = Field(default=None, min_length=1, max_length=40)
    role: HouseholdRole | None = None
    can_make_purchases: bool | None = None
    can_make_payments: bool | None = None
    status: HouseholdStatus | None = None


class HouseholdMemberOut(BaseModel):
    id: int
    store_id: int
    household_id: int
    customer_id: int
    customer_name: str
    customer_code: str
    phone: str
    relationship: str
    role: str
    can_make_purchases: bool
    can_make_payments: bool
    status: str
    created_at: str
    updated_at: str


class HouseholdCreate(BaseModel):
    primary_customer_id: int = Field(gt=0)
    household_name: str = Field(min_length=1, max_length=100)
    notes: str = Field(default="", max_length=400)
    members: list[HouseholdMemberCreate] = Field(default_factory=list)


class HouseholdUpdate(BaseModel):
    household_name: str | None = Field(default=None, min_length=1, max_length=100)
    notes: str | None = Field(default=None, max_length=400)
    status: HouseholdStatus | None = None


class HouseholdOut(BaseModel):
    id: int
    store_id: int
    primary_customer_id: int
    primary_customer_name: str
    primary_customer_code: str
    household_name: str
    notes: str
    status: str
    balance_paise: int
    balance: float
    outstanding_paise: int
    outstanding: float
    advance_paise: int
    advance: float
    balance_status: Literal["due", "settled", "advance"]
    member_count: int
    members: list[HouseholdMemberOut] = Field(default_factory=list)
    created_at: str
    updated_at: str
