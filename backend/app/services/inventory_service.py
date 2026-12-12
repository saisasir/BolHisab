"""Store-scoped inventory movements, adjustments, stock arrivals, and stock reconciliation."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.core.database import iso_ist
from app.core.money import paise_to_float, to_paise
from app.core.quantity import (
    calculate_line_cost_paise,
    milli_to_float,
    normalise_qty,
    to_milli,
)
from app.models.inventory import StockArrival, StockArrivalItem
from app.repositories import inventory_repo
from app.services import catalogue_service
from app.services.catalogue_service import ProductNotFound

IN_MOVEMENT_TYPES = {"opening_stock", "stock_in", "stock_adjustment_in"}
OUT_MOVEMENT_TYPES = {"stock_adjustment_out", "damaged_stock", "lost_stock"}


class InsufficientStockError(Exception):
    """Raised when an outgoing adjustment or arrival reversal would leave negative stock."""


class InactiveProductError(Exception):
    """Raised when attempting stock changes on an inactive product."""


class ArrivalNotFound(Exception):
    """Raised when stock arrival does not exist in active store."""


class ArrivalIdempotencyConflict(Exception):
    """Raised when arrival idempotency_key is reused with a different payload."""


class ArrivalAlreadyReversed(Exception):
    """Raised when stock arrival has already been reversed or is a reversal."""


def _serialize_movement(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "reference_id": str(row["reference_id"]),
        "product_id": int(row["product_id"]),
        "product_name": str(row["product_name"]),
        "product_code": str(row["product_code"]),
        "product_status": str(row["product_status"]),
        "movement_type": str(row["movement_type"]),
        "direction": str(row["direction"]),
        "quantity_milli": int(row["quantity_milli"]),
        "quantity": milli_to_float(int(row["quantity_milli"])),
        "unit_id": int(row["unit_id"]),
        "unit_name": str(row["unit_name"]),
        "unit_code": str(row["unit_code"]),
        "quantity_base_milli": int(row["quantity_base_milli"]),
        "quantity_base": milli_to_float(int(row["quantity_base_milli"])),
        "signed_quantity_base_milli": int(row["signed_quantity_base_milli"]),
        "signed_quantity_base": milli_to_float(int(row["signed_quantity_base_milli"])),
        "unit_cost_paise": row["unit_cost_paise"],
        "unit_cost": (
            paise_to_float(int(row["unit_cost_paise"]))
            if row["unit_cost_paise"] is not None
            else None
        ),
        "stock_arrival_id": row["stock_arrival_id"],
        "reverses_movement_id": row["reverses_movement_id"],
        "reason": str(row["reason"] or ""),
        "return_condition": row.get("return_condition"),
        "recorded_by_user_id": row["recorded_by_user_id"],
        "recorded_by_name": row["recorded_by_name"],
        "created_at": str(row["created_at"]),
    }


def _resolve_direction(movement_type: str, direction: str | None) -> str:
    if movement_type in IN_MOVEMENT_TYPES:
        return "in"
    if movement_type in OUT_MOVEMENT_TYPES:
        return "out"
    if movement_type == "stock_correction":
        if direction not in ("in", "out"):
            raise ValueError("stock_correction requires explicit direction ('in' or 'out').")
        return direction
    raise ValueError(f"Unsupported movement_type: {movement_type}")


def record_adjustment(
    db: Session,
    *,
    store_id: int,
    user_id: int | None,
    product_id: int,
    movement_type: str,
    direction: str | None,
    quantity: Decimal,
    unit_id: int | None,
    reason: str,
    unit_cost: Decimal | None,
    now: datetime,
) -> dict[str, Any]:
    prod = inventory_repo.get_product(db, store_id, product_id)
    if prod is None:
        raise ProductNotFound(str(product_id))
    if prod.status != "active":
        raise InactiveProductError(
            f"Product '{prod.name}' is inactive. Reactivate it before adjusting stock."
        )

    resolved_dir = _resolve_direction(movement_type, direction)
    qty_milli = to_milli(quantity)
    used_unit_id = unit_id or prod.primary_unit_id
    base_milli, used_unit, primary_unit = catalogue_service.convert_to_primary_milli(
        db,
        store_id=store_id,
        product=prod,
        quantity_milli=qty_milli,
        from_unit_id=used_unit_id,
    )

    signed_delta = base_milli if resolved_dir == "in" else -base_milli
    ledger_total = inventory_repo.sum_product_movements_milli(db, store_id, prod.id)
    if ledger_total + signed_delta < 0:
        raise InsufficientStockError(
            f"Cannot deduct {milli_to_float(base_milli)} {primary_unit.code} from '{prod.name}' "
            f"(available: {milli_to_float(ledger_total)} {primary_unit.code})."
        )

    now_str = iso_ist(now)
    cost_paise = to_paise(unit_cost) if unit_cost is not None else None
    mov = inventory_repo.create_stock_movement(
        db,
        store_id=store_id,
        product_id=prod.id,
        movement_type=movement_type,
        direction=resolved_dir,
        quantity_milli=qty_milli,
        unit_id=used_unit.id,
        quantity_base_milli=base_milli,
        unit_cost_paise=cost_paise,
        stock_arrival_id=None,
        reverses_movement_id=None,
        reason=reason,
        recorded_by_user_id=user_id,
        created_at=now_str,
    )
    prod.current_stock_milli = inventory_repo.sum_product_movements_milli(db, store_id, prod.id)
    prod.updated_at = now_str
    db.flush()

    return {
        "movement_id": mov.id,
        "reference_id": mov.reference_id,
        "product": catalogue_service.serialize_product(db, store_id, prod, include_children=False),
        "movement_type": mov.movement_type,
        "direction": mov.direction,
        "quantity": milli_to_float(qty_milli),
        "unit_code": used_unit.code,
        "quantity_base": milli_to_float(base_milli),
        "new_stock": milli_to_float(prod.current_stock_milli),
        "reason": mov.reason,
        "created_at": mov.created_at,
    }


def _arrival_payload_hash(payload: dict[str, Any]) -> str:
    canonical_items = [
        {
            "product_id": int(item["product_id"]),
            "unit_id": item.get("unit_id"),
            "quantity": str(normalise_qty(item["quantity"])),
            "purchase_price": str(Decimal(str(item["purchase_price"])).quantize(Decimal("0.01"))),
        }
        for item in payload.get("items", [])
    ]
    canonical = json.dumps(
        {
            "supplier_reference": str(payload.get("supplier_reference", "")).strip(),
            "invoice_number": str(payload.get("invoice_number", "")).strip(),
            "arrival_date": str(payload.get("arrival_date") or ""),
            "notes": str(payload.get("notes", "")).strip(),
            "items": canonical_items,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def serialize_arrival(db: Session, store_id: int, arrival: StockArrival) -> dict[str, Any]:
    item_rows = inventory_repo.list_arrival_items(db, store_id, arrival.id)
    items = [
        {
            "id": item.id,
            "product_id": prod.id,
            "product_name": prod.name,
            "product_code": prod.product_code,
            "unit_id": unit.id,
            "unit_name": unit.name,
            "unit_code": unit.code,
            "quantity_milli": item.quantity_milli,
            "quantity": milli_to_float(item.quantity_milli),
            "quantity_base_milli": item.quantity_base_milli,
            "quantity_base": milli_to_float(item.quantity_base_milli),
            "purchase_price_paise": item.purchase_price_paise,
            "purchase_price": paise_to_float(item.purchase_price_paise),
            "line_total_cost_paise": item.line_total_cost_paise,
            "line_total_cost": paise_to_float(item.line_total_cost_paise),
            "stock_movement_id": item.stock_movement_id,
        }
        for item, prod, unit in item_rows
    ]
    return {
        "id": arrival.id,
        "store_id": arrival.store_id,
        "reference_id": arrival.reference_id,
        "supplier_reference": arrival.supplier_reference,
        "invoice_number": arrival.invoice_number,
        "arrival_date": arrival.arrival_date,
        "notes": arrival.notes,
        "total_cost_paise": arrival.total_cost_paise,
        "total_cost": paise_to_float(arrival.total_cost_paise),
        "status": arrival.status,
        "reverses_arrival_id": arrival.reverses_arrival_id,
        "reversed_by_arrival_id": arrival.reversed_by_arrival_id,
        "recorded_by_user_id": arrival.recorded_by_user_id,
        "item_count": len(items),
        "items": items,
        "created_at": arrival.created_at,
        "updated_at": arrival.updated_at,
    }


def create_stock_arrival(
    db: Session,
    *,
    store_id: int,
    user_id: int | None,
    payload: dict[str, Any],
    now: datetime,
) -> tuple[dict[str, Any], bool]:
    """Atomically record multi-product arrival, purchase cost, and stock movements."""
    now_str = iso_ist(now)
    arrival_date = str(payload.get("arrival_date") or now.date().isoformat())
    idem_key = payload.get("idempotency_key")
    digest = _arrival_payload_hash({**payload, "arrival_date": arrival_date})

    if idem_key:
        prior = inventory_repo.get_arrival_by_idempotency_key(db, store_id, str(idem_key))
        if prior is not None:
            if prior.payload_hash != digest:
                raise ArrivalIdempotencyConflict(str(idem_key))
            return serialize_arrival(db, store_id, prior), True

    arrival = StockArrival(
        store_id=store_id,
        reference_id="",
        supplier_reference=str(payload.get("supplier_reference", "")).strip(),
        invoice_number=str(payload.get("invoice_number", "")).strip(),
        arrival_date=arrival_date,
        notes=str(payload.get("notes", "")).strip(),
        total_cost_paise=0,
        status="posted",
        idempotency_key=str(idem_key) if idem_key else None,
        payload_hash=digest,
        recorded_by_user_id=user_id,
        created_at=now_str,
        updated_at=now_str,
    )
    db.add(arrival)
    db.flush()
    arrival.reference_id = f"ARR-{arrival.id:06d}"

    total_cost_paise = 0
    touched_product_ids: set[int] = set()
    for raw_item in payload["items"]:
        pid = int(raw_item["product_id"])
        prod = inventory_repo.get_product(db, store_id, pid)
        if prod is None:
            raise ProductNotFound(str(pid))
        if prod.status != "active":
            raise InactiveProductError(f"Product '{prod.name}' is inactive.")

        qty_milli = to_milli(raw_item["quantity"])
        used_unit_id = int(raw_item.get("unit_id") or prod.primary_unit_id)
        base_milli, used_unit, _ = catalogue_service.convert_to_primary_milli(
            db,
            store_id=store_id,
            product=prod,
            quantity_milli=qty_milli,
            from_unit_id=used_unit_id,
        )
        price_paise = to_paise(raw_item["purchase_price"])
        line_cost_paise = calculate_line_cost_paise(qty_milli, price_paise)
        total_cost_paise += line_cost_paise

        unit_cost_per_base = (
            int(
                (
                    (Decimal(line_cost_paise) * Decimal("1000")) / Decimal(base_milli)
                ).quantize(Decimal("1"))
            )
            if base_milli > 0
            else price_paise
        )

        reason_parts = [f"Stock arrival {arrival.reference_id}"]
        if arrival.invoice_number:
            reason_parts.append(f"Inv {arrival.invoice_number}")
        if arrival.supplier_reference:
            reason_parts.append(arrival.supplier_reference)
        mov = inventory_repo.create_stock_movement(
            db,
            store_id=store_id,
            product_id=prod.id,
            movement_type="stock_in",
            direction="in",
            quantity_milli=qty_milli,
            unit_id=used_unit.id,
            quantity_base_milli=base_milli,
            unit_cost_paise=unit_cost_per_base,
            stock_arrival_id=arrival.id,
            reverses_movement_id=None,
            reason=" · ".join(reason_parts),
            recorded_by_user_id=user_id,
            created_at=now_str,
        )
        item = StockArrivalItem(
            store_id=store_id,
            arrival_id=arrival.id,
            product_id=prod.id,
            unit_id=used_unit.id,
            quantity_milli=qty_milli,
            quantity_base_milli=base_milli,
            purchase_price_paise=price_paise,
            line_total_cost_paise=line_cost_paise,
            stock_movement_id=mov.id,
        )
        db.add(item)
        touched_product_ids.add(prod.id)

    arrival.total_cost_paise = total_cost_paise
    db.flush()

    for pid in touched_product_ids:
        p = inventory_repo.get_product(db, store_id, pid)
        if p is not None:
            p.current_stock_milli = inventory_repo.sum_product_movements_milli(db, store_id, pid)
            p.updated_at = now_str

    db.flush()
    return serialize_arrival(db, store_id, arrival), False


def reverse_stock_arrival(
    db: Session,
    *,
    store_id: int,
    user_id: int | None,
    arrival_id: int,
    reason: str,
    now: datetime,
) -> dict[str, Any]:
    orig = inventory_repo.get_arrival(db, store_id, arrival_id)
    if orig is None:
        raise ArrivalNotFound(str(arrival_id))
    if orig.status == "reversed" or orig.reverses_arrival_id is not None:
        raise ArrivalAlreadyReversed(str(arrival_id))

    item_rows = inventory_repo.list_arrival_items(db, store_id, orig.id)
    # Check aggregate outgoing deductions per product before mutating so no partial writes occur.
    required_by_prod: dict[int, int] = {}
    for item, prod, _unit in item_rows:
        required_by_prod[prod.id] = required_by_prod.get(prod.id, 0) + item.quantity_base_milli

    for pid, needed_milli in required_by_prod.items():
        current_milli = inventory_repo.sum_product_movements_milli(db, store_id, pid)
        if current_milli < needed_milli:
            prod_obj = inventory_repo.get_product(db, store_id, pid)
            pname = prod_obj.name if prod_obj else str(pid)
            raise InsufficientStockError(
                f"Cannot reverse arrival {orig.reference_id}: stock of '{pname}' is already below "
                f"{milli_to_float(needed_milli)}."
            )

    now_str = iso_ist(now)
    rev_arrival = StockArrival(
        store_id=store_id,
        reference_id="",
        supplier_reference=orig.supplier_reference,
        invoice_number=orig.invoice_number,
        arrival_date=now.date().isoformat(),
        notes=f"Reversal of {orig.reference_id}: {reason}".strip()[:400],
        total_cost_paise=orig.total_cost_paise,
        status="reversed",
        reverses_arrival_id=orig.id,
        recorded_by_user_id=user_id,
        created_at=now_str,
        updated_at=now_str,
    )
    db.add(rev_arrival)
    db.flush()
    rev_arrival.reference_id = f"ARR-{rev_arrival.id:06d}"

    for item, prod, unit in item_rows:
        mov = inventory_repo.create_stock_movement(
            db,
            store_id=store_id,
            product_id=prod.id,
            movement_type="arrival_reversal",
            direction="out",
            quantity_milli=item.quantity_milli,
            unit_id=unit.id,
            quantity_base_milli=item.quantity_base_milli,
            unit_cost_paise=item.purchase_price_paise,
            stock_arrival_id=rev_arrival.id,
            reverses_movement_id=item.stock_movement_id,
            reason=f"Reversal of {orig.reference_id}: {reason}".strip()[:240],
            recorded_by_user_id=user_id,
            created_at=now_str,
        )
        db.add(
            StockArrivalItem(
                store_id=store_id,
                arrival_id=rev_arrival.id,
                product_id=prod.id,
                unit_id=unit.id,
                quantity_milli=item.quantity_milli,
                quantity_base_milli=item.quantity_base_milli,
                purchase_price_paise=item.purchase_price_paise,
                line_total_cost_paise=item.line_total_cost_paise,
                stock_movement_id=mov.id,
            )
        )

    for pid in required_by_prod:
        p = inventory_repo.get_product(db, store_id, pid)
        if p is not None:
            p.current_stock_milli = inventory_repo.sum_product_movements_milli(db, store_id, pid)
            p.updated_at = now_str

    orig.status = "reversed"
    orig.reversed_by_arrival_id = rev_arrival.id
    orig.updated_at = now_str
    db.flush()
    return serialize_arrival(db, store_id, rev_arrival)


def inventory_overview(db: Session, *, store_id: int) -> dict[str, Any]:
    products, _ = inventory_repo.search_products(
        db, store_id, status="active", page=1, page_size=5000
    )
    low_stock_items: list[dict[str, Any]] = []
    out_of_stock_items: list[dict[str, Any]] = []
    total_qty_milli = 0
    cost_valuation_paise = 0
    selling_valuation_paise = 0

    for p in products:
        total_qty_milli += p.current_stock_milli
        if p.current_stock_milli > 0:
            cost_valuation_paise += calculate_line_cost_paise(
                p.current_stock_milli, p.purchase_price_paise
            )
            selling_valuation_paise += calculate_line_cost_paise(
                p.current_stock_milli, p.selling_price_paise
            )
        if p.current_stock_milli <= 0:
            out_of_stock_items.append(
                catalogue_service.serialize_product(db, store_id, p, include_children=False)
            )
        elif p.current_stock_milli <= p.reorder_level_milli:
            low_stock_items.append(
                catalogue_service.serialize_product(db, store_id, p, include_children=False)
            )

    recent_movs = [
        _serialize_movement(r)
        for r in inventory_repo.list_movements(db, store_id, limit=25)
    ]

    return {
        "total_active_products": len(products),
        "total_stock_quantity": milli_to_float(total_qty_milli),
        "low_stock_count": len(low_stock_items) + len(out_of_stock_items),
        "out_of_stock_count": len(out_of_stock_items),
        "cost_valuation_paise": cost_valuation_paise,
        "cost_valuation": paise_to_float(cost_valuation_paise),
        "selling_valuation_paise": selling_valuation_paise,
        "selling_valuation": paise_to_float(selling_valuation_paise),
        "low_stock_products": low_stock_items + out_of_stock_items,
        "out_of_stock_products": out_of_stock_items,
        "recent_movements": recent_movs,
    }


def list_movements(
    db: Session,
    *,
    store_id: int,
    product_id: int | None = None,
    movement_type: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    rows = inventory_repo.list_movements(
        db,
        store_id,
        product_id=product_id,
        movement_type=movement_type,
        start_date=start_date,
        end_date=end_date,
        limit=min(max(limit, 1), 250),
    )
    return [_serialize_movement(r) for r in rows]


def reconcile_product_stock(db: Session, *, store_id: int, product_id: int) -> dict[str, Any]:
    prod = inventory_repo.get_product(db, store_id, product_id)
    if prod is None:
        raise ProductNotFound(str(product_id))
    ledger_sum = inventory_repo.sum_product_movements_milli(db, store_id, product_id)
    return {
        "product_id": prod.id,
        "cached_stock_milli": prod.current_stock_milli,
        "ledger_sum_milli": ledger_sum,
        "reconciled": prod.current_stock_milli == ledger_sum,
    }
