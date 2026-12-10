# PHASE 4.1 VERIFICATION REPORT
**BolHisab — Independent Implementation Audit & Verification (POS Billing & Sales Management)**

*Audit Date: 2026-12-10*  
*Baseline Documents Audited Against:*
- `PHASE_4_IMPLEMENTATION_PLAN.md` (note: referenced as `(3)` in prompt; synchronized revised version on disk)
- `PHASE_4_PLAN_REVIEW_REPORT.md` (synchronized revised version on disk)
- `PHASE_4_IMPLEMENTATION_REPORT.md`

---

## 1. Executive Summary

An independent source-code, accounting, database, RBAC, voice-safety, frontend, and test audit of Phase 4 (**POS Billing and Sales Management**) was conducted without assuming prior claims in `PHASE_4_IMPLEMENTATION_REPORT.md`.

During initial inspection and expanded audit testing, **6 genuine defects** were discovered across backend services and frontend components — **3 HIGH** and **3 MEDIUM** (including `SaleHistoryPage` displaying `₹NaN` in the `Paid` column, `App.jsx` locking the voice command bar in `"Working…"` after any `sale_draft`, missing service-layer RBAC on `reverse_sale`/`refund_*`, double-counting `credit_retained_advance_paise` across re-issue + cancel cycles, `_acquire_write_lock` silently ignoring `"within a transaction"`, and `InventoryPage` omitting `sale_stock_out`/`sale_reversal_stock_in` filter options alongside stale movement names in `README.md` and `PHASE_4_IMPLEMENTATION_REPORT.md`).

All confirmed **HIGH** and **functional MEDIUM** defects in Phase 4 were fixed cleanly within the approved accounting design and verified with dedicated backend regression tests ([test_phase4_1_audit.py](file:///c:/Users/karth/Downloads/bolhisab/backend/tests/test_phase4_1_audit.py)), updated Vitest tests ([phase4.billing.test.jsx](file:///c:/Users/karth/Downloads/bolhisab/frontend/src/__tests__/phase4.billing.test.jsx)), mocked Playwright regressions, and a live full-stack Playwright E2E run against a real FastAPI server and migrated SQLite database.

Two pre-existing / environment limitations remain documented honestly: (1) **PostgreSQL runtime execution (`FOR UPDATE NOWAIT`) is unverified locally** (no local PostgreSQL server available), and (2) an unrelated pre-existing Round 3 randomized Hypothesis test (`tests/test_interpreter_properties.py::test_property_8_no_fabricated_customer_names`) failed on generated input `['Mohan', 'to', 'Mohan', '500', 'bought']`.

**Final Audit Verdict:** **CONDITIONAL PASS — No critical/high defects, but listed medium risks remain.**

---

## 2. Audit Scope & Files Inspected

### Backend Files Inspected
- `backend/alembic/versions/0005_phase4_pos_billing.py`
- `backend/app/core/database.py`
- `backend/app/core/dependencies.py`
- `backend/app/models/sales.py`, `backend/app/models/inventory.py`
- `backend/app/schemas/sales.py`, `backend/app/schemas/inventory.py`
- `backend/app/repositories/sales_repo.py`, `backend/app/repositories/inventory_repo.py`
- `backend/app/services/sales_service.py`, `backend/app/services/ledger_service.py`, `backend/app/services/inventory_service.py`, `backend/app/services/voice_service.py`
- `backend/app/routers/sales.py`, `backend/app/routers/ledger.py`, `backend/app/main.py`
- `backend/tests/test_phase4_pos_billing.py`, `backend/tests/test_interpreter_properties.py`

### Frontend Files Inspected
- `frontend/src/App.jsx`, `frontend/src/api.js`, `frontend/src/reviewMachine.js`, `frontend/src/style.css`
- `frontend/src/components/BillingPage.jsx`, `CheckoutModal.jsx`, `SaleHistoryPage.jsx`, `SaleDetailView.jsx`, `ReceiptView.jsx`, `RefundModal.jsx`, `InventoryPage.jsx`, `AuthScreen.jsx`
- `frontend/src/__tests__/phase4.billing.test.jsx`
- `frontend/e2e/phase1-flows.spec.js`, `frontend/e2e/layout.spec.js`, `frontend/e2e-live/phase4-live.spec.js`

---

## 3. Git Status & Changes Discovered

Inspected via `git status`:
- Branch: `round3-stabilisation`.
- Prior Phase 1–4 working-tree modifications (`README.md`, `App.jsx`, `api.js`, `style.css`, `main.py`, `requirements.txt`, etc.) and untracked Phase 1–4 modules (`backend/app/models/`, `repositories/`, `routers/`, `services/`, `alembic/`, `frontend/src/components/`, `e2e-live/`, design & phase reports) were all preserved intact.
- Initial `git status` matched the implementation baseline prior to Phase 4.1 fixes; Phase 4.1 added `backend/tests/test_phase4_1_audit.py`, `PHASE_4_1_VERIFICATION_REPORT.md`, and surgical fixes in backend/frontend files detailed in Section 13.

---

## 4. Findings Classified by Severity

### Critical Findings
None remaining. (Note: `SaleHistoryPage` `₹NaN` and `App.jsx` `"Working…"` voice lock were classified **HIGH** below and fixed.)

### High Findings (All Fixed & Verified)

#### FINDING-H1: Missing Service-Layer RBAC Enforcement on Reversal & Refund Operations
- **Location:** `backend/app/services/sales_service.py` — `reverse_sale`, `refund_sale_payment`, `confirm_sale_refund`, `fail_sale_refund`, `retry_sale_refund`, `cancel_sale_refund`; callers in `backend/app/routers/sales.py`.
- **Reproduction:** Call `sales_service.reverse_sale(...)` or `sales_service.refund_sale_payment(...)` directly in Python without passing an HTTP route through `require_roles("owner", "manager")`.
- **Expected Behavior:** Service layer must enforce `owner`/`manager` role checks identically to router dependencies (`PermissionDeniedError`), preventing bypass via direct service invocation.
- **Actual Behavior (Before Fix):** Only `create_sale()` accepted and checked `role`. All 6 reversal/refund methods accepted no `role` parameter and performed mutations unconditionally.
- **Business Impact:** Any internal caller, CLI job, or future endpoint reusing `sales_service` without explicit router RBAC could let cashiers reverse sales or confirm/cancel refunds.
- **Correction Applied:** Added `role: str = ""` + `_require_service_role(role, ...)` across `collect_sale_credit` (`owner`/`manager`/`cashier`), `reverse_sale`, `refund_sale_payment`, `confirm_sale_refund`, `fail_sale_refund`, `retry_sale_refund`, and `cancel_sale_refund` (`owner`/`manager`); passed `role=ctx.role` from all endpoints in `routers/sales.py`.

#### FINDING-H2: `credit_retained_advance_paise` Double-Counted on Re-Issued + Cancelled Collection Refunds
- **Location:** `backend/app/services/sales_service.py` — `cancel_sale_refund` (lines 1522–1528) and `refund_sale_payment` (lines 1353–1363).
- **Reproduction:**
  1. Reverse a `₹1,000` sale (with `₹200` UPI collection) under `outcome="refund"` -> pending collection refund `R1` (`credit_retained_advance_paise = 0`).
  2. Cancel `R1` -> `credit_retained_advance_paise` becomes `20,000`.
  3. Initiate replacement UPI refund `R2` (`20,000`, `pending`) via `POST /api/v1/sales/{id}/refund`.
  4. Cancel `R2` -> `cancel_sale_refund` executes `credit_retained_advance_paise += 20,000` a second time.
- **Expected Behavior:** Invariant `credit_retained_advance_paise + credit_refunded_paise <= credit_collected_paise` holds (`credit_retained_advance_paise == 20,000`).
- **Actual Behavior (Before Fix):** `credit_retained_advance_paise` became `40,000` (`₹400` retained advance on a `₹200` collection).
- **Business Impact:** Corrupted the five-field retained-advance accounting column on repeated UPI refund fallback/cancel flows.
- **Correction Applied:** `refund_sale_payment` now decrements `credit_retained_advance_paise` when moving a previously retained collection back into a `pending` non-cash refund, and `cancel_sale_refund` caps retained advance at `max(0, credit_collected_paise - credit_refunded_paise)`.

#### FINDING-H3: `SaleHistoryPage` Displayed `Paid: ₹NaN` & `App.jsx` Locked Voice Input After Any `sale_draft`
- **Location:**
  - `backend/app/services/sales_service.py` (`_serialize_sale_list_row`) & `frontend/src/components/SaleHistoryPage.jsx` (line 195).
  - `frontend/src/App.jsx` (`submitCommand` line 262 and `confirmSaleDraft` line 470).
- **Reproduction:**
  1. Open `/sales` against real backend list API (`GET /api/v1/sales`): `_serialize_sale_list_row` returned `credit_refunded_paise` but omitted `credit_refunded`, so `row.initial_paid + row.credit_collected - row.credit_refunded` evaluated to `NaN` (`₹NaN`).
  2. Enter a voice billing command (`"Ravi bought 2 kg rice"`) -> `submitCommand` dispatched `CANCEL` from `STATUS.INTERPRETING` -> `reviewReducer` ignored `CANCEL` outside `STATUS.REVIEWING`, leaving `flow.status = STATUS.INTERPRETING` (`"Working…"`, `Process command` button permanently disabled). Confirming `sale_draft` also referenced `created.sale_number` (`undefined`) instead of `created.reference_id`.
- **Expected Behavior:** `/sales` renders exact completed money paid without `NaN`; `SaleReviewCard` returns the voice command bar to `Idle` and reports `SAL-XXXXXX` cleanly after confirmation.
- **Business Impact:** Major UI failure on the live Sales History table and broken subsequent voice commands after any POS voice draft.
- **Correction Applied:** Added batch `net_completed_payments` + missing float fields (`credit_reversed`, `credit_retained_advance`, `credit_refunded`) in `sales_repo.list_sales` / `_serialize_sale_list_row` and updated `SaleHistoryPage.jsx`. Switched `App.jsx` `sale_draft` dispatch to `INTERPRET_ERR` (returning reducer to `Idle`), fixed `created.reference_id`, added synchronous `saleInFlight` / `checkoutInFlight` refs, and added overpaid guard in `SaleReviewCard`.

#### FINDING-H4 (Resolved Defect): Silent SQLite Lock Fallback in `_acquire_write_lock`
- **Location:** `backend/app/services/sales_service.py` (`_acquire_write_lock`, lines 79–91).
- **Finding:** `_acquire_write_lock` caught `OperationalError("within a transaction")` and returned silently without guaranteeing `BEGIN IMMEDIATE` serialization, and didn't flush/close clean `db.in_transaction()` read transactions first.
- **Correction Applied:** Close any open session transaction via `if db.dirty or db.new or db.deleted or db.in_transaction(): db.commit()` and execute `BEGIN IMMEDIATE` directly without silently ignoring `OperationalError`.

### Medium Findings

#### FINDING-M1 (Fixed): Stock Movement History Filter & Docs Naming Discrepancy (`sale_out` vs `sale_stock_out`)
- **Location:** `frontend/src/components/InventoryPage.jsx` (lines 331–342), `README.md`, and `PHASE_4_IMPLEMENTATION_REPORT.md` (§§5, 18).
- **Finding (Audit §6):** Inspected code confirms `sales_service.py` uses **`sale_stock_out`** (line 766) and **`sale_reversal_stock_in`** (line 1143, paired with `damaged_stock` / `lost_stock` / `stock_adjustment_out`), **matching `PHASE_4_IMPLEMENTATION_PLAN.md`**. However, `PHASE_4_IMPLEMENTATION_REPORT.md` and `README.md` misstated these as `sale_out`, `sale_return_restock`, `sale_return_damage`, etc., and `InventoryPage.jsx` omitted `sale_stock_out` and `sale_reversal_stock_in` from its filter `<select>`.
- **Correction Applied:** Added `sale_stock_out` and `sale_reversal_stock_in` options in `InventoryPage.jsx` and corrected `README.md`.

#### FINDING-M2 (Open / Environment): Pre-Existing Round 3 Randomized Hypothesis Failure in `test_interpreter_properties.py`
- **Location:** `backend/tests/test_interpreter_properties.py::test_property_8_no_fabricated_customer_names`.
- **Reproduction:** Observed during full pytest run with random seed hitting `words=['Mohan', 'to', 'Mohan', '500', 'bought']`.
- **Cause:** Pre-existing `_extract_new_name` filler-word stripping drops `'to'` between two occurrences of `'Mohan'`, producing `'Mohan Mohan'`, which does not appear verbatim in `'Mohan to Mohan 500 bought'`. Not caused by Phase 4 POS billing, but observed in full regression run (`88 passed, 1 failed`).
- **Recommendation:** Fix `_extract_new_name` contiguous-span extraction in a dedicated pre-Phase-5 cleanup patch without altering Phase 4 scope.

#### FINDING-M3 (Open / Design Limitation): PostgreSQL Runtime Concurrency Unverified Locally
- **Location:** `sales_repo.py` (`with_for_update(nowait=True)`), `0005_phase4_pos_billing.py`.
- **Finding:** PostgreSQL row locking and DDL syntax were audited by inspection only; no PostgreSQL instance is running locally.
- **Recommendation:** Run pytest + Alembic migration against PostgreSQL in CI or staging prior to cloud production deployment.

### Low Findings
- **FINDING-L1:** Alternate-unit selling price quantization in `sales_service.create_sale` (line 659) rounds `selling_price_paise * base_milli / qty_milli` to integer paise per unit (`unit_selling_price_paise`); sub-paise unit rates (e.g., 1 gram of ₹15/kg = 1.5 paise/g) round at per-unit granularity because `sale_items.unit_selling_price_paise` stores integer paise.
- **FINDING-L2:** Windows host requires Node `>=22` (`v24.15.0` verified) for Vitest 5 / Vite 8 (`v20.9.0` lacks `node:util.styleText`; `v22.12.0` fails on `zlib.createZstdDecompress`), and `frontend/e2e/probe-buttons.spec.js` remains an ad-hoc screenshot probe helper that blocks `npm run e2e` if not excluded.

---

## 5. Financial Accounting Verification

Verified directly in `sales_service.py`, `ledger_service.py`, `test_phase4_pos_billing.py`, and `test_phase4_1_audit.py`:
- All money arithmetic uses integer paise and `Decimal` quantization (`to_paise`, `calculate_line_cost_paise`).
- All 5 approved credit fields (`original_credit_paise`, `credit_collected_paise`, `credit_reversed_paise`, `credit_retained_advance_paise`, `credit_refunded_paise`) and derived `net_credit_position_paise`, `outstanding_credit_paise`, `sale_advance_paise` reconcile strictly with `transactions` / `ledger_entries` (`balance_paise_for`, `household_statement`).
- **Tested scenarios (10/10):** Full cash, full UPI, full card, split payment, full credit, partial credit collection, multiple credit collections, over-collection rejection (`422`), duplicate collection idempotency replay & `409` mismatch, and individual + household ledger balance reconciliation (`test_phase4_pos_billing.py` & `test_phase4_1_audit.py`).
- **No double-counting:** `initial` payments stay off customer ledger; `credit` posts `kind="credit"`; `collection` posts `kind="payment"` linked via `ledger_transaction_id`.

---

## 6. Reversal & Refund Verification

Verified in `sales_service.py`, `test_phase4_pos_billing.py`, `test_phase4_1_audit.py`, and `phase4-live.spec.js`:
- **Outcome A (`advance`):** Reverses original credit (`credit_reversal`), preserves collection ledger transactions intact, records `credit_retained_advance_paise`, and leaves customer advance intact (`₹200` advance in exact ₹1,000 test).
- **Outcome B (`refund`):** Reverses original credit (`credit_reversal`); Cash collection refund processes immediately (`status="processed"`, negative `refund_audit`, `payment_reversal`); UPI/Card collection refunds stay `pending` without `refund_audit` or ledger reversal until `/confirm`.
- **All 13 refund checks verified:** Cash immediate refund, UPI pending -> confirm, Card pending -> confirm (`test_phase4_1_audit.py`), pending refund cancellation, `failed -> retry -> pending`, `failed -> cancelled`, duplicate confirm (`409`), **concurrent multi-threaded confirm (`threading.Barrier(2)` -> strictly 1 `ok` & 1 `RefundStateConflict`)**, duplicate refund idempotency replay/`409`, capacity reservation across `pending`+`failed`+`processed`, capacity release on cancellation, refunds after reversal + cash fallback, and customer advance preservation while UPI refund is pending or cancelled.

---

## 7. Inventory Reconciliation Verification

- Checked `sales_service.py` + `inventory_repo.py` + `inventory_service.py`:
  - Checkout creates `movement_type="sale_stock_out"`, `direction="out"`, aggregating repeated cart lines via `defaultdict(int)` before checking `sum_product_movements_milli`.
  - Fractional quantities (e.g., `500 g` + `2.5 kg` = `3.0 kg`) accurately deduct base milli-units.
  - Concurrent SQLite checkouts (`threading.Barrier(2)` asking 3+3 against 4 available -> strictly `[201, 422]`, 1 unit left).
  - Mid-sale exception rolls back all `Sale`, `SaleItem`, `SalePayment`, `StockMovement`, and `Product.current_stock_milli` changes cleanly.
  - Reversal creates `sale_reversal_stock_in` (`+qty`); `damaged`/`expired`/`sample` pair `+qty` with `-qty` (`damaged_stock` / `lost_stock` / `stock_adjustment_out`) so sellable `current_stock_milli` never inflates.
  - `inventory_service.reconcile_product_stock(db, store_id=..., product_id=...)` verified `reconciled == True`.
- **Resolved Discrepancy (`sale_out` vs `sale_stock_out`):** Confirmed backend uses `sale_stock_out` and `sale_reversal_stock_in` per approved plan; corrected `InventoryPage.jsx` filter dropdown and `README.md`.

---

## 8. Database & Migration Verification

- Inspected `database.py`, `dependencies.py`, and `0005_phase4_pos_billing.py`.
- Empirical check confirmed SQLAlchemy 2.0 SQLite `BEGIN IMMEDIATE` succeeds cleanly after auth `SELECT`s and runs **before** product stock reads (`test_sqlite_begin_immediate_executes_after_auth_and_before_stock_recheck`).
- Partial unique indexes (`ux_sales_store_idem`, `ux_payments_sale_idem`, `ux_sale_refunds_store_idem`, `ux_sale_refunds_audit_payment`) and non-circular FKs enforced at DB level.
- `test_alembic_upgrade_from_0004_preserves_data_and_downgrade_works` verified `0004 -> 0005` preserving legacy stores/units/customers/products/transactions, verified clean `0005 -> 0004` downgrade, and clean `0004 -> 0005` re-upgrade.

---

## 9. RBAC & Store Isolation Verification

- Both FastAPI router (`require_roles`) and `sales_service` (`_require_service_role`) now enforce:
  - `owner`: checkout, collection, discounts, price override (`>= purchase_price`), reversal, all refund actions.
  - `manager`: checkout, collection, discounts, reversal, all refund actions; **403** on price override.
  - `cashier`: checkout, collection only; **403** on discounts, price override, reversal, and refund actions (verified both via HTTP API and direct Python service calls in `test_phase4_1_audit.py`).
- Cross-store ID substitution attempts (Store B billing Store A product, viewing Store A sale/receipt, collecting, or reversing Store A sale) return **404** (`test_phase4_pos_billing.py`).

---

## 10. Voice Confirmation Safety Verification

- Audited `voice_service.py`, `routers/ledger.py`, `api.js`, `App.jsx` (`SaleReviewCard`), and `reviewMachine.js`.
- Verified English, Hindi, and Telugu billing commands return `action: "sale_draft"`, `requires_confirmation: True` without saving to DB or deducting stock.
- Ambiguous products/customers, insufficient stock, and `"credit"` as a payment method return `clarify`.
- Fixed `App.jsx` `submitCommand` (`INTERPRET_ERR` resets `reviewReducer` cleanly back to `Idle`), `confirmSaleDraft` (`created.reference_id` + synchronous `saleInFlight` double-click ref), and `SaleReviewCard` overpaid guard; verified edit qty -> submit, double-click -> single `POST`, overpaid disable, cancel -> zero `POST`, and existing `transaction`/`inventory_draft` voice commands intact.

---

## 11. Frontend Verification

- Inspected all 6 Phase 4 components plus `InventoryPage.jsx` and `App.jsx`:
  - Fixed `SaleHistoryPage.jsx` `Paid` column (`₹NaN` bug resolved via `net_completed_payments`).
  - Verified `BillingPage` + `CheckoutModal` repeated lines, household purchaser/payer filtering, split payments, and synchronous double-submit lock.
  - Verified `SaleDetailView` distinguishes Outstanding Credit, Customer Advance, Completed Refunds, and **Pending Refunds (excluded)** clearly, with role-gated actions (`cashier` controls hidden).
  - Verified `RefundModal` requires reasons on `damaged`/`expired` returns and supports Outcome `advance` vs `refund`.
  - Verified `ReceiptView` renders store GSTIN/UPI, itemized snapshot, and completed payments.
  - Verified desktop (`1440px`), tablet (`768px`), and mobile (`375px`) responsive layouts via Playwright.

---

## 12. Exact Test Commands & Actual Results

All commands below were executed **after the final code fixes**:

| Check | Command | Exit Code | Actual Result |
|---|---|---|---|
| **Backend Ruff** | `cd backend; python -m ruff check app alembic/versions/0005_phase4_pos_billing.py tests/test_phase4_pos_billing.py tests/test_phase4_1_audit.py` | `0` | **`All checks passed!`** |
| **Backend Mypy** | `cd backend; python -m mypy app` | `0` | **`Success: no issues found in 63 source files`** |
| **Phase 4 + 4.1 Pytest** | `cd backend; python -m pytest tests/test_phase4_pos_billing.py tests/test_phase4_1_audit.py -p no:asyncio -v` | `0` | **`12 passed, 7 warnings in 19.34s`** |
| **Full Backend Pytest** | `cd backend; python -m pytest tests/ -p no:asyncio --tb=short` | `1` | **`88 passed, 1 failed, 7 warnings in 163.33s`** — failure is pre-existing Round 3 `test_interpreter_properties.py::test_property_8_no_fabricated_customer_names` on Hypothesis seed `['Mohan', 'to', 'Mohan', '500', 'bought']`. Every Phase 1–4.1 test passed (`88/88` excluding that Round 3 flake). |
| **Frontend ESLint** | `cd frontend; npm run lint` (Node `v24.15.0`) | `0` | **`0 errors, 0 warnings`** |
| **Frontend Vitest** | `cd frontend; npm test -- --run` (Node `v24.15.0`) | `0` | **`Test Files 11 passed (11), Tests 112 passed (112)`** (`11.00s`) |
| **Frontend Build** | `cd frontend; npm run build` (Node `v24.15.0`) | `0` | **`built in 1.28s`** |
| **Playwright Mocked E2E** | `npx playwright test e2e/layout.spec.js e2e/phase1-flows.spec.js e2e/phase2-flows.spec.js --workers=1` | `0` | **`11 passed (9.8s)`** (`probe-buttons.spec.js` excluded) |
| **Playwright Live E2E** | `run_live_e2e.ps1` -> `npx playwright test e2e-live/phase4-live.spec.js --config=playwright.live.config.js` | `0` | **`1 passed (8.8s)`** (real FastAPI + real Vite + migrated SQLite temp DB; verified `SaleHistoryPage` `Paid = 400`, no `NaN`, stock `10->5->10`, collection across reload, Outcomes B & A, confirm & cancel refunds) |

---

## 13. Defects Fixed & Regression Tests Added

### Code Fixes
1. `backend/app/services/sales_service.py` & `backend/app/routers/sales.py`: added service-layer RBAC (`_require_service_role`), removed silent `"within a transaction"` swallow in `_acquire_write_lock` (closing clean open txns first), fixed double-counted `credit_retained_advance_paise` across re-issue + cancel cycles, added float/net fields to `_serialize_sale_list_row`.
2. `backend/app/repositories/sales_repo.py`: added batch `net_completed_payments_paise` aggregation per page in `list_sales`.
3. `frontend/src/App.jsx`: fixed `sale_draft` state-machine transition (`INTERPRET_ERR`), `created.reference_id` toast notice, synchronous `saleInFlight` double-click guard, and `SaleReviewCard` overpaid guard.
4. `frontend/src/components/BillingPage.jsx`: added synchronous `checkoutInFlight` double-submit guard.
5. `frontend/src/components/SaleHistoryPage.jsx`: used `row.net_completed_payments` with safe fallback so `Paid` never renders `₹NaN`.
6. `frontend/src/components/InventoryPage.jsx` & `README.md`: added `sale_stock_out` and `sale_reversal_stock_in` movement filter options and fixed movement type names in README.

### Regression Tests Added
- `backend/tests/test_phase4_1_audit.py`:
  1. `test_service_layer_rbac_cannot_be_bypassed_directly`
  2. `test_reissued_collection_refund_cancel_does_not_double_count_retained_advance`
  3. `test_concurrent_refund_confirmation_card_lifecycle_and_reconciliation` (also covers card pending/fail/cancel capacity, partial collection replay/`409`, `net_completed_payments` list field, household ledger reconciliation, `sale_stock_out` movement, and `reconcile_product_stock`)
- Updated `frontend/src/__tests__/phase4.billing.test.jsx`:
  - Expanded voice `SaleReviewCard` test (edit quantity -> overpaid block -> valid submit -> double-click guard -> `SAL-000002` toast -> cancel flow never saves -> follow-up command succeeds cleanly).
  - Added `renders SaleHistoryPage Paid column without NaN using net_completed_payments`.
- Updated `frontend/e2e-live/phase4-live.spec.js`: added live DOM verification that `SaleHistoryPage` `Paid` column renders `400` without `NaN`.

---

## 14. Remaining Risks & Limitations

1. **PostgreSQL concurrency & locking untested at runtime.**
2. **Pre-existing Round 3 `test_interpreter_properties.py` randomized Hypothesis edge case (`'Mohan to Mohan 500 bought'`) remains open.**
3. **Alternate-unit sub-paise rate quantization (`FINDING-L1`)** when selling fractional base-ratio quantities at odd prices.
4. **Deferred capabilities:** Partial item returns (Phase 5), external payment gateway webhooks, and cloud multilingual STT/TTS (Phase 7).

---

## 15. PostgreSQL Verification Status

**UNVERIFIED AT RUNTIME.** No local PostgreSQL server is installed or running in this environment. Dialect branching (`db.get_bind().dialect.name == "postgresql"`, `with_for_update(nowait=True)`, and PostgreSQL partial-index DDL in `0005_phase4_pos_billing.py`) was inspected by static analysis and `mypy`, not executed against PostgreSQL.

---

## 16. Final Recommendation

Address `FINDING-M2` (`_extract_new_name` contiguous-span handling) in a minor hygiene commit and run the Alembic + pytest concurrency suite against PostgreSQL in CI/staging before production rollout. Phase 4 POS billing logic, accounting invariants, RBAC, voice confirmation safety, and UI integration are solid and ready for Phase 5 authorization.

**Status:** **CONDITIONAL PASS — No critical/high defects, but listed medium risks remain.**
