# BolHisab — Implementation Roadmap

This roadmap sequences the transformation of BolHisab from a single-file Round 3 prototype into a complete, multi-store, **multilingual & code-switching voice-first** Kirana Store Management System.

Because multilingual support and code-switching are core architectural requirements—not cosmetic add-ons—the i18n framework, three independent language settings, modular STT/TTS provider abstractions, and hybrid multilingual orchestrator begin in **Phase 1** and expand alongside every domain module.

---

## Phase Dependency Overview

```text
Phase 0 (Completed): Audit, Gap Analysis & Multilingual Architecture
   │
   ▼
Phase 1: Foundation — Modular Backend, Paise Migration, Auth, Multi-Store,
         Core i18n (11 Locales), 3-Language Settings & Modular Voice/STT Core
   │
   ├──► Phase 2: Customer Ledger, Households, Payment Modes & Multilingual Ledger Intents
   │       │
   │       ▼
   └──► Phase 3: Product Catalogue (+ Regional Aliases), Suppliers, Stock Arrivals & Batches
           │
           ▼
        Phase 4: Item-Level POS Billing (Voice-to-Cart Code-Switching), Sales & Purchase History
           │
           ├──► Phase 5: Shop Expenses, Expiry Tracking, Localized Alerts & Discount Recommendations
           │       │
           │       ▼
           ├──► Phase 6: Localized Reports, GST Compliance & Business Analytics
           │
           ▼
        Phase 7: Deep Code-Switching NLU (Optional LLM Extractor), Server STT/TTS Adapters
                 & 10-Category Multilingual Certification Suite
           │
           ▼
        Phase 8: Offline Resilience, Hardening & Production Deployment
```

---

## Phase 1: Foundation — Modular Backend, Paise Migration, Auth, Multi-Store & Multilingual Core

- **Objective:** Refactor the prototype monolith into a modular architecture with Alembic migrations, integer paise storage, user auth, multi-store isolation, a complete i18n infrastructure, three independent language settings, and modular STT/TTS interfaces.
- **Features:**
  - User login/registration & JWT/session auth (`owner`, `manager`, `cashier`).
  - Multi-store creation and store switching (replacing static `"Sai's General Store"` UI).
  - Settings & Store Profile baseline (`name`, `phone`, `address`, `gstin`, `upi_vpa`) + **3 independent language selectors**:
    - Display Language (`en-IN`, `hi-IN`, `te-IN`, `ta-IN`, `kn-IN`, `mr-IN`, `gu-IN`, `bn-IN`, `ml-IN`, `pa-IN`, `or-IN`)
    - Voice Input Language (`auto` or any of the 11 locales)
    - Voice Response Language (any of the 11 locales)
  - Full `i18next` + `react-i18next` setup with `en-IN` baseline dictionaries, locale date/currency formatters, and English fallback; zero hardcoded strings in new shell/navigation/dashboard/settings components.
  - Modular `VoiceInputTransport` (Web Speech API with configurable locale + `MediaRecorder` hook) and `TTSProvider` (`speechSynthesis` with configurable locale + server fallback hook).
  - Non-destructive migration of existing `customers`, `transactions` (`REAL` -> `amount_paise`), and `idempotency_keys`; append-only reversal entries alongside 30s undo.
- **Files Likely to Change:**
  - `backend/app/main.py` -> split into `core/`, `i18n/`, `models/`, `schemas/`, `repositories/`, `services/`, `routers/`.
  - `backend/app/store.py` -> SQLAlchemy + Alembic migrations (`backend/alembic/`).
  - `backend/app/security.py` -> password hashing, JWT verification, `get_store_context()`, RBAC guards.
  - `backend/app/interpreter.py` -> refactored into `services/voice_service.py` (Stage 1 normalizer + Stage 2 multilingual deterministic fast-path) & `services/speech/` (`STTProvider` / `TTSProvider` interfaces).
  - `backend/requirements.txt`, `backend/requirements-dev.txt` (align `pytest` / `pytest-asyncio`).
  - `frontend/src/App.jsx` -> extract `AppShell`, add `react-router-dom`, `i18next`, `AuthContext`, `StoreSwitcher`, `SettingsPage`.
  - `frontend/src/voice.js`, `frontend/src/speech.js` -> accept dynamic locale & `auto` mode instead of hardcoded `"en-IN"`.
  - `frontend/src/api.js` -> attach auth token, `X-Store-Id`, `Accept-Language`, and map backend `error_code` + `params`.
- **Database Changes:**
  - Add `stores`, `users`, `store_memberships`, `ledger_entries` (integer `amount_paise`), `alembic_version`.
  - Add `display_language`, `voice_input_language`, `voice_response_language` columns on `users` / `stores`.
  - Add `store_id` to `customers` and `idempotency_keys`; enable SQLite WAL + foreign keys; pre-migration `.bak` backup + balance checksum verification.
- **API Changes:**
  - `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `GET /api/v1/auth/me`
  - `GET/POST /api/v1/stores`, `PATCH /api/v1/stores/{id}`, `PATCH /api/v1/users/me/preferences`
  - `POST /api/v1/transactions/{id}/reverse`
  - `POST /api/v1/interpret` returns localized `message` + `message_key` + `params`; legacy `/api/*` endpoints preserved as store-scoped adapters.
- **Frontend Changes:**
  - `frontend/src/i18n/` (`en-IN` complete + structural resource files for all 10 Indian languages + fallback tests).
  - Login/onboarding, interactive sidebar store switcher, Settings page with 3 independent language dropdowns, React Router shell.
- **Tests Required:**
  - Migration tests against a seeded Round 3 SQLite DB verifying zero paisa drift.
  - Cross-store isolation and RBAC tests (`cashier` vs `owner`).
  - i18n key completeness, `en-IN` fallback, and independent 3-language preference persistence tests.
  - Existing 34 backend tests + frontend unit suite passing (Node >= 20.19 / 22).
- **Dependencies:** None (starting phase).
- **Risks:**
  - Breaking existing Round 3 `/api/*` contracts or `api/index.py` Vercel routing during refactor. Mitigation: keep compatibility router tests green on every commit.
  - Translation key drift across 11 languages. Mitigation: CI check enforcing `en-IN` canonical keys and valid fallback resolution.

---

## Phase 2: Customer Ledger, Households, Payment Modes & Multilingual Ledger Intents

- **Objective:** Upgrade the flat customer list into full Customer & Household Account Management with Cash/UPI/Card payment tracking and code-switched customer/household voice commands.
- **Features:**
  - Customer CRUD (create, edit phone/address, credit limit, archive, phonetic/transliterated aliases).
  - Household & Family Accounts (group members under a household, shared credit limit, consolidated vs member-wise statement).
  - Customer & Household Ledger Statements with running balance, overdue flags, and "Collect Payment" flow.
  - Payment modes (`Cash`, `UPI`, `Card`, `Bank`) with optional UTR/reference tracking.
  - Voice intents for English, Hindi, Telugu, Tamil, and code-switched ledger/payment commands (e.g., `"Ramesh ke account mein 500 add karo"`, `"Priya ne 300 rupees UPI se pay kiya"`) with localized confirmation responses.
- **Files Likely to Change:**
  - Backend: `models/customer.py`, `models/household.py`, `models/payment.py`, `services/ledger_service.py`, `services/voice_service.py`, `i18n/*.json`, `routers/customers.py`, `routers/households.py`, `routers/payments.py`.
  - Frontend: `features/customers/`, `features/payments/`, `reviewMachine.js` (payment mode + household attribution), `i18n/locales/*`.
- **Database Changes:**
  - Add `households(id, store_id, name, head_customer_id, phone, address, shared_credit_limit_paise)`.
  - Extend `customers` with `household_id`, `relation_label`, `aliases_json`, `address`, `credit_limit_paise`, `is_active`, `created_at`.
  - Add `payments(id, store_id, direction, party_type, party_id, method, amount_paise, reference_no, note, created_at)` linked to `ledger_entries`.
- **API Changes:**
  - `GET/POST/PATCH /api/v1/customers`, `GET /api/v1/customers/{id}/ledger`
  - `GET/POST/PATCH /api/v1/households`, `POST /api/v1/households/{id}/members`, `GET /api/v1/households/{id}/ledger`
  - `POST /api/v1/payments`, `GET /api/v1/payments`
- **Frontend Changes:**
  - Localized Customers & Households views, Customer Detail page with running ledger table, Payment Mode selector, UPI QR display, localized `ReviewCard` showing customer/household & payment method.
- **Tests Required:**
  - Household consolidated balance = sum of member credits minus household & member payments.
  - Code-switched credit & UPI payment voice intent tests (transliterated + native script) verifying 8-step confirmation safety.
  - Credit limit warning & concurrent payment idempotency tests.
- **Dependencies:** Phase 1.
- **Risks:**
  - Ambiguity between family member name and household name in voice commands. Mitigation: return `Clarify` with explicit member/household options before saving.

---

## Phase 3: Product Catalogue (with Regional Aliases), Suppliers, Stock Arrivals & Batch Inventory

- **Objective:** Build the product master with multi-script/transliterated aliases, supplier directory, stock arrival (GRN) intake, batch tracking, and immutable inventory movement ledger.
- **Features:**
  - Product Catalogue (SKU, barcode, category, unit, MRP, selling price, GST slab %, HSN, low-stock threshold).
  - **Multilingual Product Aliases (`product_aliases`):** Store English, native-script, and transliterated spellings per SKU (e.g., `atta` / `आटा` / `aata`, `milk` / `doodh` / `పాలు`, `sugar` / `cheeni` / `చక్కెర`).
  - Supplier Ledger (supplier directory, payables from stock arrivals, supplier payouts, statement).
  - Stock Arrivals / GRN (receive stock against supplier invoice with batch codes, mfg/expiry dates, cost price, MRP) + voice-assisted stock intake (`"20 milk packets stock mein add karo"`).
  - Inventory Management (live stock levels per product/batch, manual adjustments/shrinkage).
- **Files Likely to Change:**
  - Backend: `models/product.py`, `models/supplier.py`, `models/inventory.py`, `services/inventory_service.py`, `services/supplier_service.py`, `services/voice_service.py` (product alias resolver), `routers/products.py`, `routers/inventory.py`, `routers/suppliers.py`.
  - Frontend: `features/catalogue/`, `features/inventory/`, `features/suppliers/`, `i18n/locales/*`.
- **Database Changes:**
  - Add `categories`, `products`, `product_aliases(id, store_id, product_id, locale, alias, script_type)`, `suppliers`, `stock_arrivals`, `product_batches`, `stock_movements`.
- **API Changes:**
  - `GET/POST/PATCH /api/v1/products`, `GET /api/v1/products/barcode/{code}`, `POST /api/v1/products/{id}/aliases`
  - `GET/POST/PATCH /api/v1/suppliers`, `GET /api/v1/suppliers/{id}/ledger`, `POST /api/v1/suppliers/{id}/payments`
  - `GET/POST/api/v1/stock-arrivals`, `GET /api/v1/inventory`, `GET /api/v1/batches`, `POST /api/v1/inventory/adjustments`
- **Frontend Changes:**
  - Localized Product Catalogue + Alias tag manager, Receive Stock (GRN) form, Batch viewer, Supplier directory & ledger screen, Stock-arrival voice review draft.
- **Tests Required:**
  - Property test: `batch.qty_remaining == SUM(stock_movements.qty_delta)` for every batch and product.
  - Fuzzy/alias lookup tests across English, Devanagari, Telugu, Tamil, and Latin transliterations (never fabricating `product_id`).
  - Supplier payable balance invariant tests.
- **Dependencies:** Phase 1, Phase 2.
- **Risks:**
  - Unit conversion complexity (`kg` vs `g`, `packet` vs `pcs`). Mitigation: enforce canonical base unit per SKU with explicit voice/POS unit multipliers (`1 kg = 1000 g`).

---

## Phase 4: Item-Level POS Billing, Voice-to-Cart & Customer Purchase History

- **Objective:** Enable fast item-level Kirana billing (manual, barcode, and code-switched voice-to-cart) with atomic FEFO batch deduction, GST math, split tender, and itemized purchase history.
- **Features:**
  - POS / Item-level Billing & Sales (search/barcode/voice cart, quantity/unit adjustment, discounts, GST calculation, FEFO batch allocation).
  - Code-switched multi-item voice billing (e.g., `"Ramesh bought 2 kilo atta aur 1 litre doodh"`) resolving into an editable Draft Cart for confirmation—never auto-saved.
  - Split payment support (Cash + UPI + Customer/Household Udhaar).
  - Sales Returns / Bill Voiding (compensating ledger + batch restoration).
  - Customer & Household Purchase History (itemized past bills, top items, repeat bill).
- **Files Likely to Change:**
  - Backend: `models/sales.py`, `services/billing_service.py`, `services/voice_service.py` (multi-item + unit/quantity slot parser), `core/money.py`, `routers/billing.py`, `routers/customers.py`.
  - Frontend: `features/billing/` (POS screen, cart, checkout modal, localized receipt), `features/customers/` (Purchase History tab), `features/voice/` (Draft Cart review modal), `i18n/locales/*`.
- **Database Changes:**
  - Add `sales_invoices`, `sales_invoice_items`, `sales_returns`, `sales_return_items`.
  - Link `payments.invoice_id` and `ledger_entries.reference_id`.
- **API Changes:**
  - `POST /api/v1/bills` (atomic checkout with `idempotency_key`), `GET /api/v1/bills`, `GET /api/v1/bills/{id}`
  - `POST /api/v1/bills/{id}/return`
  - `GET /api/v1/customers/{id}/purchases`, `GET /api/v1/households/{id}/purchases`
- **Frontend Changes:**
  - Localized POS workspace, Voice-to-Cart confirmation card, split tender checkout, printable/WhatsApp receipt in store/customer language, Customer Purchase History tab.
- **Tests Required:**
  - Atomic rollback test: insufficient stock or invalid split tender leaves batches, movements, invoices, and customer balances untouched.
  - FEFO order test across multiple batches.
  - GST inclusive/exclusive rounding tests (`cgst + sgst == total_tax` exact to 1 paisa).
  - End-to-end voice-to-cart -> edit/confirm -> persisted bill + deducted batch + updated customer balance tests.
- **Dependencies:** Phase 2, Phase 3.
- **Risks:**
  - Concurrent POS checkouts selling the last unit of the same batch. Mitigation: `BEGIN IMMEDIATE` (SQLite) / `SELECT ... FOR UPDATE` (Postgres) on `product_batches`.

---

## Phase 5: Shop Expenses, Expiry Tracking, Localized Alerts & Discount Recommendations

- **Objective:** Complete operational store controls with categorized expenses, automated expiry monitoring, localized alert notifications, and margin-safe discount recommendations.
- **Features:**
  - Categorized Shop Expenses (Rent, Electricity, Salary, Transport, Packaging, Vendor, Payment Mode, filters, voice expense commands).
  - Expiry Tracking dashboard (Expired, Critical <=7d, Warning <=30d, Watch <=60d, batch write-off) + voice expiry queries (`"Kal expire hone wale products show karo"`).
  - Localized Expiry & Low-Stock Notification Center (bell badge, dashboard banner, read/snooze, configurable thresholds).
  - Discount Recommendations engine (rules based on days-to-expiry, stock remaining, sales velocity, cost margin floor; one-click apply to POS).
- **Files Likely to Change:**
  - Backend: `models/expense.py`, `models/notification.py`, `services/expense_service.py`, `services/expiry_service.py`, `services/billing_service.py`, `services/voice_service.py` (expiry/expense/discount intents), `i18n/*.json`, `routers/expenses.py`, `routers/expiry.py`, `routers/notifications.py`.
  - Frontend: `features/expenses/`, `features/inventory/ExpiryTracker.jsx`, `features/inventory/DiscountRecommendations.jsx`, topbar `NotificationBell`, `i18n/locales/*`.
- **Database Changes:**
  - Add `expense_categories`, `expenses`, `notifications` (store template key + params for runtime localization), `discount_recommendations` (plus promo price on `product_batches`).
- **API Changes:**
  - `GET/POST/PATCH /api/v1/expenses`, `GET /api/v1/expense-categories`
  - `GET /api/v1/expiry/batches`, `POST /api/v1/batches/{id}/writeoff`
  - `GET /api/v1/notifications`, `POST /api/v1/notifications/scan`, `POST /api/v1/notifications/{id}/read`, `POST /api/v1/notifications/{id}/snooze`
  - `GET /api/v1/discounts/recommendations`, `POST /api/v1/discounts/recommendations/{id}/apply`, `POST /api/v1/discounts/recommendations/{id}/dismiss`
- **Frontend Changes:**
  - Localized Expenses tab, Expiry & Alerts tab, Notification drawer, Discount Recommendation cards with "Apply to POS".
- **Tests Required:**
  - Expiry bucket boundary tests (0, 7, 30, 60 days in IST).
  - Notification deduplication and localization tests.
  - Discount floor tests + POS integration test.
- **Dependencies:** Phase 3, Phase 4.
- **Risks:**
  - Alert fatigue from noisy notifications. Mitigation: per-batch deduplication, severity tiers, and snooze controls.

---

## Phase 6: Localized Reports, GST Compliance & Business Analytics

- **Objective:** Provide financial accountability, tax-ready GST summaries, and actionable business insights—localized in the shopkeeper's chosen display language and queryable by voice.
- **Features:**
  - Financial Reports: Daybook / Cashbook, Profit & Loss, Udhaar Aging Report.
  - GST Reports: Slab-wise output tax (`0%`, `5%`, `12%`, `18%`, `28%`), HSN summary, Purchase ITC summary, CSV/PDF export.
  - Business Analytics: Revenue & profit trends, payment-mode split, top/slow-moving SKUs, credit collection rate, expiry waste metrics.
  - Voice analytics/sales queries across languages (e.g., `"ఈరోజు sales ఎంత అయ్యాయి?"`).
- **Files Likely to Change:**
  - Backend: `services/report_service.py`, `services/analytics_service.py`, `services/voice_service.py`, `routers/reports.py`, `routers/analytics.py`.
  - Frontend: `features/reports/`, `features/analytics/`, `i18n/locales/*`.
- **Database Changes:**
  - Composite reporting indexes on `(store_id, created_at)` across `sales_invoices`, `ledger_entries`, `expenses`, `stock_movements`.
- **API Changes:**
  - `GET /api/v1/reports/daybook`, `/reports/pnl`, `/reports/aging`, `/reports/gst`, `/reports/export?type=...&format=csv`
  - `GET /api/v1/analytics/overview`, `/analytics/products`, `/analytics/credit`
- **Frontend Changes:**
  - Localized Reports & GST hub with date-range selector, locale-formatted numbers/headers, and CSV export; Analytics charts.
- **Tests Required:**
  - P&L reconciliation test (`revenue - cogs - expenses - writeoffs == net_profit`).
  - GST slab aggregation test and CSV injection neutralization tests.
  - Multilingual sales/summary voice query tests.
- **Dependencies:** Phase 4, Phase 5.
- **Risks:**
  - Slow aggregation queries as invoice volume grows. Mitigation: composite `(store_id, created_at)` indexes and bounded date ranges.

---

## Phase 7: Deep Code-Switching NLU, Server STT/TTS Adapters & Multilingual Certification

- **Objective:** Deliver production-grade audio transcription (with automatic language/code-switch detection), optional structured LLM intent extraction for complex multi-clause commands, regional TTS fallback, and full 10-category multilingual verification.
- **Features:**
  - Pluggable server STT integration (`POST /api/v1/voice/transcribe`) with Indian code-switching provider (e.g., Sarvam AI / self-hosted IndicWhisper) + `auto` language detection + store-vocabulary biasing, with graceful fallback to Web Speech API and manual text input.
  - Optional LLM structured extractor (Stage 4 of `VoiceOrchestrator`) bounded to Pydantic `VoiceIntent` schemas and active store DB entity candidates, handling complex regional/mixed-language syntax across all 11 locales.
  - Server TTS audio synthesis fallback (`POST /api/v1/voice/speak`) when browser `speechSynthesis` lacks an OS voice for the user's `voice_response_language` (e.g., `te-IN`, `or-IN`, `ml-IN`).
  - Full translation completion & QA pass across all 11 target locale bundles (`en-IN`, `hi-IN`, `te-IN`, `ta-IN`, `kn-IN`, `mr-IN`, `gu-IN`, `bn-IN`, `ml-IN`, `pa-IN`, `or-IN`).
- **Files Likely to Change:**
  - Backend: `services/speech/sarvam_adapter.py` (or chosen provider), `services/speech/whisper_adapter.py`, `services/voice_service.py` (Stage 4 LLM structured extractor), `routers/voice.py`, `models/voice_log.py`, `i18n/*.json`.
  - Frontend: `features/voice/` (`AudioCaptureTransport`, waveform animation, server TTS playback), `frontend/src/i18n/locales/*.json`.
- **Database Changes:**
  - Add `voice_command_logs(id, store_id, user_id, input_lang, detected_lang, transcript, parsed_intent_json, status, created_at)`.
- **API Changes:**
  - `POST /api/v1/voice/transcribe` (multipart audio -> transcript + detected language + confidence)
  - `POST /api/v1/voice/speak` (localized text + target locale -> audio stream)
  - `GET /api/v1/voice/capabilities` (reports live STT/TTS support status per locale honestly)
- **Frontend Changes:**
  - Mic mode indicator (Browser vs Cloud/Auto-Detect), audio recording UI for unsupported browsers, voice-command history/audit view.
- **Tests Required:**
  - **Mandatory 10-Category Multilingual Dataset (`backend/tests/datasets/multilingual_commands.json`)** executed end-to-end (speech/text -> interpret -> review -> confirm -> DB state):
    1. English-only
    2. Hindi-only (Devanagari)
    3. Telugu-only (Telugu script)
    4. Tamil-only (Tamil script)
    5. Mixed English-Hindi (Hinglish)
    6. Mixed English-Telugu (Tenglish)
    7. Regional transliteration in Latin script
    8. Native-script inputs across remaining supported locales
    9. Spoken Indian number & fraction variations
    10. Ambiguous customer, household, and product names
  - Generate and publish **Verified Language Coverage Report** documenting exact per-language STT, TTS, NLU, and UI verification status and any provider limitations.
- **Dependencies:** Phases 1–6.
- **Risks:**
  - External STT/LLM API latency, cost spikes, or internet outages in Kirana stores. Mitigation: deterministic Stage 1–3 local parser handles common commands without LLM/network; audio/LLM calls carry strict timeouts and never auto-save unconfirmed drafts.
  - Uneven STT/TTS quality on low-resource locales (`or-IN`, `pa-IN`). Mitigation: `GET /api/v1/voice/capabilities` explicitly surfaces verified vs text-only support instead of claiming false coverage.

---

## Phase 8: Offline Resilience, Hardening & Production Deployment

- **Objective:** Harden security, performance, backup/restore, and deployment across Docker/on-prem and cloud environments.
- **Features:**
  - Full-stack E2E Playwright suite against a live backend (including multilingual UI + voice-to-bill flows).
  - Store data export/backup & restore (JSON/SQLite snapshot).
  - Persistent cloud database support (PostgreSQL) eliminating Vercel `/tmp` ephemeral storage risk.
  - Distributed rate limiting (Redis/DB) when multi-instance, structured logging, security audit.
- **Files Likely to Change:**
  - `docker-compose.yml`, `vercel.json`, `api/index.py`, `backend/Dockerfile`, `frontend/Dockerfile`, `frontend/e2e/`.
- **Database Changes:**
  - Production PostgreSQL verification of all Alembic migrations.
- **API Changes:**
  - `GET /api/v1/stores/{id}/backup` (owner-only).
- **Frontend Changes:**
  - PWA / offline read-only cache indicator and graceful degraded mode when cloud STT/LLM is offline (local deterministic text command fallback).
- **Tests Required:**
  - End-to-end Playwright flows across multiple locales (Auth -> Stock Arrival -> Voice POS Bill -> Household Payment -> Expiry Discount -> GST Report) against live FastAPI + DB.
  - Load/concurrency tests on batch checkout and rate limiter.
- **Dependencies:** Phases 1–7.
- **Risks:**
  - SQLite concurrency bottlenecks in multi-worker cloud setups. Mitigation: WAL single-writer for local/Docker or PostgreSQL for multi-worker cloud deployments.
