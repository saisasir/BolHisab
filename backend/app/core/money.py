"""Integer paise monetary utilities.

All persisted and intermediate financial amounts use integer paise (1 INR = 100 paise).
Decimal with ROUND_HALF_UP is used strictly at conversion and display boundaries.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

CENT = Decimal("0.01")
ONE = Decimal("1")
HUNDRED = Decimal("100")


def normalise_amount(value: Decimal | int | float | str) -> Decimal:
    """Round a rupee amount to 2 decimal places using ROUND_HALF_UP."""
    source = value if isinstance(value, Decimal) else Decimal(str(value))
    return source.quantize(CENT, rounding=ROUND_HALF_UP)


def to_paise(value: Decimal | int | float | str) -> int:
    """Convert a rupee amount into integer paise without float arithmetic."""
    source = value if isinstance(value, Decimal) else Decimal(str(value))
    quantized = (source * HUNDRED).quantize(ONE, rounding=ROUND_HALF_UP)
    return int(quantized)


def paise_to_decimal(paise: int) -> Decimal:
    """Convert integer paise to a 2-decimal Decimal rupee value."""
    return (Decimal(int(paise)) / HUNDRED).quantize(CENT, rounding=ROUND_HALF_UP)


def paise_to_float(paise: int) -> float:
    """Convert integer paise to JSON-serializable float rupee value."""
    return float(paise_to_decimal(paise))


def format_rupees_paise(paise: int) -> str:
    """Format integer paise with Indian grouping, e.g. '₹1,250.00'."""
    amount = paise_to_decimal(paise)
    sign = "-" if amount < 0 else ""
    absolute = abs(amount)
    whole, _, frac = f"{absolute:.2f}".partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join([*groups, tail])
    return f"{sign}₹{whole}.{frac}"


def money_decimal(value: Any) -> Decimal:
    return normalise_amount(Decimal(str(value)))
