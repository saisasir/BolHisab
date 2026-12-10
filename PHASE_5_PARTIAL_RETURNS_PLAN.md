# BolHisab — Phase 5 Final Frozen Implementation Plan: Partial Returns

**Phase:** Phase 5 (Frozen Specification — Planning Only, No Code Changes)  
**Date:** 2026-12-10  
**Status:** **FROZEN FOR APPROVAL**

---

## 1. Mandatory Policy Decisions (Final)

1. **Full reversal after partial return:** `POST /api/v1/sales/{sale_id}/reverse` returns **HTTP 409** if any `SaleReturn` exists on the sale; remaining quantities must be returned via `POST /api/v1/sales/{sale_id}/returns`.
2. **Bill-level discount allocation:** Proportional cumulative-remainder integer-paise allocation (`ROUND_HALF_UP`) across returned items; zero penny drift; no promotional threshold clawback in Phase 5.
3. **Partial-return permissions:** `owner` and `manager` only for creating partial returns (`POST /returns`) and executing refund lifecycle mutations (`confirm`, `fail`, `retry`, `cancel`); `cashier` has read-only access (`GET` return eligibility and return history).
4. **Sale status:** Persisted `Sale.status` remains `"posted"`; partial/full return and refund indicators (`has_returns`, `return_state`, `has_pending_refund`, `has_failed_refund`) are derived from returned quantities, `returned_total_paise`, and `SaleRefund` states.

---

## 2. Accounting Model, Safeguards & Invariants (Integer Paise & Milli-Units)

### 2.1 Five-Field Credit Model & Derived Properties on `Sale`
- `original_credit_paise` *(historical immutable)*: `total_paise - initial_paid_paise` posted to customer ledger at sale creation.
- `credit_collected_paise` *(historical cumulative)*: sum of `collection` payments on this sale.
- `credit_reversed_paise` *(historical cumulative)*: sum of all credit-backed reductions on this sale (`credit_reduced_paise` + collection-backed return portions + `advance_restored_paise` + full reversal).
- `credit_refunded_paise` *(historical cumulative)*: sum of `processed` collection refunds only (excludes `pending`/`failed`/`cancelled`).
- `credit_retained_advance_paise` *(current mutable)*: advance currently held and available from this sale (increases on `outcome="advance"`, cancelled collection refund, or `advance_allocation_reversals`; decreases on `processed` collection refund or `advance_allocations`).
- `advance_applied_paise` *(current mutable, new on `Sale`)*: `SUM(applied_paise - reversed_paise)` across `advance_allocations` targeting this sale (`dest_sale_id = sale.id`).

```text
net_credit_position_paise =
    (original_credit_paise - credit_reversed_paise)
    - (credit_collected_paise - credit_refunded_paise)
    - advance_applied_paise

outstanding_credit_paise = max(0, net_credit_position_paise)
sale_advance_paise       = max(0, -net_credit_position_paise)
```

### 2.2 Critical Safeguards
1. **Cumulative restorations vs. current retained advance:** Cumulative `SUM(advance_allocation_reversals.amount_paise WHERE source_sale_id = s)` is a **historical audit total** of restored advance; `s.credit_retained_advance_paise` is the **current mutable balance** (which can subsequently be spent via a new `AdvanceAllocation` or refunded). The two must never be conflated.
2. **Pending/failed refund holds (`available_spendable_advance_paise`):**
   - `raw_advance_paise = max(0, -customer_repo.balance_paise_for(db, store_id, customer_id))`
   - `pending_refund_hold_paise = SUM(SaleRefund.amount_paise)` for `(store_id, customer_id)` where `SaleRefund.status IN ('pending', 'failed')` AND (`SalePayment.payment_type == 'collection'` OR `SaleRefund.consumes_retained_advance == True`).
   - `available_spendable_advance_paise = max(0, raw_advance_paise - pending_refund_hold_paise)`
   - Enforced in backend service logic inside the write lock so pending/failed refunds can never be spent twice.
3. **Refund allocation & method override:**
   - Excess after unpaid credit reduction (`credit_reduced = min(R, sale.outstanding_credit_paise)`) allocates **collection-first, oldest-payment-first** (`SalePayment.id ASC`).
   - Omitting `refund_method` defaults each `SaleRefund.method` to `source_payment.method`; supplying `refund_method` overrides all generated `SaleRefund.method` values while preserving `SalePayment.method` untouched and recording `SaleRefund.source_payment_method`.
4. **Line & bill discount math:** Reconstruct exact item gross (`line_total_paise + line_discount_paise`); prorate gross, line discount, net item, and bill discount via cumulative-remainder `ROUND_HALF_UP`.

---

## 3. Final Schema & Migration Sequence (`0006_phase5_partial_returns.py`)

`down_revision = "0005_phase4_pos_billing"`.

1. **Create `sale_returns`:**
   - `id` (`Integer PK`), `store_id` (`FK stores.id CASCADE NOT NULL`), `sale_id` (`FK sales.id CASCADE NOT NULL`), `reference_id` (`String(64) NOT NULL`), `reason` (`String(240) NOT NULL`), `outcome` (`String(20) NOT NULL`, `CHECK outcome IN ('credit_adjust','advance','refund')`), `refund_method` (`String(20) NULL`), `returned_subtotal_paise` (`BigInteger NOT NULL`), `bill_discount_share_paise` (`BigInteger NOT NULL DEFAULT 0`), `returned_total_paise` (`BigInteger NOT NULL > 0`), `credit_reduced_paise` (`BigInteger NOT NULL DEFAULT 0`), `advance_restored_paise` (`BigInteger NOT NULL DEFAULT 0`), `advance_retained_paise` (`BigInteger NOT NULL DEFAULT 0`), `refund_amount_paise` (`BigInteger NOT NULL DEFAULT 0`), `credit_adjustment_tx_id` (`FK transactions.id SET NULL`), `advance_adjustment_tx_id` (`FK transactions.id SET NULL`), `idempotency_key` (`String(64) NULL`), `payload_hash` (`String(64) NULL`), `recorded_by_user_id` (`FK users.id SET NULL`), `created_at` (`String(40)`), `updated_at` (`String(40)`).
   - Indexes: `ix_sale_returns_store_sale (store_id, sale_id, created_at)`, unique `ux_sale_returns_store_idem (store_id, idempotency_key) WHERE idempotency_key IS NOT NULL`.
2. **Create `sale_return_items`:**
   - `id` (`Integer PK`), `store_id` (`FK stores.id CASCADE`), `sale_return_id` (`FK sale_returns.id CASCADE`), `sale_id` (`FK sales.id CASCADE`), `sale_item_id` (`FK sale_items.id RESTRICT`), `product_id` (`FK products.id RESTRICT`), `unit_id` (`FK units.id RESTRICT`), `quantity_milli` (`BigInteger > 0`), `quantity_base_milli` (`BigInteger > 0`), `return_condition` (`String(20) CHECK IN ('resalable','damaged','expired','sample')`), `condition_reason` (`String(240) DEFAULT ''`), `gross_amount_paise` (`BigInteger`), `line_discount_share_paise` (`BigInteger DEFAULT 0`), `bill_discount_share_paise` (`BigInteger DEFAULT 0`), `net_return_paise` (`BigInteger`), `stock_movement_id` (`FK stock_movements.id SET NULL`), `writeoff_movement_id` (`FK stock_movements.id SET NULL`).
   - `UniqueConstraint("sale_return_id", "sale_item_id", "return_condition", name="ux_sale_return_items_item_cond")`, `ix_sale_return_items_sale_item (store_id, sale_item_id)`.
3. **Create `advance_allocations`:**
   - `id` (`Integer PK`), `store_id` (`FK stores.id CASCADE`), `customer_id` (`FK customers.id RESTRICT`), `source_sale_id` (`FK sales.id CASCADE`), `dest_sale_id` (`FK sales.id CASCADE`), `applied_paise` (`BigInteger > 0`), `reversed_paise` (`BigInteger DEFAULT 0`), `status` (`String(24) CHECK IN ('active','partially_reversed','fully_reversed')`), `idempotency_key` (`String(64) NULL`), `payload_hash` (`String(64) NULL`), `recorded_by_user_id` (`FK users.id SET NULL`), `created_at`, `updated_at`.
   - `CheckConstraint("reversed_paise >= 0 AND reversed_paise <= applied_paise")`, `ix_adv_alloc_store_cust (store_id, customer_id)`, `ix_adv_alloc_dest (store_id, dest_sale_id)`, unique `ux_advance_alloc_store_idem (store_id, idempotency_key) WHERE idempotency_key IS NOT NULL`.
4. **Create `advance_allocation_reversals`:**
   - `id` (`Integer PK`), `store_id` (`FK stores.id CASCADE`), `advance_allocation_id` (`FK advance_allocations.id CASCADE`), `sale_return_id` (`FK sale_returns.id SET NULL`), `source_sale_id` (`FK sales.id CASCADE`), `dest_sale_id` (`FK sales.id CASCADE`), `amount_paise` (`BigInteger > 0`), `ledger_transaction_id` (`FK transactions.id SET NULL`), `reason` (`String(240)`), `idempotency_key` (`String(64) NULL`), `recorded_by_user_id` (`FK users.id SET NULL`), `created_at`.
   - `ix_adv_alloc_rev_alloc (store_id, advance_allocation_id)`, `ix_adv_alloc_rev_return (sale_return_id)`, unique `ux_adv_alloc_rev_store_idem (store_id, idempotency_key) WHERE idempotency_key IS NOT NULL`.
5. **Alter `sale_refunds`:** add `sale_return_id` (`FK sale_returns.id SET NULL`, `ix_sale_refunds_return`), `source_payment_method` (`String(20) NULL`), `consumes_retained_advance` (`Boolean DEFAULT 0`).
6. **Alter `sales`:** add `returned_total_paise` (`BigInteger DEFAULT 0`), `advance_applied_paise` (`BigInteger DEFAULT 0`).
7. **Downgrade:** Drop added columns/indexes/tables in strict reverse order (`sales` -> `sale_refunds` -> `advance_allocation_reversals` -> `advance_allocations` -> `sale_return_items` -> `sale_returns`).

---

## 4. API Contracts & Examples (`/api/v1`)

1. **`GET /api/v1/sales/{sale_id}/return-eligibility`** — returns `{ sale_id, reference_id, can_return, block_reason, return_state, outstanding_credit_paise, refundable_remaining_paise, items: [{ sale_item_id, product_id, product_name, unit_code, sold_quantity, returned_quantity, remaining_quantity, line_total_paise }] }`.
2. **`POST /api/v1/sales/{sale_id}/returns`** (`201 Created`):
   - Request:
     ```json
     {
       "reason": "Customer returned damaged and extra packets",
       "outcome": "refund",
       "refund_method": "cash",
       "idempotency_key": "ret-sale1-0001",
       "items": [
         { "sale_item_id": 10, "quantity": "1", "condition": "resalable", "reason": "" },
         { "sale_item_id": 10, "quantity": "1", "condition": "damaged", "reason": "Torn pack" }
       ]
     }
     ```
   - Response (`201`): `{ "return": { "id": 1, "reference_id": "RET-000001", "returned_total_paise": 20000, "credit_reduced_paise": 0, "advance_restored_paise": 0, "advance_retained_paise": 0, "refund_amount_paise": 20000, "items": [...] }, "refunds": [...], "sale": {...}, "replayed": false }`.
3. **`GET /api/v1/sales/{sale_id}/returns`** & **`GET /api/v1/sales/{sale_id}/returns/{return_id}`**.
4. **`GET /api/v1/customers/{customer_id}/spendable-advance`** — returns `{ customer_id, raw_balance_paise, pending_refund_hold_paise, available_spendable_advance_paise, sources: [{ sale_id, reference_id, credit_retained_advance_paise }] }`.
5. **Both Advance Application Paths (Shared Service):**
   - **Path A — Checkout (`POST /api/v1/sales`):** Optional `advance_allocations: [{ "source_sale_id": 1, "amount": "200.00" }]` on `SaleCreate`.
   - **Path B — Standalone (`POST /api/v1/sales/{sale_id}/apply-advance`, `200`/`201`):**
     - Request: `{ "allocations": [{ "source_sale_id": 1, "amount": "200.00" }], "idempotency_key": "adv-sale2-0001" }`
     - Response: `{ "allocations": [...], "sale": {...}, "available_spendable_advance_paise": 0, "replayed": false }`.

---

## 5. Service Flows, Transaction Boundaries & Locking Order

All mutations run inside a single DB transaction using `_acquire_write_lock(db)` (`BEGIN IMMEDIATE` on SQLite) and `with_for_update(nowait=True)` on PostgreSQL in strict deadlock-free lock order:
1. `Customer` row (when customer-scoped)
2. `Sale` rows ordered by `Sale.id ASC` (source sale(s) + destination/target sale)
3. `AdvanceAllocation` rows ordered by `AdvanceAllocation.id ASC`
4. `SaleItem` rows ordered by `SaleItem.id ASC`
5. `SalePayment` rows ordered by `SalePayment.id ASC`
6. `SaleRefund` rows ordered by `SaleRefund.id ASC`
7. `Product` rows ordered by `Product.id ASC`

- **Shared `apply_advance_allocations(...)` service:** Both `create_sale` (Path A, after `Sale #2` is flushed with `original_credit_paise`) and `apply_advance_to_sale` (Path B) invoke the exact same `apply_advance_allocations` helper inside the active write lock, verifying store ownership, customer match, `available_spendable_advance_paise`, `source_sale.credit_retained_advance_paise`, and `dest_sale.outstanding_credit_paise`.

---

## 6. Authorization Matrix

| Operation | `owner` | `manager` | `cashier` |
|---|---|---|---|
| `GET` return eligibility & return history | Allow | Allow | Allow |
| `GET` customer spendable advance | Allow | Allow | Allow |
| `POST /sales/{id}/returns` (create partial return) | Allow | Allow | **403** |
| `POST /sales/{id}/refunds/{rid}/{confirm\|fail\|retry\|cancel}` | Allow | Allow | **403** |
| `POST /sales` (with or without `advance_allocations`) | Allow | Allow | Allow |
| `POST /sales/{id}/apply-advance` | Allow | Allow | Allow |

---

## 7. Frontend & Voice Workflows

- **`SaleDetailView.jsx`:** Adds `Returned` and `Remaining` columns to Billed Items, derived return/refund badges, `Return Items` button (`owner`/`manager`), and `Partial Returns History`.
- **`PartialReturnModal.jsx`:** Supports adding multiple condition rows per `sale_item_id`, quantity bounds, mandatory `damaged`/`expired` reason, `outcome` selector (`credit_adjust` | `advance` | `refund`), optional `refund_method` override, and live impact preview.
- **`CheckoutModal.jsx` & `SaleDetailView.jsx`:** Optional "Apply Customer Advance" picker backed by `GET /customers/{id}/spendable-advance` (showing `pending_refund_hold_paise` separately so held funds cannot be selected).
- **`voice_service.py`:** `ReturnDraft` (`action: "return_draft"`) -> `ReturnReviewCard` in `App.jsx` requiring explicit `owner`/`manager` confirmation (`POST /returns`).

---

## 8. Failure Handling & Idempotency

- Scoped idempotency keys (`saleret:`, `advalloc:`, `advrev:`) + SHA-256 `payload_hash`: exact replay returns stored result (`replayed: true`), mismatched payload raises `409`.
- Any validation/stock/lock failure rolls back the entire transaction atomically.

---

## 9. Six Mandatory Phase 5.3 Numerical Scenarios (All Verified in Paise)

Baseline: `Sale #1` (`ret_adv=20000`) allocated to `Sale #2` (`total=50000, orig=50000, adv_applied=20000, out=30000`, `Alloc #1: 20000/0`, `Sale #1.ret_adv=0`, ledger `+30000`).

1. **Return `₹400` (`40000`):** `credit_reduced=30000`, `adv_restored=10000` -> `Sale #2`: `rev=40000, adv_applied=10000, out=0`; `Sale #1.ret_adv=10000`; `Alloc #1: 20000/10000`; ledger `-10000`; remaining Sale #2 value `10000`.
2. **Return `₹100` (`10000`):** `credit_reduced=10000`, `adv_restored=0` -> `Sale #2`: `rev=10000, adv_applied=20000, out=20000`; `Sale #1.ret_adv=0`; `Alloc #1: 20000/0`; ledger `+20000`; remaining value `40000`.
3. **Return `₹500` (`50000`, full):** `credit_reduced=30000`, `adv_restored=20000` -> `Sale #2`: `rev=50000, adv_applied=0, out=0`; `Sale #1.ret_adv=20000`; `Alloc #1: 20000/20000`; ledger `-20000`; remaining value `0`.
4. **Sequential `₹350` then `₹150`:** Return 1 (`credit_reduced=30000, adv_restored=5000`, `Sale #2 out=0`, `Alloc #1: 20000/5000`, `Sale #1.ret_adv=5000`, ledger `-5000`); Return 2 (`adv_restored=15000`, `Sale #2 rev=50000, adv_applied=0, out=0`, `Alloc #1: 20000/20000`, `Sale #1.ret_adv=20000`, ledger `-20000`).
5. **Partial reversal (`Case 1`) + `₹100` to `Sale #3` (`30000`):** `Alloc #2: 10000/0` (`Sale #1.ret_adv=0`, `Sale #3: orig=30000, adv_applied=10000, out=20000`, ledger `+20000`, `Alloc #1` unchanged `20000/10000`).
6. **Advance-funded `Sale #2` + `₹200` UPI collection + `₹450` return (`refund` -> `processed`):** Collection -> `coll=20000, out=10000`, ledger `+10000`. Return `45000` -> `credit_reduced=10000`, `SaleRefund #1 (20000 upi pending, TX -20000)`, `adv_restored=15000` (`Alloc #1: 20000/15000`, `Sale #1.ret_adv=15000`, `TX -15000`). While pending: `Sale #2.rev=45000, adv_applied=5000, sale_advance=20000` (hold), `spendable=15000`. After confirm: `refund_audit -20000`, `TX +20000`, `Sale #2.ref=20000, out=0`, ledger `-15000`.

---

## 10. Test Matrix & Pre-Production Checks

- **Backend (`test_phase5_partial_returns.py`):** Mixed conditions (`resalable`+`damaged`), exact line/bill discount proration, Cases 1–6 above, both Path A & Path B advance allocation sharing validation/idempotency, pending/failed refund hold blocking spendable advance, cancelled refund release, `refund_method` override audit, `409` on `reverse_sale` after partial return, `cashier` `403` on returns & `200`/`201` on `apply-advance`, cross-store `404`, concurrent return/allocation/refund threads, Alembic `0006` upgrade/downgrade.
- **Frontend (`phase5.partial_returns.test.jsx`):** `PartialReturnModal`, `CheckoutModal` advance picker, `SaleDetailView` indicators/history, `cashier` controls hidden, `ReturnReviewCard` confirmation gate.
- **Live E2E (`e2e-live/phase5-live.spec.js`):** Real FastAPI + SQLite + React partial return, pending UPI confirm, advance checkout + standalone application, reload persistence.
- **Deferred Items & Pre-Production Checks:** GST (Phase 6), cloud STT/TTS (Phase 7), supplier returns, external gateways; **PostgreSQL pre-production validation** (`alembic upgrade/downgrade 0006`, `SELECT ... FOR UPDATE NOWAIT`, concurrent threads) required on CI/staging PostgreSQL before production rollout.
