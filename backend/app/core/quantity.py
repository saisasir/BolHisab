"""Fixed-precision stock quantity utilities using integer milli-units (1 unit = 1000 milli-units).

Supports exact fractional kirana quantities down to 0.001 (e.g. 0.5 kg, 0.250 kg, 1.5 L)
without binary floating-point drift.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

QTY_QUANTUM = Decimal("0.001")
QTY_SCALE = Decimal("1000")
ONE = Decimal("1")


def normalise_qty(value: Decimal | int | float | str) -> Decimal:
    """Parse and round a stock quantity to 3 decimal places using ROUND_HALF_UP."""
    try:
        source = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Invalid quantity value: {value}") from exc
    return source.quantize(QTY_QUANTUM, rounding=ROUND_HALF_UP)


def to_milli(value: Decimal | int | float | str) -> int:
    """Convert a quantity into integer milli-units (0.001 precision) using Decimal."""
    source = normalise_qty(value)
    return int((source * QTY_SCALE).quantize(ONE, rounding=ROUND_HALF_UP))


def milli_to_decimal(milli: int) -> Decimal:
    """Convert integer milli-units back to a 3-decimal Decimal quantity."""
    return (Decimal(int(milli)) / QTY_SCALE).quantize(QTY_QUANTUM, rounding=ROUND_HALF_UP)


def milli_to_float(milli: int) -> float:
    """Convert integer milli-units to a JSON number rounded safely to 3 decimals."""
    return float(milli_to_decimal(milli))


def calculate_line_cost_paise(quantity_milli: int, unit_price_paise: int) -> int:
    """Compute exact total cost in paise = (quantity * unit_price_paise), ROUND_HALF_UP."""
    if quantity_milli < 0 or unit_price_paise < 0:
        raise ValueError("Quantity and price must be non-negative.")
    raw = (Decimal(int(quantity_milli)) * Decimal(int(unit_price_paise))) / QTY_SCALE
    return int(raw.quantize(ONE, rounding=ROUND_HALF_UP))
