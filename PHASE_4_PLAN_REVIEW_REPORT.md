# PHASE 4 PLAN REVIEW REPORT
**BolHisab — Phase 4 Implementation Plan Review & Corrections**

*Generated: 2026-12-10*
*Based on: Mandatory design review of original `PHASE_4_IMPLEMENTATION_PLAN.md`*

---

## 1. Issues Corrected

### 1.1 Payment Payload Consistency
**Original Issue:** `SaleCreate` schema lacked payment allocations; `create_sale_atomic()` created payments without schema validation.

**Corrected:**
- `SaleCreate` now includes `payments: list[SalePaymentIn]` with `method` (cash/upi/card) and `amount`
- `SalePaymentIn` schema validates actual payment methods only (no credit)
- Idempotency key validation regex
- Full request/response examples provided

### 1.2 Payment vs Credit Separation
**Original Issue:** Credit was treated as a payment method in `SalePaymentIn.method = "credit"`.

**Corrected:**
- **Actual money movement only**: `cash`, `upi`, `card` in `payments` table (`payment_type` = `"initial"` | `"collection"` | `"refund_audit"`)
- **Credit**: Tracked via immutable `original_credit_paise = total_paise - initial_paid_paise` on `sales` table (`credit_paise` column removed)
- **Ledger integration**: Credit creates ledger entry via `ledger_service.save_transaction(kind="credit")` linked via `sales.credit_transaction_id`
- **No duplicate credit entries**: Single source of truth
- **Reconciliation rule**: `total_paise = subtotal_paise - discount_paise + tax_paise = initial_paid_paise + original_credit_paise`

### 1.3 Subsequent Payment Collection
**Original Issue:** `POST /sales/{id}/payments` conflated initial split payments with later credit collection and previously decremented a mutable `sale.credit_paise`.

**Corrected:**
- **Initial sale**: Payments in `SaleCreate.payments` (`payment_type="initial"`, actual money received at sale time)
- **Later collection**: `POST /api/v1/sales/{id}/payments` with `SalePaymentCollectionIn` schema (`payment_type="collection"`, optional `paid_by_customer_id`)
- Creates real ledger payment via `ledger_service.save_transaction(kind="payment")` linked via `payments.ledger_transaction_id`
- Increments `sale.credit_collected_paise += amount_paise` without mutating `sale.original_credit_paise`
- Idempotency via partial unique index `ux_payments_sale_idem (store_id, sale_id, idempotency_key)`
- Overpayment beyond `sale.outstanding_credit_paise` rejected (general advances go through customer ledger endpoints)

### 1.4 SQLite Concurrency Design
**Original Issue:** Claimed `isolation_level="IMMEDIATE"` is a SQLAlchemy option and overlooked `get_store_context()` auth queries on the request session.

**Corrected:**
- **SQLite**: Verify `db.get_bind().dialect.name == "sqlite"` (note `is_sqlite_url(url)` expects `str`), commit any dirty auth state (e.g., first-time `user.active_store_id` assignment in `_resolve_store_for_user`), then run `db.execute(text("BEGIN IMMEDIATE"))` before any sale/stock `SELECT` or DML
- Verified compatible with existing `NullPool`, WAL mode, `autoflush=False`, and `session_scope()`
- **PostgreSQL**: `SELECT ... FOR UPDATE NOWAIT` on products/sale rows during lock acquisition
- **Both**: Re-check stock and idempotency after lock acquired
- **Honest labeling**: PostgreSQL concurrency is **untested** in this environment

### 1.5 Discount & Price Override Authorization
**Original Issue:** No RBAC or audit for price overrides/discounts, and example notes conflicted on manager price override rights.

**Corrected:**
| Action | Roles | Validation | Audit |
|---|---|---|---|
| Bill-level discount | `owner`, `manager` | `<= 20%` of `subtotal_paise`, non-negative | `discount_paise`, `recorded_by_user_id` |
| Line-level discount | `owner`, `manager` | `<= line_gross_paise` | `line_discount_paise` on `sale_items` |
| Price override | `owner` only | `>= purchase_price_paise` | `unit_selling_price_paise` vs product snapshot |
| Sale reversal & refund | `owner`, `manager` | Explicit `outcome` + return conditions | `reversal_outcome`, `SaleRefund`, `recorded_by_user_id` |
| Cashier | Checkout & collection only | `403` enforced on discounts/overrides/reversals/refunds | N/A |

### 1.6 Stock Validation
**Original Issue:** No aggregation of multiple cart lines for same product; stock check only at cart add.

**Corrected:**
- **Aggregation**: `defaultdict` sums base milli-units per product before check
- **Recheck**: Stock validated inside transaction after `BEGIN IMMEDIATE` / `FOR UPDATE` lock
- **Atomic**: Sale + stock movements + payments + ledger + product cache update + idempotency = single commit/rollback via `session_scope()`

### 1.7 Reversal & Refund Design
**Original Issue:** Conflated credit reversal, collection retention/refund, cash/UPI refund status, and stock restoration.

**Corrected:**

| Type | Trigger | Stock Movement | Ledger | Payment / Refund Records |
|---|---|---|---|---|
| **Full Sale Reversal** | `POST /sales/{id}/reverse` (`SaleReverseRequest` with explicit `outcome` & `return_conditions`) | Paired return-condition movements (`sale_reversal_stock_in`; plus `damaged_stock`/`lost_stock`/`stock_adjustment_out` if non-resalable) | Reverses `original_credit` (`credit_reversal`); preserves or reverses `collection` (`payment_reversal`) per `outcome` | Initial payments -> `SaleRefund` (`cash`: `processed` + `refund_audit`; `upi`/`card`: `pending`, no `refund_audit` yet) |
| **Standalone Payment Refund** | `POST /sales/{id}/refund` | None (partial returns deferred to Phase 5) | Reverses `collection` (`payment_reversal`) only on `status="processed"` | `SaleRefund` created; negative `refund_audit` created **only** when `status="processed"` |
| **Gateway Settlement / Retry / Cancel** | `POST /sales/{id}/refunds/{refund_id}/confirm\|fail\|retry\|cancel` | None | Reverses `collection` tx on `pending -> processed` | Inserts `refund_audit` & sets `SaleRefund.audit_payment_id` on `pending -> processed` |

**Partial Returns:** Explicitly **deferred to Phase 5** — requires safe accounting for prorated discounts, tax, stock, and credit.

### 1.8 Testing & Frontend Baseline
**Original Issue:** Mocked vs live tests not distinguished; refund/reversal invariants lacked end-to-end assertions.

**Corrected:**
- **Prerequisite**: Fix Node/Vitest/undici compatibility (or verify clean runner baseline) before Phase 4 frontend work
- **Backend tests**: Full suite covering 5-field credit model, Outcomes A & B, pending vs processed refund isolation, `credit_reversal` vs `payment_reversal`, return-condition pairs, idempotency, and `BEGIN IMMEDIATE`
- **Frontend tests**: Unit + mocked integration + **live integration** (real backend + temp DB)
- **Production build**: `npm run build` verification required

---

## 2. Final Transaction Design

### Sale Creation (Atomic)
```
Commit any dirty auth setup -> BEGIN IMMEDIATE (SQLite) / BEGIN; SELECT ... FOR UPDATE NOWAIT (PG)
├─ 1. Check idempotency key (store_id, idempotency_key) -> replay / 409 conflict
├─ 2. Validate all products (exist, active) & aggregate cart lines per product (base milli)
├─ 3. Re-check stock: available >= required per product
├─ 4. Validate discount/override RBAC & caps
├─ 5. Calculate subtotal_paise, discount_paise, tax_paise=0, total_paise, initial_paid_paise, original_credit_paise
├─ 6. Insert Sale (status="posted", initial_paid_paise, original_credit_paise, credit_collected=0,
│                  credit_reversed=0, credit_retained_advance=0, credit_refunded=0)
├─ 7. For each item:
│   ├─ Insert SaleItem (snapshot: name, code, unit, selling_price, purchase_price)
│   ├─ Insert StockMovement (sale_stock_out, out, signed_quantity_base_milli = -base_milli)
│   └─ Link sale_item.stock_movement_id
├─ 8. Insert SalePayment records (payment_type="initial", cash/upi/card only)
├─ 9. If original_credit_paise > 0:
│    ledger_tx = ledger_service.save_transaction(
│      kind="credit", amount=original_credit_paise, customer_id, household_id,
│      purchased_by_customer_id, paid_by_customer_id, note, idempotency_key
│    ) -> sale.credit_transaction_id = ledger_tx.transaction_id
├─ 10. Update Product.current_stock_milli = SUM(stock_movements.signed_quantity_base_milli)
├─ 11. Persist IdempotencyKey record (if provided)
COMMIT (ROLLBACK on ANY exception)
```

### Credit Collection
```
Commit any dirty auth setup -> BEGIN IMMEDIATE / FOR UPDATE
├─ 1. Check idempotency key (ux_payments_sale_idem) -> replay / 409
├─ 2. Get sale; verify status == "posted" and not sale.is_reversed
├─ 3. derived outstanding_credit_paise = max(
│        0, (original_credit_paise - credit_reversed_paise) - (credit_collected_paise - credit_refunded_paise)
│     )
├─ 4. Validate 0 < amount_paise <= outstanding_credit_paise
├─ 5. ledger_tx = ledger_service.save_transaction(kind="payment", paid_by_customer_id=...)
├─ 6. Create SalePayment (payment_type="collection", ledger_transaction_id=ledger_tx.transaction_id)
├─ 7. Update sale.credit_collected_paise += amount_paise (original_credit_paise untouched)
COMMIT
```

### Full Sale Reversal (`POST /api/v1/sales/{id}/reverse`)
```
Commit any dirty auth setup -> BEGIN IMMEDIATE / FOR UPDATE
├─ 1. Check idempotency key (req.idempotency_key) -> replay / 409
├─ 2. Verify sale status == "posted" and not sale.is_reversed
├─ 3. Restore stock per item using return_conditions (resalable: +qty; damaged/expired/sample: +qty & write-off -qty)
├─ 4. If original_credit_paise > 0:
│    ledger_service.reverse_transaction(credit_transaction_id) -> credit_reversal (-original_credit_paise)
│    sale.credit_reversed_paise = sale.original_credit_paise
├─ 5. Handle collection payments per req.outcome:
│    ├─ outcome="advance": keep collection txs; sale.credit_retained_advance_paise = credit_collected_paise - credit_refunded_paise
│    └─ outcome="refund": sale.credit_retained_advance_paise = 0; for each collection payment:
│         ├─ cash -> SaleRefund(processed) + refund_audit + reverse_transaction(payment_reversal) + credit_refunded_paise += amt
│         └─ upi/card -> SaleRefund(pending) ONLY (no refund_audit / payment_reversal until confirm)
├─ 6. Initial payments -> SaleRefund (cash: processed + refund_audit; upi/card: pending only)
├─ 7. Insert reversal counter-entry Sale (status="reversed", reverses_sale_id, zeroed amounts, reversal_outcome)
├─ 8. Mark original Sale reversed (status="reversed", is_reversed=True, reversed_by_sale_id, reversal_outcome)
├─ 9. Recompute Product.current_stock_milli = SUM(movements)
COMMIT
```

---

## 3. Final Payment & Credit Accounting Design (Unified Authoritative Model)

### Schema
```python
sales.initial_paid_paise              # immutable: SUM(initial payments) at checkout
sales.original_credit_paise           # immutable: credit at sale creation (total - initial_paid)
sales.credit_collected_paise          # cumulative gross collections (payment_type == "collection")
sales.credit_reversed_paise           # original sale credit cancelled via credit_reversal (0 or original_credit_paise)
sales.credit_retained_advance_paise   # collected credit explicitly retained as customer advance
sales.credit_refunded_paise           # collected credit actually refunded (only SaleRefund.status == "processed")

# Derived values:
# net_credit_position_paise = (original_credit_paise - credit_reversed_paise) - (credit_collected_paise - credit_refunded_paise)
# outstanding_credit_paise  = max(0, net_credit_position_paise)
# sale_advance_paise        = max(0, -net_credit_position_paise)

payments.method IN ('cash', 'upi', 'card')  # actual money only
payments.payment_type IN ('initial', 'collection', 'refund_audit')
```

### Accounting Rules
1. `sale.total_paise = sale.subtotal_paise - sale.discount_paise + sale.tax_paise`
2. `sale.original_credit_paise = sale.total_paise - sale.initial_paid_paise`
3. `credit_collected_paise = credit_reversed_paise = credit_retained_advance_paise = credit_refunded_paise = 0` at creation
4. Credit creation posts `ledger_service.save_transaction(kind="credit", amount=original_credit_paise)`
5. Collection posts `ledger_service.save_transaction(kind="payment", amount=collection_amount)` -> `credit_collected_paise += amount_paise`
6. Full reversal calls `ledger_service.reverse_transaction(credit_tx)` (`credit_reversal`) -> `credit_reversed_paise = original_credit_paise`
7. Under `outcome="advance"`, collection `TX-2` is preserved and `credit_retained_advance_paise = credit_collected_paise - credit_refunded_paise`
8. Under `outcome="refund"`, `credit_refunded_paise += amount_paise` and `reverse_transaction(collection_tx)` (`payment_reversal`) execute **only** when the collection `SaleRefund` reaches `status="processed"`
9. Authoritative overall customer balance = `SUM(credits) - SUM(payments)` via existing `ledger_service.balance_breakdown()`

### Separation Guarantees
- Credit **never** appears in `payments` table or creates a `SalePayment` row
- `initial` payments **never** create ledger entries; `collection` payments link 1:1 via `payments.ledger_transaction_id`
- `pending`, `failed`, and `cancelled` refunds **never** emit `refund_audit` `SalePayment` rows
- Reconciliation: `sale.total_paise == sale.initial_paid_paise + sale.original_credit_paise`
- Completed payment total = `SUM(payments.amount_paise)` (`initial + collection + refund_audit`), excluding `pending`/`failed`/`cancelled` refunds

---

## 4. SQLite & PostgreSQL Concurrency Strategy (Updated)

### 4.1 SQLite Transaction Lifecycle (Inspected from Actual Codebase)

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

Because FastAPI runs `get_current_user()` -> `get_store_context()` on the request's `db` session *before* the route handler runs (and `_resolve_store_for_user` may update `user.active_store_id` on a user's first store resolution), any dirty auth state must be committed first so SQLite has no open write transaction when `BEGIN IMMEDIATE` runs:

```python
def create_sale_atomic(db: Session, ..., now: datetime) -> tuple[dict, bool]:
    # 1. Commit any dirty auth setup writes so SQLite has no active write transaction
    if db.dirty or db.new or db.deleted:
        db.commit()

    # 2. Execute BEGIN IMMEDIATE BEFORE any sale/stock SELECT or DML
    if db.get_bind().dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))

    # 3. Stock re-check, creates, ledger & idempotency run inside the IMMEDIATE lock;
    #    session_scope() commits on success and rolls back on any BaseException.
    ...
    db.flush()
    return result, False
```

**Why This Works:**
1. `is_sqlite_url(url: str)` expects `str(db.get_bind().url)`, or inspect `db.get_bind().dialect.name == "sqlite"`.
2. Under Python `sqlite3` + SQLAlchemy 2.0 (`autocommit=False`), auth read-only `SELECT`s leave SQLite without a write lock until DML runs, so `BEGIN IMMEDIATE` succeeds cleanly after `SELECT`s (verified against SQLAlchemy 2.0.50 in this repo).
3. `BEGIN IMMEDIATE` executes before stock-recheck `SELECT`s and acquires SQLite's `RESERVED` write lock immediately (respecting `PRAGMA busy_timeout=5000`).
4. `session_scope()` commits at request end or calls `session.rollback()` on any exception.

**Test Coverage Required:**
- `test_concurrent_checkout_sqlite`: Two threads attempt sale of same limited-stock product; verify no oversell
- `test_begin_immediate_timing`: Verify `BEGIN IMMEDIATE` executes cleanly after `get_store_context()` and before stock-recheck `SELECT`
- `test_rollback_on_exception`: Verify full rollback including stock movements

**What NOT to Do:**
- ❌ Don't use `isolation_level="IMMEDIATE"` (not a SQLAlchemy option)
- ❌ Don't call `BEGIN IMMEDIATE` after any DML (`INSERT`/`UPDATE`/`DELETE`) in the same SQLite transaction
- ❌ Don't nest transactions (SQLite doesn't support nested)

### 4.2 PostgreSQL (Row-Level Locking)

```python
# Lock products for stock check
products = db.execute(
    select(Product)
    .where(Product.id.in_(product_ids))
    .with_for_update(nowait=True)
).scalars().all()
```
- Row-level lock on product rows
- `nowait=True` fails fast if locked
- Alternative: `skip_locked=True` for queue-like behavior

### Oversell Prevention
1. Both: Stock re-checked **after** lock acquired (not at cart add)
2. SQLite: Second writer waits for `BEGIN IMMEDIATE` lock
3. PostgreSQL: Second writer blocks on `FOR UPDATE` or fails fast
4. Aggregate cart lines per product before check

### Verification Status
| Platform | Status |
|---|---|
| SQLite | Designed, compatible with existing session architecture; test coverage defined |
| PostgreSQL | **Design only** — not tested in this environment |

---

## 5. Reversal/Refund Design (Final Synchronized)

### 5.1 Critical: Reversal After Partial Credit Collection — Two Outcomes

**Scenario:**
- Sale total: ₹1,000 (`100,000` paise)
- Initial UPI payment (`PAY-1`): ₹400 (`40,000` paise, `payment_type="initial"`)
- Original credit: ₹600 (`60,000` paise) -> creates ledger `TX-1` (`kind="credit"`, `+60,000`)
- Subsequent Cash collection (`PAY-2`): ₹200 (`20,000` paise, `payment_type="collection"`) -> creates ledger `TX-2` (`kind="payment"`, `-20,000`)
- Before reversal: `outstanding_credit_paise = 40,000` (`₹400`); Customer ledger = `+₹400` due.
- Full sale reversed (`POST /api/v1/sales/{id}/reverse`).

**Outcome A (`outcome="advance"`): Collected ₹200 retained as customer advance**

| Step | Operation | Ledger Entry (`ledger_service`) | Derived Sale Credit State | Customer Balance |
|---|---|---|---|---|
| 1. Initial | `TX-1` (`credit`, `+600`) | `+600` (`+60,000` paise) | `orig=60000, outstanding=60000` | `+₹600` due |
| 2. Collection | `TX-2` (`payment`, `-200`) | `-200` (`-20,000` paise) | `orig=60000, coll=20000, outstanding=40000` | `+₹400` due |
| 3. Reversal (`outcome="advance"`) | Reverse `TX-1` ONLY | `TX-1_rev`: `credit_reversal` (`-600`) | `rev=60000, ret_adv=20000, outstanding=0, advance=20000` | **`-₹200` (`₹200` advance)** |
| 4. Collection Preserved | **Keep `TX-2`** (NOT reversed, NOT refunded) | No change | `ret_adv=20000, ref=0` | **`-₹200` (`₹200` advance)** |
| 5. Initial UPI Refund | `SaleRefund(₹400, status="pending")` | No ledger entry | Unchanged (`refund_audit` deferred until `confirm`) | **`-₹200` (`₹200` advance)** |

**Result:** Customer balance = `-₹200` (`₹200` advance). Derived `outstanding_credit_paise = 0`, `sale_advance_paise = 20,000`. Initial UPI ₹400 refund enters completed payments only when confirmed `processed`.

**Outcome B (`outcome="refund"`): Collected ₹200 actually refunded to customer**

| Step | Operation | Ledger Entry (`ledger_service`) | Derived Sale Credit State | Customer Balance |
|---|---|---|---|---|
| 1. Initial | `TX-1` (`credit`, `+600`) | `+600` (`+60,000` paise) | `orig=60000, outstanding=60000` | `+₹600` due |
| 2. Collection | `TX-2` (`payment`, `-200`) | `-200` (`-20,000` paise) | `orig=60000, coll=20000, outstanding=40000` | `+₹400` due |
| 3a. Reversal (`outcome="refund"`) | Reverse `TX-1` | `TX-1_rev`: `credit_reversal` (`-600`) | `rev=60000` | Interim `-₹200` |
| 3b. Cash Collection Refund | `SaleRefund(PAY-2, cash, status="processed")` + `refund_audit(-200)` + reverse `TX-2` | `TX-2_rev`: `payment_reversal` (`+200`) | `rev=60000, ret_adv=0, ref=20000, outstanding=0, advance=0` | **`₹0` (settled)** |
| 4. Initial UPI Refund | `SaleRefund(PAY-1, upi, status="pending")` | No ledger entry | Completed payments still include ₹400 until `confirm` (`0` after `confirm`) | **`₹0` (settled)** |

**Note on async UPI collection refunds:** If `PAY-2` used UPI/card, `SaleRefund(PAY-2)` starts `status="pending"` without `refund_audit`, `TX-2_rev`, or `credit_refunded_paise` increment until gateway `confirm` transitions `pending -> processed`.

**Rule:** Never reverse `TX-2` (the collection payment) and simultaneously claim the collected money remains as customer advance (`outcome="advance"`). `outcome` chooses ONE path explicitly.

### 5.2 Reversal Flow (Synchronized)

```python
def reverse_sale(db, store_id, user_id, sale_id, req: SaleReverseRequest, now):
    # 1. Check idempotency key (req.idempotency_key) -> replay / 409
    # 2. Verify sale exists, status == "posted", not sale.is_reversed
    # 3. For each SaleItem using req.return_conditions (default "resalable"):
    #    - Create StockMovement(sale_reversal_stock_in, direction="in", +qty, reverses_movement_id)
    #    - If damaged/expired/sample -> create paired outward movement (-qty) so resalable stock stays net 0
    # 4. If sale.original_credit_paise > 0:
    #    - ledger_service.reverse_transaction(sale.credit_transaction_id) -> credit_reversal (-original_credit_paise)
    #    - sale.credit_reversed_paise = sale.original_credit_paise
    # 5. Collection payments (`payment_type == "collection"`):
    #    - If req.outcome == "advance": preserve TX-2s; sale.credit_retained_advance_paise = credit_collected_paise - credit_refunded_paise
    #    - If req.outcome == "refund": sale.credit_retained_advance_paise = 0; create SaleRefund for each collection:
    #      * cash -> immediate status="processed" + refund_audit + reverse_transaction(TX-2 -> payment_reversal) + credit_refunded_paise += amt
    #      * upi/card -> status="pending" (defer refund_audit, TX-2 reversal, credit_refunded_paise until confirm)
    # 6. Initial payments (`payment_type == "initial"`):
    #    - For unreserved balance: cash -> processed + refund_audit; upi/card -> pending (NO refund_audit yet)
    # 7. Insert reversal Sale audit row (status="reversed", reverses_sale_id=sale.id, zeroed amounts, reversal_outcome=req.outcome)
    # 8. Mark original Sale reversed (status="reversed", is_reversed=True, reversed_by_sale_id, reversal_outcome=req.outcome)
    # 9. Recompute Product.current_stock_milli = SUM(movements)
    # 10. Return reversal details including refund statuses and outcome
```

### 5.3 Refund Flow (`POST /sales/{id}/refund` & Lifecycle Endpoints)

```python
def refund_sale_payment(db, store_id, user_id, sale_id, req: SaleRefundRequest, now):
    # 1. Check ux_sale_refunds_store_idem (req.idempotency_key) -> replay / 409
    # 2. Verify sale & source payment (payment_type IN ("initial", "collection"))
    # 3. Validate 0 < amount_paise <= payment.amount_paise - SUM(sale_refunds.amount_paise WHERE status != "cancelled")
    #    (For "collection" payments in Phase 4: require full payment.amount_paise to match reverse_transaction)
    # 4. method = req.method or payment.method
    # 5. If method == "cash":
    #    - Create SaleRefund(status="processed", processed_by_user_id=user_id, processed_at=now)
    #    - Atomically insert negative refund_audit SalePayment & set SaleRefund.audit_payment_id
    #    - If payment.payment_type == "collection": reverse_transaction(TX-2 -> payment_reversal) + sale.credit_refunded_paise += amount_paise
    # 6. Else (method in ("upi", "card")):
    #    - Create SaleRefund(status="pending") ONLY (no refund_audit, no TX-2 reversal, no credit_refunded_paise yet)
    # 7. Return refund record (plus separate confirm/fail/retry/cancel endpoints handle async gateway completion)
```

### 5.4 Stock Restoration Policy (Return-Condition Handling)

**Policy:** Do NOT silently restore damaged/expired returns into sellable `current_stock_milli`. Require explicit per-item `return_condition` at reversal time.

| Return Condition | Stock Movement Pair | Net Sellable `current_stock_milli` Effect | Audit |
|---|---|---|---|
| **Resalable** (default) | `sale_reversal_stock_in` (`in`, `+qty`) | `+qty` | `return_condition="resalable"`, `reverses_movement_id` |
| **Damaged** | `sale_reversal_stock_in` (`+qty`) + `damaged_stock` (`-qty`) | `0` net change | `return_condition="damaged"` + reason required |
| **Expired/Unsellable** | `sale_reversal_stock_in` (`+qty`) + `lost_stock` (`-qty`) | `0` net change | `return_condition="expired"` + reason required |
| **Sample/Display** | `sale_reversal_stock_in` (`+qty`) + `stock_adjustment_out` (`-qty`) | `0` net change | `return_condition="sample"` |

### 5.5 Refund Status Lifecycle & Validation

| Status | Meaning | Transitions | Reserves Cap? | `refund_audit` Created? |
|---|---|---|---|---|
| `pending` | Refund initiated, awaiting gateway (UPI/card) | `pending` → `processed` / `failed` / `cancelled` | Yes | **No** |
| `processed` | Money returned to customer (cash immediate / gateway confirmed) | Terminal | Yes | **Yes** (atomically on `processed`) |
| `failed` | Gateway rejected / unreachable | `failed` → `pending` (retry) / `cancelled` | Yes | **No** |
| `cancelled` | Refund cancelled before completion | Terminal | **No** (released) | **No** |

**Rules:**
- Cash refunds: `status="processed"` immediately (shopkeeper hands cash) + `refund_audit` created atomically
- UPI/Card: `status="pending"` -> `/confirm` (`processed` + `refund_audit` + collection `payment_reversal`) or `/fail` -> `/retry` (same row `failed -> pending`) or `/cancel` (`cancelled`, releasing capacity)
- **Available refundable amount**: `payment.amount_paise - SUM(sale_refunds.amount_paise WHERE payment_id = payment.id AND status != 'cancelled')`
- **Completed payments total**: `SUM(payments.amount_paise)` (only `initial`, `collection`, and `refund_audit`, strictly excluding `pending`/`failed`/`cancelled`)

### 5.6 Payment & Refund Record Classification

**`payments` table — explicit classification fields:**

| Field | Purpose |
|---|---|
| `payment_type` | `"initial" \| "collection" \| "refund_audit"` |
| `method` | `"cash" \| "upi" \| "card"` |
| `amount_paise` | Strictly `> 0` (`initial`, `collection`); strictly `< 0` (`refund_audit`) |
| `original_payment_id` | FK to `payments.id` (set for `refund_audit`) |
| `ledger_transaction_id` | FK to `transactions.id` (`collection` -> `TX(payment)`; `refund_audit` on collection -> `TX(payment_reversal)`) |
| `idempotency_key` | Partial unique index `ux_payments_sale_idem` |
| `recorded_by_user_id` | Audit trail |

**`sale_refunds` link (no circular DB FK):**
- `sale_refunds.payment_id` -> `payments.id` (`RESTRICT`)
- `sale_refunds.audit_payment_id` -> `payments.id` (`SET NULL`, unique partial index `ux_sale_refunds_audit_payment`) populated strictly upon `status == "processed"`

### 5.7 Partial Returns
**Deferred to Phase 5** — requires:
- Prorated line/bill discounts
- Prorated tax
- Partial stock restoration
- Partial credit/collection proration

---

## 6. Role Permission Matrix (Corrected)

| Action | Allowed Roles | Enforcement Point |
|---|---|---|
| Bill-level discount | `owner`, `manager` | Router: `require_roles("owner", "manager")` + Service validation |
| Line-level discount | `owner`, `manager` | Router: `require_roles("owner", "manager")` + Service validation |
| Selling price override | `owner` only | Router: `require_roles("owner")` + Service validation (`override >= purchase_price_paise`) |
| Sale reversal & refund actions | `owner`, `manager` | Router: `require_roles("owner", "manager")` + Service validation |
| Cashier | Checkout & credit collection only (**403 on discounts/overrides/reversals/refunds**) | Router `require_roles` |

---

## 7. Updated Test Matrix

### Backend Tests
| Category | Key Scenarios |
|---|---|
| **Sale Creation** | Cash, UPI, Card, Split (Cash+UPI), Split (Cash+Credit), Full Credit |
| **Attribution** | Walk-in, Individual, Household (purchaser + payer) |
| **Stock** | Insufficient, Out-of-stock, Concurrent (`BEGIN IMMEDIATE` / `FOR UPDATE`), Multi-line same product, Return-condition pairs |
| **Validation** | Idempotency replay/conflict, Discount/override/reversal RBAC, Price override ≥ cost |
| **Credit Accounting** | 5-field credit invariants (`original_credit_paise` immutable), `outstanding_credit_paise` derivation, Duplicate collection replay, Overpayment rejection |
| **Reversal Outcomes** | Outcome A (`advance` retained, `credit_reversal`, `TX-2` kept, customer advance `-200`), Outcome B (`refund`, `credit_reversal` + `payment_reversal`, customer settled `0`), Duplicate reversal 409 |
| **Refund Lifecycle** | Cash immediate `processed` + `refund_audit`; UPI `pending` excludes completed payment totals & creates zero `refund_audit` until `confirm`; `fail -> retry -> cancel` reservation math |
| **Integrity** | Historical price preservation, Store isolation, Customer balance 1:1 reconciliation |
| **Rollback** | Ledger failure → full rollback, Stock failure at confirmation → rollback |
| **Voice** | Sale draft with split payments, Ambiguity clarification, Confirmation safety |

### Frontend Tests
| Type | Scope |
|---|---|
| **Prerequisite** | Verify Node ≥ 20.12 / Vitest compatibility |
| **Unit** | `BillingPage`, `CheckoutModal`, `SaleHistoryPage`, `SaleDetailView`, `RefundModal` |
| **Mocked Integration** | Existing pattern (`phase3.inventory.test.jsx`) |
| **Live Integration** | Backend + Frontend against real temp DB (critical paths) |
| **Build** | `npm run build` production verification |

---

## 8. Remaining Risks & Assumptions (Updated)

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| SQLite concurrent checkout serialization | Medium | Medium | `BEGIN IMMEDIATE` after dirty-auth flush/commit; acceptable for single-store Kirana |
| PostgreSQL concurrency untested | High | Medium | Design compatible (`FOR UPDATE NOWAIT`); explicitly unverified in this environment |
| Frontend test environment drift | Low-Medium | Medium | Verify `npm test -- --run` & `npm run build` baseline before UI edits |
| Partial returns deferred | Medium | Medium | Explicitly Phase 5; full reversal + full collection refund only in Phase 4 |
| GST compliance | N/A | N/A | Explicitly excluded from Phase 4 (`tax_paise = 0`) |
| Price override below cost | Low | Medium | `owner` only; validated against `purchase_price_paise` |
| Idempotency key collisions | Low | High | SHA256 `payload_hash` + partial unique indexes |
| Async UPI/card gateway confirmation | Medium | Medium | External PSP out of scope; manual/webhook status endpoints enforce atomicity |
| First-request `active_store_id` DML + `BEGIN IMMEDIATE` | Low | High | Flush/commit `db.dirty/new/deleted` before `BEGIN IMMEDIATE`; dedicated timing test |

### Assumptions
1. Single-store POS usage (concurrent checkouts rare in Kirana)
2. PostgreSQL deployed with proper connection pooling in production
3. GST will be handled in separate reporting module (Phase 6)
4. General unallocated customer advances use existing ledger endpoints (`balance_breakdown()`)
5. No hardware barcode scanner integration in Phase 4
6. Voice = text NLU only in Phase 4; cloud STT/TTS in Phase 7
7. UPI/Card refund gateway integration is external; status transitions are explicit API actions
8. Return condition decision is captured per item at reversal time (default `"resalable"`)

---

## 9. Approval Status (Final Synchronized)

**All Phase 4 design contradictions resolved across `PHASE_4_IMPLEMENTATION_PLAN.md` and `PHASE_4_PLAN_REVIEW_REPORT.md`:**

1. ✅ Replaced broken `credit_paise` / 3-field formula with unified 5-field integer-paise model (`original_credit_paise`, `credit_collected_paise`, `credit_reversed_paise`, `credit_retained_advance_paise`, `credit_refunded_paise`) + derived `net_credit_position_paise`, `outstanding_credit_paise`, `sale_advance_paise`
2. ✅ Fixed swapped `credit_reversal` / `payment_reversal` labels to match actual `app/services/ledger_service.py`
3. ✅ Unified full-sale reversal contract (`SaleReverseRequest` with explicit `outcome`, `return_conditions`, `collection_refund_method`, `idempotency_key`) across all sections and schemas
4. ✅ Eliminated circular DB FK by putting `audit_payment_id` on `sale_refunds` and synchronized ORM models, partial unique indexes, and migration `0005_phase4_pos_billing.py`
5. ✅ Restricted `refund_audit` `SalePayment` rows (and collection ledger reversals) to `SaleRefund.status == "processed"`, keeping `pending`/`failed`/`cancelled` refunds out of completed totals
6. ✅ Verified SQLite `BEGIN IMMEDIATE` strategy against actual `database.py` & `dependencies.py` lifecycle
7. ✅ Proved numerical reconciliation for both Outcomes A & B and all 9 accounting/stock invariants

---

## 10. FINAL_CONSISTENCY_AUDIT

| Audit Check | Defect Found Before Correction | Resolution Applied Across Both Docs | Synchronized Sections |
|---|---|---|---|
| **Credit Accounting Formula** | `outstanding = original - collected + refunded` ignored `credit_reversed_paise` and conflated receivable cancellation with money refunded; stale `sale.credit_paise` decrements remained | Removed `credit_paise`; introduced `original_credit_paise`, `credit_collected_paise`, `credit_reversed_paise`, `credit_retained_advance_paise`, `credit_refunded_paise` + derived `net_credit_position_paise` / `outstanding_credit_paise` / `sale_advance_paise` | Plan §2, §3.1, §3.3, §4, §5, §9.3, §12.1–12.3, §18; Review §1.2–1.3, §2, §3, §5.1–5.2 |
| **Ledger Reversal Types** | Docs wrote `payment_reversal` for original credit and `credit_reversal` for collections (opposite of `ledger_service.py` lines 559–568) | Corrected everywhere: reversing `credit` creates `credit_reversal` (`-amount`); reversing `payment` creates `payment_reversal` (`+amount`) | Plan §9.1–9.2, §9.5–9.6, §12.3–12.4, §14.1, §18; Review §1.7, §5.1–5.3, §7 |
| **Contradictory Reversal Flows** | Duplicate §9.2/§9.7 sections and Review §5.2 reversed collections while claiming advance; §3.2 `SaleReverseRequest` lacked `outcome`, `return_conditions`, `idempotency_key`; non-resalable return stock deducted stock twice | Consolidated into one `outcome`-driven `reverse_sale()` contract, updated `SaleReverseRequest` & `reverseSale()`, and paired `damaged`/`expired`/`sample` outward movements with `sale_reversal_stock_in` | Plan §3.2, §9.1–9.8, §11, §12.3; Review §2, §5.1–5.2, §5.4 |
| **Models & Migration Drift** | Plan §2 table & §3.1 models omitted `payment_type`, `original_payment_id`, `ledger_transaction_id`, `idempotency_key` on `SalePayment`, omitted `cancelled` & lifecycle columns on `SaleRefund`, and contained a Python `sum()` syntax error & Role mismatch in §3.3 | Synchronized `0005_phase4_pos_billing.py`, FKs (using non-circular `SaleRefund.audit_payment_id`), partial unique indexes, §3.1 ORM classes, §3.2 Pydantic schemas, and §3.3 arithmetic & `owner`-only override rule | Plan §2, §3.1, §3.2, §3.3, §7; Review §1.5, §5.5–5.6 |
| **Pending Refund Accounting** | Reversal/refund pseudocode created negative `refund_audit` `SalePayment` rows immediately even for `status="pending"` UPI/card refunds | Restricted `refund_audit` `SalePayment` creation (and collection `TX-2` reversal) strictly to `status == "processed"`, with `failed -> pending \| cancelled` and capacity reserved by `status != "cancelled"` | Plan §2, §3.1, §9.4, §9.6, §12.3–12.4, §18; Review §5.3, §5.5–5.6, §7 |
| **SQLite `BEGIN IMMEDIATE` & `database.py`** | Used `db.bind.url` on `is_sqlite_url(str)` and ignored `get_store_context()` queries/first-login `active_store_id` write before endpoint entry | Verified against `database.py` & `dependencies.py`; switched to `db.get_bind().dialect.name == "sqlite"` after flushing/committing any dirty auth state | Plan §6.1, §12.1–12.3, §14.1; Review §1.4, §4.1, §8 |

### Remaining Unresolved Assumptions & Risks
1. **External UPI/Card Gateway Integration:** Gateway PSP webhooks/APIs are outside Phase 4 scope; `/confirm`, `/fail`, `/retry`, and `/cancel` are explicit shopkeeper/operator API actions.
2. **PostgreSQL Concurrency Untested:** Only SQLite is exercised locally; `FOR UPDATE NOWAIT` behavior under PostgreSQL connection pooling remains unverified until cloud staging tests.
3. **Partial Returns Deferred:** Multi-item or partial-quantity returns after billing require discount/credit proration and remain deferred to Phase 5.
4. **Full Collection Refund Granularity:** In Phase 4, refunding a `collection` payment via `POST /sales/{id}/refund` requires the full collection amount to align 1:1 with `ledger_service.reverse_transaction()`.

**Ready for explicit approval to proceed with Phase 4 implementation.**

---

*End of Phase 4 Plan Review Report*