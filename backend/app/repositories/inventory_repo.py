"""Store-scoped product catalogue, categories, units, movements & arrivals repository."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.inventory import (
    Category,
    Product,
    ProductAlias,
    ProductUnitConversion,
    StockArrival,
    StockArrivalItem,
    StockMovement,
    Unit,
)
from app.models.store import User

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


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------


def list_categories(
    db: Session, store_id: int, *, status: str | None = None
) -> list[Category]:
    stmt = select(Category).where(Category.store_id == store_id)
    if status and status != "all":
        stmt = stmt.where(Category.status == status)
    return list(db.execute(stmt.order_by(Category.name, Category.id)).scalars())


def get_category(db: Session, store_id: int, category_id: int) -> Category | None:
    return db.execute(
        select(Category).where(Category.store_id == store_id, Category.id == category_id)
    ).scalar_one_or_none()


def get_category_by_name_ci(db: Session, store_id: int, name: str) -> Category | None:
    return db.execute(
        select(Category).where(
            Category.store_id == store_id,
            func.lower(Category.name) == name.strip().lower(),
        )
    ).scalar_one_or_none()


def count_active_products_in_category(db: Session, store_id: int, category_id: int) -> int:
    return int(
        db.execute(
            select(func.count(Product.id)).where(
                Product.store_id == store_id,
                Product.category_id == category_id,
                Product.status == "active",
            )
        ).scalar_one()
    )


def create_category(
    db: Session,
    *,
    store_id: int,
    name: str,
    description: str,
    parent_id: int | None,
    created_at: str,
) -> Category:
    cat = Category(
        store_id=store_id,
        name=name.strip(),
        description=description.strip(),
        parent_id=parent_id,
        status="active",
        created_at=created_at,
        updated_at=created_at,
    )
    db.add(cat)
    db.flush()
    return cat


# ---------------------------------------------------------------------------
# Units & Packaging Conversions
# ---------------------------------------------------------------------------


def ensure_default_units(db: Session, store_id: int, created_at: str = "") -> list[Unit]:
    existing = list(
        db.execute(
            select(Unit).where(Unit.store_id == store_id).order_by(Unit.id)
        ).scalars()
    )
    existing_codes = {u.code.lower() for u in existing}
    added = False
    for name, code, family, num, den, frac in DEFAULT_UNITS:
        if code.lower() not in existing_codes:
            u = Unit(
                store_id=store_id,
                name=name,
                code=code,
                unit_family=family,
                canonical_num=num,
                canonical_den=den,
                is_fractional_allowed=frac,
                status="active",
                created_at=created_at,
            )
            db.add(u)
            added = True
    if added:
        db.flush()
        existing = list(
            db.execute(
                select(Unit).where(Unit.store_id == store_id).order_by(Unit.id)
            ).scalars()
        )
    return existing


def get_unit(db: Session, store_id: int, unit_id: int) -> Unit | None:
    return db.execute(
        select(Unit).where(Unit.store_id == store_id, Unit.id == unit_id)
    ).scalar_one_or_none()


def get_unit_by_code_or_name_ci(db: Session, store_id: int, token: str) -> Unit | None:
    low = token.strip().lower()
    return db.execute(
        select(Unit).where(
            Unit.store_id == store_id,
            or_(func.lower(Unit.code) == low, func.lower(Unit.name) == low),
        )
    ).scalar_one_or_none()


def create_unit(
    db: Session,
    *,
    store_id: int,
    name: str,
    code: str,
    unit_family: str,
    canonical_num: int,
    canonical_den: int,
    is_fractional_allowed: bool,
    created_at: str,
) -> Unit:
    u = Unit(
        store_id=store_id,
        name=name.strip(),
        code=code.strip(),
        unit_family=unit_family,
        canonical_num=canonical_num,
        canonical_den=canonical_den,
        is_fractional_allowed=is_fractional_allowed,
        status="active",
        created_at=created_at,
    )
    db.add(u)
    db.flush()
    return u


def list_product_conversions(
    db: Session, store_id: int, product_id: int
) -> list[tuple[ProductUnitConversion, Unit]]:
    rows = db.execute(
        select(ProductUnitConversion, Unit)
        .join(Unit, Unit.id == ProductUnitConversion.unit_id)
        .where(
            ProductUnitConversion.store_id == store_id,
            ProductUnitConversion.product_id == product_id,
            Unit.store_id == store_id,
        )
        .order_by(ProductUnitConversion.id)
    ).all()
    return [(conv, unit) for conv, unit in rows]


def get_product_conversion(
    db: Session, store_id: int, product_id: int, unit_id: int
) -> ProductUnitConversion | None:
    return db.execute(
        select(ProductUnitConversion).where(
            ProductUnitConversion.store_id == store_id,
            ProductUnitConversion.product_id == product_id,
            ProductUnitConversion.unit_id == unit_id,
        )
    ).scalar_one_or_none()


def upsert_product_conversion(
    db: Session,
    *,
    store_id: int,
    product_id: int,
    unit_id: int,
    multiplier_milli: int,
    created_at: str,
) -> ProductUnitConversion:
    existing = get_product_conversion(db, store_id, product_id, unit_id)
    if existing is not None:
        existing.multiplier_milli = multiplier_milli
        db.flush()
        return existing
    conv = ProductUnitConversion(
        store_id=store_id,
        product_id=product_id,
        unit_id=unit_id,
        multiplier_milli=multiplier_milli,
        created_at=created_at,
    )
    db.add(conv)
    db.flush()
    return conv


# ---------------------------------------------------------------------------
# Products & Aliases
# ---------------------------------------------------------------------------


def next_product_code(db: Session, store_id: int) -> str:
    existing = set(
        db.execute(
            select(func.lower(Product.product_code)).where(Product.store_id == store_id)
        ).scalars()
    )
    seq = len(existing) + 1
    while f"prod-{seq:04d}" in existing:
        seq += 1
    return f"PROD-{seq:04d}"


def get_product(db: Session, store_id: int, product_id: int) -> Product | None:
    return db.execute(
        select(Product).where(Product.store_id == store_id, Product.id == product_id)
    ).scalar_one_or_none()


def get_product_by_sku_ci(db: Session, store_id: int, sku: str) -> Product | None:
    return db.execute(
        select(Product).where(
            Product.store_id == store_id,
            Product.sku.is_not(None),
            func.lower(Product.sku) == sku.strip().lower(),
        )
    ).scalar_one_or_none()


def get_product_by_barcode_ci(db: Session, store_id: int, barcode: str) -> Product | None:
    return db.execute(
        select(Product).where(
            Product.store_id == store_id,
            Product.barcode.is_not(None),
            func.lower(Product.barcode) == barcode.strip().lower(),
        )
    ).scalar_one_or_none()


def create_product(
    db: Session,
    *,
    store_id: int,
    name: str,
    description: str,
    category_id: int | None,
    brand: str,
    primary_unit_id: int,
    purchase_price_paise: int,
    selling_price_paise: int,
    reorder_level_milli: int,
    barcode: str | None,
    sku: str | None,
    status: str,
    created_at: str,
) -> Product:
    prod = Product(
        store_id=store_id,
        product_code=next_product_code(db, store_id),
        name=name.strip(),
        description=description.strip(),
        category_id=category_id,
        brand=brand.strip(),
        primary_unit_id=primary_unit_id,
        purchase_price_paise=purchase_price_paise,
        selling_price_paise=selling_price_paise,
        current_stock_milli=0,
        reorder_level_milli=reorder_level_milli,
        barcode=barcode,
        sku=sku,
        status=status,
        created_at=created_at,
        updated_at=created_at,
    )
    db.add(prod)
    db.flush()
    return prod


def search_products(
    db: Session,
    store_id: int,
    *,
    q: str = "",
    category_id: int | None = None,
    status: str | None = None,
    stock_filter: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[Product], int]:
    stmt = select(Product).where(Product.store_id == store_id)
    if category_id is not None:
        stmt = stmt.where(Product.category_id == category_id)
    if status and status != "all":
        stmt = stmt.where(Product.status == status)
    if stock_filter == "low_stock":
        stmt = stmt.where(
            Product.status == "active",
            Product.current_stock_milli <= Product.reorder_level_milli,
        )
    elif stock_filter == "out_of_stock":
        stmt = stmt.where(Product.status == "active", Product.current_stock_milli <= 0)

    cleaned = q.strip()
    if cleaned:
        like_pat = f"%{cleaned.lower()}%"
        alias_subq = select(ProductAlias.product_id).where(
            ProductAlias.store_id == store_id,
            func.lower(ProductAlias.alias).like(like_pat),
        )
        stmt = stmt.where(
            or_(
                func.lower(Product.name).like(like_pat),
                func.lower(Product.product_code).like(like_pat),
                func.lower(func.coalesce(Product.sku, "")).like(like_pat),
                func.lower(func.coalesce(Product.barcode, "")).like(like_pat),
                func.lower(Product.brand).like(like_pat),
                Product.id.in_(alias_subq),
            )
        )

    total = int(db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one())
    rows = list(
        db.execute(
            stmt.order_by(Product.name, Product.id)
            .offset(max(0, (page - 1) * page_size))
            .limit(page_size)
        ).scalars()
    )
    return rows, total


def list_aliases_for_product(db: Session, store_id: int, product_id: int) -> list[ProductAlias]:
    return list(
        db.execute(
            select(ProductAlias)
            .where(
                ProductAlias.store_id == store_id,
                ProductAlias.product_id == product_id,
            )
            .order_by(ProductAlias.id)
        ).scalars()
    )


def list_all_store_product_aliases(
    db: Session, store_id: int
) -> list[tuple[ProductAlias, Product]]:
    rows = db.execute(
        select(ProductAlias, Product)
        .join(Product, Product.id == ProductAlias.product_id)
        .where(ProductAlias.store_id == store_id, Product.store_id == store_id)
        .order_by(ProductAlias.id)
    ).all()
    return [(a, p) for a, p in rows]


def add_product_alias(
    db: Session,
    *,
    store_id: int,
    product_id: int,
    alias: str,
    locale: str = "en-IN",
    created_at: str = "",
) -> ProductAlias:
    cleaned = " ".join(alias.strip().split())
    existing = db.execute(
        select(ProductAlias).where(
            ProductAlias.store_id == store_id,
            ProductAlias.product_id == product_id,
            func.lower(ProductAlias.alias) == cleaned.lower(),
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    row = ProductAlias(
        store_id=store_id,
        product_id=product_id,
        alias=cleaned,
        locale=locale,
        created_at=created_at,
    )
    db.add(row)
    db.flush()
    return row


def delete_product_alias(
    db: Session, *, store_id: int, product_id: int, alias_id: int
) -> bool:
    row = db.execute(
        select(ProductAlias).where(
            ProductAlias.id == alias_id,
            ProductAlias.store_id == store_id,
            ProductAlias.product_id == product_id,
        )
    ).scalar_one_or_none()
    if row is None:
        return False
    db.delete(row)
    db.flush()
    return True


# ---------------------------------------------------------------------------
# Stock Movements & Stock Arrivals
# ---------------------------------------------------------------------------


def create_stock_movement(
    db: Session,
    *,
    store_id: int,
    product_id: int,
    movement_type: str,
    direction: str,
    quantity_milli: int,
    unit_id: int,
    quantity_base_milli: int,
    unit_cost_paise: int | None,
    stock_arrival_id: int | None,
    reverses_movement_id: int | None,
    reason: str,
    recorded_by_user_id: int | None,
    created_at: str,
    return_condition: str | None = None,
) -> StockMovement:
    signed_delta = quantity_base_milli if direction == "in" else -quantity_base_milli
    mov = StockMovement(
        store_id=store_id,
        product_id=product_id,
        movement_type=movement_type,
        direction=direction,
        quantity_milli=quantity_milli,
        unit_id=unit_id,
        quantity_base_milli=quantity_base_milli,
        signed_quantity_base_milli=signed_delta,
        unit_cost_paise=unit_cost_paise,
        stock_arrival_id=stock_arrival_id,
        reverses_movement_id=reverses_movement_id,
        reference_id="",
        reason=reason.strip()[:240],
        return_condition=return_condition,
        recorded_by_user_id=recorded_by_user_id,
        created_at=created_at,
    )
    db.add(mov)
    db.flush()
    mov.reference_id = f"MOV-{mov.id:06d}"
    db.flush()
    return mov


def sum_product_movements_milli(db: Session, store_id: int, product_id: int) -> int:
    return int(
        db.execute(
            select(func.coalesce(func.sum(StockMovement.signed_quantity_base_milli), 0)).where(
                StockMovement.store_id == store_id,
                StockMovement.product_id == product_id,
            )
        ).scalar_one()
    )


def list_movements(
    db: Session,
    store_id: int,
    *,
    product_id: int | None = None,
    movement_type: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    stmt = (
        select(
            StockMovement.id,
            StockMovement.reference_id,
            StockMovement.product_id,
            Product.name.label("product_name"),
            Product.product_code,
            Product.status.label("product_status"),
            StockMovement.movement_type,
            StockMovement.direction,
            StockMovement.quantity_milli,
            StockMovement.unit_id,
            Unit.name.label("unit_name"),
            Unit.code.label("unit_code"),
            StockMovement.quantity_base_milli,
            StockMovement.signed_quantity_base_milli,
            StockMovement.unit_cost_paise,
            StockMovement.stock_arrival_id,
            StockMovement.reverses_movement_id,
            StockMovement.reason,
            StockMovement.return_condition,
            StockMovement.recorded_by_user_id,
            User.name.label("recorded_by_name"),
            StockMovement.created_at,
        )
        .join(Product, Product.id == StockMovement.product_id)
        .join(Unit, Unit.id == StockMovement.unit_id)
        .outerjoin(User, User.id == StockMovement.recorded_by_user_id)
        .where(StockMovement.store_id == store_id)
    )
    if product_id is not None:
        stmt = stmt.where(StockMovement.product_id == product_id)
    if movement_type and movement_type != "all":
        stmt = stmt.where(StockMovement.movement_type == movement_type)
    if start_date:
        stmt = stmt.where(func.substr(StockMovement.created_at, 1, 10) >= start_date)
    if end_date:
        stmt = stmt.where(func.substr(StockMovement.created_at, 1, 10) <= end_date)

    rows = db.execute(stmt.order_by(StockMovement.id.desc()).limit(limit)).mappings().all()
    return [dict(r) for r in rows]


def get_arrival_by_idempotency_key(
    db: Session, store_id: int, key: str
) -> StockArrival | None:
    return db.execute(
        select(StockArrival).where(
            StockArrival.store_id == store_id,
            StockArrival.idempotency_key == key,
        )
    ).scalar_one_or_none()


def get_arrival(db: Session, store_id: int, arrival_id: int) -> StockArrival | None:
    return db.execute(
        select(StockArrival).where(
            StockArrival.store_id == store_id,
            StockArrival.id == arrival_id,
        )
    ).scalar_one_or_none()


def list_arrivals(db: Session, store_id: int, limit: int = 50) -> list[StockArrival]:
    return list(
        db.execute(
            select(StockArrival)
            .where(StockArrival.store_id == store_id)
            .order_by(StockArrival.id.desc())
            .limit(limit)
        ).scalars()
    )


def list_arrival_items(
    db: Session, store_id: int, arrival_id: int
) -> list[tuple[StockArrivalItem, Product, Unit]]:
    rows = db.execute(
        select(StockArrivalItem, Product, Unit)
        .join(Product, Product.id == StockArrivalItem.product_id)
        .join(Unit, Unit.id == StockArrivalItem.unit_id)
        .where(
            StockArrivalItem.store_id == store_id,
            StockArrivalItem.arrival_id == arrival_id,
        )
        .order_by(StockArrivalItem.id)
    ).all()
    return [(item, prod, unit) for item, prod, unit in rows]
