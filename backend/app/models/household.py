"""Household account, family member, and customer alias ORM models."""

from __future__ import annotations

from sqlalchemy import (
    Boolean,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class CustomerAlias(Base):
    __tablename__ = "customer_aliases"
    __table_args__ = (
        Index("ix_customer_aliases_store_id", "store_id"),
        Index("ix_customer_aliases_customer_id", "customer_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False
    )
    alias: Mapped[str] = mapped_column(String(80), nullable=False)
    locale: Mapped[str] = mapped_column(String(20), nullable=False, default="en-IN")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default="")


Index(
    "ux_customer_aliases_customer_alias_nocase",
    CustomerAlias.customer_id,
    func.lower(CustomerAlias.alias),
    unique=True,
)
Index(
    "ix_customer_aliases_store_alias_nocase",
    CustomerAlias.store_id,
    func.lower(CustomerAlias.alias),
)


class HouseholdAccount(Base):
    __tablename__ = "household_accounts"
    __table_args__ = (
        Index("ix_household_accounts_store_id", "store_id"),
        Index("ix_household_accounts_primary_customer", "primary_customer_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    primary_customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    household_name: Mapped[str] = mapped_column(String(100), nullable=False)
    notes: Mapped[str] = mapped_column(String(400), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, default="")


class HouseholdMember(Base):
    __tablename__ = "household_members"
    __table_args__ = (
        UniqueConstraint("household_id", "customer_id", name="ux_household_members_pair"),
        Index("ix_household_members_store_id", "store_id"),
        Index("ix_household_members_household_id", "household_id"),
        Index("ix_household_members_customer_id", "customer_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    household_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("household_accounts.id", ondelete="CASCADE"), nullable=False
    )
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    relationship: Mapped[str] = mapped_column(String(40), nullable=False, default="family")
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="family_member")
    can_make_purchases: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    can_make_payments: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, default="")
