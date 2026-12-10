# BolHisab — Phase 5 Implementation Report: Partial Returns

**Date:** 2026-12-10  
**Branch:** `round3-stabilisation`  
**Authoritative Specifications:** `PHASE_5_PARTIAL_RETURNS_PLAN.md`, `PHASE_5_PLAN_REVIEW_REPORT.md`  
**Status:** Implemented, Hardened (Phase 5.1), and Verified (SQLite + Full-Stack Live E2E); Awaiting Independent Review

---

## 1. Executive Summary

Phase 5 (**Partial Returns**) has been implemented strictly according to the frozen Phase 5 plan and review report while preserving all Phase 1–4 security, RBAC, store isolation, ledger, inventory, and POS billing guarantees.

Key capabilities delivered:
- Atomic multi-item and **mixed-condition** partial returns (`resalable`, `damaged`, `expired`, `sample`) on a single `sale_item_id`, enforced via `UniqueConstraint("sale_return_id", "sale_item_id", "return_condition", name="ux_sale_return_items_item_cond")`.
- Paired stock write-off movements (`sale_partial_return_stock_in` paired with `damaged_stock` / `lost_stock` / `stock_adjustment_out`) so non-resalable returns never inflate sellable stock.
- Cumulative-remainder integer-paise line-discount and bill-discount proration (`ROUND_HALF_UP`) across multiple partial returns reconciling exactly to `sale.total_paise`.
- Full-sale reversal (`POST /api/v1/sales/{sale_id}/reverse`) blocked with HTTP `409` (`SaleAlreadyPartiallyReturned`) whenever any `SaleReturn` exists; persisted `Sale.status` remains `"posted"` with derived indicators (`has_returns`, `return_count`, `return_state`, `has_pending_refund`, `has_failed_refund`).
- Explicit customer advance tracking via `Sale.credit_retained_advance_paise`, `Sale.advance_applied_paise`, `advance_allocations`, and `advance_allocation_reversals`, supporting both checkout advance allocation (`POST /api/v1/sales`) and standalone application (`POST /api/v1/sales/{sale_id}/apply-advance`).
- Pending/failed refund holds (`consumes_retained_advance`) preventing retained advances or pending refunds from being double-spent.
- Partial-return UI (`PartialReturnModal`, `SaleDetailView`, `CheckoutModal`), voice `return_draft` NLU + `ReturnReviewCard` confirmation gate (`owner`/`manager` only), unit/integration tests, and live full-stack Playwright E2E tests.

---

## 2. Files Changed

### Backend
- `backend/app/models/sales.py` — Added `returned_total_paise` and `advance_applied_paise` to `Sale` (updated `net_credit_position_paise`), `sale_return_id`, `source_payment_method`, and `consumes_retained_advance` to `SaleRefund`, and added `SaleReturn`, `SaleReturnItem`, `AdvanceAllocation`, and `AdvanceAllocationReversal`.
- `backend/app/models/__init__.py` — Exported `SaleReturn`, `SaleReturnItem`, `AdvanceAllocation`, and `AdvanceAllocationReversal`.
- `backend/alembic/versions/0006_phase5_partial_returns.py` — Alembic migration `0006_phase5_partial_returns` (`down_revision = "0005_phase4_pos_billing"`).
- `backend/app/schemas/sales.py` — Added `ReturnOutcome`, `AdvanceAllocationIn`, `SaleCreate.advance_allocations`, `SaleReturnItemIn` (with `AliasChoices` for `condition`/`return_condition` and `reason`/`condition_reason`), `SaleReturnCreate`, and `ApplyAdvanceRequest`.
- `backend/app/repositories/sales_repo.py` — Added locked query helpers (`get_customer_for_update`, `get_sales_by_ids`, `list_sale_items_locked`, `list_sale_payments_locked`, `list_sale_refunds_locked`), return/return-item queries, advance allocation/reversal queries, and `sum_pending_refund_holds_for_customer`.
- `backend/app/services/ledger_service.py` — Added `post_partial_sale_adjustment` and `get_available_spendable_advance_paise`.
- `backend/app/services/partial_returns_service.py` — Implemented `get_customer_spendable_advance`, `apply_advance_allocations_in_tx`, `apply_advance_to_sale`, `get_return_eligibility`, `list_sale_returns`, `get_sale_return`, and `create_partial_return`, enforcing the frozen lock order (`Customer → Sale (asc) → AdvanceAllocation (asc) → SaleItem (asc) → SalePayment (asc) → SaleRefund (asc) → Product (asc)`).
- `backend/app/services/sales_service.py` — Added `SaleAlreadyPartiallyReturned` and `SaleReturnNotFound`; integrated `SaleCreate.advance_allocations` with pre-`Product` locking (`Customer → Sale (asc) → SaleRefund (asc) → Product (asc)`); extended `serialize_sale`, `_serialize_sale_list_row`, and `serialize_refund`; blocked `reverse_sale` after partial returns; updated `_finalize_refund_processed`, `refund_sale_payment`, and `cancel_sale_refund`.
- `backend/app/services/voice_service.py` — Added `ReturnItemDraft`, `ReturnDraft`, `_format_return_draft_message`, `_detect_return_condition`, and `_interpret_return_command` in `interpret_with_entities`.
- `backend/app/routers/sales.py` — Added `/sales/{sale_id}/return-eligibility`, `/sales/{sale_id}/returns`, `/sales/{sale_id}/returns/{return_id}`, `/sales/{sale_id}/apply-advance`, `/customers/{customer_id}/spendable-advance`, `Idempotency-Key` header forwarding, and `404`/`409` exception mappings.
- `backend/app/routers/ledger.py` — Serialized `ReturnDraft` (`action: "return_draft"`, `requires_confirmation: True`) in `handle_interpret`.
- `backend/tests/test_phase5_partial_returns.py` — Added 16 backend Phase 5 & 5.1 tests (covering all 6 scenarios, approved Scenario 4 `₹350` + `₹150` and Scenario 6 `₹200` UPI + `₹450` return, mixed conditions, cumulative discount proration, RBAC, store isolation, idempotency, concurrent partial returns & concurrent advance allocations, lock-order verification, voice `return_draft`, and Alembic `0006` upgrade/downgrade).
- `backend/tests/test_phase1_foundation.py`, `backend/tests/test_phase2_customers_households.py`, `backend/tests/test_phase3_catalogue_inventory.py` — Updated Alembic head revision assertions to `"0006_phase5_partial_returns"`.

### Frontend
- `frontend/src/api.js` — Added `getReturnEligibility`, `listSaleReturns`, `createPartialReturn`, `applyAdvanceToSale`, and `getCustomerSpendableAdvance`, and whitelisted `return_draft` in `parseInterpret`.
- `frontend/src/components/PartialReturnModal.jsx` — Created partial return modal with multi-condition item splits, quantity bounds, loss-reason validation, outcome/method selection, live proration preview, and idempotency key generation.
- `frontend/src/components/SaleDetailView.jsx` — Added `Returned`/`Remaining` columns, return/refund status indicators, `Return Items` action, `Partial Returns History`, `Apply Customer Advance`, and hid `Reverse sale` when `sale.has_returns` is true.
- `frontend/src/components/CheckoutModal.jsx` — Added optional `Apply Customer Advance` source & amount selector at checkout.
- `frontend/src/App.jsx` — Added `returnDraft` handling and `ReturnReviewCard` (`data-testid="return-review-card"`) with `owner`/`manager` confirmation gating.
- `frontend/src/__tests__/phase5.partial_returns.test.jsx` — Added 3 Vitest component/integration tests.
- `frontend/e2e-live/phase5-live.spec.js` — Added live full-stack Playwright E2E test.

---

## 3. Database Migration Details

- **Migration file:** `backend/alembic/versions/0006_phase5_partial_returns.py`
- **Revises:** `0005_phase4_pos_billing`
- **Schema changes:**
  - `sales`: `returned_total_paise` (`Integer`, NOT NULL, server default `0`), `advance_applied_paise` (`Integer`, NOT NULL, server default `0`).
  - `sale_refunds`: `sale_return_id` (nullable `Integer` with named FK `fk_sale_refunds_sale_return` -> `sale_returns.id`), `source_payment_method` (nullable `String(16)`), `consumes_retained_advance` (`Boolean`, NOT NULL, server default `0`).
  - `sale_returns`: store-scoped return header with `reference_id`, `outcome`, `refund_method`, `returned_subtotal_paise`, `bill_discount_share_paise`, `returned_total_paise`, `credit_reduced_paise`, `advance_restored_paise`, `advance_retained_paise`, `refund_amount_paise`, `credit_adjustment_tx_id`, `advance_adjustment_tx_id`, `recorded_by_user_id`.
  - `sale_return_items`: per-(return, sale_item, condition) rows with `quantity_milli`, `quantity_base_milli`, `return_condition`, `condition_reason`, `gross_amount_paise`, `line_discount_share_paise`, `bill_discount_share_paise`, `net_return_paise`, `stock_movement_id`, `writeoff_movement_id`, and `ux_sale_return_items_item_cond`.
  - `advance_allocations` & `advance_allocation_reversals`: explicit source-to-destination advance tracking (`applied_paise`, `reversed_paise`, `status`) and immutable reversal audit events.
- **Verification:** `command.upgrade(cfg, "head")` → `command.downgrade(cfg, "0005_phase4_pos_billing")` → `command.upgrade(cfg, "head")` passed in `test_alembic_0006_upgrade_and_downgrade` and on live E2E startup.

---

## 4. API & Frontend Changes

| Endpoint | Roles | Purpose |
| --- | --- | --- |
| `GET /api/v1/sales/{sale_id}/return-eligibility` | `owner`, `manager`, `cashier` | Item-level remaining returnable quantities & refundable balance |
| `GET /api/v1/sales/{sale_id}/returns` | `owner`, `manager`, `cashier` | Store-scoped return history for a sale |
| `GET /api/v1/sales/{sale_id}/returns/{return_id}` | `owner`, `manager`, `cashier` | Single partial return detail |
| `POST /api/v1/sales/{sale_id}/returns` | `owner`, `manager` | Atomic partial return (`credit_adjust` / `advance` / `refund`) |
| `POST /api/v1/sales/{sale_id}/apply-advance` | `owner`, `manager`, `cashier` | Apply retained advance to an existing posted sale |
| `GET /api/v1/customers/{customer_id}/spendable-advance` | `owner`, `manager`, `cashier` | Retained-advance sources minus pending/failed refund holds |
| `POST /api/v1/sales/{sale_id}/reverse` | `owner`, `manager` | Returns HTTP `409` if any `SaleReturn` exists |
| `POST /api/v1/interpret` | `owner`, `manager`, `cashier` | Returns `return_draft` (`requires_confirmation: True`) without persisting |

---

## 5. Verification Commands & Exact Results

### Backend (Phase 5.1 post-final-edit checks)
1. **Backend lint (`ruff`):**
   - Command: `python -m ruff check app alembic/versions/0006_phase5_partial_returns.py tests/test_phase5_partial_returns.py`
   - Result: `All checks passed!` (exit code `0`)
2. **Backend typecheck (`mypy`):**
   - Command: `python -m mypy app`
   - Result: `Success: no issues found in 64 source files` (exit code `0`)
3. **Backend Phase 4 + 5 targeted suite (`pytest`):**
   - Command: `python -m pytest tests/test_phase5_partial_returns.py tests/test_phase4_pos_billing.py tests/test_phase4_1_audit.py -p no:asyncio --tb=short`
   - Result: **`29 passed, 63 warnings in 43.15s`** (exit code `0`; includes all 16 tests in `test_phase5_partial_returns.py`)
4. **Backend full test suite (`pytest`):**
   - Command: `python -m pytest tests/ -p no:asyncio --tb=short`
   - Result: **`107 passed, 177 warnings in 204.62s`** (exit code `0`; executed on the identical Phase 5.1 code prior to wrapping 3 E501 comment/line-length lines)

### Frontend (no frontend files modified in Phase 5.1)
5. **Frontend lint (`eslint`):**
   - Command: `npm run lint`
   - Result: **0 errors, 0 warnings** (exit code `0`)
6. **Frontend unit & component tests (`vitest`):**
   - Command: `npm test -- --run`
   - Result: **`12 passed (12)` files, `116 passed (116)` tests** (exit code `0`)
7. **Frontend production build (`vite build`):**
   - Command: `npm run build`
   - Result: **`✓ built in 1.17s`** (exit code `0`)
8. **Mocked Playwright E2E (`npm run e2e`):**
   - Command: `npm run e2e`
   - Result: **`11 passed (7.6s)`** (exit code `0`)
9. **Live Full-Stack Playwright E2E (FastAPI + SQLite + Vite):**
   - Command: `npx playwright test e2e-live --config=playwright.live.config.js`
   - Result: **`2 passed (12.7s)`** (`phase4-live.spec.js` and `phase5-live.spec.js`, exit code `0`)

---

## 6. Accounting Reconciliation — All Six Phase 5.3 Numerical Scenarios

Verified in `backend/tests/test_phase5_partial_returns.py`:

| Scenario | Return / Action | `credit_reversed_paise` | `advance_applied_paise` | `outstanding_credit_paise` | Source Sale `credit_retained_advance_paise` | Customer Ledger (`balance_paise_for`) |
| --- | --- | --- | --- | --- | --- | --- |
| **1** | Return ₹400 on ₹500 Sale #2 (₹200 adv applied) | `40000` | `10000` | `0` | `10000` | `-10000` (`-₹100.00`) |
| **2** | Return ₹100 on ₹500 Sale #2 (₹200 adv applied) | `10000` | `20000` | `20000` | `0` | `+20000` (`+₹200.00`) |
| **3** | Full return ₹500 on ₹500 Sale #2 (₹200 adv applied) | `50000` | `0` | `0` | `20000` | `-20000` (`-₹200.00`) |
| **4 (₹400 + ₹100)** | Two returns (₹400 then ₹100) on Sale #2 | `50000` | `0` | `0` | `20000` | `-20000` (`-₹200.00`) |
| **4 (Approved: ₹350 + ₹150)** | Two returns (₹350 then ₹150) on Sale #2 | `50000` | `0` | `0` | `20000` | `-20000` (`-₹200.00`) |
| **5** | Restore ₹100 to Sale #1, apply ₹100 to ₹300 Sale #3 | Sale #3: `0` | Sale #3: `10000` | Sale #3: `20000` | `0` | `+20000` (`+₹200.00`) |
| **6 (₹300 UPI + ₹400 ret)** | Collect ₹300 UPI, return ₹400 (`refund`), confirm ₹300 UPI refund | `40000` | `10000` | `0` (`credit_refunded_paise=30000`) | `10000` | `-10000` (`-₹100.00`) |
| **6 (Approved: ₹200 UPI + ₹450 ret)** | Collect ₹200 UPI, return ₹450 (`refund`: ₹100 credit + ₹200 pending UPI + ₹150 adv), confirm | `45000` | `5000` | `0` (`credit_refunded_paise=20000`) | `15000` | `-15000` (`-₹150.00`) |

Additional invariants verified:
- Mixed-condition return (1 `resalable` + 1 `damaged` in one request on the same `sale_item_id`) increases sellable stock by `+1` only.
- Cumulative line-discount (`₹30`) + bill-discount (`₹35`) proration across 4 partial returns reconciles exactly to `sale.total_paise = 28500`.
- Concurrent partial returns on the same `sale_item_id` yield `[201, 422]` with zero over-return; concurrent advance allocations for the same ₹200 retained advance yield `[200, 422]` with `credit_retained_advance_paise == 0`.
- While pending UPI refunds exist in Scenario 6, `available_spendable_advance_paise` excludes the pending refund hold (`10000` with `30000` hold; `15000` with `20000` hold).
- Instrumented lock-order tests confirm `create_partial_return()` and `create_sale()` (with checkout `advance_allocations`) acquire locks strictly in the frozen hierarchy.

---

## 7. Known Limitations & Deviations

### Known Limitations
- **PostgreSQL runtime verification:** Not executed on this host (no local PostgreSQL service configured). All schema migrations, locking paths, and tests were verified on SQLite. PostgreSQL `SELECT ... FOR UPDATE NOWAIT` and constraint checks remain a pre-production validation requirement.
- **Voice testing scope:** Deterministic text-NLU (`POST /api/v1/interpret`) was verified; live microphone audio capture and TTS playback were not exercised in automated tests.

### Deviations from the Frozen Plan
- **Spendable advance validation scope:** `apply_advance_allocations_in_tx` and `get_customer_spendable_advance` compute spendable advance from `Sale.credit_retained_advance_paise` on the customer's source sales minus `consumes_retained_advance` pending/failed refund holds rather than `max(0, -customer_ledger_balance)`, because `dest_sale`'s credit is already posted to the customer ledger prior to both checkout advance allocation and standalone `apply-advance`.
- **`SaleReturnItemIn` field aliases:** Added Pydantic `AliasChoices` for `condition`/`return_condition` and `reason`/`condition_reason` so both backend API conventions and frontend payloads validate cleanly.
