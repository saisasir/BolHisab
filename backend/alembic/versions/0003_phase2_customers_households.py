"""Phase 2: Customer ledger extensions, household accounts, family members, and customer aliases.

Revision ID: 0003_phase2_customers_households
Revises: 0002_phase1_1_hardening
Create Date: 2026-12-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003_phase2_customers_households"
down_revision: str | Sequence[str] | None = "0002_phase1_1_hardening"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()

    # 1. Extend customers for Phase 2 directory, duplicate-confirmation, and status tracking.
    op.drop_index("ux_customers_store_name_nocase", table_name="customers")
    op.add_column(
        "customers",
        sa.Column("customer_code", sa.String(length=32), nullable=False, server_default=""),
    )
    op.add_column(
        "customers",
        sa.Column("alternate_phone", sa.String(length=30), nullable=False, server_default=""),
    )
    op.add_column(
        "customers",
        sa.Column("address", sa.String(length=240), nullable=False, server_default=""),
    )
    op.add_column(
        "customers",
        sa.Column("notes", sa.String(length=400), nullable=False, server_default=""),
    )
    op.add_column(
        "customers",
        sa.Column(
            "account_type", sa.String(length=20), nullable=False, server_default="individual"
        ),
    )
    op.add_column(
        "customers",
        sa.Column("status", sa.String(length=20), nullable=False, server_default="active"),
    )
    op.add_column(
        "customers",
        sa.Column("updated_at", sa.String(length=40), nullable=False, server_default=""),
    )

    existing_customers = bind.execute(
        sa.text("SELECT id, created_at FROM customers ORDER BY id")
    ).mappings()
    for row in existing_customers:
        cid = int(row["id"])
        code = f"CUST-{cid:04d}"
        bind.execute(
            sa.text(
                "UPDATE customers SET customer_code = :code, updated_at = :updated_at "
                "WHERE id = :cid AND customer_code = ''"
            ),
            {"code": code, "updated_at": str(row["created_at"] or ""), "cid": cid},
        )

    op.create_index(
        "ix_customers_store_name_nocase",
        "customers",
        ["store_id", sa.text("lower(name)")],
    )
    op.create_index(
        "ux_customers_store_code",
        "customers",
        ["store_id", sa.text("lower(customer_code)")],
        unique=True,
    )
    op.create_index("ix_customers_store_phone", "customers", ["store_id", "phone"])
    op.create_index("ix_customers_store_status", "customers", ["store_id", "status"])

    # 2. Create customer_aliases table.
    op.create_table(
        "customer_aliases",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("alias", sa.String(length=80), nullable=False),
        sa.Column("locale", sa.String(length=20), nullable=False, server_default="en-IN"),
        sa.Column("created_at", sa.String(length=40), nullable=False, server_default=""),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_customer_aliases_store_id", "customer_aliases", ["store_id"])
    op.create_index("ix_customer_aliases_customer_id", "customer_aliases", ["customer_id"])
    op.create_index(
        "ux_customer_aliases_customer_alias_nocase",
        "customer_aliases",
        ["customer_id", sa.text("lower(alias)")],
        unique=True,
    )
    op.create_index(
        "ix_customer_aliases_store_alias_nocase",
        "customer_aliases",
        ["store_id", sa.text("lower(alias)")],
    )

    # 3. Create household_accounts and household_members tables.
    op.create_table(
        "household_accounts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("primary_customer_id", sa.Integer(), nullable=False),
        sa.Column("household_name", sa.String(length=100), nullable=False),
        sa.Column("notes", sa.String(length=400), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="active"),
        sa.Column("created_at", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("updated_at", sa.String(length=40), nullable=False, server_default=""),
        sa.ForeignKeyConstraint(["primary_customer_id"], ["customers.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_household_accounts_store_id", "household_accounts", ["store_id"])
    op.create_index(
        "ix_household_accounts_primary_customer",
        "household_accounts",
        ["primary_customer_id"],
    )

    op.create_table(
        "household_members",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("relationship", sa.String(length=40), nullable=False, server_default="family"),
        sa.Column("role", sa.String(length=32), nullable=False, server_default="family_member"),
        sa.Column(
            "can_make_purchases", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
        sa.Column(
            "can_make_payments", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="active"),
        sa.Column("created_at", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("updated_at", sa.String(length=40), nullable=False, server_default=""),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["household_id"], ["household_accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("household_id", "customer_id", name="ux_household_members_pair"),
    )
    op.create_index("ix_household_members_store_id", "household_members", ["store_id"])
    op.create_index("ix_household_members_household_id", "household_members", ["household_id"])
    op.create_index("ix_household_members_customer_id", "household_members", ["customer_id"])

    # 4. Extend transactions and ledger_entries with household/actor attribution and reference_id.
    op.add_column("transactions", sa.Column("household_id", sa.Integer(), nullable=True))
    op.add_column(
        "transactions", sa.Column("purchased_by_customer_id", sa.Integer(), nullable=True)
    )
    op.add_column("transactions", sa.Column("paid_by_customer_id", sa.Integer(), nullable=True))
    op.add_column("transactions", sa.Column("recorded_by_user_id", sa.Integer(), nullable=True))
    op.add_column(
        "transactions",
        sa.Column(
            "transaction_type", sa.String(length=32), nullable=False, server_default="credit"
        ),
    )
    op.add_column(
        "transactions", sa.Column("adjustment_direction", sa.String(length=10), nullable=True)
    )
    op.add_column(
        "transactions",
        sa.Column("reference_id", sa.String(length=64), nullable=False, server_default=""),
    )
    op.add_column("transactions", sa.Column("idempotency_key", sa.String(length=64), nullable=True))
    op.create_index(
        "ix_transactions_store_household", "transactions", ["store_id", "household_id"]
    )

    existing_txs = bind.execute(
        sa.text(
            "SELECT id, kind, created_by_user_id, reverses_tx_id FROM transactions ORDER BY id"
        )
    ).mappings()
    for row in existing_txs:
        tx_id = int(row["id"])
        kind = str(row["kind"])
        rev_id = row["reverses_tx_id"]
        tx_type = f"{kind}_reversal" if rev_id is not None else kind
        ref_id = f"TX-{tx_id:06d}"
        bind.execute(
            sa.text(
                "UPDATE transactions SET transaction_type = :tx_type, "
                "recorded_by_user_id = COALESCE(recorded_by_user_id, :uid), "
                "reference_id = CASE WHEN reference_id = '' THEN :ref_id ELSE reference_id END "
                "WHERE id = :tx_id"
            ),
            {
                "tx_type": tx_type,
                "uid": row["created_by_user_id"],
                "ref_id": ref_id,
                "tx_id": tx_id,
            },
        )

    op.add_column("ledger_entries", sa.Column("household_id", sa.Integer(), nullable=True))
    op.add_column(
        "ledger_entries", sa.Column("purchased_by_customer_id", sa.Integer(), nullable=True)
    )
    op.add_column("ledger_entries", sa.Column("paid_by_customer_id", sa.Integer(), nullable=True))
    op.add_column(
        "ledger_entries",
        sa.Column("reference_id", sa.String(length=64), nullable=False, server_default=""),
    )
    op.create_index(
        "ix_ledger_store_household", "ledger_entries", ["store_id", "household_id"]
    )

    existing_entries = bind.execute(
        sa.text("SELECT id, transaction_id FROM ledger_entries ORDER BY id")
    ).mappings()
    for row in existing_entries:
        eid = int(row["id"])
        tx_id = row["transaction_id"]
        ref_id = f"TX-{int(tx_id):06d}" if tx_id is not None else f"LE-{eid:06d}"
        bind.execute(
            sa.text(
                "UPDATE ledger_entries SET reference_id = :ref_id "
                "WHERE id = :eid AND reference_id = ''"
            ),
            {"ref_id": ref_id, "eid": eid},
        )


def downgrade() -> None:
    op.drop_index("ix_ledger_store_household", table_name="ledger_entries")
    op.drop_column("ledger_entries", "reference_id")
    op.drop_column("ledger_entries", "paid_by_customer_id")
    op.drop_column("ledger_entries", "purchased_by_customer_id")
    op.drop_column("ledger_entries", "household_id")

    op.drop_index("ix_transactions_store_household", table_name="transactions")
    op.drop_column("transactions", "idempotency_key")
    op.drop_column("transactions", "reference_id")
    op.drop_column("transactions", "adjustment_direction")
    op.drop_column("transactions", "transaction_type")
    op.drop_column("transactions", "recorded_by_user_id")
    op.drop_column("transactions", "paid_by_customer_id")
    op.drop_column("transactions", "purchased_by_customer_id")
    op.drop_column("transactions", "household_id")

    op.drop_index("ix_household_members_customer_id", table_name="household_members")
    op.drop_index("ix_household_members_household_id", table_name="household_members")
    op.drop_index("ix_household_members_store_id", table_name="household_members")
    op.drop_table("household_members")

    op.drop_index("ix_household_accounts_primary_customer", table_name="household_accounts")
    op.drop_index("ix_household_accounts_store_id", table_name="household_accounts")
    op.drop_table("household_accounts")

    op.drop_index("ix_customer_aliases_store_alias_nocase", table_name="customer_aliases")
    op.drop_index("ux_customer_aliases_customer_alias_nocase", table_name="customer_aliases")
    op.drop_index("ix_customer_aliases_customer_id", table_name="customer_aliases")
    op.drop_index("ix_customer_aliases_store_id", table_name="customer_aliases")
    op.drop_table("customer_aliases")

    op.drop_index("ix_customers_store_status", table_name="customers")
    op.drop_index("ix_customers_store_phone", table_name="customers")
    op.drop_index("ux_customers_store_code", table_name="customers")
    op.drop_index("ix_customers_store_name_nocase", table_name="customers")
    op.drop_column("customers", "updated_at")
    op.drop_column("customers", "status")
    op.drop_column("customers", "account_type")
    op.drop_column("customers", "notes")
    op.drop_column("customers", "address")
    op.drop_column("customers", "alternate_phone")
    op.drop_column("customers", "customer_code")
    op.create_index(
        "ux_customers_store_name_nocase",
        "customers",
        ["store_id", sa.text("lower(name)")],
        unique=True,
    )
