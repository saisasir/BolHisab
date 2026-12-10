# BolHisab — Phase 5 Final Plan Freeze Review Report

**Date:** 2026-12-10  
**Scope:** Final frozen review of [PHASE_5_PARTIAL_RETURNS_PLAN.md](file:///c:/Users/karth/Downloads/bolhisab/PHASE_5_PARTIAL_RETURNS_PLAN.md) (planning only; zero source-code, schema, migration, test, or configuration edits made).

**Status:** **FROZEN — READY FOR IMPLEMENTATION APPROVAL**

---

## 1. Frozen Design Confirmation

1. **Approved Policies (Locked):**
   - Block full-sale reversal with **HTTP 409** once any `SaleReturn` exists.
   - Proportional cumulative-remainder integer-paise bill discount allocation; no promo threshold clawback.
   - `owner`/`manager` only for `POST /returns` and refund mutations; `cashier` read-only on returns.
   - Persisted `Sale.status` remains `"posted"`; return/refund states are derived.
2. **Accounting & Advance Reconciliation (Locked):**
   - Preserved five-field credit model + `Sale.advance_applied_paise` (`net_credit_position_paise = (orig - rev) - (coll - ref) - advance_applied_paise`).
   - `Sale.credit_reversed_paise` tracks both unpaid credit reductions and advance-funded return reversals.
   - Normalized `advance_allocations` (`applied_paise`, `reversed_paise`, `status`) + immutable `advance_allocation_reversals` + `sale_returns.advance_restored_paise`.
   - Historical `SUM(advance_allocation_reversals.amount_paise)` remains strictly separated from mutable `source_sale.credit_retained_advance_paise`.
   - `available_spendable_advance_paise` enforces `pending`/`failed` refund holds inside write locks (`BEGIN IMMEDIATE` / `FOR UPDATE NOWAIT`).
3. **Final Advance Application API Decision (Locked):**
   - **Both** checkout allocation (`SaleCreate.advance_allocations` on `POST /api/v1/sales`) **and** standalone `POST /api/v1/sales/{sale_id}/apply-advance` share a single `apply_advance_allocations(...)` service and deadlock-free lock order (`Customer` -> `Sale` -> `AdvanceAllocation` -> `SaleItem` -> `SalePayment` -> `SaleRefund` -> `Product`).

---

## 2. Pre-Production Checks & Deferred Scope

- **Pre-Production Checklist Item:** Live PostgreSQL verification (`alembic upgrade/downgrade 0006`, `SELECT ... FOR UPDATE NOWAIT`, concurrent threads) must run in CI/staging PostgreSQL prior to production deployment.
- **Explicitly Deferred:** GST (Phase 6), cloud STT/TTS (Phase 7), supplier returns, batch/expiry lot tracking, external payment gateways, barcode hardware.
- **Remaining Open Decisions:** None — all design decisions are resolved and frozen pending your explicit authorization to begin Phase 5 implementation.
