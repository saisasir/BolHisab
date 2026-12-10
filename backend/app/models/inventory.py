"""Store-scoped product catalogue, categories, units, aliases, stock movements & arrivals."""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Category(Base):
    __tablename__ = "categories"
    __table_args__ = (
        Index("ix_categories_store_id", "store_id"),
        Index("ix_categories_parent_id", "parent_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    parent_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("categories.id", ondelete="SET NULL"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str] = mapped_column(String(240), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, default="")


Index(
    "ux_categories_store_name_nocase",
    Category.store_id,
    func.lower(Category.name),
    unique=True,
)


class Unit(Base):
    __tablename__ = "units"
    __table_args__ = (Index("ix_units_store_id", "store_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    unit_family: Mapped[str] = mapped_column(String(20), nullable=False, default="pack")
    # Exact rational conversion relative to the canonical unit of its family (e.g. g or ml or pcs).
    # Non-convertible pack units store canonical_num=0, canonical_den=1.
    canonical_num: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    canonical_den: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    is_fractional_allowed: Mapped[bool] = mapped_column(nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default="")


Index(
    "ux_units_store_code_nocase",
    Unit.store_id,
    func.lower(Unit.code),
    unique=True,
)
Index(
    "ux_units_store_name_nocase",
    Unit.store_id,
    func.lower(Unit.name),
    unique=True,
)


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        Index("ix_products_store_id", "store_id"),
        Index("ix_products_store_category", "store_id", "category_id"),
        Index("ix_products_store_status", "store_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    product_code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(String(400), nullable=False, default="")
    category_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("categories.id", ondelete="SET NULL"), nullable=True
    )
    brand: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    primary_unit_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("units.id", ondelete="RESTRICT"), nullable=False
    )
    purchase_price_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    selling_price_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    current_stock_milli: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    reorder_level_milli: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    barcode: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sku: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, default="")


Index(
    "ux_products_store_code",
    Product.store_id,
    func.lower(Product.product_code),
    unique=True,
)
Index(
    "ux_products_store_barcode",
    Product.store_id,
    func.lower(Product.barcode),
    unique=True,
    sqlite_where=text("barcode IS NOT NULL AND barcode != ''"),
    postgresql_where=text("barcode IS NOT NULL AND barcode != ''"),
)
Index(
    "ux_products_store_sku",
    Product.store_id,
    func.lower(Product.sku),
    unique=True,
    sqlite_where=text("sku IS NOT NULL AND sku != ''"),
    postgresql_where=text("sku IS NOT NULL AND sku != ''"),
)


class ProductUnitConversion(Base):
    __tablename__ = "product_unit_conversions"
    __table_args__ = (
        UniqueConstraint("product_id", "unit_id", name="ux_product_unit_conv_pair"),
        Index("ix_product_unit_conv_store", "store_id", "product_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    product_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    unit_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("units.id", ondelete="CASCADE"), nullable=False
    )
    # 1 unit_id = (multiplier_milli / 1000) of product.primary_unit_id
    multiplier_milli: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default="")


class ProductAlias(Base):
    __tablename__ = "product_aliases"
    __table_args__ = (
        Index("ix_product_aliases_store_id", "store_id"),
        Index("ix_product_aliases_product_id", "product_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    product_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    alias: Mapped[str] = mapped_column(String(100), nullable=False)
    locale: Mapped[str] = mapped_column(String(20), nullable=False, default="en-IN")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default="")


Index(
    "ux_product_aliases_product_alias_nocase",
    ProductAlias.product_id,
    func.lower(ProductAlias.alias),
    unique=True,
)
Index(
    "ix_product_aliases_store_alias_nocase",
    ProductAlias.store_id,
    func.lower(ProductAlias.alias),
)


class StockArrival(Base):
    __tablename__ = "stock_arrivals"
    __table_args__ = (
        Index("ix_stock_arrivals_store_date", "store_id", "arrival_date"),
        Index("ix_stock_arrivals_store_status", "store_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    reference_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    supplier_reference: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    invoice_number: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    arrival_date: Mapped[str] = mapped_column(String(20), nullable=False)
    notes: Mapped[str] = mapped_column(String(400), nullable=False, default="")
    total_cost_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="posted")
    reverses_arrival_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reversed_by_arrival_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payload_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    recorded_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)


Index(
    "ux_stock_arrivals_store_idem",
    StockArrival.store_id,
    StockArrival.idempotency_key,
    unique=True,
    sqlite_where=text("idempotency_key IS NOT NULL"),
    postgresql_where=text("idempotency_key IS NOT NULL"),
)


class StockArrivalItem(Base):
    __tablename__ = "stock_arrival_items"
    __table_args__ = (
        Index("ix_stock_arrival_items_arrival", "arrival_id"),
        Index("ix_stock_arrival_items_product", "store_id", "product_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    arrival_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stock_arrivals.id", ondelete="CASCADE"), nullable=False
    )
    product_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    unit_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("units.id", ondelete="RESTRICT"), nullable=False
    )
    quantity_milli: Mapped[int] = mapped_column(BigInteger, nullable=False)
    quantity_base_milli: Mapped[int] = mapped_column(BigInteger, nullable=False)
    purchase_price_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    line_total_cost_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    stock_movement_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class StockMovement(Base):
    __tablename__ = "stock_movements"
    __table_args__ = (
        Index("ix_stock_movements_store_product", "store_id", "product_id"),
        Index("ix_stock_movements_store_created", "store_id", "created_at"),
        Index("ix_stock_movements_store_type", "store_id", "movement_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False
    )
    product_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("products.id", ondelete="RESTRICT"), nullable=False
    )
    movement_type: Mapped[str] = mapped_column(String(32), nullable=False)
    direction: Mapped[str] = mapped_column(String(10), nullable=False)
    quantity_milli: Mapped[int] = mapped_column(BigInteger, nullable=False)
    unit_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("units.id", ondelete="RESTRICT"), nullable=False
    )
    quantity_base_milli: Mapped[int] = mapped_column(BigInteger, nullable=False)
    signed_quantity_base_milli: Mapped[int] = mapped_column(BigInteger, nullable=False)
    unit_cost_paise: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    stock_arrival_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("stock_arrivals.id", ondelete="SET NULL"), nullable=True
    )
    reverses_movement_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("stock_movements.id", ondelete="SET NULL"), nullable=True
    )
    reference_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    reason: Mapped[str] = mapped_column(String(240), nullable=False, default="")
    return_condition: Mapped[str | None] = mapped_column(String(20), nullable=True)
    recorded_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
