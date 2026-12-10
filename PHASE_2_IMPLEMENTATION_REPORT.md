# BolHisab — Phase 2 Implementation Report
## Customer Ledger, Household Accounts, Family Members and Payments

## 1. Implementation Status Breakdown

### Fully Implemented (Backend + Database + Frontend + Tests)
1. **Relational Customer & Household Data Model (`0003_phase2_customers_households`)**
   - Extended `customers` (`backend/app/models/ledger.py`): added `customer_code` (`CUST-XXXX`, unique per store via `ux_customers_store_code`), `alternate_phone`, `address`, `notes`, `account_type` (`individual` | `household`), `status` (`active` | `inactive`), and `updated_at`.
   - Replaced strict unique lowercase-name constraint `ux_customers_store_name_nocase` with non-unique index `ix_customers_store_name_nocase` so duplicate customer names can be stored safely when explicitly confirmed (`confirm_duplicate=True`).
   - Added `customer_aliases` (`backend/app/models/household.py`): store-scoped aliases (`store_id`, `customer_id`, `alias`, `locale`, `created_at`) allowing shared aliases across distinct customers (triggering clarification rather than guessing).
   - Added `household_accounts` (`store_id`, `primary_customer_id`, `household_name`, `notes`, `status`, `created_at`, `updated_at`) and `household_members` (`store_id`, `household_id`, `customer_id`, `relationship`, `role`, `can_make_purchases`, `can_make_payments`, `status`, `created_at`, `updated_at` with unique `(household_id, customer_id)`).
   - Extended `transactions` and `ledger_entries` with `household_id`, `purchased_by_customer_id`, `paid_by_customer_id`, `recorded_by_user_id`, `transaction_type` (`credit`, `payment`, `expense`, `credit_reversal`, `payment_reversal`, `expense_reversal`, `adjustment`), `adjustment_direction`, `reference_id` (`TX-XXXXXX`), and `idempotency_key`.
2. **Non-Destructive Migration & Backup Safety (`backend/alembic/versions/0003_phase2_customers_households.py`, `backend/app/services/migration_service.py`)**
   - Automatically takes a timestamped SQLite backup (`.bak-*`) before upgrading an existing `0002_phase1_1_hardening` database to `0003_phase2_customers_households` (and restores from backup on error).
   - Backfills existing `customer_code`, `updated_at`, `recorded_by_user_id`, `transaction_type`, and `reference_id` without modifying monetary `amount_paise` or losing existing records.
3. **Customer Management APIs & UI (`backend/app/routers/customers.py`, `backend/app/services/customer_service.py`, `frontend/src/components/CustomersPage.jsx`)**
   - Search by `name`, `phone`, `alternate_phone`, `customer_code`, or store-scoped `customer_aliases`.
   - Active/inactive filtering (`status=active|inactive|all`) and pagination (`paginated=true&page=...&page_size=...`, preserving legacy array response on unpaginated `/api/v1/customers` calls).
   - Duplicate detection (`409` with `{ code: "duplicate_customer", duplicates: [...] }`) unless `confirm_duplicate=True`; never auto-merges customers.
   - Customer detail view clearly indicates `Individual account` vs `Household: <name>`, supports editing/deactivating, adding/removing voice aliases, quick purchase/payment entry, and viewing statements.
4. **Household & Family Member APIs & UI (`backend/app/routers/households.py`, `backend/app/services/household_service.py`, `frontend/src/components/HouseholdsPage.jsx`)**
   - `GET/POST /api/v1/households`, `GET/PATCH /api/v1/households/{id}`, `POST/PATCH/DELETE /api/v1/households/{id}/members`, `GET /api/v1/households/{id}/ledger`, `GET /api/v1/households/{id}/statement`.
   - `DELETE /api/v1/households/{id}/members/{member_id}` deactivates membership (`status="inactive"`, revokes purchase/payment flags) while preserving all historical financial records; blocks removing the primary holder (`409`).
   - Household creation/update and membership administration restricted to `owner` and `manager` roles (`403` for `cashier`); store isolation enforced on all queries and associations (`404` for cross-store customer IDs).
5. **Financial Workflows, Accounting Rules & Statements (`backend/app/services/ledger_service.py`, `frontend/src/components/StatementView.jsx`)**
   - All calculations use integer paise (`amount_paise > 0`).
   - Net receivable balance = `SUM(credit) - SUM(payment)` (matching `ledger_entries` `SUM(debit) - SUM(credit)`).
   - Overpayment / Advance Policy: excess payments above outstanding debt are preserved transparently as customer/household advance credit (`outstanding_paise = max(0, net)`, `advance_paise = max(0, -net)`, `balance_status = "due" | "settled" | "advance"`).
   - Household purchases attribute both `customer_id = primary_customer_id`, `household_id`, and `purchased_by_customer_id`; family payments attribute `paid_by_customer_id` and validate member `can_make_purchases` / `can_make_payments` permissions (`403` if denied).
   - Append-only reversals propagate `household_id`, `purchased_by_customer_id`, `paid_by_customer_id`, and `*_reversal` `transaction_type`. Owner/manager-only audited `adjustment` entries enforced (`403` for `cashier`).
   - Unified `build_statement(...)` produces opening balance, period purchases/payments/reversals/adjustments, chronological running balances, closing balance, actor attributions, reference IDs, and date-range filtering.
6. **Entity Resolution & Editable Voice Confirmation (`backend/app/services/entity_resolution_service.py`, `frontend/src/reviewMachine.js`, `frontend/src/App.jsx`)**
   - Store-scoped `resolve_query` and `scan_command_entities` match exact names, phones, `customer_code`, `customer_aliases`, and `household_names`.
   - Disambiguates household owner vs acting family member (`purchased_by_customer_id` / `paid_by_customer_id`) when both appear in a shared household command, and returns `clarify` with candidate options whenever an alias/name is shared or ambiguous (`candidates` attached, zero writes without confirmation).
   - `ReviewCard` displays `Customer account`, `Household`, `Purchased by` / `Paid by`, `Transaction`, `Amount`, and `Description` prior to confirmation.

### Partially Implemented
1. **Multilingual Voice Command Interpreter (`backend/app/services/voice_service.py`, `backend/app/i18n/locales/*.json`)**
   - Deterministic text patterns, Indic-script boundary matching (combining-mark safe), and localized draft/response templates are implemented for **English**, **Hindi (Devanagari + Hinglish)**, and **Telugu (Telugu script + Tenglish)**, plus Indic numerals across 9 regional scripts.
   - Other configured locales (`ta-IN`, `kn-IN`, `mr-IN`, `gu-IN`, `bn-IN`, `ml-IN`, `pa-IN`, `or-IN`) have shell/settings UI dictionaries with `en-IN` fallback and do not yet have native NLU grammar/verb patterns or full customer/household translations.
   - Natural spoken number words (e.g., `"five hundred"`, `"రెండు వందలు"`, `"पांच सौ"`) and server-side speech transcription/LLM fallback are deferred to Phase 7.

### Not Implemented (Outside Phase 2 Scope)
- Product catalogue, inventory, batch tracking, expiry management, POS item-level billing, supplier ledger, and GST reports (reserved for Phases 3–6).
- Cloud/server STT & TTS adapters and certification across all 11 spoken Indian languages (reserved for Phase 7).

---

## 2. Testing & Verification Matrix

| Area | Verification Scope | Channel / Evidence |
|---|---|---|
| **Customers, Aliases & Duplicate Confirmation** | Full backend + API + UI + E2E | `pytest` (`test_phase2_customers_households.py`), Vitest (`phase2.customers.households.test.jsx`), Playwright Chromium (`phase2-flows.spec.js`) |
| **Households, Members, Permissions & Isolation** | Full backend + API + UI + E2E | `pytest` (`test_phase2_customers_households.py`), Vitest, Playwright Chromium (`phase2-flows.spec.js`) |
| **Financial Flows (Household Credit/Pay, Partial, Advance Overpayment, Reversal, Rollback, RBAC, Idempotency)** | Full backend + DB reconciliation | `pytest` (`test_phase2_customers_households.py`, `test_phase1_1_hardening.py`, `test_ledger_properties.py`) |
| **Database Upgrade `0002` -> `0003` & Backup** | Real SQLite migration + rollback safety | `pytest` (`test_upgrade_migration_0002_to_0003_creates_backup_and_preserves_balances`) |
| **Multilingual Voice Commands & Ambiguity Clarification** | **Tested with text only** (API + React + mocked Playwright routes) | `pytest` (`test_multilingual_voice_households_aliases_and_confirmation_safety`), Vitest, Playwright Chromium |
| **Actual Live Microphone Audio & Browser Speech Synthesis** | **Not executed automatically** (no live microphone/OS TTS audio run in headless test runner) | Browser `VoiceInputTransport` & `TTSProvider` abstractions verified via unit tests (`voice.test.js`, `speech.test.js`) |

---

## 3. Files Added or Modified in Phase 2

### Backend
- `backend/app/models/household.py` *(new)* — `CustomerAlias`, `HouseholdAccount`, `HouseholdMember`
- `backend/app/models/ledger.py` — Phase 2 customer, transaction, and ledger columns/indexes
- `backend/app/models/__init__.py` — Registered Phase 2 models
- `backend/alembic/versions/0003_phase2_customers_households.py` *(new)* — Non-destructive upgrade + backfill migration
- `backend/app/services/migration_service.py` — Pre-upgrade `.bak-*` SQLite backup on 0002->0003 + updated seed/legacy insert columns
- `backend/app/schemas/customer.py` *(new)*, `backend/app/schemas/household.py` *(new)*, `backend/app/schemas/ledger.py`
- `backend/app/repositories/customer_repo.py`, `backend/app/repositories/household_repo.py` *(new)*, `backend/app/repositories/ledger_repo.py`
- `backend/app/services/customer_service.py` *(new)*, `backend/app/services/household_service.py` *(new)*, `backend/app/services/ledger_service.py`
- `backend/app/services/entity_resolution_service.py` *(new)*, `backend/app/services/voice_service.py`
- `backend/app/i18n/locales/en-IN.json`, `hi-IN.json`, `te-IN.json`
- `backend/app/routers/customers.py` *(new)*, `backend/app/routers/households.py` *(new)*, `backend/app/routers/ledger.py`, `backend/app/main.py`
- `backend/tests/test_phase2_customers_households.py` *(new)*, `backend/tests/test_phase1_foundation.py` (updated expected Alembic head version)

### Frontend & Docs
- `frontend/src/api.js`, `frontend/src/reviewMachine.js`, `frontend/src/App.jsx`, `frontend/src/style.css`
- `frontend/src/components/StatementView.jsx` *(new)*, `CustomersPage.jsx` *(new)*, `HouseholdsPage.jsx` *(new)*
- `frontend/src/i18n/locales/en-IN/navigation.json`, `customers.json`, `transactions.json`; `hi-IN/navigation.json`; `te-IN/navigation.json`
- `frontend/src/__tests__/phase2.customers.households.test.jsx` *(new)*, `frontend/e2e/phase2-flows.spec.js` *(new)*
- `README.md`, `PHASE_2_IMPLEMENTATION_REPORT.md` *(new)*

---

## 4. Exact Test Commands & Executed Results

- **Backend Lint:** `cd backend; ruff check .` -> `All checks passed!`
- **Backend Type Check:** `cd backend; mypy app` -> `Success: no issues found in 50 source files`
- **Backend Tests:** `cd backend; pytest -p no:asyncio` -> **70 passed** (`test_api_examples.py`, `test_interpreter_properties.py`, `test_ledger_properties.py`, `test_phase1_1_hardening.py`, `test_phase1_foundation.py`, `test_phase2_customers_households.py`, `test_regressions.py`, `test_regressions_save.py`)
- **Frontend Lint:** `cd frontend; npm run lint` -> `0 errors, 0 warnings`
- **Frontend Unit Tests:** `cd frontend; npm run test` -> **106 passed** across **9 test files** (Vitest)
- **Frontend Production Build:** `cd frontend; npm run build` -> Built cleanly (`vite v8.4.2`)
- **Playwright Chromium E2E:** `cd frontend; npx playwright test e2e/layout.spec.js e2e/phase1-flows.spec.js e2e/phase2-flows.spec.js --reporter=list` -> **11 passed** (see note: legacy ad-hoc debug script `e2e/probe-buttons.spec.js` was excluded from this targeted run)
