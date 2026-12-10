"""Store-scoped POS sales, sale items, payments, and refund lifecycle ORM models."""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Sale(Base):
    __tablename__ = "sales"
    __table_args__ = (
        Index("ix_sales_store_created", "store_id", "created_at"),
        Index("ix_sales_store_customer", "store_id", "customer_id"),
        Index("ix_sales_store_household", "store_id", "household_id"),
        Index("ix_sales_store_status", "store_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    reference_id: Mapped[str] = mapped_column(
        String(64), nullable=False, default="", server_default=""
    )
    customer_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="SET NULL"), nullable=True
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
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="posted", server_default="posted"
    )
    subtotal_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    discount_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    tax_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    total_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    initial_paid_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    original_credit_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    credit_collected_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    credit_reversed_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    credit_retained_advance_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    credit_refunded_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    returned_total_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    advance_applied_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    credit_transaction_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )
    is_reversed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    reverses_sale_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("sales.id", ondelete="SET NULL"), nullable=True
    )
    reversed_by_sale_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("sales.id", ondelete="SET NULL"), nullable=True
    )
    reversal_outcome: Mapped[str | None] = mapped_column(String(20), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payload_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    notes: Mapped[str] = mapped_column(String(400), nullable=False, default="", server_default="")
    recorded_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)

    @property
    def net_credit_position_paise(self) -> int:
        """Signed credit position on this sale (+ receivable, - advance, 0 settled)."""
        return (
            (self.original_credit_paise - self.credit_reversed_paise)
            - (self.credit_collected_paise - self.credit_refunded_paise)
            - self.advance_applied_paise
        )

    @property
    def outstanding_credit_paise(self) -> int:
        """Derived collectible credit on this sale (>= 0)."""
        return max(0, self.net_credit_position_paise)

    @property
    def sale_advance_paise(self) -> int:
        """Derived advance created/held from unrefunded collections on this sale (>= 0)."""
        return max(0, -self.net_credit_position_paise)


Index(
    "ux_sales_store_idem",
    Sale.store_id,
    Sale.idempotency_key,
    unique=True,
    sqlite_where=text("idempotency_key IS NOT NULL"),
    postgresql_where=text("idempotency_key IS NOT NULL"),
)


class SaleItem(Base):
    __tablename__ = "sale_items"
    __table_args__ = (
        Index("ix_sale_items_sale", "sale_id"),
        Index("ix_sale_items_product", "store_id", "product_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    sale_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sales.id", ondelete="CASCADE"), nullable=False
    )
    product_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    unit_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("units.id", ondelete="RESTRICT"), nullable=False
    )
    quantity_milli: Mapped[int] = mapped_column(BigInteger, nullable=False)
    quantity_base_milli: Mapped[int] = mapped_column(BigInteger, nullable=False)
    unit_selling_price_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    unit_purchase_price_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    line_discount_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    line_total_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    product_name_snapshot: Mapped[str] = mapped_column(String(120), nullable=False)
    product_code_snapshot: Mapped[str] = mapped_column(String(32), nullable=False)
    unit_name_snapshot: Mapped[str] = mapped_column(String(50), nullable=False)
    stock_movement_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("stock_movements.id", ondelete="SET NULL"), nullable=True
    )


class SalePayment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        Index("ix_payments_sale", "sale_id"),
        Index("ix_payments_store_sale_type", "store_id", "sale_id", "payment_type"),
        Index("ix_payments_original_payment", "original_payment_id"),
        CheckConstraint(
            "(payment_type IN ('initial', 'collection') AND amount_paise > 0) OR "
            "(payment_type = 'refund_audit' AND amount_paise < 0)",
            name="ck_payments_type_amount_sign",
        ),
        CheckConstraint("method IN ('cash', 'upi', 'card')", name="ck_payments_method_valid"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    sale_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sales.id", ondelete="CASCADE"), nullable=False
    )
    payment_type: Mapped[str] = mapped_column(String(20), nullable=False)
    method: Mapped[str] = mapped_column(String(20), nullable=False)
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reference_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    original_payment_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("payments.id", ondelete="SET NULL"), nullable=True
    )
    ledger_transaction_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    recorded_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


Index(
    "ux_payments_sale_idem",
    SalePayment.store_id,
    SalePayment.sale_id,
    SalePayment.idempotency_key,
    unique=True,
    sqlite_where=text("idempotency_key IS NOT NULL"),
    postgresql_where=text("idempotency_key IS NOT NULL"),
)


class SaleRefund(Base):
    __tablename__ = "sale_refunds"
    __table_args__ = (
        Index("ix_sale_refunds_sale", "store_id", "sale_id", "status"),
        Index("ix_sale_refunds_payment", "payment_id", "status"),
        Index("ix_sale_refunds_return", "sale_return_id"),
        CheckConstraint("amount_paise > 0", name="ck_sale_refunds_amount_pos"),
        CheckConstraint(
            "method IN ('cash', 'upi', 'card')",
            name="ck_sale_refunds_method_valid",
        ),
        CheckConstraint(
            "status IN ('pending', 'processed', 'failed', 'cancelled')",
            name="ck_sale_refunds_status_valid",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    sale_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sales.id", ondelete="CASCADE"), nullable=False
    )
    payment_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("payments.id", ondelete="RESTRICT"), nullable=False
    )
    audit_payment_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("payments.id", ondelete="SET NULL"), nullable=True
    )
    sale_return_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("sale_returns.id", ondelete="SET NULL"), nullable=True
    )
    method: Mapped[str] = mapped_column(String(20), nullable=False)
    source_payment_method: Mapped[str | None] = mapped_column(String(20), nullable=True)
    consumes_retained_advance: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reason: Mapped[str] = mapped_column(String(240), nullable=False, default="", server_default="")
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", server_default="pending"
    )
    failure_reason: Mapped[str | None] = mapped_column(String(240), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payload_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    initiated_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    processed_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    processed_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)


Index(
    "ux_sale_refunds_store_idem",
    SaleRefund.store_id,
    SaleRefund.idempotency_key,
    unique=True,
    sqlite_where=text("idempotency_key IS NOT NULL"),
    postgresql_where=text("idempotency_key IS NOT NULL"),
)
Index(
    "ux_sale_refunds_audit_payment",
    SaleRefund.audit_payment_id,
    unique=True,
    sqlite_where=text("audit_payment_id IS NOT NULL"),
    postgresql_where=text("audit_payment_id IS NOT NULL"),
)


class SaleReturn(Base):
    __tablename__ = "sale_returns"
    __table_args__ = (
        Index("ix_sale_returns_store_sale", "store_id", "sale_id", "created_at"),
        CheckConstraint(
            "outcome IN ('credit_adjust', 'advance', 'refund')",
            name="ck_sale_returns_outcome_valid",
        ),
        CheckConstraint("returned_total_paise > 0", name="ck_sale_returns_total_pos"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    sale_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sales.id", ondelete="CASCADE"), nullable=False
    )
    reference_id: Mapped[str] = mapped_column(
        String(64), nullable=False, default="", server_default=""
    )
    reason: Mapped[str] = mapped_column(String(240), nullable=False)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    refund_method: Mapped[str | None] = mapped_column(String(20), nullable=True)
    returned_subtotal_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    bill_discount_share_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    returned_total_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    credit_reduced_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    advance_restored_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    advance_retained_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    refund_amount_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    credit_adjustment_tx_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )
    advance_adjustment_tx_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payload_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    recorded_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)


Index(
    "ux_sale_returns_store_idem",
    SaleReturn.store_id,
    SaleReturn.idempotency_key,
    unique=True,
    sqlite_where=text("idempotency_key IS NOT NULL"),
    postgresql_where=text("idempotency_key IS NOT NULL"),
)


class SaleReturnItem(Base):
    __tablename__ = "sale_return_items"
    __table_args__ = (
        UniqueConstraint(
            "sale_return_id",
            "sale_item_id",
            "return_condition",
            name="ux_sale_return_items_item_cond",
        ),
        Index("ix_sale_return_items_sale_item", "store_id", "sale_item_id"),
        CheckConstraint("quantity_milli > 0", name="ck_sale_return_items_qty_pos"),
        CheckConstraint("quantity_base_milli > 0", name="ck_sale_return_items_base_pos"),
        CheckConstraint(
            "return_condition IN ('resalable', 'damaged', 'expired', 'sample')",
            name="ck_sale_return_items_cond_valid",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    sale_return_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sale_returns.id", ondelete="CASCADE"), nullable=False
    )
    sale_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sales.id", ondelete="CASCADE"), nullable=False
    )
    sale_item_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sale_items.id", ondelete="RESTRICT"), nullable=False
    )
    product_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    unit_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("units.id", ondelete="RESTRICT"), nullable=False
    )
    quantity_milli: Mapped[int] = mapped_column(BigInteger, nullable=False)
    quantity_base_milli: Mapped[int] = mapped_column(BigInteger, nullable=False)
    return_condition: Mapped[str] = mapped_column(String(20), nullable=False)
    condition_reason: Mapped[str] = mapped_column(
        String(240), nullable=False, default="", server_default=""
    )
    gross_amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    line_discount_share_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    bill_discount_share_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    net_return_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    stock_movement_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("stock_movements.id", ondelete="SET NULL"), nullable=True
    )
    writeoff_movement_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("stock_movements.id", ondelete="SET NULL"), nullable=True
    )


class AdvanceAllocation(Base):
    __tablename__ = "advance_allocations"
    __table_args__ = (
        Index("ix_adv_alloc_store_cust", "store_id", "customer_id"),
        Index("ix_adv_alloc_dest", "store_id", "dest_sale_id"),
        CheckConstraint("applied_paise > 0", name="ck_adv_alloc_applied_pos"),
        CheckConstraint(
            "reversed_paise >= 0 AND reversed_paise <= applied_paise",
            name="ck_adv_alloc_rev_bounds",
        ),
        CheckConstraint(
            "status IN ('active', 'partially_reversed', 'fully_reversed')",
            name="ck_adv_alloc_status_valid",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    source_sale_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sales.id", ondelete="CASCADE"), nullable=False
    )
    dest_sale_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sales.id", ondelete="CASCADE"), nullable=False
    )
    applied_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reversed_paise: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="active", server_default="active"
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payload_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    recorded_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)

    @property
    def remaining_applied_paise(self) -> int:
        return self.applied_paise - self.reversed_paise


Index(
    "ux_advance_alloc_store_idem",
    AdvanceAllocation.store_id,
    AdvanceAllocation.idempotency_key,
    unique=True,
    sqlite_where=text("idempotency_key IS NOT NULL"),
    postgresql_where=text("idempotency_key IS NOT NULL"),
)


class AdvanceAllocationReversal(Base):
    __tablename__ = "advance_allocation_reversals"
    __table_args__ = (
        Index("ix_adv_alloc_rev_alloc", "store_id", "advance_allocation_id"),
        Index("ix_adv_alloc_rev_return", "sale_return_id"),
        CheckConstraint("amount_paise > 0", name="ck_adv_alloc_rev_amount_pos"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    advance_allocation_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("advance_allocations.id", ondelete="CASCADE"), nullable=False
    )
    sale_return_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("sale_returns.id", ondelete="SET NULL"), nullable=True
    )
    source_sale_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sales.id", ondelete="CASCADE"), nullable=False
    )
    dest_sale_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sales.id", ondelete="CASCADE"), nullable=False
    )
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    ledger_transaction_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )
    reason: Mapped[str] = mapped_column(String(240), nullable=False, default="", server_default="")
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    recorded_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


Index(
    "ux_adv_alloc_rev_store_idem",
    AdvanceAllocationReversal.store_id,
    AdvanceAllocationReversal.idempotency_key,
    unique=True,
    sqlite_where=text("idempotency_key IS NOT NULL"),
    postgresql_where=text("idempotency_key IS NOT NULL"),
)
