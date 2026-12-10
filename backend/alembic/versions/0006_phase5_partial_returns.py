"""Phase 5: Partial returns, mixed conditions, and advance allocations.

Revision ID: 0006_phase5_partial_returns
Revises: 0005_phase4_pos_billing
Create Date: 2026-12-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0006_phase5_partial_returns"
down_revision: str | Sequence[str] | None = "0005_phase4_pos_billing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sale_returns",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("sale_id", sa.Integer(), nullable=False),
        sa.Column("reference_id", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("reason", sa.String(length=240), nullable=False),
        sa.Column("outcome", sa.String(length=20), nullable=False),
        sa.Column("refund_method", sa.String(length=20), nullable=True),
        sa.Column("returned_subtotal_paise", sa.BigInteger(), nullable=False),
        sa.Column("bill_discount_share_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("returned_total_paise", sa.BigInteger(), nullable=False),
        sa.Column("credit_reduced_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("advance_restored_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("advance_retained_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("refund_amount_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("credit_adjustment_tx_id", sa.Integer(), nullable=True),
        sa.Column("advance_adjustment_tx_id", sa.Integer(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=64), nullable=True),
        sa.Column("payload_hash", sa.String(length=64), nullable=True),
        sa.Column("recorded_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.Column("updated_at", sa.String(length=40), nullable=False),
        sa.CheckConstraint(
            "outcome IN ('credit_adjust', 'advance', 'refund')",
            name="ck_sale_returns_outcome_valid",
        ),
        sa.CheckConstraint("returned_total_paise > 0", name="ck_sale_returns_total_pos"),
        sa.ForeignKeyConstraint(
            ["advance_adjustment_tx_id"], ["transactions.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["credit_adjustment_tx_id"], ["transactions.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["recorded_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["sale_id"], ["sales.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_sale_returns_store_sale", "sale_returns", ["store_id", "sale_id", "created_at"]
    )
    op.create_index(
        "ux_sale_returns_store_idem",
        "sale_returns",
        ["store_id", "idempotency_key"],
        unique=True,
        sqlite_where=sa.text("idempotency_key IS NOT NULL"),
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.create_table(
        "sale_return_items",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("sale_return_id", sa.Integer(), nullable=False),
        sa.Column("sale_id", sa.Integer(), nullable=False),
        sa.Column("sale_item_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("unit_id", sa.Integer(), nullable=False),
        sa.Column("quantity_milli", sa.BigInteger(), nullable=False),
        sa.Column("quantity_base_milli", sa.BigInteger(), nullable=False),
        sa.Column("return_condition", sa.String(length=20), nullable=False),
        sa.Column("condition_reason", sa.String(length=240), nullable=False, server_default=""),
        sa.Column("gross_amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("line_discount_share_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("bill_discount_share_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("net_return_paise", sa.BigInteger(), nullable=False),
        sa.Column("stock_movement_id", sa.Integer(), nullable=True),
        sa.Column("writeoff_movement_id", sa.Integer(), nullable=True),
        sa.CheckConstraint("quantity_milli > 0", name="ck_sale_return_items_qty_pos"),
        sa.CheckConstraint("quantity_base_milli > 0", name="ck_sale_return_items_base_pos"),
        sa.CheckConstraint(
            "return_condition IN ('resalable', 'damaged', 'expired', 'sample')",
            name="ck_sale_return_items_cond_valid",
        ),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["sale_id"], ["sales.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["sale_item_id"], ["sale_items.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["sale_return_id"], ["sale_returns.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["stock_movement_id"], ["stock_movements.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["unit_id"], ["units.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["writeoff_movement_id"], ["stock_movements.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "sale_return_id",
            "sale_item_id",
            "return_condition",
            name="ux_sale_return_items_item_cond",
        ),
    )
    op.create_index(
        "ix_sale_return_items_sale_item", "sale_return_items", ["store_id", "sale_item_id"]
    )

    op.create_table(
        "advance_allocations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("source_sale_id", sa.Integer(), nullable=False),
        sa.Column("dest_sale_id", sa.Integer(), nullable=False),
        sa.Column("applied_paise", sa.BigInteger(), nullable=False),
        sa.Column("reversed_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
        sa.Column("idempotency_key", sa.String(length=64), nullable=True),
        sa.Column("payload_hash", sa.String(length=64), nullable=True),
        sa.Column("recorded_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.Column("updated_at", sa.String(length=40), nullable=False),
        sa.CheckConstraint("applied_paise > 0", name="ck_adv_alloc_applied_pos"),
        sa.CheckConstraint(
            "reversed_paise >= 0 AND reversed_paise <= applied_paise",
            name="ck_adv_alloc_rev_bounds",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'partially_reversed', 'fully_reversed')",
            name="ck_adv_alloc_status_valid",
        ),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["dest_sale_id"], ["sales.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["recorded_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["source_sale_id"], ["sales.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_adv_alloc_store_cust", "advance_allocations", ["store_id", "customer_id"])
    op.create_index("ix_adv_alloc_dest", "advance_allocations", ["store_id", "dest_sale_id"])
    op.create_index(
        "ux_advance_alloc_store_idem",
        "advance_allocations",
        ["store_id", "idempotency_key"],
        unique=True,
        sqlite_where=sa.text("idempotency_key IS NOT NULL"),
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.create_table(
        "advance_allocation_reversals",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("advance_allocation_id", sa.Integer(), nullable=False),
        sa.Column("sale_return_id", sa.Integer(), nullable=True),
        sa.Column("source_sale_id", sa.Integer(), nullable=False),
        sa.Column("dest_sale_id", sa.Integer(), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("ledger_transaction_id", sa.Integer(), nullable=True),
        sa.Column("reason", sa.String(length=240), nullable=False, server_default=""),
        sa.Column("idempotency_key", sa.String(length=64), nullable=True),
        sa.Column("recorded_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.CheckConstraint("amount_paise > 0", name="ck_adv_alloc_rev_amount_pos"),
        sa.ForeignKeyConstraint(
            ["advance_allocation_id"], ["advance_allocations.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["dest_sale_id"], ["sales.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["ledger_transaction_id"], ["transactions.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["recorded_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["sale_return_id"], ["sale_returns.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["source_sale_id"], ["sales.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_adv_alloc_rev_alloc",
        "advance_allocation_reversals",
        ["store_id", "advance_allocation_id"],
    )
    op.create_index(
        "ix_adv_alloc_rev_return", "advance_allocation_reversals", ["sale_return_id"]
    )
    op.create_index(
        "ux_adv_alloc_rev_store_idem",
        "advance_allocation_reversals",
        ["store_id", "idempotency_key"],
        unique=True,
        sqlite_where=sa.text("idempotency_key IS NOT NULL"),
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    with op.batch_alter_table("sale_refunds") as batch_op:
        batch_op.add_column(sa.Column("sale_return_id", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("source_payment_method", sa.String(length=20), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "consumes_retained_advance",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch_op.create_foreign_key(
            "fk_sale_refunds_sale_return",
            "sale_returns",
            ["sale_return_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index("ix_sale_refunds_return", ["sale_return_id"])

    with op.batch_alter_table("sales") as batch_op:
        batch_op.add_column(
            sa.Column("returned_total_paise", sa.BigInteger(), nullable=False, server_default="0")
        )
        batch_op.add_column(
            sa.Column(
                "advance_applied_paise", sa.BigInteger(), nullable=False, server_default="0"
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("sales") as batch_op:
        batch_op.drop_column("advance_applied_paise")
        batch_op.drop_column("returned_total_paise")

    with op.batch_alter_table("sale_refunds") as batch_op:
        batch_op.drop_index("ix_sale_refunds_return")
        batch_op.drop_constraint("fk_sale_refunds_sale_return", type_="foreignkey")
        batch_op.drop_column("consumes_retained_advance")
        batch_op.drop_column("source_payment_method")
        batch_op.drop_column("sale_return_id")

    op.drop_index("ux_adv_alloc_rev_store_idem", table_name="advance_allocation_reversals")
    op.drop_index("ix_adv_alloc_rev_return", table_name="advance_allocation_reversals")
    op.drop_index("ix_adv_alloc_rev_alloc", table_name="advance_allocation_reversals")
    op.drop_table("advance_allocation_reversals")

    op.drop_index("ux_advance_alloc_store_idem", table_name="advance_allocations")
    op.drop_index("ix_adv_alloc_dest", table_name="advance_allocations")
    op.drop_index("ix_adv_alloc_store_cust", table_name="advance_allocations")
    op.drop_table("advance_allocations")

    op.drop_index("ix_sale_return_items_sale_item", table_name="sale_return_items")
    op.drop_table("sale_return_items")

    op.drop_index("ux_sale_returns_store_idem", table_name="sale_returns")
    op.drop_index("ix_sale_returns_store_sale", table_name="sale_returns")
    op.drop_table("sale_returns")
