"""Store-scoped product catalogue, category, unit packaging, and alias service."""

from __future__ import annotations

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.core.database import iso_ist
from app.core.money import paise_to_float, to_paise
from app.core.quantity import milli_to_float, to_milli
from app.models.inventory import Category, Product, Unit
from app.repositories import inventory_repo


class CategoryNotFound(Exception):
    """Raised when category does not exist in active store."""


class DuplicateCategoryError(Exception):
    """Raised when category name already exists in active store."""


class CategoryHasActiveProducts(Exception):
    """Raised when deactivating/deleting a category that still holds active products."""


class UnitNotFound(Exception):
    """Raised when unit does not exist in active store."""


class DuplicateUnitError(Exception):
    """Raised when unit code or name already exists in active store."""


class InvalidUnitConversionError(Exception):
    """Raised when requested unit cannot be safely converted to product's primary unit."""


class ProductNotFound(Exception):
    """Raised when product does not exist in active store."""


class DuplicateProductCodeError(Exception):
    """Raised when SKU or barcode collides within the active store."""


def serialize_category(db: Session, store_id: int, cat: Category) -> dict[str, Any]:
    parent_name: str | None = None
    if cat.parent_id is not None:
        parent = inventory_repo.get_category(db, store_id, cat.parent_id)
        parent_name = parent.name if parent else None
    return {
        "id": cat.id,
        "store_id": cat.store_id,
        "parent_id": cat.parent_id,
        "parent_name": parent_name,
        "name": cat.name,
        "description": cat.description,
        "status": cat.status,
        "active_product_count": inventory_repo.count_active_products_in_category(
            db, store_id, cat.id
        ),
        "created_at": cat.created_at,
        "updated_at": cat.updated_at or cat.created_at,
    }


def serialize_unit(u: Unit) -> dict[str, Any]:
    return {
        "id": u.id,
        "store_id": u.store_id,
        "name": u.name,
        "code": u.code,
        "unit_family": u.unit_family,
        "canonical_num": u.canonical_num,
        "canonical_den": u.canonical_den,
        "is_fractional_allowed": bool(u.is_fractional_allowed),
        "status": u.status,
        "created_at": u.created_at,
    }


def list_categories(
    db: Session, *, store_id: int, status: str | None = None
) -> list[dict[str, Any]]:
    rows = inventory_repo.list_categories(db, store_id, status=status)
    return [serialize_category(db, store_id, c) for c in rows]


def create_category(
    db: Session,
    *,
    store_id: int,
    name: str,
    description: str,
    parent_id: int | None,
    now: datetime,
) -> dict[str, Any]:
    if inventory_repo.get_category_by_name_ci(db, store_id, name) is not None:
        raise DuplicateCategoryError(f"Category '{name}' already exists.")
    if parent_id is not None:
        parent = inventory_repo.get_category(db, store_id, parent_id)
        if parent is None:
            raise CategoryNotFound(str(parent_id))
    now_str = iso_ist(now)
    cat = inventory_repo.create_category(
        db,
        store_id=store_id,
        name=name,
        description=description,
        parent_id=parent_id,
        created_at=now_str,
    )
    return serialize_category(db, store_id, cat)


def update_category(
    db: Session,
    *,
    store_id: int,
    category_id: int,
    updates: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    cat = inventory_repo.get_category(db, store_id, category_id)
    if cat is None:
        raise CategoryNotFound(str(category_id))

    if "name" in updates and updates["name"] is not None:
        existing = inventory_repo.get_category_by_name_ci(db, store_id, str(updates["name"]))
        if existing is not None and existing.id != cat.id:
            raise DuplicateCategoryError(f"Category '{updates['name']}' already exists.")
        cat.name = str(updates["name"]).strip()
    if "description" in updates and updates["description"] is not None:
        cat.description = str(updates["description"]).strip()
    if "parent_id" in updates:
        pid = updates["parent_id"]
        if pid is not None:
            if pid == cat.id:
                raise ValueError("A category cannot be its own parent.")
            if inventory_repo.get_category(db, store_id, int(pid)) is None:
                raise CategoryNotFound(str(pid))
        cat.parent_id = pid
    if "status" in updates and updates["status"] is not None:
        next_status = str(updates["status"])
        if next_status == "inactive":
            active_cnt = inventory_repo.count_active_products_in_category(db, store_id, cat.id)
            if active_cnt > 0:
                raise CategoryHasActiveProducts(
                    f"Category '{cat.name}' still has {active_cnt} active product(s). "
                    "Reassign or deactivate products first."
                )
        cat.status = next_status

    cat.updated_at = iso_ist(now)
    db.flush()
    return serialize_category(db, store_id, cat)


def list_units(db: Session, *, store_id: int, now: datetime) -> list[dict[str, Any]]:
    units = inventory_repo.ensure_default_units(db, store_id, created_at=iso_ist(now))
    return [serialize_unit(u) for u in units]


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
    now: datetime,
) -> dict[str, Any]:
    inventory_repo.ensure_default_units(db, store_id, created_at=iso_ist(now))
    if inventory_repo.get_unit_by_code_or_name_ci(db, store_id, code) is not None:
        raise DuplicateUnitError(f"Unit code '{code}' already exists.")
    if inventory_repo.get_unit_by_code_or_name_ci(db, store_id, name) is not None:
        raise DuplicateUnitError(f"Unit name '{name}' already exists.")
    unit = inventory_repo.create_unit(
        db,
        store_id=store_id,
        name=name,
        code=code,
        unit_family=unit_family,
        canonical_num=canonical_num,
        canonical_den=canonical_den,
        is_fractional_allowed=is_fractional_allowed,
        created_at=iso_ist(now),
    )
    return serialize_unit(unit)


def convert_to_primary_milli(
    db: Session,
    *,
    store_id: int,
    product: Product,
    quantity_milli: int,
    from_unit_id: int,
) -> tuple[int, Unit, Unit]:
    """Convert quantity_milli in from_unit_id into primary_unit milli-units cleanly in Decimal."""
    if quantity_milli <= 0:
        raise ValueError("Quantity must be greater than zero.")
    from_unit = inventory_repo.get_unit(db, store_id, from_unit_id)
    if from_unit is None:
        raise UnitNotFound(str(from_unit_id))
    primary_unit = inventory_repo.get_unit(db, store_id, product.primary_unit_id)
    if primary_unit is None:
        raise UnitNotFound(str(product.primary_unit_id))

    if not from_unit.is_fractional_allowed and quantity_milli % 1000 != 0:
        raise InvalidUnitConversionError(
            f"Unit '{from_unit.name}' does not allow fractional quantities."
        )

    if from_unit.id == primary_unit.id:
        return quantity_milli, from_unit, primary_unit

    conv = inventory_repo.get_product_conversion(db, store_id, product.id, from_unit.id)
    if conv is not None:
        base_milli = int(
            (
                (Decimal(quantity_milli) * Decimal(conv.multiplier_milli)) / Decimal("1000")
            ).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        )
        if base_milli <= 0:
            raise InvalidUnitConversionError("Converted quantity must be greater than zero.")
        return base_milli, from_unit, primary_unit

    if (
        from_unit.unit_family == primary_unit.unit_family
        and from_unit.canonical_num > 0
        and primary_unit.canonical_num > 0
    ):
        num = Decimal(quantity_milli) * Decimal(from_unit.canonical_num) * Decimal(
            primary_unit.canonical_den
        )
        den = Decimal(from_unit.canonical_den) * Decimal(primary_unit.canonical_num)
        base_milli = int((num / den).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        if base_milli <= 0:
            raise InvalidUnitConversionError("Converted quantity rounds to zero in primary unit.")
        if not primary_unit.is_fractional_allowed and base_milli % 1000 != 0:
            raise InvalidUnitConversionError(
                f"Cannot convert to fractional '{primary_unit.name}'."
            )
        return base_milli, from_unit, primary_unit

    raise InvalidUnitConversionError(
        f"Cannot convert '{from_unit.name}' ({from_unit.code}) to '{primary_unit.name}' "
        f"({primary_unit.code}) without configuring a product packaging conversion."
    )


def stock_status_for(current_stock_milli: int, reorder_level_milli: int) -> str:
    if current_stock_milli <= 0:
        return "out_of_stock"
    if current_stock_milli <= reorder_level_milli:
        return "low_stock"
    return "in_stock"


def serialize_product(
    db: Session, store_id: int, prod: Product, *, include_children: bool = True
) -> dict[str, Any]:
    primary_unit = inventory_repo.get_unit(db, store_id, prod.primary_unit_id)
    cat = (
        inventory_repo.get_category(db, store_id, prod.category_id)
        if prod.category_id is not None
        else None
    )
    status_label = stock_status_for(prod.current_stock_milli, prod.reorder_level_milli)
    suggested_reorder_milli = (
        max(0, prod.reorder_level_milli - prod.current_stock_milli)
        if prod.reorder_level_milli > 0 and prod.current_stock_milli <= prod.reorder_level_milli
        else 0
    )

    aliases: list[dict[str, Any]] = []
    conversions: list[dict[str, Any]] = []
    if include_children:
        aliases = [
            {
                "id": a.id,
                "product_id": a.product_id,
                "alias": a.alias,
                "locale": a.locale,
                "created_at": a.created_at,
            }
            for a in inventory_repo.list_aliases_for_product(db, store_id, prod.id)
        ]
        conversions = [
            {
                "id": conv.id,
                "product_id": conv.product_id,
                "unit_id": conv.unit_id,
                "unit_name": unit.name,
                "unit_code": unit.code,
                "multiplier": milli_to_float(conv.multiplier_milli),
                "multiplier_milli": conv.multiplier_milli,
            }
            for conv, unit in inventory_repo.list_product_conversions(db, store_id, prod.id)
        ]

    return {
        "id": prod.id,
        "store_id": prod.store_id,
        "product_code": prod.product_code,
        "name": prod.name,
        "description": prod.description,
        "category_id": prod.category_id,
        "category_name": cat.name if cat else None,
        "brand": prod.brand,
        "primary_unit_id": prod.primary_unit_id,
        "primary_unit_name": primary_unit.name if primary_unit else "",
        "primary_unit_code": primary_unit.code if primary_unit else "",
        "purchase_price_paise": prod.purchase_price_paise,
        "purchase_price": paise_to_float(prod.purchase_price_paise),
        "selling_price_paise": prod.selling_price_paise,
        "selling_price": paise_to_float(prod.selling_price_paise),
        "current_stock_milli": prod.current_stock_milli,
        "current_stock": milli_to_float(prod.current_stock_milli),
        "reorder_level_milli": prod.reorder_level_milli,
        "reorder_level": milli_to_float(prod.reorder_level_milli),
        "suggested_reorder_qty": milli_to_float(suggested_reorder_milli),
        "stock_status": status_label,
        "barcode": prod.barcode,
        "sku": prod.sku,
        "status": prod.status,
        "aliases": aliases,
        "unit_conversions": conversions,
        "created_at": prod.created_at,
        "updated_at": prod.updated_at or prod.created_at,
    }


def list_products(
    db: Session,
    *,
    store_id: int,
    q: str = "",
    category_id: int | None = None,
    status: str | None = None,
    stock_filter: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    rows, total = inventory_repo.search_products(
        db,
        store_id,
        q=q,
        category_id=category_id,
        status=status,
        stock_filter=stock_filter,
        page=page,
        page_size=page_size,
    )
    return {
        "items": [serialize_product(db, store_id, p, include_children=True) for p in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def create_product(
    db: Session,
    *,
    store_id: int,
    user_id: int | None,
    payload: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    now_str = iso_ist(now)
    inventory_repo.ensure_default_units(db, store_id, created_at=now_str)

    unit_id = int(payload["primary_unit_id"])
    primary_unit = inventory_repo.get_unit(db, store_id, unit_id)
    if primary_unit is None:
        raise UnitNotFound(str(unit_id))

    cat_id = payload.get("category_id")
    if cat_id is not None and inventory_repo.get_category(db, store_id, int(cat_id)) is None:
        raise CategoryNotFound(str(cat_id))

    sku = payload.get("sku")
    barcode = payload.get("barcode")
    if sku and inventory_repo.get_product_by_sku_ci(db, store_id, str(sku)) is not None:
        raise DuplicateProductCodeError(f"SKU '{sku}' already exists in this store.")
    if barcode and inventory_repo.get_product_by_barcode_ci(db, store_id, str(barcode)) is not None:
        raise DuplicateProductCodeError(f"Barcode '{barcode}' already exists in this store.")

    purchase_paise = to_paise(payload.get("purchase_price", 0))
    selling_paise = to_paise(payload.get("selling_price", 0))
    reorder_milli = to_milli(payload.get("reorder_level", 0))

    prod = inventory_repo.create_product(
        db,
        store_id=store_id,
        name=str(payload["name"]),
        description=str(payload.get("description", "")),
        category_id=int(cat_id) if cat_id is not None else None,
        brand=str(payload.get("brand", "")),
        primary_unit_id=primary_unit.id,
        purchase_price_paise=purchase_paise,
        selling_price_paise=selling_paise,
        reorder_level_milli=reorder_milli,
        barcode=str(barcode) if barcode else None,
        sku=str(sku) if sku else None,
        status=str(payload.get("status", "active")),
        created_at=now_str,
    )

    for conv in payload.get("unit_conversions", []):
        conv_unit_id = int(conv["unit_id"])
        if inventory_repo.get_unit(db, store_id, conv_unit_id) is None:
            raise UnitNotFound(str(conv_unit_id))
        mult_milli = to_milli(conv["multiplier"])
        if mult_milli <= 0:
            raise InvalidUnitConversionError("Conversion multiplier must be greater than zero.")
        inventory_repo.upsert_product_conversion(
            db,
            store_id=store_id,
            product_id=prod.id,
            unit_id=conv_unit_id,
            multiplier_milli=mult_milli,
            created_at=now_str,
        )

    for raw_alias in payload.get("aliases", []):
        cleaned = str(raw_alias).strip()
        if cleaned:
            inventory_repo.add_product_alias(
                db, store_id=store_id, product_id=prod.id, alias=cleaned, created_at=now_str
            )

    opening_milli = to_milli(payload.get("opening_stock", 0))
    if opening_milli > 0:
        opening_unit_id = int(payload.get("opening_stock_unit_id") or primary_unit.id)
        base_milli, used_unit, _ = convert_to_primary_milli(
            db,
            store_id=store_id,
            product=prod,
            quantity_milli=opening_milli,
            from_unit_id=opening_unit_id,
        )
        inventory_repo.create_stock_movement(
            db,
            store_id=store_id,
            product_id=prod.id,
            movement_type="opening_stock",
            direction="in",
            quantity_milli=opening_milli,
            unit_id=used_unit.id,
            quantity_base_milli=base_milli,
            unit_cost_paise=purchase_paise,
            stock_arrival_id=None,
            reverses_movement_id=None,
            reason="Opening stock",
            recorded_by_user_id=user_id,
            created_at=now_str,
        )
        prod.current_stock_milli = inventory_repo.sum_product_movements_milli(db, store_id, prod.id)

    db.flush()
    return serialize_product(db, store_id, prod)


def get_product_detail(db: Session, *, store_id: int, product_id: int) -> dict[str, Any]:
    prod = inventory_repo.get_product(db, store_id, product_id)
    if prod is None:
        raise ProductNotFound(str(product_id))
    return serialize_product(db, store_id, prod, include_children=True)


def update_product(
    db: Session,
    *,
    store_id: int,
    product_id: int,
    updates: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    prod = inventory_repo.get_product(db, store_id, product_id)
    if prod is None:
        raise ProductNotFound(str(product_id))

    if "name" in updates and updates["name"] is not None:
        prod.name = str(updates["name"]).strip()
    if "description" in updates and updates["description"] is not None:
        prod.description = str(updates["description"]).strip()
    if "brand" in updates and updates["brand"] is not None:
        prod.brand = str(updates["brand"]).strip()
    if "category_id" in updates:
        cid = updates["category_id"]
        if cid is not None and inventory_repo.get_category(db, store_id, int(cid)) is None:
            raise CategoryNotFound(str(cid))
        prod.category_id = cid
    if "purchase_price" in updates and updates["purchase_price"] is not None:
        prod.purchase_price_paise = to_paise(updates["purchase_price"])
    if "selling_price" in updates and updates["selling_price"] is not None:
        prod.selling_price_paise = to_paise(updates["selling_price"])
    if "reorder_level" in updates and updates["reorder_level"] is not None:
        prod.reorder_level_milli = to_milli(updates["reorder_level"])
    if "sku" in updates:
        sku = updates["sku"]
        if sku:
            hit = inventory_repo.get_product_by_sku_ci(db, store_id, str(sku))
            if hit is not None and hit.id != prod.id:
                raise DuplicateProductCodeError(f"SKU '{sku}' already exists in this store.")
        prod.sku = sku
    if "barcode" in updates:
        barcode = updates["barcode"]
        if barcode:
            hit = inventory_repo.get_product_by_barcode_ci(db, store_id, str(barcode))
            if hit is not None and hit.id != prod.id:
                raise DuplicateProductCodeError(
                    f"Barcode '{barcode}' already exists in this store."
                )
        prod.barcode = barcode
    if "status" in updates and updates["status"] is not None:
        prod.status = str(updates["status"])

    prod.updated_at = iso_ist(now)
    db.flush()
    return serialize_product(db, store_id, prod)


def add_product_alias(
    db: Session,
    *,
    store_id: int,
    product_id: int,
    alias: str,
    locale: str,
    now: datetime,
) -> dict[str, Any]:
    prod = inventory_repo.get_product(db, store_id, product_id)
    if prod is None:
        raise ProductNotFound(str(product_id))
    row = inventory_repo.add_product_alias(
        db,
        store_id=store_id,
        product_id=product_id,
        alias=alias,
        locale=locale,
        created_at=iso_ist(now),
    )
    return {
        "id": row.id,
        "product_id": row.product_id,
        "alias": row.alias,
        "locale": row.locale,
        "created_at": row.created_at,
    }


def remove_product_alias(
    db: Session, *, store_id: int, product_id: int, alias_id: int
) -> bool:
    prod = inventory_repo.get_product(db, store_id, product_id)
    if prod is None:
        raise ProductNotFound(str(product_id))
    return inventory_repo.delete_product_alias(
        db, store_id=store_id, product_id=product_id, alias_id=alias_id
    )


def add_product_conversion(
    db: Session,
    *,
    store_id: int,
    product_id: int,
    unit_id: int,
    multiplier: Decimal,
    now: datetime,
) -> dict[str, Any]:
    prod = inventory_repo.get_product(db, store_id, product_id)
    if prod is None:
        raise ProductNotFound(str(product_id))
    unit = inventory_repo.get_unit(db, store_id, unit_id)
    if unit is None:
        raise UnitNotFound(str(unit_id))
    if unit.id == prod.primary_unit_id:
        raise InvalidUnitConversionError("Cannot configure conversion from primary unit to itself.")
    mult_milli = to_milli(multiplier)
    if mult_milli <= 0:
        raise InvalidUnitConversionError("Multiplier must be greater than zero.")
    conv = inventory_repo.upsert_product_conversion(
        db,
        store_id=store_id,
        product_id=prod.id,
        unit_id=unit.id,
        multiplier_milli=mult_milli,
        created_at=iso_ist(now),
    )
    return {
        "id": conv.id,
        "product_id": conv.product_id,
        "unit_id": conv.unit_id,
        "unit_name": unit.name,
        "unit_code": unit.code,
        "multiplier": milli_to_float(conv.multiplier_milli),
        "multiplier_milli": conv.multiplier_milli,
    }
