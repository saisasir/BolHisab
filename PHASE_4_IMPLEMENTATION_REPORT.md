# PHASE 4 IMPLEMENTATION REPORT
**BolHisab — POS Billing and Sales Management**

*Generated: 2026-12-10*

---

## 1. Executive Summary

**Phase 4 (POS Billing and Sales Management)** has been implemented following the approved Phase 4 design contract (`PHASE_4_IMPLEMENTATION_PLAN.md` and `PHASE_4_PLAN_REVIEW_REPORT.md`).

BolHisab now supports multi-line item billing with fractional and custom unit conversions, repeated-line stock aggregation, split payments (`cash`, `upi`, `card`, and store ledger `credit`), individual and household member purchaser/payer attribution, owner/manager discounts and owner-only selling-price overrides, full-sale reversal with explicit `outcome` (`advance` vs `refund`), operator-controlled refund lifecycle (`pending`, `processed`, `failed`, `cancelled`), paired return-condition stock movements (`resalable`, `damaged`, `expired`, `sample`), printable POS receipts, and text-based voice `sale_draft` confirmation.

All backend lint/typecheck/tests (**86 passed**), frontend lint/Vitest unit tests (**111 passed** across 11 suites), production Vite build, mocked Playwright regression tests (**11 passed**), and live full-stack Playwright E2E tests against a real FastAPI server and migrated SQLite database (**1 passed**) passed after the final edit.

---

## 2. Files Created, Modified, and Deleted

### Created (Phase 4 Backend, Frontend & Tests)
- `backend/alembic/versions/0005_phase4_pos_billing.py`
- `backend/app/models/sales.py`
- `backend/app/schemas/sales.py`
- `backend/app/repositories/sales_repo.py`
- `backend/app/services/sales_service.py`
- `backend/app/routers/sales.py`
- `backend/tests/test_phase4_pos_billing.py`
- `frontend/src/i18n/locales/en-IN/sales.json`
- `frontend/src/components/BillingPage.jsx`
- `frontend/src/components/CheckoutModal.jsx`
- `frontend/src/components/SaleHistoryPage.jsx`
- `frontend/src/components/SaleDetailView.jsx`
- `frontend/src/components/ReceiptView.jsx`
- `frontend/src/components/RefundModal.jsx`
- `frontend/src/__tests__/phase4.billing.test.jsx`
- `frontend/playwright.live.config.js`
- `frontend/e2e-live/phase4-live.spec.js`
- `PHASE_4_IMPLEMENTATION_REPORT.md`

### Modified
- `backend/app/models/__init__.py` — exported `Sale`, `SaleItem`, `SalePayment`, `SaleRefund`.
- `backend/app/models/inventory.py` — added `StockMovement.return_condition`.
- `backend/app/repositories/inventory_repo.py` & `backend/app/services/inventory_service.py` — supported optional `return_condition` persistence and serialization on stock movements.
- `backend/app/services/voice_service.py` & `backend/app/routers/ledger.py` — added `PaymentDraft`, `SaleItemDraft`, `SaleDraft`, `_interpret_sale_command`, and `"sale_draft"` serialization in `/api/v1/interpret`.
- `backend/app/main.py` — registered `sales.router`.
- `backend/tests/test_phase1_foundation.py`, `backend/tests/test_phase2_customers_households.py`, `backend/tests/test_phase3_catalogue_inventory.py` — updated expected Alembic `head` assertion to `0005_phase4_pos_billing`.
- `frontend/src/api.js` — added Phase 4 sales/refund client functions and allowed `"sale_draft"` in `parseInterpret()`.
- `frontend/src/i18n/index.js`, `frontend/src/i18n/locales/en-IN/navigation.json` — registered `"sales"` i18n namespace and sidebar nav labels.
- `frontend/src/App.jsx` — wired `/billing`, `/sales`, `/sales/:saleId`, `/sales/:saleId/receipt`, sidebar navigation links, and `SaleReviewCard` (mandatory confirmation before calling `createSale`).
- `frontend/src/style.css` — added POS billing, modal, refund status badge, receipt print styles, and responsive desktop sidebar scroll/spacing rules (`@media(min-width:761px)`).
- `README.md` — documented Phase 4 billing, credit vs payment rules, refund lifecycle, endpoints, and test commands.

### Deleted
- None (`0` files deleted).

---

## 3. Database Migration & Schema Changes

Migration: `backend/alembic/versions/0005_phase4_pos_billing.py` (revises `0004_phase3_catalogue_inventory`).

### New Tables
1. **`sales`**
   - Attribution & status: `store_id`, `reference_id`, `customer_id`, `household_id`, `purchased_by_customer_id`, `paid_by_customer_id`, `status`, `is_reversed`, `reverses_sale_id`, `reversed_by_sale_id`, `reversal_outcome`, `recorded_by_user_id`.
   - Monetary totals (integer paise): `subtotal_paise`, `discount_paise`, `tax_paise`, `total_paise`, `initial_paid_paise`.
   - Approved **five-field credit model** (NO mutable `credit_paise`):
     - `original_credit_paise`
     - `credit_collected_paise`
     - `credit_reversed_paise`
     - `credit_retained_advance_paise`
     - `credit_refunded_paise`
   - Idempotency & links: `credit_transaction_id` FK -> `transactions.id`, `idempotency_key`, `payload_hash`, partial unique index `ux_sales_store_idem` on `(store_id, idempotency_key)`.
2. **`sale_items`**
   - Links `sale_id`, `store_id`, `product_id`, `unit_id`, `stock_movement_id` (`SET NULL`).
   - Stores exact precision (`quantity_milli`, `quantity_base_milli`), integer-paise historical price & cost snapshots (`unit_selling_price_paise`, `unit_purchase_price_paise`, `line_discount_paise`, `line_total_paise`), and catalog string snapshots (`product_name_snapshot`, `product_code_snapshot`, `unit_name_snapshot`).
3. **`payments`** (`SalePayment`)
   - `payment_type` (`initial` | `collection` | `refund_audit`), `method` (`cash` | `upi` | `card`), `amount_paise` (`CHECK`: positive for `initial`/`collection`, negative for `refund_audit`), `reference_no`, `original_payment_id` (self-FK), `ledger_transaction_id` (FK -> `transactions.id`), `idempotency_key`, partial unique index `ux_payments_sale_idem` on `(store_id, sale_id, idempotency_key)`.
4. **`sale_refunds`** (`SaleRefund`)
   - Links `store_id`, `sale_id`, `payment_id` (`RESTRICT`), `audit_payment_id` (`SET NULL`, partial unique index `ux_sale_refunds_audit_payment` avoiding circular FK DDL cycles).
   - Fields: `method`, `amount_paise > 0`, `reason`, `status` (`pending` | `processed` | `failed` | `cancelled`), `failure_reason`, `idempotency_key`, `payload_hash`, `initiated_by_user_id`, `processed_by_user_id`, `processed_at`, partial unique index `ux_sale_refunds_store_idem`.

### Altered Table
- **`stock_movements`**: added nullable `return_condition` (`String(20)`).

---

## 4. API Endpoints & Request/Response Behavior

Implemented in `backend/app/routers/sales.py` (`/api/v1`):

| Endpoint | Roles | Behavior |
|---|---|---|
| `GET /api/v1/sales` | Any store member | Store-scoped paginated list with filters (`q`, `customer_id`, `household_id`, `status`, `payment_method`, date/amount ranges). |
| `POST /api/v1/sales` | `owner`, `manager`, `cashier` | Atomic sale creation, stock deduction, `payments` (`initial`), and ledger `credit` posting; idempotent (`replayed` flag, 409 on payload mismatch). |
| `GET /api/v1/sales/{sale_id}` | Any store member | Full sale breakdown: items, `payments` with `available_refundable_paise`, `refunds`, 5 credit fields, derived `outstanding_credit_paise` / `sale_advance_paise`, and `payment_summary`. |
| `GET /api/v1/sales/{sale_id}/receipt` | Any store member | Store metadata (`name`, `address`, `phone`, `gstin`, `upi_vpa`) + receipt items/payments/balances. |
| `POST /api/v1/sales/{sale_id}/payments` | `owner`, `manager`, `cashier` | Collect credit against open sale (`method` cash/upi/card, household `paid_by_customer_id`, idempotent, rejects over-collection with 422). |
| `POST /api/v1/sales/{sale_id}/reverse` | `owner`, `manager` | Idempotent full-sale reversal with `outcome` (`advance` \| `refund`), `collection_refund_method`, and `return_conditions`. |
| `POST /api/v1/sales/{sale_id}/refund` | `owner`, `manager` | Operator-initiated refund (`cash` -> `processed`; `upi`/`card` -> `pending`); enforces capacity reservation across active `pending`/`failed`/`processed` refunds. |
| `POST /api/v1/sales/{sale_id}/refunds/{refund_id}/confirm` | `owner`, `manager` | Confirms `pending` refund -> `processed`, creates `refund_audit` payment, updates `credit_refunded_paise`, and reverses collection ledger tx if Outcome B collection refund. |
| `POST /api/v1/sales/{sale_id}/refunds/{refund_id}/fail` | `owner`, `manager` | Marks `pending` -> `failed` with `failure_reason`. |
| `POST /api/v1/sales/{sale_id}/refunds/{refund_id}/retry` | `owner`, `manager` | Resets `failed` -> `pending` (same payment method). |
| `POST /api/v1/sales/{sale_id}/refunds/{refund_id}/cancel` | `owner`, `manager` | Cancels `pending`/`failed` -> `cancelled`, releasing reserved capacity (retaining advance cleanly when cancelling Outcome B collection refund). |

---

## 5. Sale Creation & Stock Deduction Flow

1. Auth/store-context writes flush cleanly before transactional locking.
2. SQLite acquires `BEGIN IMMEDIATE` via `_acquire_write_lock`; PostgreSQL path issues `SELECT ... FOR UPDATE NOWAIT`.
3. Every cart item validates active status, store scope, unit conversions (`quantity_base_milli`), RBAC (`cashier` blocked from discounts / price overrides; price override `< purchase_price_paise` rejected unless valid), and aggregates repeated cart lines by `product_id` BEFORE stock check (`total_base_milli <= current_stock_milli`).
4. Insufficient stock or inactive products fail cleanly with full rollback (`422`), leaving zero sale, payment, stock, or ledger mutations.
5. Each line inserts an immutable `SaleItem` price/cost snapshot + a `sale_out` `StockMovement` via `inventory_service`.

---

## 6. Payment & Credit Accounting Implementation

- **Separation:** Cash/UPI/Card inflows are recorded strictly in `payments` (`initial` and `collection`). Unpaid balance (`total_paise - initial_paid_paise`) is recorded ONLY via `ledger_service.save_transaction(..., kind="credit")`.
- **Five-Field Model & Derived Values:**
  - `net_credit_position_paise = original_credit_paise - credit_collected_paise - credit_reversed_paise + credit_refunded_paise`
  - `outstanding_credit_paise = max(0, net_credit_position_paise)`
  - `sale_advance_paise = max(0, -net_credit_position_paise)` (tracks `credit_retained_advance_paise` / settled advance cleanly alongside authoritative customer ledger).
- **Over-collection protection:** `POST /api/v1/sales/{id}/payments` rejects `amount_paise > outstanding_credit_paise` (422) and reversed sales.

---

## 7. Both Reversal Outcomes with Actual Test Calculations

Verified in `test_exact_1000_rupee_reversal_outcome_a_and_b_numerical_reconciliation`:

**Baseline Sale (`total = ₹1,000` / `100,000 paise`):**
- `initial_paid_paise = 40,000` (`₹400 UPI`), `original_credit_paise = 60,000` (`₹600`) -> `TX-1` ledger `credit` (`+60,000`).
- Subsequent Cash collection `₹200` (`20,000 paise`) -> `TX-2` ledger `payment` (`-20,000`); `credit_collected_paise = 20,000`, `outstanding_credit_paise = 40,000`.

### Outcome A (`outcome = "advance"`)
- Action: Reverses original credit (`TX-1_rev: credit_reversal -60,000`), preserves `TX-2` collection (`-20,000`), sets `credit_reversed_paise = 60,000`, `credit_retained_advance_paise = 20,000`, `credit_refunded_paise = 0`, `outstanding_credit_paise = 0`, `sale_advance_paise = 20,000`.
- Initial `₹400 UPI` refund starts as `SaleRefund(status="pending", audit_payment_id=None)`: `pending_refunds_paise = 40,000`, `completed_refunds_paise = 0`, `net_completed_payments_paise = 60,000`.
- Customer Statement: `[credit (+60,000), payment (-20,000), credit_reversal (-60,000)]` -> **`closing_balance_paise = -20,000` (`advance_paise = 20,000`)**.
- After confirming initial UPI refund: `completed_refunds_paise = 40,000`, `pending_refunds_paise = 0`, `net_completed_payments_paise = 20,000`.

### Outcome B (`outcome = "refund"`)
- Action: Reverses original credit (`credit_reversal -60,000`).
- Cash `₹200` collection refund processes immediately (`status="processed"`, `audit_payment_id` set, `credit_refunded_paise = 20,000`, `credit_retained_advance_paise = 0`, `sale_advance_paise = 0`, ledger emits `payment_reversal +20,000`).
- Initial `₹400 UPI` refund remains `pending` until confirmed (`pending_refunds_paise = 40,000`, `completed_refunds_paise = 20,000`, `net_completed_payments_paise = 40,000`).
- Customer Statement: `[credit (+60,000), payment (-20,000), credit_reversal (-60,000), payment_reversal (+20,000)]` -> **`closing_balance_paise = 0` (`outstanding_paise = 0`, `advance_paise = 0`)**.
- After confirming initial UPI refund: `net_completed_payments_paise = 0`.

---

## 8. Refund Lifecycle Implementation

- **Cash refunds:** Executed synchronously as `status="processed"` with negative `refund_audit` `SalePayment` row.
- **UPI/Card refunds:** Created with `status="pending"`, `audit_payment_id=None`. Never appear in `completed_refunds_paise` or `net_completed_payments_paise` until `/confirm` sets `processed`.
- **Capacity reservation:** `sum(processed) + sum(pending) + sum(failed) <= original payment amount_paise`. Cancelling a `pending`/`failed` refund sets `status="cancelled"` and frees refundable capacity so an operator can issue an alternative method (e.g., Cash fallback verified in `test_phase4_pos_billing.py`).
- **UPI Collection Cancellation under Outcome B:** Verified that an unconfirmed (`pending`) UPI collection refund keeps customer advance (`-₹500`) intact; only confirming (`processed`) reverses the collection ledger payment (`closing_balance_paise = 0`).

---

## 9. RBAC & Store Isolation

| Action | Allowed Roles | Verified Enforcement |
|---|---|---|
| Checkout (`POST /api/v1/sales`) | Owner, Manager, Cashier | Router + `sales_service` |
| Credit collection (`POST /api/v1/sales/{id}/payments`) | Owner, Manager, Cashier | Router + `sales_service` |
| Line / Bill discounts | Owner, Manager | Router + `sales_service` (`403` for Cashier) |
| Selling-price override | Owner only | Router + `sales_service` (`403` for Manager/Cashier; floor `< purchase_price` checked) |
| Sale reversal & Refund actions | Owner, Manager | Router (`403` for Cashier) + `sales_service` |

Cross-store access attempts for sales, receipts, refunds, products, customers, and households return `404`/`403` across store boundaries (`test_rbac_store_isolation_return_conditions_and_rollback`).

---

## 10. Frontend Components & Workflows

- **`BillingPage.jsx`:** Searchable active product grid (name, code, SKU, barcode, aliases), multi-line cart supporting repeated lines for the same product with combined stock check warning, role-gated line discount & selling price override inputs, subtotal readout, and voice seed handoff.
- **`CheckoutModal.jsx`:** Account mode (`Walk-in` / `Individual` / `Household`), household `purchased_by` & `paid_by` filtering based on member permissions, role-gated bill discount, quick-fill buttons + multi-row split payment allocator (`Cash`/`UPI`/`Card`), live remaining credit / error display, idempotency key.
- **`SaleHistoryPage.jsx`:** Search & status/payment/date filters, paginated table showing bill #, account, total, paid, outstanding/advance balance, status badge, and Detail/Receipt links.
- **`SaleDetailView.jsx`:** Four summary tiles (`Bill Total`, `Outstanding Credit` with 5-field breakdown, `Customer Advance`, `Net Completed Money` with **explicit Pending Refunds exclusion readout**), inline credit collection form, billed items table, payments audit table showing `available_refundable`, and Refunds Lifecycle table with distinct `pending`/`processed`/`failed`/`cancelled` badges and `Confirm`/`Fail`/`Retry`/`Cancel` buttons.
- **`RefundModal.jsx`:** Mode `"reverse"` (Outcome A vs Outcome B radios, collection method override, per-item return condition selector requiring reason on `damaged`/`expired`) and Mode `"refund"` (selecting refundable payment, amount, method, reason).
- **`ReceiptView.jsx`:** Clean thermal/print-friendly layout displaying store header/GSTIN/UPI, bill attribution, itemized snapshot table, completed payment breakdown (excluding pending refunds), and print trigger.

---

## 11. Voice / NLU Integration

- `backend/app/services/voice_service.py` + `backend/app/routers/ledger.py` interpret sales commands in **English**, **Hindi** (Devanagari + Hinglish), and **Telugu** (Telugu script + Tenglish) when billing cues or product + sale verb/payment cues match.
- Produces `SaleDraft` (`action: "sale_draft"`, `requires_confirmation: True`) resolving customers, household members, products (including regional aliases), units, and split/credit payments strictly against the active store's DB.
- Ambiguous customer/product aliases return `clarify`; insufficient stock returns `clarify`; `"credit"` is rejected as a payment method cleanly (`clarify`).
- **Safety guarantee:** `App.jsx` renders `SaleReviewCard` (`data-testid="sale-review-card"`) with editable item quantities, "Edit in Billing" handoff, Cancel, and Confirm & Save. Neither `/api/v1/interpret` nor `SaleReviewCard` ever auto-commits `POST /api/v1/sales` without explicit confirmation (verified in both backend tests and Vitest `phase4.billing.test.jsx`).

---

## 12. Backend Test Commands & Actual Results

All ran from `c:\Users\karth\Downloads\bolhisab\backend` after final edits:

1. **Ruff Lint**
   - Command: `python -m ruff check app alembic/versions/0005_phase4_pos_billing.py tests/test_phase4_pos_billing.py`
   - Result: **`All checks passed!`** (exit code `0`)
2. **Mypy Typecheck**
   - Command: `python -m mypy app`
   - Result: **`Success: no issues found in 63 source files`** (exit code `0`)
3. **Complete Backend Pytest Suite (Phases 1–4)**
   - Command: `python -m pytest tests/ -p no:asyncio --tb=short`
   - Result: **`86 passed, 7 warnings in 146.65s`** (`0 failed`, `0 skipped`).
   - Note: `tests/test_phase4_pos_billing.py` contributes 9 comprehensive end-to-end test functions covering: checkout methods/split/household/stock aggregation, exact ₹1,000 Outcomes A & B reconciliation, refund lifecycle/fail/retry/cancel/cash fallback/UPI collection cancel, RBAC/return condition pairs/rollback/cross-store isolation, `create_sale` idempotency replay/conflict/over-collection, SQLite `BEGIN IMMEDIATE` multi-threaded concurrency overselling protection, 0004->0005->0004->0005 migration preservation, and multilingual text NLU `sale_draft` safety.

---

## 13. Frontend Test Commands & Actual Results

All ran from `c:\Users\karth\Downloads\bolhisab\frontend` using Node `v24.15.0` (`C:\Users\karth\AppData\Roaming\nvm\v24.15.0`) after final CSS/frontend edits:

1. **ESLint**
   - Command: `npm run lint`
   - Result: **`0 errors, 0 warnings`** (exit code `0`)
2. **Vitest Unit & Component Suite**
   - Command: `npm test -- --run`
   - Result: **`Test Files 11 passed (11), Tests 111 passed (111)`** (`6.46s`), including 4 new tests in `src/__tests__/phase4.billing.test.jsx` (`creates split household sale with repeated lines`, `collects credit, confirms refund, renders receipt, validates RefundModal damaged reason`, `requires confirmation before voice sale_draft checkout`, and `hides owner/manager controls from cashiers`).
3. **Production Vite Build**
   - Command: `npm run build`
   - Result: **`built in 872ms`** (`dist/index.html`, CSS `29.51 kB`, JS `546.01 kB`).
4. **Mocked Playwright E2E Regressions**
   - Command: `npx playwright test e2e/layout.spec.js e2e/phase1-flows.spec.js e2e/phase2-flows.spec.js --workers=1` (against `vite preview`)
   - Result: **`11 passed (7.1s)`** (verified desktop/tablet/mobile layout with new sidebar scroll/spacing rules + Phase 1.1 & Phase 2 E2E flows). Note: `e2e/probe-buttons.spec.js` is an unauthenticated screenshot probe helper and was excluded from regression execution.

---

## 14. Live Full-Stack Test Evidence

- Runner: `run_live_e2e.ps1` -> runs `alembic upgrade head` on a temporary SQLite DB, starts `uvicorn app.main:app` on `127.0.0.1:8011`, starts `vite` dev server (proxying `/api` and `/health`) on `127.0.0.1:4174`, executes Playwright Chromium (`npx playwright test e2e-live/phase4-live.spec.js --config=playwright.live.config.js`) with **zero mocked routes**, then tears down servers and temp DB.
- Result after final edit: **`1 passed (6.1s)`** — verified end-to-end in real browser:
  1. Register owner & seed Basmati Rice (`10 kg`), Customer (`Ramesh Kumar`), Household (`Ramesh Family`), Purchaser (`Ravi`), Payer (`Priya`).
  2. Browser login (`Live Kirana Mart`) -> Checkout `5 kg` Rice (`₹1,000`: `₹400` UPI + `₹600` Credit on Household purchased by Ravi) -> stock deducted `10 -> 5` -> Ramesh ledger `60,000 paise` (`₹600`).
  3. Collect `₹200` Cash credit (paid by Priya) -> browser `page.reload()` confirms persisted `Credit: ₹600 · Collected: ₹200`.
  4. Outcome B reversal (`outcome="refund"`) -> pending `₹400` UPI refund displayed -> UI `Confirm` updates pending readout to `₹0` -> stock restored `5 -> 10` -> Ramesh final balance `0 paise`.
  5. Second sale (`5 kg`) + `₹200` collection -> Outcome A reversal (`outcome="advance"`) + `Cancel` pending UPI refund -> reload confirms `credit_retained_advance = ₹200` and Ramesh customer ledger `balance_paise = -20000` (`advance_paise = 20000`).

---

## 15. Migration Upgrade / Downgrade Evidence

Verified in `test_alembic_upgrade_from_0004_preserves_data_and_downgrade_works`:
- Seeded real SQLite DB at revision `0004_phase3_catalogue_inventory` containing legacy Store, Unit (`pcs`), Customer (`Ramesh`), Product (`Soap`, `12000` stock milli), and Transaction (`TX-000001`, `25000 paise`).
- Upgraded `0004_phase3_catalogue_inventory -> 0005_phase4_pos_billing`: verified tables (`sales`, `sale_items`, `payments`, `sale_refunds`), `stock_movements.return_condition`, all 5 credit columns, absence of `credit_paise`, and complete preservation of seeded rows.
- Downgraded `0005_phase4_pos_billing -> 0004_phase3_catalogue_inventory`: cleanly dropped Phase 4 tables & column using `batch_alter_table`, preserved seeded data, and cleanly re-upgraded `0004 -> 0005`.

---

## 16. Known Limitations & Unverified Areas

1. **PostgreSQL runtime execution & locking (`FOR UPDATE NOWAIT`) unverified locally:** Code paths and dialect guards exist, but no local PostgreSQL server was running in this environment to execute runtime concurrency or Alembic checks against Postgres.
2. **External Payment Gateway integration deferred:** Refunds follow operator-driven confirmation/failure/retry/cancellation; live Razorpay/Paytm/bank gateway webhooks are out of scope for Phase 4.
3. **Partial returns deferred to Phase 5:** Reversals operate on full sales only.
4. **Cloud speech-to-text / text-to-speech:** Phase 4 voice billing is verified via `/api/v1/interpret` text NLU; browser/cloud audio STT & regional TTS upgrades belong to Phase 7.
5. **Windows Node version for Vite/Vitest:** Host default Node (`v20.9.0`) cannot run Vite 8 / Vitest 5 (`node:util.styleText` missing); tests require Node `v24.15.0` (note `nvm/v22.12.0` fails on missing `zlib.createZstdDecompress`).

---

## 17. Deviations from the Approved Plan (with Reasons)

1. **Non-circular FK between `payments` and `sale_refunds` (`sale_refunds.audit_payment_id` only):** Approved and documented in `PHASE_4_IMPLEMENTATION_PLAN.md` so SQLite/PostgreSQL DDL and Alembic downgrade drop cleanly without foreign-key dependency cycles.
2. **Scoped desktop sidebar padding/scroll (`@media(min-width:761px)`) in `frontend/src/style.css`:** Added after Phase 4 nav expansion (`POS Billing`, `Sales history`) pushed `Sign out` below `720px` desktop viewport height while preserving `375px` mobile collapse layout (`layout.spec.js`).
3. **`frontend/src/api.js` `parseInterpret` & `BillingPage.jsx` customer query:** Updated `parseInterpret` to accept `"sale_draft"` and switched `BillingPage` from unpaginated `getCustomers()` to `searchCustomers({ status: "active", page: 1, pageSize: 200 })` so API shape contracts match backend routes cleanly.

---

## 18. Final Completion Checklist

- [x] Migration `0005_phase4_pos_billing.py` upgrade/downgrade verified on SQLite with existing data intact.
- [x] `Sale`, `SaleItem`, `SalePayment`, `SaleRefund`, and `StockMovement.return_condition` implemented with integer paise and milli-units.
- [x] Approved 5-field credit model implemented (`credit_paise` absent).
- [x] Repeated cart lines aggregated before stock validation; SQLite `BEGIN IMMEDIATE` concurrency verified.
- [x] Exact ₹1,000 Outcome A & Outcome B numerical reconciliation tests pass.
- [x] Pending/processed/failed/cancelled refund lifecycle, capacity reservation, and cash fallback verified.
- [x] RBAC enforced across router + service + frontend (`owner`/`manager`/`cashier`).
- [x] Cross-store isolation verified.
- [x] All 6 frontend components wired into `App.jsx` + i18n + printable receipt styles.
- [x] Voice `sale_draft` interpreter + `SaleReviewCard` confirmation flow verified without auto-checkout.
- [x] Backend suite (`86 passed`), frontend Vitest (`111 passed`), production build, mocked Playwright (`11 passed`), live full-stack Playwright (`1 passed`), and `README.md` updated.
- [x] Stopped cleanly at Phase 4 completion boundary — awaiting independent review and explicit approval before Phase 5.
