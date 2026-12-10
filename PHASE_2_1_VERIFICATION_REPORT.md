# BolHisab — Phase 2.1 Independent Verification Report

**Date:** 2026-12-10  
**Scope:** Independent QA, financial accounting audit, household permission audit, entity-resolution audit, voice text vs speech capability audit, and live full-stack browser verification of Phase 2.

---

## 1. Executive Summary & Audit Findings

Phase 2 modules were audited against a live SQLite database, real FastAPI endpoints, concurrent request workloads, and a live headless Chromium browser connected directly to the running backend (zero mocked API fixtures for live verification). Five confirmed defects (2 High, 3 Medium) discovered during audit were fixed and re-verified across all automated suites.

### Bugs Found & Fixed During Phase 2.1

| Severity | Finding | Fix & Files Modified |
|---|---|---|
| **High** | Quick transaction form on a non-primary household member's Customer Detail page (e.g., opening **Ravi**'s page inside **Ramesh Family**) sent both `customer_id: <member_id>` and `household_id: <household_id>`, triggering HTTP `422` (`Account customer_id must match the household's primary account holder`). | Exposed `household_primary_customer_id` in [customer.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/schemas/customer.py) and [customer_service.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/services/customer_service.py); updated [CustomersPage.jsx](file:///c:/Users/karth/Downloads/bolhisab/frontend/src/components/CustomersPage.jsx) so non-primary members attribute household entries cleanly (`household_id` + `purchased_by_customer_id` / `paid_by_customer_id`). Verified live in Chromium (`tx 11`). |
| **High** | Customer overpayment / advance balances (`balance < 0`) displayed as raw negative amounts (e.g., `-₹200.00`) under `"Outstanding"` or `"Balance"` headings in the Overview Customer List, Balance Answer Card, and Statement Opening/Running Balance cells. | Updated [App.jsx](file:///c:/Users/karth/Downloads/bolhisab/frontend/src/App.jsx) (`CustomerList` & `AnswerCard`) and [StatementView.jsx](file:///c:/Users/karth/Downloads/bolhisab/frontend/src/components/StatementView.jsx) to show `Advance credit` / `Advance ₹...` in positive rupees (`Math.abs(balance)`) instead of negative debt labels, while preserving `total_outstanding` ledger invariant compatibility for Phase 1 property tests. |
| **Medium** | Voice/text command interpreter (`interpret_with_entities`) could not match 10-digit customer phone numbers (`"9876543210 credit 500"`), treating the phone number as a second amount and clarifying `multi_amount`. | Added normalized 10-digit phone matching to [entity_resolution_service.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/services/entity_resolution_service.py) and masked mobile phone tokens before monetary `find_amounts()` extraction in [voice_service.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/services/voice_service.py). |
| **Medium** | Tenglish command vocabulary gaps (`"account lo"`, `"cheyyandi"`, `"kattindi"`, `"teesukunnadu"`, `"sarukulu"`) caused valid Romanized Telugu commands to fall through to clarification. | Extended Tenglish tokens and account owner cues in [voice_service.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/services/voice_service.py) and [entity_resolution_service.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/services/entity_resolution_service.py). |
| **Medium** | Inactive customers (`status = "inactive"`) could still receive new API transactions via `customer_id` or `name` lookup. | Blocked new credit/payment mutations against inactive customers (`ValueError` -> HTTP `422`) and inactive household actors (`MemberPermissionDenied` -> HTTP `403`) in [ledger_service.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/services/ledger_service.py), while keeping historical statements accessible. |

---

## 2. Verified Features Matrix

1. **Ramesh–Ravi–Priya Workflow (`test_ramesh_ravi_priya_end_to_end_workflow_and_db_verification`)**
   - Created `Ramesh` (primary), `Ravi` (`authorized_purchaser`, `can_make_purchases=True, can_make_payments=False`), and `Priya` (`authorized_payer`, `can_make_purchases=False, can_make_payments=True`).
   - Recorded: Ravi ₹350 purchase -> Ramesh ₹150 purchase -> Priya ₹200 payment.
   - Verified final balance = `300.00` (`30000` paise), running balances `[35000, 50000, 30000]`, purchaser/payer/account-owner attribution, and equality across household statement, Ramesh customer statement, and raw SQLite rows.
2. **Financial Accounting Audit (`test_financial_accounting_audit_comprehensive`)**
   - Partial payments (`400` + `600` on `1000`) -> exact settlement (`outstanding_paise=0`, `advance_paise=0`).
   - Overpayment (`250` payment on settled account) -> `outstanding_paise=0`, `advance_paise=25000`.
   - Purchase after advance (`400` credit after `250` advance) -> consumes advance and leaves `outstanding_paise=15000`.
   - Reversals of purchase & payment -> accurate compensating ledger entries (`credit_reversal`, `payment_reversal`); attempt to reverse a reversal or re-reverse returns HTTP `409 AlreadyReversed`.
   - Concurrent payment requests (8 parallel `POST /api/v1/transactions` calls via `ThreadPoolExecutor` against SQLite WAL) -> all 8 succeeded, reconciling exactly with `SUM(ledger_entries)` (`-20000` paise).
   - Failed mid-transaction rollback -> zero orphaned `transactions` or `customers` rows committed.
   - Date-range statements -> accurate `opening_balance_paise` from backdated history + period `running_balance_paise` -> `closing_balance_paise`.
3. **Household Permission & Security Audit (`test_permissions_inactive_blocking_and_entity_resolution_audit` + Phase 2 tests)**
   - Unauthorized purchaser/payer -> HTTP `403`.
   - Deactivated household member -> blocked (`403`) from future household actions while keeping historical payments/purchases intact on household statements.
   - Primary holder removal -> blocked (`409`).
   - Cashier role attempting `transaction_type="adjustment"` or household management -> blocked (`403`).
   - Cross-store customer association, household lookup, and cross-store alias leakage -> blocked (`404` / empty resolution).
4. **Entity-Resolution Audit**
   - Verified exact customer name, duplicate confirmed names, shared alias (`RK` -> `clarify` with 2 candidates, zero auto-writes), 10-digit phone number (`9876543210`), `customer_code` (`CUST-XXXX`), household name (`Ramesh Ghar`), and ambiguous multi-customer commands (`clarify`).

---

## 3. Actual Database & API Evidence

### A. Real Database Evidence — Isolated `test_ramesh_ravi_priya_end_to_end_workflow_and_db_verification`
SQLite query `SELECT customer_id, household_id, purchased_by_customer_id, paid_by_customer_id, recorded_by_user_id, transaction_type, amount_paise FROM transactions ORDER BY id`:
- Row 1: `(customer_id=1 [Ramesh], household_id=1, purchased_by_customer_id=2 [Ravi], paid_by_customer_id=None, recorded_by_user_id=1, "credit", 35000)`
- Row 2: `(customer_id=1 [Ramesh], household_id=1, purchased_by_customer_id=1 [Ramesh], paid_by_customer_id=None, recorded_by_user_id=1, "credit", 15000)`
- Row 3: `(customer_id=1 [Ramesh], household_id=1, purchased_by_customer_id=None, paid_by_customer_id=3 [Priya], recorded_by_user_id=1, "payment", 20000)`
- Net `ledger_entries` sum (`SUM(debit) - SUM(credit)`): **`30000` paise (`₹300.00`)**.
- API responses:
  - `GET /api/v1/households/1`: `outstanding_paise = 30000`, `advance_paise = 0`
  - `GET /api/v1/households/1/statement`: `closing_balance_paise = 30000`, `running_balance_paise = [35000, 50000, 30000]`, `purchased_by_name = ["Ravi", "Ramesh", None]`, `paid_by_name = [None, None, "Priya"]`
  - `GET /api/v1/customers/1/statement`: `closing_balance_paise = 30000`
  - `GET /api/v1/customers/2` (`Ravi`): `balance_paise = 0`, `household_primary_customer_id = 1`, `len(recent_transactions) == 1`

### B. Live Browser + Real FastAPI/SQLite E2E Evidence (`live_verify.mjs`)
Executed headless Chromium directly against `uvicorn app.main:app --port 8011` (temporary SQLite DB) and Vite dev proxy (`4174`) with **zero mocked API responses**:
1. Registered new shopkeeper (`live@kirana.in`, `Live Kirana`), verified seeded DB + created `Rameshwar`, `Ravi Kumar`, `Priya Devi`.
2. Tested duplicate detection (`409` warning rendered when re-entering `Rameshwar`).
3. Created `Rameshwar Family` household, added `Ravi Kumar` (`can_make_purchases=True, can_make_payments=False`) and `Priya Devi` (`can_make_purchases=False, can_make_payments=True`).
4. Triggered live permission error (`Ravi Kumar` attempting household payment -> backend `403` error displayed in UI).
5. Executed overview text commands (`"Ravi Kumar bought 350 rupees on Rameshwar's account."` and `"Priya Devi paid 200 rupees for Rameshwar."`), confirmed `ReviewCard` attributions, and saved.
6. Recorded primary ₹150 purchase, deactivated `Priya Devi`, reloaded browser (`page.reload()`), verified `₹300.00` closing balance, inactive badge, and preserved buyer/payer statement rows persisted in SQLite.
7. Opened non-primary member `Ravi Kumar` detail page and recorded a ₹50 quick entry directly to `Rameshwar Family` without 422 error (`tx 11` committed cleanly in SQLite: `[11, 6, 1, 7, null, 5000, "credit"]`).

---

## 4. Voice & Speech Verification vs Limitations

| Capability | Verification Method | Actual Finding & Limitation |
|---|---|---|
| **English, Hindi Devanagari, Hinglish, Telugu script & Tenglish NLU** | **Text-only automated API & unit tests** (`test_phase2_customers_households.py`, `test_phase2_1_audit.py`) | Interprets configured customer/household/alias/phone commands across English, Hindi, Hinglish, Telugu script, and Tenglish text; ambiguous inputs return `clarify` without saving. |
| **Browser SpeechRecognition & MediaRecorder Detection** | Headless Chromium DOM probe (`live_verify.mjs`) | Reported `hasSpeechRecognition: true`, `hasMediaRecorder: true`, `hasSpeechSynthesis: true`, `voicesCount: 0`. |
| **Live Microphone Audio & Spoken TTS Audio** | **Not tested end-to-end** | Headless Chromium exposes 0 local OS/browser TTS voices (`voicesCount: 0`), so `createSpeaker` returns `"voice-unavailable"` and no real microphone audio capture or audible TTS playback was run in CI. |
| **Remaining 8 Locales (`ta`, `kn`, `mr`, `gu`, `bn`, `ml`, `pa`, `or`) & Number Words** | **Not implemented / Not tested** | Only regional numerals (`०-९`, `౦-౯`, etc.) normalize; spoken number words (e.g., `"five hundred"`) and 8 other regional NLU grammars belong to Phase 7. |

---

## 5. Exact Test Commands & Verified Results (Post-Fix)

| Verification Suite | Exact Command | Observed Result |
|---|---|---|
| **Backend Lint** | `cd backend; ruff check .` | `All checks passed!` |
| **Backend Type Check** | `cd backend; mypy app` | `Success: no issues found in 50 source files` |
| **Backend Full Suite** | `cd backend; pytest -p no:asyncio` | **73 passed, 0 failed** (`test_api_examples`, `test_interpreter_properties`, `test_ledger_properties`, `test_phase1_foundation`, `test_phase1_1_hardening`, `test_phase2_customers_households`, `test_phase2_1_audit`, `test_regressions`, `test_regressions_save`) |
| **Frontend Lint** | `cd frontend; npm run lint` | `0 errors, 0 warnings` |
| **Frontend Unit & Component Suite** | `cd frontend; npm run test` (Node `v22.24.0`) | **106 passed, 0 failed** across **9 files** (Vitest) |
| **Frontend Production Build** | `cd frontend; npm run build` (Node `v22.24.0`) | **Passed** (`vite v8.4.2`, `1.05s`) |
| **Live Full-Stack Chromium Verification** | `node "...\scratch\live_verify.mjs"` (uvicorn + Vite + Chromium, real SQLite DB, unmocked API) | **PASSED** (`exit code 0`, `15s`, SQLite rows & reload persistence verified) |

---

## 6. Remaining Risks Before Phase 3

1. **Multi-household membership:** Schema/API supports adding a customer to multiple households, though `CustomerOutPhase2.household_id` currently surfaces the customer's primary/first active household (`memberships[0]`); multi-household disambiguation UI may be expanded if store owners place the same person in multiple households.
2. **PostgreSQL live execution:** SQL/migrations continue using PostgreSQL-compatible constructs (`INSERT ... RETURNING`, `batch_alter_table`, `func.lower` indexes), but automated Phase 2.1 runs executed against SQLite `3.40.1` only.
3. **Production voice STT/TTS:** Real audio transcription (mixed-language Hinglish/Tenglish speech) and cloud TTS fallback remain for Phase 7.
