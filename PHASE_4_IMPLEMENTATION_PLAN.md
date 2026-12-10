# PHASE 4 IMPLEMENTATION PLAN (REVISED)
**BolHisab — POS Billing and Sales Management**

*Prepared: 2026-12-10*
*Based on: Phase 3.1 verification report, existing codebase inspection, mandatory design review*

---

## 1. Executive Summary

Phase 4 implements POS billing and sales management for Indian Kirana stores, building on the verified Phase 1-3 foundation. The implementation reuses existing models, services, and infrastructure — **no architectural rewrites**. Key design principles:

- **Reuse existing**: Customer/household ledger, inventory movements, unit conversions, money/quantity precision, reversal patterns
- **Atomic transactions**: Single DB transaction for sale + stock-out + payment + ledger + audit
- **No duplicate logic**: Extend `ledger_service.py`, `inventory_service.py`, `voice_service.py`
- **Store isolation & RBAC**: Every query/mutation scoped to `store_id`, roles enforced
- **Audit-first**: Idempotency keys, reversal chains, historical price preservation
- **Payment/Credit separation**: Actual payments (cash/UPI/card) vs credit (customer/household ledger)

---

## 2. Database Changes (Alembic Migration)

### Migration: `0005_phase4_pos_billing.py`

| Table | Purpose | Key Columns |
|---|---|---|
| `sales` | Sale header (bill) & reversal audit link | `id`, `store_id`, `reference_id`, `customer_id`, `household_id`, `purchased_by_customer_id`, `paid_by_customer_id`, `status`, `subtotal_paise`, `discount_paise`, `tax_paise`, `total_paise`, `initial_paid_paise`, `original_credit_paise`, `credit_collected_paise`, `credit_reversed_paise`, `credit_retained_advance_paise`, `credit_refunded_paise`, `credit_transaction_id`, `is_reversed`, `reverses_sale_id`, `reversed_by_sale_id`, `reversal_outcome`, `idempotency_key`, `payload_hash`, `notes`, `recorded_by_user_id`, `created_at`, `updated_at` |
| `sale_items` | Line items with snapshot pricing | `id`, `store_id`, `sale_id`, `product_id`, `unit_id`, `quantity_milli`, `quantity_base_milli`, `unit_selling_price_paise`, `unit_purchase_price_paise`, `line_discount_paise`, `line_total_paise`, `product_name_snapshot`, `product_code_snapshot`, `unit_name_snapshot`, `stock_movement_id` |
| `payments` | Actual cash/UPI/card inflows & completed refund audits | `id`, `store_id`, `sale_id`, `payment_type` (`initial` \| `collection` \| `refund_audit`), `method`, `amount_paise`, `reference_no`, `original_payment_id`, `ledger_transaction_id`, `idempotency_key`, `recorded_by_user_id`, `created_at` |
| `sale_refunds` | Refund lifecycle records (cash/UPI/card) | `id`, `store_id`, `sale_id`, `payment_id`, `audit_payment_id`, `method`, `amount_paise`, `reason`, `status` (`pending` \| `processed` \| `failed` \| `cancelled`), `failure_reason`, `idempotency_key`, `payload_hash`, `initiated_by_user_id`, `processed_by_user_id`, `processed_at`, `created_at`, `updated_at` |
| `stock_movements` (extend) | Return condition on sale reversals/write-offs | Add nullable `return_condition` (`String(20)`) (`resalable` \| `damaged` \| `expired` \| `sample`) |
| `idempotency_keys` | Deduplicate ledger, sale, & reversal ops | Reuse existing `idempotency_keys` table (store-scoped `key`, `payload_hash`, `transaction_id`) |

**Important:** The `payments` table **only tracks actual money movement** (`cash`, `upi`, `card`) via `payment_type` = `"initial"` (checkout money), `"collection"` (later credit payment linked via `ledger_transaction_id`), and `"refund_audit"` (negative row inserted **only** when a `SaleRefund` reaches `status="processed"`). Sale credit is **never** a payment method in `payments`; it creates a `kind="credit"` ledger entry via `ledger_service.save_transaction()` tracked on `sales.original_credit_paise` (with `credit_transaction_id`) and derived `outstanding_credit_paise`. Note: `sales.credit_paise` is **not used** (no mutable shadow balance column).

### Foreign Key Relationships
```
sales.store_id → stores.id (CASCADE)
sales.customer_id → customers.id (SET NULL)
sales.household_id → household_accounts.id (SET NULL)
sales.purchased_by_customer_id → customers.id (SET NULL)
sales.paid_by_customer_id → customers.id (SET NULL)
sales.credit_transaction_id → transactions.id (SET NULL)
sales.reverses_sale_id → sales.id (SET NULL)
sales.reversed_by_sale_id → sales.id (SET NULL)
sales.recorded_by_user_id → users.id (SET NULL)
sale_items.store_id → stores.id (CASCADE)
sale_items.sale_id → sales.id (CASCADE)
sale_items.product_id → products.id (RESTRICT)
sale_items.unit_id → units.id (RESTRICT)
sale_items.stock_movement_id → stock_movements.id (SET NULL)
payments.store_id → stores.id (CASCADE)
payments.sale_id → sales.id (CASCADE)
payments.original_payment_id → payments.id (SET NULL)
payments.ledger_transaction_id → transactions.id (SET NULL)
payments.recorded_by_user_id → users.id (SET NULL)
sale_refunds.store_id → stores.id (CASCADE)
sale_refunds.sale_id → sales.id (CASCADE)
sale_refunds.payment_id → payments.id (RESTRICT)
sale_refunds.audit_payment_id → payments.id (SET NULL)
sale_refunds.initiated_by_user_id → users.id (SET NULL)
sale_refunds.processed_by_user_id → users.id (SET NULL)
```

*Migration compatibility note:* Creating `payments` before `sale_refunds` and storing `audit_payment_id` on `sale_refunds` (rather than `sale_refund_id` on `payments`) avoids circular foreign keys so Alembic `0005_phase4_pos_billing.py` runs identically on SQLite and PostgreSQL.

### Indexes & Unique Constraints
- `ix_sales_store_created` (`store_id`, `created_at`)
- `ix_sales_store_customer` (`store_id`, `customer_id`)
- `ix_sales_store_household` (`store_id`, `household_id`)
- `ix_sales_store_status` (`store_id`, `status`)
- `ux_sales_store_idem` (`store_id`, `idempotency_key`) UNIQUE `WHERE idempotency_key IS NOT NULL`
- `ix_sale_items_sale` (`sale_id`)
- `ix_sale_items_product` (`store_id`, `product_id`)
- `ix_payments_sale` (`sale_id`)
- `ix_payments_store_sale_type` (`store_id`, `sale_id`, `payment_type`)
- `ix_payments_original_payment` (`original_payment_id`)
- `ux_payments_sale_idem` (`store_id`, `sale_id`, `idempotency_key`) UNIQUE `WHERE idempotency_key IS NOT NULL`
- `ix_sale_refunds_sale` (`store_id`, `sale_id`, `status`)
- `ix_sale_refunds_payment` (`payment_id`, `status`)
- `ux_sale_refunds_store_idem` (`store_id`, `idempotency_key`) UNIQUE `WHERE idempotency_key IS NOT NULL`
- `ux_sale_refunds_audit_payment` (`audit_payment_id`) UNIQUE `WHERE audit_payment_id IS NOT NULL`

### Movement Types to Add (`stock_movements`)
- `sale_stock_out` (direction: `out`)
- `sale_return_stock_in` (direction: `in`)
- `sale_reversal_stock_in` (direction: `in`)

---

## 3. Backend Architecture

### 3.1 New Models (`app/models/sales.py`)
```python
class Sale(Base):
    __tablename__ = "sales"
    __table_args__ = (
        Index("ix_sales_store_created", "store_id", "created_at"),
        Index("ix_sales_store_customer", "store_id", "customer_id"),
        Index("ix_sales_store_household", "store_id", "household_id"),
        Index("ix_sales_store_status", "store_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False)
    reference_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    customer_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("customers.id", ondelete="SET NULL"), nullable=True)
    household_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("household_accounts.id", ondelete="SET NULL"), nullable=True)
    purchased_by_customer_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("customers.id", ondelete="SET NULL"), nullable=True)
    paid_by_customer_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("customers.id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="posted")  # "draft" | "posted" | "reversed"
    subtotal_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    discount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    tax_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    initial_paid_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    original_credit_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    credit_collected_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    credit_reversed_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    credit_retained_advance_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    credit_refunded_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    credit_transaction_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True)
    is_reversed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reverses_sale_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("sales.id", ondelete="SET NULL"), nullable=True)
    reversed_by_sale_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("sales.id", ondelete="SET NULL"), nullable=True)
    reversal_outcome: Mapped[str | None] = mapped_column(String(20), nullable=True)  # "advance" | "refund" | None
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payload_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    notes: Mapped[str] = mapped_column(String(400), nullable=False, default="")
    recorded_by_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)

    @property
    def net_credit_position_paise(self) -> int:
        """Signed credit balance on this sale (+ receivable, - advance, 0 settled)."""
        return (
            (self.original_credit_paise - self.credit_reversed_paise)
            - (self.credit_collected_paise - self.credit_refunded_paise)
        )

    @property
    def outstanding_credit_paise(self) -> int:
        """Derived collectible credit on this sale (>= 0)."""
        return max(0, self.net_credit_position_paise)

    @property
    def sale_advance_paise(self) -> int:
        """Derived advance created/held from collections on this sale (>= 0)."""
        return max(0, -self.net_credit_position_paise)


class SaleItem(Base):
    __tablename__ = "sale_items"
    __table_args__ = (
        Index("ix_sale_items_sale", "sale_id"),
        Index("ix_sale_items_product", "store_id", "product_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False)
    sale_id: Mapped[int] = mapped_column(Integer, ForeignKey("sales.id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[int] = mapped_column(Integer, ForeignKey("products.id", ondelete="RESTRICT"), nullable=False)
    unit_id: Mapped[int] = mapped_column(Integer, ForeignKey("units.id", ondelete="RESTRICT"), nullable=False)
    quantity_milli: Mapped[int] = mapped_column(BigInteger, nullable=False)
    quantity_base_milli: Mapped[int] = mapped_column(BigInteger, nullable=False)
    unit_selling_price_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    unit_purchase_price_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    line_discount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    line_total_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    product_name_snapshot: Mapped[str] = mapped_column(String(120), nullable=False)
    product_code_snapshot: Mapped[str] = mapped_column(String(32), nullable=False)
    unit_name_snapshot: Mapped[str] = mapped_column(String(50), nullable=False)
    stock_movement_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("stock_movements.id", ondelete="SET NULL"), nullable=True
    )


class SalePayment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        Index("ix_payments_sale", "sale_id"),
        Index("ix_payments_store_sale_type", "store_id", "sale_id", "payment_type"),
        Index("ix_payments_original_payment", "original_payment_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False)
    sale_id: Mapped[int] = mapped_column(Integer, ForeignKey("sales.id", ondelete="CASCADE"), nullable=False)
    payment_type: Mapped[str] = mapped_column(String(20), nullable=False)  # "initial" | "collection" | "refund_audit"
    method: Mapped[str] = mapped_column(String(20), nullable=False)  # "cash" | "upi" | "card"
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)  # >0 initial/collection; <0 refund_audit
    reference_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    original_payment_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("payments.id", ondelete="SET NULL"), nullable=True)
    ledger_transaction_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    recorded_by_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class SaleRefund(Base):
    __tablename__ = "sale_refunds"
    __table_args__ = (
        Index("ix_sale_refunds_sale", "store_id", "sale_id", "status"),
        Index("ix_sale_refunds_payment", "payment_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_id: Mapped[int] = mapped_column(Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False)
    sale_id: Mapped[int] = mapped_column(Integer, ForeignKey("sales.id", ondelete="CASCADE"), nullable=False)
    payment_id: Mapped[int] = mapped_column(Integer, ForeignKey("payments.id", ondelete="RESTRICT"), nullable=False)
    audit_payment_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("payments.id", ondelete="SET NULL"), nullable=True)
    method: Mapped[str] = mapped_column(String(20), nullable=False)  # "cash" | "upi" | "card"
    amount_paise: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reason: Mapped[str] = mapped_column(String(240), nullable=False, default="")
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending"
    )  # "pending" | "processed" | "failed" | "cancelled"
    failure_reason: Mapped[str | None] = mapped_column(String(240), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payload_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    initiated_by_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    processed_by_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    processed_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)

# Partial unique indexes (defined alongside ORM models & in migration 0005):
# - ux_sales_store_idem (store_id, idempotency_key) WHERE idempotency_key IS NOT NULL
# - ux_payments_sale_idem (store_id, sale_id, idempotency_key) WHERE idempotency_key IS NOT NULL
# - ux_sale_refunds_store_idem (store_id, idempotency_key) WHERE idempotency_key IS NOT NULL
# - ux_sale_refunds_audit_payment (audit_payment_id) WHERE audit_payment_id IS NOT NULL
```

### 3.2 New Schemas (`app/schemas/sales.py`)
```python
from __future__ import annotations
import re
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, Field, field_validator, model_validator

IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


class SalePaymentIn(BaseModel):
    method: Literal["cash", "upi", "card"]
    amount: Decimal = Field(gt=0, le=10000000)
    reference_no: str | None = Field(default=None, max_length=64)


class SaleItemIn(BaseModel):
    product_id: int = Field(gt=0)
    quantity: Decimal = Field(gt=0, le=10000000)
    unit_id: int | None = Field(default=None, gt=0)
    unit_selling_price: Decimal | None = Field(default=None, ge=0, le=10000000)  # owner override only
    line_discount: Decimal = Field(default=Decimal("0"), ge=0, le=10000000)


class SaleCreate(BaseModel):
    customer_id: int | None = Field(default=None, gt=0)
    household_id: int | None = Field(default=None, gt=0)
    purchased_by_customer_id: int | None = Field(default=None, gt=0)
    paid_by_customer_id: int | None = Field(default=None, gt=0)
    items: list[SaleItemIn] = Field(min_length=1, max_length=100)
    discount: Decimal = Field(default=Decimal("0"), ge=0, le=10000000)
    idempotency_key: str | None = None
    notes: str = Field(default="", max_length=400)
    payments: list[SalePaymentIn] = Field(default_factory=list)  # cash/upi/card only

    @field_validator("idempotency_key")
    @classmethod
    def _check_key(cls, value: str | None) -> str | None:
        if value is not None and not IDEMPOTENCY_KEY_RE.match(value):
            raise ValueError("idempotency_key must be 8 to 64 letters, digits, underscores, or hyphens.")
        return value

    @model_validator(mode="after")
    def _validate_structure(self) -> "SaleCreate":
        _ = sum((p.amount for p in self.payments), Decimal("0"))
        # Exact total_paise >= initial_paid_paise and credit attribution verified in service
        return self


class SalePaymentCollectionIn(BaseModel):
    """For subsequent credit collection: POST /api/v1/sales/{id}/payments"""
    method: Literal["cash", "upi", "card"]
    amount: Decimal = Field(gt=0, le=10000000)
    paid_by_customer_id: int | None = Field(default=None, gt=0)
    reference_no: str | None = Field(default=None, max_length=64)
    idempotency_key: str | None = None

    @field_validator("idempotency_key")
    @classmethod
    def _check_key(cls, value: str | None) -> str | None:
        if value is not None and not IDEMPOTENCY_KEY_RE.match(value):
            raise ValueError("idempotency_key must be 8 to 64 characters.")
        return value


class ReturnConditionIn(BaseModel):
    sale_item_id: int = Field(gt=0)
    condition: Literal["resalable", "damaged", "expired", "sample"] = "resalable"
    reason: str = Field(default="", max_length=240)

    @model_validator(mode="after")
    def _require_reason_for_loss(self) -> "ReturnConditionIn":
        if self.condition in ("damaged", "expired") and not self.reason.strip():
            raise ValueError("Reason is required when return condition is damaged or expired.")
        return self


class SaleReverseRequest(BaseModel):
    reason: str = Field(min_length=2, max_length=240)
    outcome: Literal["advance", "refund"] = "advance"
    collection_refund_method: Literal["cash", "upi", "card"] | None = None
    return_conditions: list[ReturnConditionIn] = Field(default_factory=list)
    idempotency_key: str | None = None

    @field_validator("idempotency_key")
    @classmethod
    def _check_key(cls, value: str | None) -> str | None:
        if value is not None and not IDEMPOTENCY_KEY_RE.match(value):
            raise ValueError("idempotency_key must be 8 to 64 characters.")
        return value


class SaleRefundRequest(BaseModel):
    payment_id: int = Field(gt=0)
    amount: Decimal = Field(gt=0, le=10000000)
    method: Literal["cash", "upi", "card"] | None = None  # defaults to payment.method
    reason: str = Field(min_length=2, max_length=240)
    idempotency_key: str | None = None

    @field_validator("idempotency_key")
    @classmethod
    def _check_key(cls, value: str | None) -> str | None:
        if value is not None and not IDEMPOTENCY_KEY_RE.match(value):
            raise ValueError("idempotency_key must be 8 to 64 characters.")
        return value


class SaleRefundFailRequest(BaseModel):
    failure_reason: str = Field(min_length=2, max_length=240)


class SaleRefundCancelRequest(BaseModel):
    reason: str = Field(min_length=2, max_length=240)
```

### 3.3 SaleCreate Request/Response Examples

**Request (Mixed: Cash ₹300 + UPI ₹90 + Credit ₹100 on ₹490 total):**
```json
POST /api/v1/sales
{
  "customer_id": 12,
  "household_id": null,
  "purchased_by_customer_id": 12,
  "paid_by_customer_id": null,
  "items": [
    {
      "product_id": 5,
      "quantity": "2.5",
      "unit_id": 3,
      "unit_selling_price": null,
      "line_discount": "0"
    },
    {
      "product_id": 8,
      "quantity": "10",
      "unit_id": 1,
      "unit_selling_price": null,
      "line_discount": "5.00"
    }
  ],
  "discount": "5.00",
  "idempotency_key": "sale-key-001",
  "notes": "Morning sale",
  "payments": [
    { "method": "cash", "amount": "300.00", "reference_no": "CSH-001" },
    { "method": "upi", "amount": "90.00", "reference_no": "UPI-REF-123" }
  ]
}
```

**Response (success):**
```json
{
  "id": 42,
  "reference_id": "SAL-000042",
  "store_id": 1,
  "customer_id": 12,
  "household_id": null,
  "purchased_by_customer_id": 12,
  "paid_by_customer_id": null,
  "status": "posted",
  "is_reversed": false,
  "subtotal_paise": 49500,
  "discount_paise": 500,
  "tax_paise": 0,
  "total_paise": 49000,
  "initial_paid_paise": 39000,
  "original_credit_paise": 10000,
  "credit_collected_paise": 0,
  "credit_reversed_paise": 0,
  "credit_retained_advance_paise": 0,
  "credit_refunded_paise": 0,
  "outstanding_credit_paise": 10000,
  "sale_advance_paise": 0,
  "credit_transaction_id": 910,
  "items": [
    {
      "id": 101,
      "product_id": 5,
      "product_name_snapshot": "Basmati Rice",
      "product_code_snapshot": "PROD-0005",
      "unit_name_snapshot": "Kilogram",
      "quantity_milli": 2500000,
      "quantity_base_milli": 2500000,
      "unit_selling_price_paise": 12000,
      "line_discount_paise": 0,
      "line_total_paise": 30000,
      "stock_movement_id": 501
    },
    {
      "id": 102,
      "product_id": 8,
      "product_name_snapshot": "Biscuits",
      "product_code_snapshot": "PROD-0008",
      "unit_name_snapshot": "Piece",
      "quantity_milli": 10000,
      "quantity_base_milli": 10000,
      "unit_selling_price_paise": 2000,
      "line_discount_paise": 500,
      "line_total_paise": 19500,
      "stock_movement_id": 502
    }
  ],
  "payments": [
    { "id": 201, "payment_type": "initial", "method": "cash", "amount_paise": 30000, "reference_no": "CSH-001" },
    { "id": 202, "payment_type": "initial", "method": "upi", "amount_paise": 9000, "reference_no": "UPI-REF-123" }
  ],
  "replayed": false,
  "created_at": "2026-12-10T10:30:00+05:30"
}
```

**Request (Full credit):**
```json
{
  "customer_id": 15,
  "household_id": 3,
  "purchased_by_customer_id": 16,
  "paid_by_customer_id": null,
  "items": [{ "product_id": 5, "quantity": "1", "unit_id": 3 }],
  "discount": "0",
  "idempotency_key": "sale-key-002",
  "payments": []
}
```

**Validation Rules:**
- `SUM(initial_payments.amount_paise) + original_credit_paise == total_paise` (`original_credit_paise = total_paise - initial_paid_paise >= 0`)
- `payments` only contains `cash`, `upi`, `card` — never `credit`
- `purchased_by_customer_id` and `paid_by_customer_id` validated for household membership permissions
- `unit_selling_price` override requires `owner` role; bill/line discounts require `owner` or `manager` role (matches §7)

---

## 4. Payment vs Credit — Clear Separation

| Aspect | Actual Payment (`initial` / `collection`) | Sale Credit (`original_credit_paise`) |
|---|---|---|
| **Methods** | `cash`, `upi`, `card` | N/A (never a payment method) |
| **Database** | `payments` table | `sales.original_credit_paise` + `sales.credit_transaction_id` |
| **Ledger** | `initial`: none; `collection`: `ledger_service.save_transaction(kind="payment")` | `ledger_service.save_transaction(kind="credit")` |
| **Customer Balance** | `initial`: no change; `collection`: reduces debt (`-amount`) | Increases receivable (`+amount`) |
| **Refund / Reversal** | `sale_refunds` + `refund_audit` (only when `status="processed"`) | `ledger_service.reverse_transaction()` (`credit_reversal` / `payment_reversal`) |
| **Collection Later** | `POST /sales/{id}/payments` (`payment_type="collection"`) | Tracked via `credit_collected_paise` |

**Reconciliation Rule:**
```
sale.total_paise = sale.subtotal_paise - sale.discount_paise + sale.tax_paise
sale.initial_paid_paise = SUM(payments.amount_paise WHERE payment_type = 'initial')
sale.original_credit_paise = sale.total_paise - sale.initial_paid_paise   (>= 0)
sale.outstanding_credit_paise = max(
    0,
    (sale.original_credit_paise - sale.credit_reversed_paise)
    - (sale.credit_collected_paise - sale.credit_refunded_paise)
)
```

---

## 5. Subsequent Payment Collection (Authoritative Immutable Model)

**Endpoint:** `POST /api/v1/sales/{id}/payments`

```python
def collect_sale_credit(
    db: Session,
    *,
    store_id: int,
    user_id: int | None,
    sale_id: int,
    method: Literal["cash", "upi", "card"],
    amount: Decimal,
    paid_by_customer_id: int | None,
    reference_no: str | None,
    idempotency_key: str | None,
    now: datetime,
) -> dict[str, Any]:
    """
    1. Acquire write lock (BEGIN IMMEDIATE on SQLite; FOR UPDATE sale row on PostgreSQL).
    2. Check idempotency if key provided: look up (store_id, sale_id, idempotency_key) in `payments`.
       If found, verify payload_hash / amount / method / ref match (409 on conflict) and return replayed result.
    3. Fetch sale; verify status == "posted" and not sale.is_reversed.
    4. Compute sale.outstanding_credit_paise = max(
           0,
           (sale.original_credit_paise - sale.credit_reversed_paise)
           - (sale.credit_collected_paise - sale.credit_refunded_paise),
       )
    5. Convert amount to integer paise via to_paise(amount). Validate 0 < amount_paise <= outstanding_credit_paise.
       (Overpayments beyond a sale's credit balance must go through general customer ledger payment, not a sale collection.)
    6. Validate paid_by_customer_id household payer permissions if household sale.
    7. Call ledger_service.save_transaction(
         db,
         store_id=store_id,
         user_id=user_id,
         req=SaveRequest(
           kind="payment",
           amount=amount,
           customer=None,
           customer_id=sale.customer_id,
           household_id=sale.household_id,
           paid_by_customer_id=paid_by_customer_id or sale.paid_by_customer_id or sale.customer_id,
           note=f"Credit collection for {sale.reference_id}",
         ),
         key=f"sale-{sale.id}-pay-{idempotency_key}" if idempotency_key else None,
         payload_hash_value=...,
         now=now,
       ) -> returns SaveResult(transaction_id=ledger_tx_id, ...)
    8. Insert `payments` row:
       - payment_type = "collection"
       - method = cash / upi / card
       - amount_paise = amount_paise
       - ledger_transaction_id = ledger_tx_id
       - idempotency_key = idempotency_key
    9. Increment sale.credit_collected_paise += amount_paise; update sale.updated_at.
       (`sale.original_credit_paise` is NEVER mutated.)
    10. Return serialized payment + updated sale (with derived outstanding_credit_paise).
    """
```

**Idempotency:** Unique partial index `ux_payments_sale_idem (store_id, sale_id, idempotency_key) WHERE idempotency_key IS NOT NULL`.

**Overpayment/Advance Rule:** Reject `amount_paise > sale.outstanding_credit_paise` on `POST /sales/{id}/payments` (422 ValidationError). General unallocated advances continue to use the customer ledger endpoint (`POST /api/v1/ledger/transactions`), which feeds `balance_breakdown()["advance_paise"]`.

---

## 6. Concurrency Strategy

### 6.1 SQLite Transaction Lifecycle (Inspected from Codebase)

**Actual SQLAlchemy Configuration (from `app/core/database.py`):**

```python
# Engine creation
engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 5.0}, poolclass=NullPool, future=True)

# On connect: WAL + FK + busy_timeout
def _configure_sqlite_connection(dbapi_conn, _):
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.execute("PRAGMA synchronous=NORMAL")

# Session factory
sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

# session_scope() context manager
@contextmanager
def session_scope(database_url=None):
    session = factory()
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()
```

**Key Observations:**
- `autoflush=False`: No implicit flush before queries — explicit control
- `autocommit=False`: Transaction starts on first SQL execution
- `expire_on_commit=False`: Objects remain accessible after commit
- `NullPool`: No connection pooling; each request gets fresh connection
- WAL mode enables concurrent readers; single writer

**Valid `BEGIN IMMEDIATE` Strategy (Verified Against `app/core/database.py` & `app/core/dependencies.py`):**

Note on `get_store_context()`: FastAPI runs `get_current_user()` -> `get_store_context()` on the request's `db` session *before* entering the route handler, issuing read-only `SELECT`s (and optionally updating `user.active_store_id` on a user's very first request if `active_store_id` was `None`). Under Python `sqlite3` + SQLAlchemy 2.0 (`autocommit=False`), read-only `SELECT`s leave SQLite without a write lock (`BEGIN (implicit)` does not start a SQLite transaction until DML runs), **unless** `active_store_id` or earlier DML dirtied the session. To guarantee `BEGIN IMMEDIATE` always succeeds and precedes the stock-recheck `SELECT`s:

```python
def create_sale_atomic(db: Session, ..., now: datetime) -> tuple[dict, bool]:
    # 1. If prior auth setup made any DML writes on db, commit them first so SQLite has no open write tx.
    if db.dirty or db.new or db.deleted:
        db.commit()

    # 2. Execute BEGIN IMMEDIATE BEFORE any sale/stock SELECT or INSERT
    if db.get_bind().dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))

    # 3. Now safe to lock/re-check stock, insert sale/items/movements, etc.
    #    session_scope() commits on clean return and calls session.rollback() on any exception.
    ...
    db.flush()
    return result, False
```

**Why This Works:**
1. `is_sqlite_url(url: str)` expects a `str` (`str(db.get_bind().url)` or `db.get_bind().dialect.name == "sqlite"`), whereas passing a SQLAlchemy `URL` object directly would fail `.startswith()`.
2. `BEGIN IMMEDIATE` executes before any stock-validation `SELECT` or DML inside the sale operation, acquiring SQLite's `RESERVED` write lock immediately (respecting `PRAGMA busy_timeout=5000`).
3. Re-checking stock and idempotency keys *after* `BEGIN IMMEDIATE` prevents TOCTOU oversells under WAL mode.
4. `session_scope()` at the request boundary commits on clean return and rolls back the entire transaction on any `BaseException`.

**Test Coverage Required:**
- `test_concurrent_checkout_sqlite`: Two threads attempt sale of same limited-stock product; verify no oversell
- `test_begin_immediate_timing`: Verify `BEGIN IMMEDIATE` executes after auth dependency `SELECT`s and before sale stock-recheck `SELECT`s without `cannot start a transaction within a transaction`
- `test_rollback_on_exception`: Verify full rollback including stock movements

**What NOT to Do:**
- ❌ Don't use `isolation_level="IMMEDIATE"` (not a SQLAlchemy engine option)
- ❌ Don't call `BEGIN IMMEDIATE` after any DML (`INSERT`/`UPDATE`/`DELETE`) in the same SQLite transaction
- ❌ Don't pass SQLAlchemy `URL` objects directly to `is_sqlite_url(str)` without `str(...)` (or check `dialect.name`)
- ❌ Don't nest transactions (SQLite doesn't support nested)

### 6.2 PostgreSQL (Row-Level Locking)

For PostgreSQL, use `SELECT ... FOR UPDATE` on products during stock validation:

```python
from sqlalchemy import select

# Lock products for stock check
products = db.execute(
    select(Product)
    .where(Product.id.in_(product_ids))
    .with_for_update(nowait=True)  # or skip_locked=True
).scalars().all()
```

**Concurrent Oversell Prevention:**
1. SQLite: `BEGIN IMMEDIATE` serializes writers; second sale waits for lock
2. PostgreSQL: `FOR UPDATE` locks product rows; second sale waits or fails fast with `nowait=True`
3. Both: Re-check stock availability at deduction point (after lock acquired)

**Note:** PostgreSQL concurrency is **not tested** in this environment. Design is PG-compatible but unverified.

---

## 7. Discount & Price Override Authorization

| Action | Allowed Roles | Validation | Audit |
|---|---|---|---|
| Bill-level discount | `owner`, `manager` | `discount_paise <= subtotal_paise`, non-negative | `discount_paise`, `recorded_by_user_id` on sale |
| Line-level discount | `owner`, `manager` | `line_discount_paise <= line_subtotal_paise` | `line_discount_paise` on sale_item |
| Selling price override | `owner` only | `override >= purchase_price_paise` (no below-cost without manager override), non-negative | `unit_selling_price_paise` vs `product.selling_price_paise` snapshot |
| Cashier | **No discounts, no price overrides** | Enforced at router via `require_roles("owner", "manager")` | N/A |

**Maximum Discount Policy:**
- Configurable per store via `store.settings` (future) or hardcoded limit (e.g., 20% max)
- Phase 4: Hardcoded max 20% of subtotal; can be extended

**Audit Fields on Sale/SaleItem:**
- `discount_paise`, `recorded_by_user_id` (sale header)
- `line_discount_paise`, `unit_selling_price_paise` vs product snapshot (sale item)

---

## 8. Stock Validation

### 8.1 Aggregation Before Check
```python
def validate_sale_stock(
    db: Session,
    store_id: int,
    items: list[SaleItemIn],
    products_by_id: dict[int, Product],
) -> dict[int, int]:
    """Return {product_id: available_base_milli} after aggregating cart lines."""
    from collections import defaultdict
    required_by_product: dict[int, int] = defaultdict(int)
    for item in items:
        prod = products_by_id[item.product_id]
        base_milli, _, _ = catalogue_service.convert_to_primary_milli(
            db,
            store_id=store_id,
            product=prod,
            quantity_milli=to_milli(item.quantity),
            from_unit_id=item.unit_id or prod.primary_unit_id,
        )
        required_by_product[item.product_id] += base_milli

    available: dict[int, int] = {}
    for pid, required in required_by_product.items():
        current = inventory_repo.sum_product_movements_milli(db, store_id, pid)
        if current < required:
            raise InsufficientStockError(...)
        available[pid] = current
    return available
```

### 8.2 Final Recheck in Transaction
Stock is re-checked at step 3 of the atomic transaction (after `BEGIN IMMEDIATE` / `FOR UPDATE` lock acquired), not just when adding to cart.

### 8.3 Atomic Commit/Rollback
All of the following commit or rollback together:
- Sale header (`initial_paid_paise`, `original_credit_paise`, `credit_transaction_id`, etc.)
- Sale items
- Stock movements (`sale_stock_out`)
- Payment records (`payment_type="initial"`, actual money only)
- Customer/household ledger entries (`kind="credit"`, for `original_credit_paise > 0`)
- Product `current_stock_milli` updates
- Idempotency key record

---

## 9. Reversal & Refund Design (Unified Authoritative Model)

### 9.1 Distinction

| Type | Trigger | Stock | Ledger | Payment / Refund Records |
|---|---|---|---|---|
| **Full Sale Reversal** (`advance` or `refund`) | `POST /sales/{id}/reverse` | Paired return-condition movements (`resalable` / `damaged` / `expired` / `sample`) | Reverses `original_credit` (`credit_reversal`); preserves or reverses `collection` tx per `outcome` | Initial payments -> `SaleRefund` (`cash`: `processed` + `refund_audit`; `upi`/`card`: `pending`, NO `refund_audit` yet) |
| **Standalone Payment Refund** | `POST /sales/{id}/refund` | None (partial item returns deferred to Phase 5) | None for `initial`; `payment_reversal` for `collection` only upon `status="processed"` | `SaleRefund` created; `refund_audit` `SalePayment` created **only** when `status="processed"` |
| **Gateway Refund Confirmation / Retry / Cancel** | `POST /sales/{id}/refunds/{refund_id}/confirm\|fail\|retry\|cancel` | None | Reverses linked `collection` tx only when transitioning `pending -> processed` | Inserts `refund_audit` `SalePayment` and sets `audit_payment_id` only on `pending -> processed` |

**Exact `ledger_service.reverse_transaction()` Semantics (Verified from `app/services/ledger_service.py`):**
- Reversing a sale's original credit tx (`kind="credit"`, `amount=+600`) produces a counter-entry with `kind="payment"`, `transaction_type="credit_reversal"`, `direction="credit"` (`-600` net customer balance).
- Reversing a subsequent collection tx (`kind="payment"`, `amount=-200`) produces a counter-entry with `kind="credit"`, `transaction_type="payment_reversal"`, `direction="debit"` (`+200` net customer balance).

### 9.2 Full-Sale Reversal After Partial Credit Collection — Two Outcomes

**Scenario:**
- Sale total: ₹1,000 (`100,000` paise)
- Initial UPI payment (`PAY-1`): ₹400 (`40,000` paise, `payment_type="initial"`, no ledger entry)
- Original sale credit: ₹600 (`60,000` paise) -> creates `TX-1` (`kind="credit"`, `transaction_type="credit"`, `+60,000` paise)
- Customer subsequently collects/pays ₹200 in Cash (`PAY-2`, `payment_type="collection"`, `20,000` paise) -> creates `TX-2` (`kind="payment"`, `transaction_type="payment"`, `-20,000` paise)
- Before reversal: `original_credit_paise = 60,000`, `credit_collected_paise = 20,000`, `credit_reversed_paise = 0`, `credit_retained_advance_paise = 0`, `credit_refunded_paise = 0`; derived `outstanding_credit_paise = 40,000`; customer ledger = `+40,000` (`₹400 due`).
- The entire sale is then reversed (`POST /api/v1/sales/{id}/reverse`).

#### Outcome A (`outcome="advance"`): Collected ₹200 retained as customer advance

| Step | Operation | Ledger Entry & `transaction_type` | `Sale` Credit Fields (`paise`) | Customer Ledger Balance | `SaleRefund` & `payments` Effect |
|---|---|---|---|---|---|
| 1. Sale Checkout | Create `SAL-001` | `TX-1`: `credit` (`+600`) | `orig=60000, coll=0, rev=0, ret_adv=0, ref=0, outstanding=60000` | `+₹600` (due) | `PAY-1`: `initial` UPI `+₹400` |
| 2. Collection | `POST /sales/{id}/payments` | `TX-2`: `payment` (`-200`) | `orig=60000, coll=20000, rev=0, ret_adv=0, ref=0, outstanding=40000` | `+₹400` (due) | `PAY-2`: `collection` Cash `+₹200` |
| 3. Full Reversal (`outcome="advance"`) | Reverse `TX-1` ONLY via `reverse_transaction(TX-1)` | `TX-1_rev`: `credit_reversal` (`-600`, `kind="payment"`, `direction="credit"`) | `orig=60000, coll=20000, rev=60000, ret_adv=20000, ref=0, outstanding=0, sale_advance=20000` | **`-₹200` (`₹200` advance)** | `PAY-2` preserved; UPI `PAY-1` creates `SaleRefund(₹400, status="pending")` (**no** `refund_audit` yet) |
| 4. Gateway Confirms UPI Refund | `POST /refunds/{r1}/confirm` | No ledger entry | Unchanged (`outstanding=0, sale_advance=20000`) | **`-₹200` (`₹200` advance)** | `SaleRefund` `pending -> processed`; `PAY-3`: `refund_audit` `-₹400` |

**Outcome A Summary:** Customer ledger balance = **`-₹200` (`advance_paise = 20000`, `outstanding_paise = 0`)**. Sale derived `outstanding_credit_paise = 0`, `sale_advance_paise = 20000`. ₹200 cash collection is **NOT** reversed and **NOT** refunded. Initial UPI ₹400 refund is tracked independently and only reduces completed `payments` total when confirmed `processed`.

#### Outcome B (`outcome="refund"`): Collected ₹200 actually refunded to customer

| Step | Operation | Ledger Entry & `transaction_type` | `Sale` Credit Fields (`paise`) | Customer Ledger Balance | `SaleRefund` & `payments` Effect |
|---|---|---|---|---|---|
| 1. Sale Checkout | Create `SAL-001` | `TX-1`: `credit` (`+600`) | `orig=60000, coll=0, rev=0, ret_adv=0, ref=0, outstanding=60000` | `+₹600` (due) | `PAY-1`: `initial` UPI `+₹400` |
| 2. Collection | `POST /sales/{id}/payments` | `TX-2`: `payment` (`-200`) | `orig=60000, coll=20000, rev=0, ret_adv=0, ref=0, outstanding=40000` | `+₹400` (due) | `PAY-2`: `collection` Cash `+₹200` |
| 3a. Full Reversal (`outcome="refund"`) — Reverse Credit | Reverse `TX-1` via `reverse_transaction(TX-1)` | `TX-1_rev`: `credit_reversal` (`-600`, `kind="payment"`, `direction="credit"`) | `rev=60000` | Interim `-₹200` (advance) | — |
| 3b. Full Reversal (`outcome="refund"`) — Refund Cash Collection | Immediate Cash `SaleRefund(PAY-2, ₹200, status="processed")` + `reverse_transaction(TX-2)` | `TX-2_rev`: `payment_reversal` (`+200`, `kind="credit"`, `direction="debit"`) | `orig=60000, coll=20000, rev=60000, ret_adv=0, ref=20000, outstanding=0, sale_advance=0` | **`₹0` (settled)** | `PAY-3`: `refund_audit` Cash `-₹200` linked via `SaleRefund.audit_payment_id`; UPI `PAY-1` creates `SaleRefund(₹400, status="pending")` (**no** `refund_audit` yet) |
| 4. Gateway Confirms UPI Refund | `POST /refunds/{r1}/confirm` | No ledger entry | Unchanged (`outstanding=0, sale_advance=0`) | **`₹0` (settled)** | `SaleRefund(r1)` `pending -> processed`; `PAY-4`: `refund_audit` UPI `-₹400` |

*Note if collected ₹200 was paid via UPI/Card (async gateway refund):* At step 3b under `outcome="refund"`, a `SaleRefund(PAY-2, ₹200, status="pending")` is created instead of an immediate refund: **neither** `refund_audit`, `credit_refunded_paise`, **nor** `TX-2_rev` (`payment_reversal`) is written yet, so the customer authoritatively retains `-₹200` (`₹200` advance) while the UPI refund is still in flight. Once `SaleRefund(PAY-2)` is confirmed `processed`, `refund_audit` (`-20000`), `credit_refunded_paise` (`+20000`), and `TX-2_rev` (`+20000`) commit atomically, settling customer balance and sale balance to `0`.

**Rule:** Never reverse `TX-2` (the collection payment) and simultaneously claim the collected money remains as customer advance (`outcome="advance"`). `outcome` must explicitly select one path.

### 9.3 Unified Credit Accounting Model & Derived Calculations

```python
# Authoritative Sale credit fields (integer paise >= 0; NO credit_paise column):
original_credit_paise: int           # Immutable credit created at checkout: total_paise - initial_paid_paise
credit_collected_paise: int          # Cumulative gross successful collections (payment_type == "collection")
credit_reversed_paise: int           # Cumulative original credit reversed via credit_reversal (0 or original_credit_paise)
credit_retained_advance_paise: int   # Collected credit explicitly retained as advance after reversal
credit_refunded_paise: int           # Collected credit actually refunded (only SaleRefund.status == "processed")

# Derived values (computed on property / serializer, never separately mutated):
net_credit_position_paise = (
    (original_credit_paise - credit_reversed_paise)
    - (credit_collected_paise - credit_refunded_paise)
)
outstanding_credit_paise = max(0, net_credit_position_paise)
sale_advance_paise = max(0, -net_credit_position_paise)
```

**Update Rules:**
1. **Sale creation:** `original_credit_paise = total_paise - initial_paid_paise`; `credit_collected_paise = credit_reversed_paise = credit_retained_advance_paise = credit_refunded_paise = 0`.
2. **Credit collection:** `credit_collected_paise += amount_paise` (`0 < amount_paise <= outstanding_credit_paise`).
3. **Full sale reversal (`outcome="advance"`):** `credit_reversed_paise = original_credit_paise`; `credit_retained_advance_paise = credit_collected_paise - credit_refunded_paise`. `credit_refunded_paise` unchanged.
4. **Full sale reversal (`outcome="refund"`):** `credit_reversed_paise = original_credit_paise`; `credit_retained_advance_paise = 0`. For each `collection` payment: Cash refund creates `status="processed"` + increments `credit_refunded_paise` immediately; UPI/Card creates `status="pending"` without incrementing `credit_refunded_paise` until confirmed `processed`. If a pending collection refund is later `cancelled`, `credit_retained_advance_paise += refund.amount_paise`.
5. **Never:** Reintroduce a mutable `sale.credit_paise` or conflate `credit_reversed_paise` (cancelled store receivable) with `credit_refunded_paise` (cash/UPI returned to customer).
6. **Customer Ledger Authority:** `ledger_service` (`transactions` + `ledger_entries`, via `balance_breakdown()`) remains authoritative for overall customer/household balance across all sales and ledger entries.

### 9.4 Payment Record Classification

```python
# In app/models/sales.py (`payments` table):
# - payment_type = "initial"      -> checkout inflow (cash/upi/card), amount_paise > 0, ledger_transaction_id = NULL
# - payment_type = "collection"   -> POST /sales/{id}/payments, amount_paise > 0, ledger_transaction_id -> TX(payment)
# - payment_type = "refund_audit" -> completed refund outflow ONLY (when SaleRefund.status == "processed"),
#                                    amount_paise < 0, original_payment_id -> source payment.id,
#                                    referenced by SaleRefund.audit_payment_id (unique partial index)
```

**Completed Payment Totals Rule:**
- **Gross inflows** = `SUM(amount_paise WHERE payment_type IN ('initial', 'collection'))`
- **Completed outflows** = `-SUM(amount_paise WHERE payment_type = 'refund_audit')` = `SUM(sale_refunds.amount_paise WHERE status = 'processed')`
- **Net completed money held** = `SUM(payments.amount_paise)` across all rows (`initial` + `collection` + `refund_audit`).
- Because `refund_audit` rows are **never** inserted while a `SaleRefund` is `pending`, `failed`, or `cancelled`, pending/failed refunds are strictly excluded from completed payment totals.

### 9.5 Atomic Full-Sale Reversal (`POST /api/v1/sales/{id}/reverse`)

```python
def reverse_sale(
    db: Session,
    *,
    store_id: int,
    user_id: int | None,
    sale_id: int,
    req: SaleReverseRequest,
    now: datetime,
) -> dict[str, Any]:
    # 1. Acquire SQLite BEGIN IMMEDIATE (after committing any dirty auth state)
    #    or PostgreSQL FOR UPDATE on Sale and Product rows.
    # 2. Check idempotency if req.idempotency_key is provided:
    #    Lookup (store_id, req.idempotency_key) in idempotency_keys; replay on same payload_hash,
    #    raise 409 IdempotencyConflict on hash mismatch.
    # 3. Verify sale exists in store, status == "posted", not sale.is_reversed, reverses_sale_id is None.
    # 4. Validate return_conditions: every sale_item_id belongs to sale.id; default = "resalable".
    # 5. For each SaleItem:
    #    cond = cond_map.get(item.id, ReturnConditionIn(sale_item_id=item.id, condition="resalable"))
    #    a. Always create incoming return reversal movement linked to original sale_stock_out:
    #       rev_mov = create_stock_movement(
    #           movement_type="sale_reversal_stock_in", direction="in",
    #           quantity_base_milli=item.quantity_base_milli,
    #           reverses_movement_id=item.stock_movement_id,
    #           return_condition=cond.condition, reason=...,
    #       )
    #    b. If cond.condition != "resalable":
    #       Create paired outward write-off movement so net resalable current_stock_milli stays unchanged:
    #       - "damaged" -> movement_type="damaged_stock", direction="out", return_condition="damaged"
    #       - "expired" -> movement_type="lost_stock", direction="out", return_condition="expired"
    #       - "sample"  -> movement_type="stock_adjustment_out", direction="out", return_condition="sample"
    # 6. Original sale credit reversal (exactly once):
    #    If sale.original_credit_paise > 0 and sale.credit_transaction_id is not None:
    #        ledger_service.reverse_transaction(
    #            db, store_id=store_id, user_id=user_id,
    #            tx_id=sale.credit_transaction_id,
    #            reason=f"Reversal of {sale.reference_id}: {req.reason}", now=now,
    #        )  # creates Transaction(kind="payment", transaction_type="credit_reversal")
    #        sale.credit_reversed_paise = sale.original_credit_paise
    # 7. Collected credit payments (payment_type == "collection"):
    #    collected = get_payments_by_type(db, store_id, sale.id, "collection")
    #    If req.outcome == "advance":
    #        sale.credit_retained_advance_paise = sale.credit_collected_paise - sale.credit_refunded_paise
    #        # Do NOT reverse collection ledger transactions; do NOT create collection SaleRefunds.
    #    Else (req.outcome == "refund"):
    #        sale.credit_retained_advance_paise = 0
    #        For coll_pay in collected:
    #            available = available_refundable_paise(db, coll_pay.id)
    #            if available == 0: continue  # already refunded/reserved earlier
    #            if available != coll_pay.amount_paise: raise ConflictError("Partial collection refund conflict")
    #            refund_method = req.collection_refund_method or coll_pay.method
    #            create_and_maybe_process_refund(
    #                db, sale=sale, payment=coll_pay, method=refund_method,
    #                amount_paise=coll_pay.amount_paise, reason=req.reason, user_id=user_id, now=now,
    #            )  # cash -> status="processed" + refund_audit + reverse_transaction(TX-2) + credit_refunded_paise += amt
    #               # upi/card -> status="pending" (NO refund_audit, NO TX-2 reversal yet)
    # 8. Initial checkout payments (payment_type == "initial"):
    #    For init_pay in get_payments_by_type(db, store_id, sale.id, "initial"):
    #        available = available_refundable_paise(db, init_pay.id)
    #        if available > 0:
    #            create_and_maybe_process_refund(
    #                db, sale=sale, payment=init_pay, method=init_pay.method,
    #                amount_paise=available, reason=req.reason, user_id=user_id, now=now,
    #            )
    # 9. Create counter-entry reversal Sale audit header (`status="reversed"`, `reverses_sale_id=sale.id`,
    #    zeroed monetary totals, `reversal_outcome=req.outcome`), mark original Sale (`status="reversed"`,
    #    `is_reversed=True`, `reversed_by_sale_id=reversal_sale.id`, `reversal_outcome=req.outcome`).
    # 10. Recompute Product.current_stock_milli = sum_product_movements_milli(db, store_id, pid) for each affected product.
    # 11. Save idempotency record if req.idempotency_key provided.
```

### 9.6 Refund Accounting, Available Balance & Lifecycle

1. **Creation (`POST /api/v1/sales/{id}/refund` or Reversal):**
   - Validates `0 < amount_paise <= payment.amount_paise - reserved_paise` where `reserved_paise = SUM(sale_refunds.amount_paise WHERE payment_id = payment.id AND status != 'cancelled')` (i.e. `pending`, `processed`, and `failed` all reserve capacity; `cancelled` releases it).
   - Validates `payment.payment_type in ("initial", "collection")` (never refund a `refund_audit` row!).
   - For `collection` payments: because Phase 4 reuses full-tx `ledger_service.reverse_transaction()` and defers partial returns to Phase 5, standalone refund of a `collection` payment requires full `amount_paise == payment.amount_paise` and rejects if the sale has already been reversed with `outcome="advance"`.
   - Inserts `SaleRefund`:
     - **Cash refund** (`refund_method == "cash"`): created directly with `status="processed"`, `processed_by_user_id=user_id`, `processed_at=iso_ist(now)` AND atomically creates `SalePayment(payment_type="refund_audit", amount_paise=-amount_paise, original_payment_id=payment.id)`, links `refund.audit_payment_id`, and (if `payment.payment_type == "collection"`) reverses the linked ledger transaction (`payment_reversal`) + increments `sale.credit_refunded_paise += amount_paise`.
     - **UPI/Card refund** (`refund_method in ("upi", "card")`): created with `status="pending"`, `audit_payment_id=None`, `processed_by_user_id=None`, `processed_at=None`. **No** `refund_audit` `SalePayment`, **no** ledger reversal, and **no** increment to `sale.credit_refunded_paise` occurs yet.
2. **Financial Recognition (`POST /api/v1/sales/{id}/refunds/{refund_id}/confirm`):**
   - Authorized (`owner`, `manager`). Acquires write lock (`BEGIN IMMEDIATE` / `FOR UPDATE`), checks `refund.status == "pending"` (409 otherwise; `ux_sale_refunds_audit_payment` enforces DB-level uniqueness).
   - Atomically: sets `status="processed"`, sets `processed_by_user_id` & `processed_at`, inserts `SalePayment(payment_type="refund_audit", amount_paise=-refund.amount_paise, original_payment_id=refund.payment_id, ledger_transaction_id=rev_tx_id)` and stores `refund.audit_payment_id`. If linked payment is `collection`, calls `ledger_service.reverse_transaction(payment.ledger_transaction_id)` (`payment_reversal`) and increments `sale.credit_refunded_paise += refund.amount_paise`.
3. **Failure, Retry, and Cancellation:**
   - `POST /api/v1/sales/{id}/refunds/{refund_id}/fail`: `pending -> failed` (records `failure_reason`). Keeps reservation active so in-place retry cannot exceed `payment.amount_paise`.
   - `POST /api/v1/sales/{id}/refunds/{refund_id}/retry`: transitions existing `SaleRefund` row `failed -> pending` (never creates a second row; clears `failure_reason`).
   - `POST /api/v1/sales/{id}/refunds/{refund_id}/cancel`: `pending | failed -> cancelled`. Releases `refund.amount_paise` back into `available_refundable_paise` so the cashier/owner can create a replacement refund (e.g., cash fallback). If this cancelled refund belonged to a `collection` payment on a reversed `outcome="refund"` sale, `sale.credit_retained_advance_paise += refund.amount_paise` so the unrefunded customer credit remains accounted for.
   - New refund creation deduplicates via `ux_sale_refunds_store_idem (store_id, idempotency_key)` + `payload_hash` (same key + same payload replays existing `SaleRefund`; different payload returns `409`).

| Status | Transitions | Reserves Refundable Cap? | Emits `refund_audit` & Ledger Effect? |
|---|---|---|---|
| `pending` | `-> processed \| failed \| cancelled` | Yes | **No** (excluded from completed totals) |
| `processed` | Terminal | Yes | **Yes** (atomically on reaching `processed`) |
| `failed` | `-> pending (retry) \| cancelled` | Yes | **No** |
| `cancelled` | Terminal | **No** (capacity released) | **No** |

### 9.7 Stock Restoration Policy (Return-Condition Handling)

**Policy:** Never silently restore damaged/expired goods into sellable inventory (`current_stock_milli`). Require explicit per-item `return_condition` at reversal time (default `"resalable"` for counter cancellations).

| Return Condition | Stock Movement Pair Created | Net Sellable `current_stock_milli` Effect | Audit (`stock_movements`) |
|---|---|---|---|
| **Resalable** (default) | `sale_reversal_stock_in` (`in`, `+qty_base_milli`) | `+qty_base_milli` (restored) | `reverses_movement_id`, `return_condition="resalable"` |
| **Damaged** | 1) `sale_reversal_stock_in` (`in`, `+qty`)<br>2) `damaged_stock` (`out`, `-qty`) | `0` net change (stays written off) | `return_condition="damaged"` + required reason |
| **Expired/Unsellable** | 1) `sale_reversal_stock_in` (`in`, `+qty`)<br>2) `lost_stock` (`out`, `-qty`) | `0` net change (stays written off) | `return_condition="expired"` + required reason |
| **Sample/Display** | 1) `sale_reversal_stock_in` (`in`, `+qty`)<br>2) `stock_adjustment_out` (`out`, `-qty`) | `0` net change | `return_condition="sample"` |

*Correction from earlier draft:* Always pair non-resalable returns with `sale_reversal_stock_in (+qty)` before `damaged_stock`/`lost_stock (-qty)`; emitting only an outward movement would erroneously double-subtract from pre-sale stock.

### 9.8 Partial Returns
**Out of scope for Phase 4** — deferred to Phase 5 (requires prorated line/bill discounts, prorated GST, partial stock return, and partial credit/collection proration).

### 9.9 Role Permission Matrix (Consistent Across Router, Service, UI & Tests)

| Action | Allowed Roles | Enforcement Point |
|---|---|---|
| Bill-level discount | `owner`, `manager` | Router: `require_roles("owner", "manager")` + Service validation |
| Line-level discount | `owner`, `manager` | Router: `require_roles("owner", "manager")` + Service validation |
| Selling price override | `owner` only | Router: `require_roles("owner")` + Service validation (`override >= purchase_price`) |
| Sale reversal & refund actions | `owner`, `manager` | Router: `require_roles("owner", "manager")` + Service validation |
| Cashier | POS checkout & credit collection only (**no discounts, overrides, reversals, or refunds**) | Router `require_roles` enforces `403` |

---

## 10. NLU / Voice Integration (Updated)

### 10.1 New Dataclasses
```python
@dataclass(frozen=True)
class SaleDraft:
    items: list[SaleItemDraft]
    customer_id: int | None
    household_id: int | None
    purchased_by_customer_id: int | None
    paid_by_customer_id: int | None
    payments: list[PaymentDraft]  # ONLY cash/upi/card
    discount: Decimal
    notes: str
    idempotency_key: str

@dataclass(frozen=True)
class SaleItemDraft:
    product_id: int
    product_name: str
    product_code: str
    quantity: Decimal
    unit_id: int
    unit_code: str
    unit_name: str
    selling_price: Decimal
    primary_unit_code: str
    line_discount: Decimal

@dataclass(frozen=True)
class PaymentDraft:
    method: Literal["cash", "upi", "card"]
    amount: Decimal
    reference_no: str | None
```

### 10.2 Interpretation Logic
1. Detect billing intent via `BILL_WORDS` + amounts + product mentions
2. Resolve products → `scan_command_products()`
3. Resolve units → `scan_command_units()`
4. Resolve customer/household → `scan_command_entities()`
5. Detect payment methods: "cash", "upi", "card" (NOT "credit")
6. Credit is IMPLICIT: `total - sum(payments)` → if > 0, credit component
7. Build `SaleDraft` with all items and payment breakdown
8. Return `action="sale_draft"` with `requires_confirmation=True`

### 10.3 Ambiguity Handling
- Multiple products → `clarify` with candidates
- Multiple customers/households → `clarify`
- Unconfigured unit for product → `clarify`
- Insufficient stock → `clarify` with available quantity
- Payment methods don't sum to total → `clarify` (credit implicit)
- "Credit" mentioned as payment method → `clarify` ("Credit is not a payment method. Do you mean this goes on their account?")

---

## 11. Frontend Components (Updated)

| Component | Path | Purpose |
|---|---|---|
| `BillingPage.jsx` | `src/components/BillingPage.jsx` | Main POS cart, item search, quantity editing, line discounts |
| `CheckoutModal.jsx` | `src/components/CheckoutModal.jsx` | Payment allocation UI: cash/UPI/card sliders, credit remainder shown, customer/household selection, purchaser/payer attribution |
| `SaleHistoryPage.jsx` | `src/components/SaleHistoryPage.jsx` | Searchable sales list, filters (date, customer, payment method, amount) |
| `SaleDetailView.jsx` | `src/components/SaleDetailView.jsx` | Full sale detail: items, payments, credit, stock movements |
| `ReceiptView.jsx` | `src/components/ReceiptView.jsx` | Printable receipt: sale #, date, items, prices, discounts, total, payment breakdown, customer |
| `RefundModal.jsx` | `src/components/RefundModal.jsx` | Refund initiation for cash/UPI/card payments |

### API Client Extensions
```javascript
export async function createSale(payload, idempotencyKey)
export async function getSales({ q, customerId, householdId, startDate, endDate, paymentMethod, minAmount, maxAmount, page, pageSize })
export async function getSaleDetail(saleId)
export async function collectSaleCredit(saleId, payload, idempotencyKey)  // POST /sales/{id}/payments
export async function reverseSale(saleId, payload)  // POST /sales/{id}/reverse { reason, outcome, collection_refund_method, return_conditions, idempotency_key }
export async function refundSalePayment(saleId, payload)  // POST /sales/{id}/refund
export async function confirmSaleRefund(saleId, refundId)  // POST /sales/{id}/refunds/{refundId}/confirm
export async function failSaleRefund(saleId, refundId, payload)  // POST /sales/{id}/refunds/{refundId}/fail
export async function retrySaleRefund(saleId, refundId)  // POST /sales/{id}/refunds/{refundId}/retry
export async function cancelSaleRefund(saleId, refundId, payload)  // POST /sales/{id}/refunds/{refundId}/cancel
export async function getSaleReceipt(saleId)
```

### Routing
```jsx
<Route path="/billing" element={<ProtectedRoute><WorkspaceShell/></ProtectedRoute>} />
<Route path="/sales" element={<ProtectedRoute><WorkspaceShell/></ProtectedRoute>} />
<Route path="/sales/:saleId" element={<ProtectedRoute><WorkspaceShell/></ProtectedRoute>} />
<Route path="/sales/:saleId/receipt" element={<ProtectedRoute><WorkspaceShell/></ProtectedRoute>} />
```

---

## 12. Transaction Boundaries (Final Synchronized)

### 12.1 Sale Creation (`POST /api/v1/sales`)
```
Commit any dirty auth setup -> BEGIN IMMEDIATE (SQLite) / BEGIN; SELECT ... FOR UPDATE NOWAIT (PG)
├─ 1. Check idempotency key (store_id, idempotency_key) -> replay / 409 conflict
├─ 2. Validate all products (exist, active) & aggregate cart quantities per product in base milli
├─ 3. Re-check stock inside lock: available >= required per product
├─ 4. Validate RBAC (discounts: owner/manager; selling price override: owner only) & discount caps
├─ 5. Calculate subtotal_paise, discount_paise, tax_paise=0, total_paise, initial_paid_paise, original_credit_paise
│     Validate initial_paid_paise <= total_paise and original_credit_paise >= 0
├─ 6. Insert Sale (status="posted", initial_paid_paise, original_credit_paise, credit_collected=0,
│                  credit_reversed=0, credit_retained_advance=0, credit_refunded=0)
├─ 7. For each item:
│   ├─ Insert SaleItem (snapshot prices, codes, names, unit)
│   ├─ Insert StockMovement (sale_stock_out, out, signed_quantity_base_milli=-base_milli)
│   └─ Link sale_item.stock_movement_id
├─ 8. Insert SalePayment rows (payment_type="initial", cash/upi/card only)
├─ 9. If original_credit_paise > 0:
│   ├─ ledger_tx = ledger_service.save_transaction(kind="credit", amount=original_credit_paise, ...)
│   └─ Set sale.credit_transaction_id = ledger_tx.transaction_id
├─ 10. Recompute Product.current_stock_milli = SUM(stock_movements.signed_quantity_base_milli)
├─ 11. Persist IdempotencyKey record (if provided)
COMMIT via session_scope() (ROLLBACK on ANY exception)
```

### 12.2 Credit Collection (`POST /api/v1/sales/{id}/payments`)
```
Commit any dirty auth setup -> BEGIN IMMEDIATE (SQLite) / SELECT ... FOR UPDATE (PG)
├─ 1. Check idempotency key (store_id, sale_id, idempotency_key) in payments -> replay / 409
├─ 2. Fetch sale; verify status == "posted" and not sale.is_reversed
├─ 3. Compute derived outstanding_credit_paise = max(
│        0, (original_credit_paise - credit_reversed_paise) - (credit_collected_paise - credit_refunded_paise)
│     )
├─ 4. Validate 0 < amount_paise <= outstanding_credit_paise
├─ 5. ledger_tx = ledger_service.save_transaction(kind="payment", amount=amount, paid_by_customer_id=...)
├─ 6. Insert SalePayment (payment_type="collection", ledger_transaction_id=ledger_tx.transaction_id, idempotency_key=...)
├─ 7. Update sale.credit_collected_paise += amount_paise (original_credit_paise stays immutable)
COMMIT via session_scope()
```

### 12.3 Full Sale Reversal (`POST /api/v1/sales/{id}/reverse`)
```
Commit any dirty auth setup -> BEGIN IMMEDIATE (SQLite) / SELECT ... FOR UPDATE (PG)
├─ 1. Check idempotency key (store_id, req.idempotency_key) -> replay / 409
├─ 2. Fetch sale; verify status == "posted" and not sale.is_reversed and reverses_sale_id is None
├─ 3. Restore stock per SaleItem via return_conditions:
│   ├─ resalable -> sale_reversal_stock_in (+qty)
│   └─ damaged/expired/sample -> sale_reversal_stock_in (+qty) + damaged_stock/lost_stock/stock_adjustment_out (-qty)
├─ 4. If original_credit_paise > 0 and credit_transaction_id is not None:
│   ├─ ledger_service.reverse_transaction(credit_transaction_id) -> credit_reversal (-original_credit_paise)
│   └─ sale.credit_reversed_paise = sale.original_credit_paise
├─ 5. Handle collected payments (payment_type="collection"):
│   ├─ outcome="advance": preserve collection ledger txs; sale.credit_retained_advance_paise = credit_collected_paise - credit_refunded_paise
│   └─ outcome="refund": sale.credit_retained_advance_paise = 0; for each collection payment:
│       ├─ method="cash" -> SaleRefund(status="processed") + refund_audit + reverse_transaction(TX-2 -> payment_reversal) + sale.credit_refunded_paise += amt
│       └─ method in ("upi","card") -> SaleRefund(status="pending") ONLY (no refund_audit / TX-2 reversal until confirm)
├─ 6. Handle initial payments (payment_type="initial"):
│   └─ For each unreserved balance: method="cash" -> SaleRefund(status="processed") + refund_audit;
│      method in ("upi","card") -> SaleRefund(status="pending") ONLY
├─ 7. Insert reversal counter-entry Sale (status="reversed", reverses_sale_id=sale.id, zeroed financials, reversal_outcome=req.outcome)
├─ 8. Mark original Sale (status="reversed", is_reversed=True, reversed_by_sale_id=reversal_sale.id, reversal_outcome=req.outcome)
├─ 9. Recompute Product.current_stock_milli = SUM(stock_movements.signed_quantity_base_milli)
├─ 10. Persist IdempotencyKey (if provided)
COMMIT via session_scope()
```

### 12.4 Standalone Refund & Gateway Settlement (`POST /sales/{id}/refund`, `/refunds/{refund_id}/confirm`)
```
POST /sales/{id}/refund:
├─ Check idempotency (ux_sale_refunds_store_idem) -> replay / 409
├─ Validate amount_paise <= payment.amount_paise - SUM(sale_refunds.amount_paise WHERE status != 'cancelled')
├─ If cash -> SaleRefund(status="processed") + refund_audit SalePayment + (if collection: reverse_transaction + credit_refunded_paise += amt)
└─ If upi/card -> SaleRefund(status="pending") ONLY

POST /sales/{id}/refunds/{refund_id}/confirm:
├─ Lock SaleRefund & Sale; verify status == "pending" (409 otherwise)
├─ Transition status -> "processed", set processed_by_user_id & processed_at
├─ Insert refund_audit SalePayment (negative amount_paise) & link refund.audit_payment_id (unique constraint)
└─ If original payment is collection -> reverse_transaction(ledger_transaction_id) -> payment_reversal + credit_refunded_paise += refund.amount_paise
COMMIT via session_scope()
```

---

## 13. Implementation Order & Dependencies (Updated)

| Phase | Task | Dependencies | Est. Effort |
|---|---|---|---|
| **1. Database** | Alembic migration `0005_phase4_pos_billing.py` | Phase 3 migration `0004` | 1 day |
| **2. Models** | `app/models/sales.py` | Migration | 0.5 day |
| **3. Schemas** | `app/schemas/sales.py` | Models | 0.5 day |
| **4. Repository** | `app/repositories/sales_repo.py` | Models | 1 day |
| **5. Service** | `app/services/sales_service.py` | Repository, ledger_service, inventory_service, catalogue_service | 2.5 days |
| **6. Router** | `app/routers/sales.py` | Service, schemas | 1 day |
| **7. NLU** | Extend `voice_service.py` for `SaleDraft` | entity_resolution_service | 1.5 days |
| **8. API Client** | Extend `src/api.js` | Router | 0.5 day |
| **9. Billing UI** | `BillingPage.jsx`, `CheckoutModal.jsx`, `RefundModal.jsx` | API client, reviewMachine | 2.5 days |
| **10. Sales UI** | `SaleHistoryPage.jsx`, `SaleDetailView.jsx`, `ReceiptView.jsx` | API client | 1.5 days |
| **11. Integration** | Add routes, sidebar tabs, register router | All above | 0.5 day |
| **12. Frontend Fix** | Fix Node/Vitest/undici compatibility; verify tests & build | N/A | 1 day |
| **13. Tests** | Backend tests, frontend tests (mocked + live integration) | All above | 2 days |
| **14. Docs** | Update README, API docs | Implementation complete | 0.5 day |

**Total Estimated: ~16.5 days**

---

## 14. Testing Strategy (Updated)

### 14.1 Backend Tests (`tests/test_phase4_pos_billing.py`)

| Test Category | Scenarios |
|---|---|
| **Cash Sale** | Single item, multiple items, walk-in |
| **UPI Sale** | Single payment method |
| **Card Sale** | Single payment method |
| **Split Payment** | Cash + UPI, UPI + Card, Cash + Credit |
| **Full Credit** | Individual customer, household |
| **Partial Credit** | 50% cash + 50% credit |
| **Walk-in Sale** | No customer/household |
| **Customer Sale** | Individual customer attribution |
| **Household Sale** | Household + purchaser + payer |
| **Unit Conversions** | kg→g, packet with custom multiplier, fractional |
| **Insufficient Stock** | Single item exceeds, total exceeds |
| **Out-of-stock Product** | Product with 0 stock |
| **Concurrent Checkout** | Two sales for same limited stock (SQLite: sequential; PG: FOR UPDATE) |
| **Duplicate Idempotency** | Same key + same payload → replay; different payload → 409 |
| **Failure Mid-Sale** | Invalid product in multi-item → full rollback |
| **Sale Reversal** | Full reversal restores stock, ledger, payments |
| **Cash Refund** | Refund cash payment; stock restored |
| **UPI/Card Refund** | Refund non-cash payment; refund record created |
| **Duplicate Reversal** | Second reversal → 409 |
| **Credit Collection** | `POST /sales/{id}/payments` reduces outstanding |
| **Duplicate Collection** | Idempotent collection replay |
| **Overpayment/Advance** | Reject > outstanding (unless advance supported) |
| **Multiple Lines Same Product** | Aggregate quantity before stock check |
| **Rollback on Ledger Failure** | ledger_service exception → full rollback |
| **Rollback on Stock Failure** | Insufficient stock at confirmation → rollback |
| **Historical Price** | Edit product price → old sales unchanged |
| **Store Isolation** | Sale in store A not visible in store B |
| **RBAC** | Cashier: create sale OK; discount/override/reverse → 403 |
| **Discount/Override Audit** | Original price, overridden price, discount, user recorded |
| **Voice Draft** | Text commands → `sale_draft` with confirmation |
| **Voice Ambiguity** | Ambiguous product/customer/unit/payment → clarify |
| **Reversal Outcome A (Advance Retained)** | Sale ₹1,000: ₹400 UPI + ₹600 credit -> collect ₹200 -> reverse (`outcome="advance"`) -> `credit_reversal` `-₹600`, `TX-2` kept, customer advance = `₹200`, `outstanding_credit_paise = 0`, UPI refund = `pending` (no `refund_audit` yet) |
| **Reversal Outcome B (Cash Refund)** | Sale ₹1,000: ₹400 UPI + ₹600 credit -> collect ₹200 Cash -> reverse (`outcome="refund"`) -> `credit_reversal` `-₹600` + Cash refund `processed` + `payment_reversal` `+₹200` -> customer balance = `0`, UPI refund = `pending`, completed payments = `₹400` until UPI confirmed |
| **UPI Pending Refund Isolation** | Pending/failed UPI `SaleRefund` creates NO `refund_audit` row, excludes pending amount from completed refund totals, reserves capacity (`available_refundable_paise` reduced), and only emits `refund_audit` + `payment_reversal` (for collection) upon `confirm` |
| **Refund Failed / Retry / Cancel** | `failed` blocks duplicate refund creation, `retry` transitions same row `failed -> pending`, `cancel` releases refundable capacity (`cancelled` terminal) |
| **Stock Return Condition** | Default `resalable`; `damaged`/`expired`/`sample` create paired `sale_reversal_stock_in` + outward write-off so resalable stock stays unchanged; links preserved |
| **Sale Cancellation vs Return** | Cancellation -> `resalable` default; post-sale return -> explicit condition & loss reason validation |
| **SQLite BEGIN IMMEDIATE** | Verify executes after auth dependency `SELECT`s without error and before sale stock-recheck `SELECT`; concurrent checkout prevents oversell; rollback on exception |
| **Refund Partial & Constraint** | Partial refund allowed up to unreserved `initial` payment amount; `collection` refund requires full collection tx amount in Phase 4 |
| **Advance & Balance Consistency** | `sale.net_credit_position_paise` matches isolated customer ledger `balance_paise` across checkout, collection, Outcome A, and Outcome B (`pending` and `processed`) |

### 14.2 Frontend Tests
- **Prerequisite:** Fix Node/Vitest/undici compatibility (Node ≥ 20.12 or dependency update)
- Unit tests for `BillingPage`, `CheckoutModal`, `SaleHistoryPage`, `SaleDetailView`
- Integration tests with mocked API (existing pattern in `phase3.inventory.test.jsx`)
- **Live integration tests:** Backend + Frontend against real temporary database (critical paths)

### 14.3 Test Commands
```bash
# Backend
python -m pytest tests/test_phase4_pos_billing.py -v -p no:asyncio

# All tests
python -m pytest tests/ -v -p no:asyncio

# Frontend (after env fix)
cd ../frontend && npm test -- --run
npm run build  # production build verification
```

---

## 15. Documentation Updates

### 15.1 README.md
- POS billing workflow overview
- Payment methods: cash, UPI, card, credit
- Customer/household attribution (purchaser, payer)
- Credit collection workflow
- Sale reversal vs refund distinction
- Voice billing commands examples

### 15.2 API Documentation
- New endpoints with request/response schemas
- Idempotency key usage
- Error codes reference

### 15.3 Migration Notes
- Backup before migration
- Verify stock reconciliation after migration
- Rollback procedure

---

## 16. Remaining Risks & Assumptions (Updated)

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| SQLite concurrency on concurrent checkouts | Medium | High | `BEGIN IMMEDIATE` documented; PG ready |
| Stock race condition | Low | High | Re-check at confirmation inside transaction |
| Price precision drift | Low | Medium | All calculations in integer paise/milli-units |
| Duplicate sale on network retry | Low | High | Idempotency key required for all sales |
| Partial returns accounting | Medium | Medium | Explicitly deferred; Phase 5 |
| Frontend test environment | High | Medium | Fix Node/Vitest before frontend work |
| PostgreSQL concurrency untested | High | Medium | Design is compatible; mark as unverified |
| GST compliance | N/A | N/A | Explicitly excluded |
| Override below purchase price | Low | Medium | `owner` role only; validation in service |
| Partial credit reversal complexity | Medium | High | Detailed reversal logic in §9.2-9.3; test coverage required |
| Refund status async handling | Medium | Medium | UPI/card gateway integration out of scope; status tracking only |
| SQLite BEGIN IMMEDIATE timing | Medium | High | Flush/commit dirty auth state; execute before sale/stock queries or DML; test coverage defined |

---

## 17. Approval Checklist

- [ ] Plan reviewed
- [ ] Payment vs credit separation confirmed
- [ ] SaleCreate schema with payment allocations approved
- [ ] Transaction atomicity design confirmed
- [ ] SQLite `BEGIN IMMEDIATE` strategy accepted (with lifecycle inspection)
- [ ] PostgreSQL `FOR UPDATE` strategy accepted (untested)
- [ ] Discount/override RBAC confirmed
- [ ] Reversal vs refund distinction clear
- [ ] Partial returns deferred
- [ ] Test scope agreed (including partial-credit reversal scenarios)
- [ ] Frontend test environment fix prioritized
- [ ] Stock restoration policy (return conditions) confirmed
- [ ] Refund status lifecycle confirmed
- [ ] **Explicit approval to proceed**

---

## 18. FINAL_ACCOUNTING_RECONCILIATION

### 18.1 Numerical Proof — Both Reversal Outcomes (Integer Paise)

**Baseline Scenario:**
- Customer starts with `₹0` ledger balance (`0` paise).
- Sale (`SAL-001`) total: `₹1,000` (`100,000` paise).
- Initial checkout payment (`PAY-1`): `UPI ₹400` (`40,000` paise, `payment_type="initial"`, no ledger entry).
- Original credit created at sale checkout: `100,000 - 40,000 = 60,000` paise (`₹600`) -> Ledger `TX-1` (`kind="credit"`, `transaction_type="credit"`, `+60,000`).
- Subsequent credit collection (`PAY-2`): `Cash ₹200` (`20,000` paise, `payment_type="collection"`) -> Ledger `TX-2` (`kind="payment"`, `transaction_type="payment"`, `-20,000`).
- State immediately before reversal:
  - `original_credit_paise = 60,000`, `credit_collected_paise = 20,000`, `credit_reversed_paise = 0`, `credit_retained_advance_paise = 0`, `credit_refunded_paise = 0`
  - `net_credit_position_paise = (60,000 - 0) - (20,000 - 0) = +40,000` -> `outstanding_credit_paise = 40,000` (`₹400 due`), `sale_advance_paise = 0`
  - Customer authoritative ledger: `+60,000 - 20,000 = +40,000` (`outstanding_paise = 40,000`, `advance_paise = 0`)
  - Payments table: `PAY-1 (+40,000, initial)` + `PAY-2 (+20,000, collection)` = `+60,000` total completed inflows

#### Outcome A (`outcome="advance"`): Collected ₹200 retained as customer advance

1. Full reversal executes (`POST /api/v1/sales/{id}/reverse` with `outcome="advance"`):
   - Reverses `TX-1` via `ledger_service.reverse_transaction(TX-1)` -> creates `TX-1_rev` (`kind="payment"`, `transaction_type="credit_reversal"`, `direction="credit"`, `-60,000` paise).
   - Preserves `TX-2` (`-20,000` paise) intact; **no** `SaleRefund` created for `PAY-2`.
   - Creates `SaleRefund(R-1, payment_id=PAY-1.id, method="upi", amount_paise=40,000, status="pending")` (**no** `refund_audit` `SalePayment` yet).
   - Updates `Sale`: `credit_reversed_paise = 60,000`, `credit_retained_advance_paise = 20,000`, `credit_refunded_paise = 0`, `is_reversed = True`, `reversal_outcome = "advance"`.
2. Resulting ledger entries & customer balance:
   - `TX-1` (`credit`): `+60,000`
   - `TX-2` (`payment`): `-20,000`
   - `TX-1_rev` (`credit_reversal`): `-60,000`
   - **Authoritative Customer Ledger Balance:** `60,000 - 20,000 - 60,000 = -20,000` paise (`outstanding_paise = 0`, **`advance_paise = 20,000` = ₹200 advance**).
3. Resulting `Sale` derived credit position:
   - `net_credit_position_paise = (60,000 - 60,000) - (20,000 - 0) = -20,000` -> `outstanding_credit_paise = 0`, **`sale_advance_paise = 20,000`**, `credit_retained_advance_paise = 20,000`. Matches ledger `1:1`.
4. `payments` & `sale_refunds`:
   - While UPI refund `R-1` is `pending`: `PAY-1 (+40,000) + PAY-2 (+20,000) = +60,000` completed money held (`R-1` reserves `PAY-1` so available refundable = `0`).
   - Once UPI gateway confirms `R-1` (`pending -> processed`): `PAY-3 (refund_audit, -40,000)` inserted -> net completed payments = `40,000 + 20,000 - 40,000 = +20,000` (exact ₹200 retained advance cash still in drawer). Ledger remains `-20,000`.

#### Outcome B (`outcome="refund"`): Collected ₹200 actually refunded to customer

1. Full reversal executes (`POST /api/v1/sales/{id}/reverse` with `outcome="refund"`):
   - Reverses `TX-1` via `ledger_service.reverse_transaction(TX-1)` -> `TX-1_rev` (`credit_reversal`, `-60,000` paise); sets `credit_reversed_paise = 60,000`.
   - For Cash collection `PAY-2` (`20,000` paise): cash refund completes immediately ->
     - Creates `SaleRefund(R-2, payment_id=PAY-2.id, method="cash", amount_paise=20,000, status="processed", processed_at=now)`.
     - Creates `PAY-3` (`payment_type="refund_audit"`, `method="cash"`, `amount_paise=-20,000`, `original_payment_id=PAY-2.id`) and sets `R-2.audit_payment_id = PAY-3.id`.
     - Reverses `TX-2` via `ledger_service.reverse_transaction(TX-2)` -> creates `TX-2_rev` (`kind="credit"`, `transaction_type="payment_reversal"`, `direction="debit"`, `+20,000` paise) and links `PAY-3.ledger_transaction_id = TX-2_rev.id`.
     - Sets `credit_refunded_paise = 20,000`, `credit_retained_advance_paise = 0`.
   - For initial UPI `PAY-1` (`40,000` paise): creates `SaleRefund(R-1, payment_id=PAY-1.id, method="upi", amount_paise=40,000, status="pending")` (**no** `refund_audit` yet).
2. Resulting ledger entries & customer balance:
   - `TX-1` (`credit`): `+60,000`
   - `TX-2` (`payment`): `-20,000`
   - `TX-1_rev` (`credit_reversal`): `-60,000`
   - `TX-2_rev` (`payment_reversal`): `+20,000`
   - **Authoritative Customer Ledger Balance:** `60,000 - 20,000 - 60,000 + 20,000 = 0` paise (`outstanding_paise = 0`, `advance_paise = 0`, **`settled`**).
3. Resulting `Sale` derived credit position:
   - `net_credit_position_paise = (60,000 - 60,000) - (20,000 - 20,000) = 0` -> `outstanding_credit_paise = 0`, `sale_advance_paise = 0`. Matches ledger `1:1`.
4. `payments` & `sale_refunds`:
   - Immediately after reversal (before UPI gateway confirms `R-1`): `PAY-1 (+40,000) + PAY-2 (+20,000) + PAY-3 (-20,000) = +40,000` (only the ₹400 UPI awaiting gateway confirmation remains held; completed outflows = `20,000`, excluding pending `R-1`).
   - Once UPI gateway confirms `R-1` (`pending -> processed`): `PAY-4 (refund_audit, UPI, -40,000)` inserted -> net completed payments = `40,000 + 20,000 - 20,000 - 40,000 = 0` (₹0 held, fully refunded).

*Async UPI collection variant:* If `PAY-2` (₹200 collection) itself used UPI/Card, `R-2` starts `pending` with `credit_refunded_paise = 0`, no `PAY-3`, and no `TX-2_rev`; customer temporarily shows `₹200` advance until `R-2` confirms `processed`, at which point `PAY-3 (-20,000)`, `TX-2_rev (+20,000)`, and `credit_refunded_paise = 20,000` commit together so net customer balance and sale balance settle to `0`.

### 18.2 Proof of All Nine Financial & Stock Invariants

1. **Sale total = initial checkout payments + original credit:**
   `sale.total_paise = subtotal_paise - discount_paise + tax_paise = initial_paid_paise + original_credit_paise` where `initial_paid_paise = SUM(payments.amount_paise WHERE payment_type = 'initial')` and `original_credit_paise >= 0`.
2. **Collection totals reconcile with ledger payment transactions:**
   `sale.credit_collected_paise = SUM(payments.amount_paise WHERE payment_type = 'collection') = SUM(transactions.amount_paise WHERE id IN collection_payments.ledger_transaction_id AND kind = 'payment')`.
3. **Original credit reversal is represented exactly once:**
   `credit_transaction.is_reversed == True` iff `sale.credit_reversed_paise == sale.original_credit_paise`; `ledger_service.reverse_transaction()` raises `AlreadyReversed` on repeat, and `sale.is_reversed` blocks second reversal (`409`).
4. **A retained collection becomes advance exactly once:**
   Under `outcome="advance"`, `TX-2` stays unreversed (`is_reversed == False`), `credit_refunded_paise == 0`, `credit_retained_advance_paise == credit_collected_paise == 20,000`, and `sale_advance_paise == -net_credit_position_paise == 20,000 == customer_ledger_advance_paise`.
5. **A refunded collection is reversed and actually refunded exactly once:**
   Under `outcome="refund"` upon `SaleRefund.status == "processed"`, `TX-2` is reversed once (`payment_reversal`, guarded by `AlreadyReversed`), `SaleRefund` inserts/links one `refund_audit` `SalePayment` (guarded by `ux_sale_refunds_audit_payment`), and `credit_refunded_paise` increases by `PAY-2.amount_paise` once.
6. **Pending refunds do not count as completed refunds:**
   Completed refunds = `SUM(sale_refunds.amount_paise WHERE status = 'processed') == -SUM(payments.amount_paise WHERE payment_type = 'refund_audit')`. Because `pending`, `failed`, and `cancelled` `SaleRefund` rows never create `refund_audit` `SalePayment` rows, they contribute `0` to completed refunds and `0` to completed payment totals.
7. **Refund totals never exceed the refundable amount:**
   For every inflow payment `p`, `SUM(sale_refunds.amount_paise WHERE payment_id = p.id AND status != 'cancelled') <= p.amount_paise` (where `pending`, `processed`, `failed` reserve capacity and `cancelled` releases it).
8. **Stock movement totals reconcile with product stock:**
   Within every sale/reversal transaction, `prod.current_stock_milli` is updated from `SUM(stock_movements.signed_quantity_base_milli WHERE store_id = prod.store_id AND product_id = prod.id)`.
9. **Duplicate requests cannot create duplicate financial or stock entries:**
   Checkouts (`ux_sales_store_idem`), collections (`ux_payments_sale_idem`), refund creations (`ux_sale_refunds_store_idem`), reversals (`idempotency_keys` + `sale.is_reversed`), and gateway confirm (`status == 'pending'` check + `ux_sale_refunds_audit_payment`) execute inside SQLite `BEGIN IMMEDIATE` / PostgreSQL `FOR UPDATE` so retries replay safely or return `409` without duplicate mutations.

### 18.3 Tests That Prove Accounting Reconciles

| Test | Verification |
|---|---|
| `test_partial_credit_reversal_outcome_advance` | Original credit gets `credit_reversal (-60,000)`, collection preserved, customer advance = `20,000`, `outstanding_credit_paise = 0` |
| `test_partial_credit_reversal_outcome_refund_cash` | Original credit gets `credit_reversal (-60,000)`, collection Cash refunded immediately (`processed` + `refund_audit` + `payment_reversal +20,000`), balance = `0` |
| `test_partial_credit_reversal_outcome_refund_upi_lifecycle` | Pending UPI collection refund keeps customer advance `20,000` and zero `refund_audit` until `confirm`, then settles to `0` |
| `test_pending_refund_excluded_from_completed_totals` | `pending`/`failed` refunds reduce `available_refundable_paise` but emit zero `refund_audit` and leave completed payment total unchanged |
| `test_refund_fail_retry_cancel_invariants` | `failed -> pending` reuses row (no duplicate), `failed -> cancelled` releases capacity |
| `test_sale_credit_five_field_invariants` | `original_credit_paise` immutable; `net_credit_position_paise` reconciles at every stage |
| `test_stock_return_condition_paired_movements` | `damaged`/`expired`/`sample` produce paired in+out movements leaving resalable stock net `0` |
| `test_duplicate_request_idempotency_replay_and_conflict` | Checkouts, collections, refunds, reversals replay identically or 409 on payload mismatch |

---

## 19. FINAL_CONSISTENCY_AUDIT

Summary of corrections synchronized across `PHASE_4_IMPLEMENTATION_PLAN.md` and `PHASE_4_PLAN_REVIEW_REPORT.md`:

| Area | Contradiction Removed | Synchronized Sections |
|---|---|---|
| **1. Credit Model Fields** | Replaced stale `credit_paise` (and broken `outstanding = original - collected + refunded` ignoring credit reversal) with `original_credit_paise`, `credit_collected_paise`, `credit_reversed_paise`, `credit_retained_advance_paise`, `credit_refunded_paise` + derived `net_credit_position_paise` / `outstanding_credit_paise` / `sale_advance_paise` | Plan §2, §3.1, §3.2, §3.3, §4, §5, §9.3, §12.1–12.3, §18; Review §1.2–1.3, §1.7, §2, §3, §5.1–5.2 |
| **2. Ledger Reversal Types** | Fixed swapped labels to match actual `app/services/ledger_service.py` (`reverse_transaction` on `credit` produces `credit_reversal`; on `payment` produces `payment_reversal`) | Plan §9.1–9.2, §9.5–9.6, §12.3–12.4, §14.1, §18; Review §1.7, §5.1–5.3, §10 |
| **3. Reversal Behavior & Schema** | Removed stale §9.2/§12.3 pseudocode that reversed collections while calling them advance; fixed duplicate §9.x headings and §11 `reverseSale` signature; expanded `SaleReverseRequest` (`outcome`, `collection_refund_method`, `return_conditions`, `idempotency_key`) and paired damaged/expired/sample return stock movements | Plan §3.2, §9.1–9.8, §11, §12.3, §14.1; Review §2, §5.1–5.2, §5.4 |
| **4. Models, Constraints & Migration** | Synchronized `Sale`, `SalePayment`, `SaleRefund`, and `StockMovement.return_condition` across §2 migration summary, FK graph (no circular FK via `SaleRefund.audit_payment_id`), partial unique indexes, and §3.1 ORM models; fixed `SaleCreate` invalid Python generator syntax & `owner`-only price override mismatch in §3.3 | Plan §2, §3.1, §3.2, §3.3; Review §1.5, §5.6 |
| **5. Refund Lifecycle Accounting** | Prohibited inserting negative `refund_audit` `SalePayment` rows (and reversing `collection` ledger tx) while a `SaleRefund` is `pending` or `failed`; defined exact state transitions (`failed -> pending \| cancelled`), reservation capacity (`status != 'cancelled'`), retry deduplication, and completed payment exclusion | Plan §2, §3.1, §3.2, §9.4, §9.6, §12.3–12.4, §14.1, §18.1–18.2; Review §5.3, §5.5–5.6 |
| **6. SQLite `BEGIN IMMEDIATE` Lifecycle** | Corrected claim about `db.bind.url` and FastAPI `get_store_context()` auth `SELECT`s vs SQLAlchemy 2.0 / `sqlite3` transaction start based on direct codebase inspection (`database.py`, `dependencies.py`) | Plan §6.1, §12.1–12.3, §14.1; Review §1.4, §4.1, §10 |

---

**End of Phase 4 Implementation Plan**  
*Stop here. Await explicit approval before implementation.*