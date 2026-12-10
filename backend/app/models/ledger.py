"""Store-scoped customer, transaction, ledger entry, and idempotency ORM models."""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Boolean,
    Computed,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Customer(Base):
    __tablename__ = "customers"
    __table_args__ = (
        Index("ix_customers_store_id", "store_id"),
        Index("ix_customers_store_phone", "store_id", "phone"),
        Index("ix_customers_store_status", "store_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    customer_code: Mapped[str] = mapped_column(
        String(32), nullable=False, default="", server_default=""
    )
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    phone: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    alternate_phone: Mapped[str] = mapped_column(
        String(30), nullable=False, default="", server_default=""
    )
    address: Mapped[str] = mapped_column(String(240), nullable=False, default="", server_default="")
    notes: Mapped[str] = mapped_column(String(400), nullable=False, default="", server_default="")
    account_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default="individual", server_default="individual"
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="active", server_default="active"
    )
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    updated_at: Mapped[str] = mapped_column(
        String(40), nullable=False, default="", server_default=""
    )


Index(
    "ix_customers_store_name_nocase",
    Customer.store_id,
    func.lower(Customer.name),
)
Index(
    "ux_customers_store_code",
    Customer.store_id,
    func.lower(Customer.customer_code),
    unique=True,
)


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        Index("ix_transactions_store_created", "store_id", "created_at"),
        Index("ix_transactions_store_customer", "store_id", "customer_id"),
        Index("ix_transactions_store_household", "store_id", "household_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    customer_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="RESTRICT"), nullable=True
    )
    household_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("household_accounts.id", ondelete="SET NULL"), nullable=True
    )
    purchased_by_customer_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="SET NULL"), nullable=True
    )
    paid_by_customer_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="SET NULL"), nullable=True
    )
    created_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    recorded_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    transaction_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="credit", server_default="credit"
    )
    adjustment_direction: Mapped[str | None] = mapped_column(String(10), nullable=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    amount: Mapped[float] = mapped_column(
        Float, Computed("amount_paise / 100.0", persisted=True)
    )
    note: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    reference_id: Mapped[str] = mapped_column(
        String(64), nullable=False, default="", server_default=""
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_reversed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reversed_by_tx_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reverses_tx_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"
    __table_args__ = (
        Index("ix_ledger_store_customer", "store_id", "customer_id"),
        Index("ix_ledger_store_household", "store_id", "household_id"),
        Index("ix_ledger_store_created", "store_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    transaction_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    customer_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="RESTRICT"), nullable=True
    )
    household_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("household_accounts.id", ondelete="SET NULL"), nullable=True
    )
    purchased_by_customer_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="SET NULL"), nullable=True
    )
    paid_by_customer_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="SET NULL"), nullable=True
    )
    entry_type: Mapped[str] = mapped_column(String(30), nullable=False)
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reverses_entry_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("ledger_entries.id", ondelete="SET NULL"), nullable=True
    )
    note: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    reference_id: Mapped[str] = mapped_column(
        String(64), nullable=False, default="", server_default=""
    )
    created_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"
    __table_args__ = (
        UniqueConstraint("store_id", "key", name="ux_idempotency_store_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    key: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    transaction_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    saved_at: Mapped[str] = mapped_column(String(40), nullable=False)
    undone: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
