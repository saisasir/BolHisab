"""ORM model registry."""

from __future__ import annotations

from app.models.base import Base
from app.models.household import CustomerAlias, HouseholdAccount, HouseholdMember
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
from app.models.ledger import Customer, IdempotencyKey, LedgerEntry, Transaction
from app.models.sales import (
    AdvanceAllocation,
    AdvanceAllocationReversal,
    Sale,
    SaleItem,
    SalePayment,
    SaleRefund,
    SaleReturn,
    SaleReturnItem,
)
from app.models.store import Store, StoreMembership, User, UserSession

__all__ = [
    "AdvanceAllocation",
    "AdvanceAllocationReversal",
    "Base",
    "Category",
    "Customer",
    "CustomerAlias",
    "HouseholdAccount",
    "HouseholdMember",
    "IdempotencyKey",
    "LedgerEntry",
    "Product",
    "ProductAlias",
    "ProductUnitConversion",
    "Sale",
    "SaleItem",
    "SalePayment",
    "SaleRefund",
    "SaleReturn",
    "SaleReturnItem",
    "StockArrival",
    "StockArrivalItem",
    "StockMovement",
    "Store",
    "StoreMembership",
    "Transaction",
    "Unit",
    "User",
    "UserSession",
]
