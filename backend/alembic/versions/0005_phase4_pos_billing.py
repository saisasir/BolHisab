"""Phase 4: POS billing, sales, sale items, payments, refunds & return conditions.

Revision ID: 0005_phase4_pos_billing
Revises: 0004_phase3_catalogue_inventory
Create Date: 2026-12-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005_phase4_pos_billing"
down_revision: str | Sequence[str] | None = "0004_phase3_catalogue_inventory"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sales",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("reference_id", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("customer_id", sa.Integer(), nullable=True),
        sa.Column("household_id", sa.Integer(), nullable=True),
        sa.Column("purchased_by_customer_id", sa.Integer(), nullable=True),
        sa.Column("paid_by_customer_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="posted"),
        sa.Column("subtotal_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("discount_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("tax_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("total_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("initial_paid_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("original_credit_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("credit_collected_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("credit_reversed_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column(
            "credit_retained_advance_paise", sa.BigInteger(), nullable=False, server_default="0"
        ),
        sa.Column("credit_refunded_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("credit_transaction_id", sa.Integer(), nullable=True),
        sa.Column("is_reversed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("reverses_sale_id", sa.Integer(), nullable=True),
        sa.Column("reversed_by_sale_id", sa.Integer(), nullable=True),
        sa.Column("reversal_outcome", sa.String(length=20), nullable=True),
        sa.Column("idempotency_key", sa.String(length=64), nullable=True),
        sa.Column("payload_hash", sa.String(length=64), nullable=True),
        sa.Column("notes", sa.String(length=400), nullable=False, server_default=""),
        sa.Column("recorded_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.Column("updated_at", sa.String(length=40), nullable=False),
        sa.ForeignKeyConstraint(
            ["credit_transaction_id"], ["transactions.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["household_id"], ["household_accounts.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["paid_by_customer_id"], ["customers.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["purchased_by_customer_id"], ["customers.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["recorded_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["reversed_by_sale_id"], ["sales.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["reverses_sale_id"], ["sales.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_sales_store_created", "sales", ["store_id", "created_at"])
    op.create_index("ix_sales_store_customer", "sales", ["store_id", "customer_id"])
    op.create_index("ix_sales_store_household", "sales", ["store_id", "household_id"])
    op.create_index("ix_sales_store_status", "sales", ["store_id", "status"])
    op.create_index(
        "ux_sales_store_idem",
        "sales",
        ["store_id", "idempotency_key"],
        unique=True,
        sqlite_where=sa.text("idempotency_key IS NOT NULL"),
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.create_table(
        "sale_items",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("sale_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("unit_id", sa.Integer(), nullable=False),
        sa.Column("quantity_milli", sa.BigInteger(), nullable=False),
        sa.Column("quantity_base_milli", sa.BigInteger(), nullable=False),
        sa.Column("unit_selling_price_paise", sa.BigInteger(), nullable=False),
        sa.Column("unit_purchase_price_paise", sa.BigInteger(), nullable=False),
        sa.Column("line_discount_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("line_total_paise", sa.BigInteger(), nullable=False),
        sa.Column("product_name_snapshot", sa.String(length=120), nullable=False),
        sa.Column("product_code_snapshot", sa.String(length=32), nullable=False),
        sa.Column("unit_name_snapshot", sa.String(length=50), nullable=False),
        sa.Column("stock_movement_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["sale_id"], ["sales.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["stock_movement_id"], ["stock_movements.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["unit_id"], ["units.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_sale_items_sale", "sale_items", ["sale_id"])
    op.create_index("ix_sale_items_product", "sale_items", ["store_id", "product_id"])

    op.create_table(
        "payments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("sale_id", sa.Integer(), nullable=False),
        sa.Column("payment_type", sa.String(length=20), nullable=False),
        sa.Column("method", sa.String(length=20), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("reference_no", sa.String(length=64), nullable=True),
        sa.Column("original_payment_id", sa.Integer(), nullable=True),
        sa.Column("ledger_transaction_id", sa.Integer(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=64), nullable=True),
        sa.Column("recorded_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.CheckConstraint(
            "(payment_type IN ('initial', 'collection') AND amount_paise > 0) OR "
            "(payment_type = 'refund_audit' AND amount_paise < 0)",
            name="ck_payments_type_amount_sign",
        ),
        sa.CheckConstraint(
            "method IN ('cash', 'upi', 'card')",
            name="ck_payments_method_valid",
        ),
        sa.ForeignKeyConstraint(
            ["ledger_transaction_id"], ["transactions.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["original_payment_id"], ["payments.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["recorded_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["sale_id"], ["sales.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_payments_sale", "payments", ["sale_id"])
    op.create_index(
        "ix_payments_store_sale_type", "payments", ["store_id", "sale_id", "payment_type"]
    )
    op.create_index("ix_payments_original_payment", "payments", ["original_payment_id"])
    op.create_index(
        "ux_payments_sale_idem",
        "payments",
        ["store_id", "sale_id", "idempotency_key"],
        unique=True,
        sqlite_where=sa.text("idempotency_key IS NOT NULL"),
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.create_table(
        "sale_refunds",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("sale_id", sa.Integer(), nullable=False),
        sa.Column("payment_id", sa.Integer(), nullable=False),
        sa.Column("audit_payment_id", sa.Integer(), nullable=True),
        sa.Column("method", sa.String(length=20), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("reason", sa.String(length=240), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("failure_reason", sa.String(length=240), nullable=True),
        sa.Column("idempotency_key", sa.String(length=64), nullable=True),
        sa.Column("payload_hash", sa.String(length=64), nullable=True),
        sa.Column("initiated_by_user_id", sa.Integer(), nullable=True),
        sa.Column("processed_by_user_id", sa.Integer(), nullable=True),
        sa.Column("processed_at", sa.String(length=40), nullable=True),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.Column("updated_at", sa.String(length=40), nullable=False),
        sa.CheckConstraint("amount_paise > 0", name="ck_sale_refunds_amount_pos"),
        sa.CheckConstraint(
            "method IN ('cash', 'upi', 'card')",
            name="ck_sale_refunds_method_valid",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'processed', 'failed', 'cancelled')",
            name="ck_sale_refunds_status_valid",
        ),
        sa.ForeignKeyConstraint(["audit_payment_id"], ["payments.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["initiated_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["payment_id"], ["payments.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["processed_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["sale_id"], ["sales.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_sale_refunds_sale", "sale_refunds", ["store_id", "sale_id", "status"])
    op.create_index("ix_sale_refunds_payment", "sale_refunds", ["payment_id", "status"])
    op.create_index(
        "ux_sale_refunds_store_idem",
        "sale_refunds",
        ["store_id", "idempotency_key"],
        unique=True,
        sqlite_where=sa.text("idempotency_key IS NOT NULL"),
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.create_index(
        "ux_sale_refunds_audit_payment",
        "sale_refunds",
        ["audit_payment_id"],
        unique=True,
        sqlite_where=sa.text("audit_payment_id IS NOT NULL"),
        postgresql_where=sa.text("audit_payment_id IS NOT NULL"),
    )

    with op.batch_alter_table("stock_movements") as batch_op:
        batch_op.add_column(
            sa.Column("return_condition", sa.String(length=20), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("stock_movements") as batch_op:
        batch_op.drop_column("return_condition")

    op.drop_index("ux_sale_refunds_audit_payment", table_name="sale_refunds")
    op.drop_index("ux_sale_refunds_store_idem", table_name="sale_refunds")
    op.drop_index("ix_sale_refunds_payment", table_name="sale_refunds")
    op.drop_index("ix_sale_refunds_sale", table_name="sale_refunds")
    op.drop_table("sale_refunds")

    op.drop_index("ux_payments_sale_idem", table_name="payments")
    op.drop_index("ix_payments_original_payment", table_name="payments")
    op.drop_index("ix_payments_store_sale_type", table_name="payments")
    op.drop_index("ix_payments_sale", table_name="payments")
    op.drop_table("payments")

    op.drop_index("ix_sale_items_product", table_name="sale_items")
    op.drop_index("ix_sale_items_sale", table_name="sale_items")
    op.drop_table("sale_items")

    op.drop_index("ux_sales_store_idem", table_name="sales")
    op.drop_index("ix_sales_store_status", table_name="sales")
    op.drop_index("ix_sales_store_household", table_name="sales")
    op.drop_index("ix_sales_store_customer", table_name="sales")
    op.drop_index("ix_sales_store_created", table_name="sales")
    op.drop_table("sales")
