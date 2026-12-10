"""Phase 3: Product catalogue, categories, units, aliases, stock movements & stock arrivals.

Revision ID: 0004_phase3_catalogue_inventory
Revises: 0003_phase2_customers_households
Create Date: 2026-12-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004_phase3_catalogue_inventory"
down_revision: str | Sequence[str] | None = "0003_phase2_customers_households"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DEFAULT_UNITS: tuple[tuple[str, str, str, int, int, bool], ...] = (
    ("Piece", "pcs", "count", 1, 1, False),
    ("Dozen", "dz", "count", 12, 1, False),
    ("Kilogram", "kg", "weight", 1000, 1, True),
    ("Gram", "g", "weight", 1, 1, True),
    ("Litre", "L", "volume", 1000, 1, True),
    ("Millilitre", "ml", "volume", 1, 1, True),
    ("Packet", "pkt", "pack", 0, 1, True),
    ("Bottle", "btl", "pack", 0, 1, True),
    ("Box", "box", "pack", 0, 1, True),
    ("Bag", "bag", "pack", 0, 1, True),
)


def upgrade() -> None:
    bind = op.get_bind()

    op.create_table(
        "categories",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("parent_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("description", sa.String(length=240), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="active"),
        sa.Column("created_at", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("updated_at", sa.String(length=40), nullable=False, server_default=""),
        sa.ForeignKeyConstraint(["parent_id"], ["categories.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_categories_store_id", "categories", ["store_id"])
    op.create_index("ix_categories_parent_id", "categories", ["parent_id"])
    op.create_index(
        "ux_categories_store_name_nocase",
        "categories",
        ["store_id", sa.text("lower(name)")],
        unique=True,
    )

    op.create_table(
        "units",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=50), nullable=False),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("unit_family", sa.String(length=20), nullable=False, server_default="pack"),
        sa.Column("canonical_num", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("canonical_den", sa.BigInteger(), nullable=False, server_default="1"),
        sa.Column(
            "is_fractional_allowed", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="active"),
        sa.Column("created_at", sa.String(length=40), nullable=False, server_default=""),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_units_store_id", "units", ["store_id"])
    op.create_index(
        "ux_units_store_code_nocase",
        "units",
        ["store_id", sa.text("lower(code)")],
        unique=True,
    )
    op.create_index(
        "ux_units_store_name_nocase",
        "units",
        ["store_id", sa.text("lower(name)")],
        unique=True,
    )

    op.create_table(
        "products",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("product_code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=400), nullable=False, server_default=""),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("brand", sa.String(length=80), nullable=False, server_default=""),
        sa.Column("primary_unit_id", sa.Integer(), nullable=False),
        sa.Column("purchase_price_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("selling_price_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("current_stock_milli", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("reorder_level_milli", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("barcode", sa.String(length=64), nullable=True),
        sa.Column("sku", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="active"),
        sa.Column("created_at", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("updated_at", sa.String(length=40), nullable=False, server_default=""),
        sa.ForeignKeyConstraint(["category_id"], ["categories.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["primary_unit_id"], ["units.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_products_store_id", "products", ["store_id"])
    op.create_index("ix_products_store_category", "products", ["store_id", "category_id"])
    op.create_index("ix_products_store_status", "products", ["store_id", "status"])
    op.create_index(
        "ux_products_store_code",
        "products",
        ["store_id", sa.text("lower(product_code)")],
        unique=True,
    )
    op.create_index(
        "ux_products_store_barcode",
        "products",
        ["store_id", sa.text("lower(barcode)")],
        unique=True,
        sqlite_where=sa.text("barcode IS NOT NULL AND barcode != ''"),
        postgresql_where=sa.text("barcode IS NOT NULL AND barcode != ''"),
    )
    op.create_index(
        "ux_products_store_sku",
        "products",
        ["store_id", sa.text("lower(sku)")],
        unique=True,
        sqlite_where=sa.text("sku IS NOT NULL AND sku != ''"),
        postgresql_where=sa.text("sku IS NOT NULL AND sku != ''"),
    )

    op.create_table(
        "product_unit_conversions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("unit_id", sa.Integer(), nullable=False),
        sa.Column("multiplier_milli", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.String(length=40), nullable=False, server_default=""),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["unit_id"], ["units.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("product_id", "unit_id", name="ux_product_unit_conv_pair"),
    )
    op.create_index(
        "ix_product_unit_conv_store", "product_unit_conversions", ["store_id", "product_id"]
    )

    op.create_table(
        "product_aliases",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("alias", sa.String(length=100), nullable=False),
        sa.Column("locale", sa.String(length=20), nullable=False, server_default="en-IN"),
        sa.Column("created_at", sa.String(length=40), nullable=False, server_default=""),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_product_aliases_store_id", "product_aliases", ["store_id"])
    op.create_index("ix_product_aliases_product_id", "product_aliases", ["product_id"])
    op.create_index(
        "ux_product_aliases_product_alias_nocase",
        "product_aliases",
        ["product_id", sa.text("lower(alias)")],
        unique=True,
    )
    op.create_index(
        "ix_product_aliases_store_alias_nocase",
        "product_aliases",
        ["store_id", sa.text("lower(alias)")],
    )

    op.create_table(
        "stock_arrivals",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("reference_id", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("supplier_reference", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("invoice_number", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("arrival_date", sa.String(length=20), nullable=False),
        sa.Column("notes", sa.String(length=400), nullable=False, server_default=""),
        sa.Column("total_cost_paise", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="posted"),
        sa.Column("reverses_arrival_id", sa.Integer(), nullable=True),
        sa.Column("reversed_by_arrival_id", sa.Integer(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=64), nullable=True),
        sa.Column("payload_hash", sa.String(length=64), nullable=True),
        sa.Column("recorded_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.Column("updated_at", sa.String(length=40), nullable=False),
        sa.ForeignKeyConstraint(["recorded_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_stock_arrivals_store_date", "stock_arrivals", ["store_id", "arrival_date"])
    op.create_index("ix_stock_arrivals_store_status", "stock_arrivals", ["store_id", "status"])
    op.create_index(
        "ux_stock_arrivals_store_idem",
        "stock_arrivals",
        ["store_id", "idempotency_key"],
        unique=True,
        sqlite_where=sa.text("idempotency_key IS NOT NULL"),
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.create_table(
        "stock_arrival_items",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("arrival_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("unit_id", sa.Integer(), nullable=False),
        sa.Column("quantity_milli", sa.BigInteger(), nullable=False),
        sa.Column("quantity_base_milli", sa.BigInteger(), nullable=False),
        sa.Column("purchase_price_paise", sa.BigInteger(), nullable=False),
        sa.Column("line_total_cost_paise", sa.BigInteger(), nullable=False),
        sa.Column("stock_movement_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["arrival_id"], ["stock_arrivals.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["unit_id"], ["units.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_stock_arrival_items_arrival", "stock_arrival_items", ["arrival_id"])
    op.create_index(
        "ix_stock_arrival_items_product", "stock_arrival_items", ["store_id", "product_id"]
    )

    op.create_table(
        "stock_movements",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("movement_type", sa.String(length=32), nullable=False),
        sa.Column("direction", sa.String(length=10), nullable=False),
        sa.Column("quantity_milli", sa.BigInteger(), nullable=False),
        sa.Column("unit_id", sa.Integer(), nullable=False),
        sa.Column("quantity_base_milli", sa.BigInteger(), nullable=False),
        sa.Column("signed_quantity_base_milli", sa.BigInteger(), nullable=False),
        sa.Column("unit_cost_paise", sa.BigInteger(), nullable=True),
        sa.Column("stock_arrival_id", sa.Integer(), nullable=True),
        sa.Column("reverses_movement_id", sa.Integer(), nullable=True),
        sa.Column("reference_id", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("reason", sa.String(length=240), nullable=False, server_default=""),
        sa.Column("recorded_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.String(length=40), nullable=False),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["recorded_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["reverses_movement_id"], ["stock_movements.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["stock_arrival_id"], ["stock_arrivals.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["unit_id"], ["units.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_stock_movements_store_product", "stock_movements", ["store_id", "product_id"]
    )
    op.create_index(
        "ix_stock_movements_store_created", "stock_movements", ["store_id", "created_at"]
    )
    op.create_index(
        "ix_stock_movements_store_type", "stock_movements", ["store_id", "movement_type"]
    )

    # Seed standard units for any existing stores in the database.
    existing_stores = bind.execute(
        sa.text("SELECT id, created_at FROM stores ORDER BY id")
    ).mappings()
    for row in existing_stores:
        sid = int(row["id"])
        ts = str(row["created_at"] or "")
        for name, code, family, num, den, frac in DEFAULT_UNITS:
            bind.execute(
                sa.text(
                    "INSERT INTO units "
                    "(store_id, name, code, unit_family, canonical_num, canonical_den, "
                    "is_fractional_allowed, status, created_at) "
                    "VALUES (:sid, :name, :code, :family, :num, :den, :frac, 'active', :ts)"
                ),
                {
                    "sid": sid,
                    "name": name,
                    "code": code,
                    "family": family,
                    "num": num,
                    "den": den,
                    "frac": frac,
                    "ts": ts,
                },
            )


def downgrade() -> None:
    op.drop_index("ix_stock_movements_store_type", table_name="stock_movements")
    op.drop_index("ix_stock_movements_store_created", table_name="stock_movements")
    op.drop_index("ix_stock_movements_store_product", table_name="stock_movements")
    op.drop_table("stock_movements")

    op.drop_index("ix_stock_arrival_items_product", table_name="stock_arrival_items")
    op.drop_index("ix_stock_arrival_items_arrival", table_name="stock_arrival_items")
    op.drop_table("stock_arrival_items")

    op.drop_index("ux_stock_arrivals_store_idem", table_name="stock_arrivals")
    op.drop_index("ix_stock_arrivals_store_status", table_name="stock_arrivals")
    op.drop_index("ix_stock_arrivals_store_date", table_name="stock_arrivals")
    op.drop_table("stock_arrivals")

    op.drop_index("ix_product_aliases_store_alias_nocase", table_name="product_aliases")
    op.drop_index("ux_product_aliases_product_alias_nocase", table_name="product_aliases")
    op.drop_index("ix_product_aliases_product_id", table_name="product_aliases")
    op.drop_index("ix_product_aliases_store_id", table_name="product_aliases")
    op.drop_table("product_aliases")

    op.drop_index("ix_product_unit_conv_store", table_name="product_unit_conversions")
    op.drop_table("product_unit_conversions")

    op.drop_index("ux_products_store_sku", table_name="products")
    op.drop_index("ux_products_store_barcode", table_name="products")
    op.drop_index("ux_products_store_code", table_name="products")
    op.drop_index("ix_products_store_status", table_name="products")
    op.drop_index("ix_products_store_category", table_name="products")
    op.drop_index("ix_products_store_id", table_name="products")
    op.drop_table("products")

    op.drop_index("ux_units_store_name_nocase", table_name="units")
    op.drop_index("ux_units_store_code_nocase", table_name="units")
    op.drop_index("ix_units_store_id", table_name="units")
    op.drop_table("units")

    op.drop_index("ux_categories_store_name_nocase", table_name="categories")
    op.drop_index("ix_categories_parent_id", table_name="categories")
    op.drop_index("ix_categories_store_id", table_name="categories")
    op.drop_table("categories")
