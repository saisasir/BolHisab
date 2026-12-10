# BolHisab — Target Architecture

This document evaluates the current BolHisab architecture against the target Kirana Store Management System and defines the recommended frontend, backend, database, and service architecture.

---

## 1. Evaluation of Architectural Requirements

### 1.1 Does the current database support the proposed product?
**No.** The current SQLite schema (`backend/app/store.py`, `SCHEMA_VERSION = 2`) contains only 3 tables (`customers`, `transactions`, `idempotency_keys`) with:
- No `stores` or `users` (cannot isolate multiple shops or enforce role permissions).
- Monetary amounts stored as `REAL` (floating-point), which creates rounding drift across multi-line invoices, GST slabs, and partial settlements.
- No `households`, `products`, `product_batches`, `stock_movements`, `sales_invoices`, `suppliers`, `payments`, `notifications`, or `expenses` metadata.
- Hard deletion on `undo_transaction()` (`DELETE FROM transactions`), which is unsafe for accounting auditability once invoices and stock movements exist.

**Database Engine Recommendation:**
- **Primary / Self-Hosted & Docker Mode:** Keep **SQLite** (with `PRAGMA journal_mode = WAL`, `PRAGMA foreign_keys = ON`, `PRAGMA busy_timeout = 5000`) for single-store / local desktop / Docker Kirana deployments—zero operational overhead, fast local reads, easy file backups.
- **Cloud / Multi-Store / Multi-Terminal Mode:** Support **PostgreSQL** via SQLAlchemy Core/ORM (2.0) + **Alembic** migrations so the same schema and queries run cleanly on SQLite locally and PostgreSQL in production (solving Vercel's `/tmp` ephemeral storage problem).

### 1.2 Can the existing backend support transactional billing?
**Not in its current structure, though the foundation pattern (`BEGIN IMMEDIATE` + idempotency keys) is sound.**
Currently, all routes live in `backend/app/main.py` (283 lines) and all SQL lives in `backend/app/store.py` (479 lines). Item-level POS billing requires an atomic Unit-of-Work across 5+ tables simultaneously:
1. Validate customer/household credit limit (if paying on credit).
2. Lock & deduct `product_batches` in FEFO order.
3. Insert `stock_movements` (`sale`).
4. Create `sales_invoices` + `sales_invoice_items` (with snapshot cost, MRP, selling price, discount, GST).
5. Insert `payment_allocations` + `ledger_entries` (for Cash/UPI/Udhaar split) + `idempotency_keys`.

All of this must execute inside a **single database transaction** (`SERIALIZABLE` / `BEGIN IMMEDIATE` in SQLite; row-level `SELECT ... FOR UPDATE` on batches in PostgreSQL) with a domain service layer separating HTTP validation from business invariants.

### 1.3 How should inventory and sales be connected?
Use an **immutable stock ledger + batch-level remaining quantities** model:
- Every stock increase (GRN/arrival, customer return, positive audit adjustment) creates or updates a `product_batches` row (`qty_received`, `qty_remaining`, `cost_price_paise`, `mrp_paise`, `selling_price_paise`, `expiry_date`) and appends an immutable `stock_movements` row (`+qty_delta`).
- Every sale invoice item allocates from active batches of that `product_id` using **FEFO (First-Expired, First-Out)**—unexpired batches with the earliest `expiry_date` first, then `NULL`-expiry batches by `created_at` (FIFO)—unless the cashier selects a specific batch.
- Each `sales_invoice_item` records `batch_id` and `unit_cost_paise` at the moment of sale, enabling exact **COGS and gross profit** per bill even if supplier cost prices change later.
- **No hard deletes on finalized sales:** Voids or customer returns issue a compensating **Sales Return / Credit Note** that reverses ledger balances and restores `qty_remaining` (or records `spoilage_writeoff` if returned damaged) via a new `stock_movements` row.

### 1.4 How should household customer accounts work?
Use a **two-level hierarchy (`households` -> `customers`)**:
- `households` represents a family/billing account (`id`, `store_id`, `name` e.g. `"Sharma Family"`, `head_customer_id`, `shared_credit_limit_paise`, `phone`).
- `customers` represents individual shoppers (`id`, `store_id`, `household_id` nullable FK, `name`, `phone`, `relation_label`, `credit_limit_paise`).
- **Attribution vs Settlement:**
  - Every bill or credit entry records `customer_id` (who bought it) and resolves `account_id` / `household_id` (who owes it, if the customer belongs to a household, or individual `customer_id` otherwise).
  - Standalone customers (no `household_id`) work identically to today with zero friction.
  - Payments can settle the consolidated household balance, and statements can be viewed either **consolidated for the household** or **filtered by family member**.

### 1.5 How should the voice assistant interact with backend services?
Keep the core Round 3 safety principle—**voice never mutates financial or stock state directly without review**—and upgrade the interpreter into a **Hybrid Voice Orchestrator**:
1. **Speech Input (Frontend + Optional Backend Fallback):**
   - Primary: Browser `SpeechRecognition` using user-selected `voice_lang` (`en-IN`, `hi-IN`, `te-IN`, `ta-IN`, `mr-IN`, etc.).
   - Fallback: Audio capture (`MediaRecorder`) -> `POST /api/voice/transcribe` (for Whisper/Sarvam/cloud STT when browser STT is unavailable or noisy).
2. **NLU / Intent Resolution (`POST /api/interpret`):**
   - **Stage A (Fast Deterministic Path):** Handles simple commands (`"Ramesh credit 500"`, `"Ramesh jama 300"`, `"summary"`, `"balance"`) locally with <10 ms latency and zero API cost.
   - **Stage B (Catalogue & Entity Fuzzy Matcher):** Matches multilingual/Hinglish aliases against `products`, `customers`, `households`, and `suppliers` in the active store.
   - **Stage C (Optional LLM Structured Extractor):** When enabled via config/API key, parses complex multi-item / regional-language utterances (e.g., `"Ramesh ke ghar pe 2 kilo aata aur ek Tata namak likh do"`) into a strictly typed JSON schema (`ActionDraft`), grounded exclusively in DB entity IDs.
3. **Human-in-the-Loop Confirmation:**
   - Returns a structured draft (`DraftTransaction`, `DraftBillCart`, `DraftPayment`, `DraftStockArrival`, or read-only `QueryAnswer` / `Clarify`).
   - Frontend renders the editable draft (`ReviewCard` or pre-filled `POS Cart`), and user confirmation calls the standard transactional REST endpoints (`POST /api/bills`, `POST /api/ledger/entries`, etc.) with an `idempotency_key`.

### 1.6 How to implement reliable financial calculations?
1. **Integer Paise Everywhere in Storage & Domain Logic:**
   - Store all money as `INTEGER`/`BIGINT` in **paise** (`100 paise = ₹1`). Never store `REAL`/`FLOAT` for currency.
   - Convert to `Decimal` / formatted INR (`₹1,234.50`) only at presentation boundaries.
2. **Deterministic Line-Item Tax & Discount Math:**
   - Compute in integer paise using `ROUND_HALF_UP` (via Python `Decimal` only during percentage division, immediately quantized to integer paise):
     - `line_gross = round_half_up(qty * unit_price_paise)`
     - `line_after_discount = line_gross - line_discount_paise`
     - For GST-inclusive MRP/selling price (standard Indian Kirana practice): `taxable = round_half_up(line_after_discount * 10000 / (10000 + gst_rate_bps))`, `tax = line_after_discount - taxable`, split `cgst = tax // 2`, `sgst = tax - cgst` (ensuring `cgst + sgst == tax` with zero 1-paisa drift).
3. **Append-Only Accounting Invariant:**
   - Customer/household/supplier balances are derived from immutable `ledger_entries` (or reconciled against cached `balance_paise` updated atomically inside the same DB transaction).
   - Keep `idempotency_keys` scoped per `(store_id, key)` for all write endpoints (bills, payments, stock arrivals, expenses).
   - Replace `DELETE` undo after 30s (or altogether for bills) with compensating reversal entries (`reverses_entry_id`) so audit trails never break.

### 1.7 How to support multiple stores safely?
1. **Tenant Model:**
   - `stores` (`id`, `name`, `gstin`, `state_code`, `upi_vpa`, `settings_json`, `is_active`).
   - `users` (`id`, `name`, `phone`, `email`, `password_hash`, `is_active`).
   - `store_memberships` (`user_id`, `store_id`, `role` in `{'owner', 'manager', 'cashier'}`).
2. **Row-Level Tenant Isolation:**
   - Every business table (`customers`, `households`, `products`, `product_batches`, `stock_arrivals`, `stock_movements`, `suppliers`, `sales_invoices`, `payments`, `expenses`, `ledger_entries`, `notifications`, `idempotency_keys`) has a `NOT NULL store_id` foreign key and composite indexes `(store_id, ...)`.
   - FastAPI dependency `get_store_context()` extracts the authenticated user from JWT/session cookie, reads `X-Store-Id` (or default store), verifies an active `store_memberships` row, and passes a scoped `StoreContext(store_id, user_id, role)` into all services/repositories.
   - Repository base helpers require `store_id` on every `SELECT`/`UPDATE`/`DELETE`—no route accepts an unscoped ID lookup without `WHERE store_id = :store_id`.

### 1.8 How to preserve existing data during migrations?
Existing Round 2 / Round 3 SQLite databases (`customers`, `transactions`, `idempotency_keys`, `PRAGMA user_version = 2`) must migrate non-destructively:
1. **Pre-Migration Backup:** Before applying schema upgrades on SQLite, copy the `.db` file to `<db_path>.bak-<timestamp>`.
2. **Bootstrap Default Store & Owner:** Create `stores(id=1, name="Sai's General Store")` (or configured default) and an initial owner/migration flag so existing rows remain accessible.
3. **Non-Destructive Backfill:**
   - Assign `store_id = 1` to all existing `customers` and `transactions`.
   - Convert `transactions.amount` (`REAL`) -> `amount_paise = CAST(ROUND(amount * 100.0) AS INTEGER)` using `Decimal` verification in Python.
   - Preserve `created_at` timestamps (appending `+05:30` if naive Round 2 timestamp).
   - Map existing `transactions` (`credit`, `payment`, `expense`) into the new `ledger_entries` / `expenses` tables, preserving `id` references in `idempotency_keys`.
4. **Automated Post-Migration Verification:** Assert that per-customer net balances (`credit - payment`) and total outstanding balance before and after migration match to the exact paisa.

---

## 2. Core Architectural Pillar: Multilingual, i18n & Code-Switching Design

Multilingual and mixed-language support is a foundational layer shared across frontend UI, backend APIs, database entity schemas, and the voice pipeline—not a superficial translation layer.

### 2.1 Supported Locales & Three Independent Language Controls

Target locales (`BCP-47`):
- `en-IN` (English — India, mandatory universal fallback)
- `hi-IN` (Hindi), `te-IN` (Telugu), `ta-IN` (Tamil), `kn-IN` (Kannada), `mr-IN` (Marathi), `gu-IN` (Gujarati), `bn-IN` (Bengali), `ml-IN` (Malayalam), `pa-IN` (Punjabi), `or-IN` (Odia)

Each user/store maintains **three independent language preferences** stored in `user_preferences` / `store_settings`:
1. **`display_language`** (`en-IN` or any of the 10 Indian languages) — controls UI navigation, dashboard labels, forms, buttons, notifications, reports, and validation messages.
2. **`voice_input_language`** (`auto` or any of the 11 locales) — hints the speech recognizer when explicit locale is chosen, or enables automatic language/code-switch detection (`auto`).
3. **`voice_response_language`** (any of the 11 locales, or `match_display`) — controls localized spoken confirmation text and TTS voice selection.

### 2.2 Application Internationalization (i18n) Architecture

- **Frontend Dictionary System:** Use `i18next` + `react-i18next` with modular JSON namespaces (`common`, `nav`, `dashboard`, `billing`, `customers`, `inventory`, `suppliers`, `expenses`, `reports`, `voice`, `settings`, `validation`).
  - **Strict Fallback:** Every key resolves cleanly to `en-IN` if a regional translation key is missing (`fallbackLng: "en-IN"`).
  - **Zero Hardcoded Strings:** Enforce lint/CI checks that reject missing translation keys or hardcoded UI copy in feature components.
  - **Locale Formatting:** Wrap `Intl.NumberFormat(locale, { style: "currency", currency: "INR" })` (always Indian numbering `1,23,450.00`) and `Intl.DateTimeFormat(locale, { timeZone: "Asia/Kolkata" })` in a reusable `formatters.ts` utility.
- **Backend Localized Errors & Messages:**
  - API responses return **machine-readable `error_code` + structured `params`** alongside an English fallback `detail`, and optionally render localized messages using `Accept-Language` / `voice_response_language` via backend locale template bundles (`backend/app/i18n/{locale}.json`).
  - Example localized confirmations:
    - `en-IN`: `"₹500 has been added to Ramesh's account."`
    - `hi-IN`: `"रमेश के खाते में ₹500 जोड़ दिए गए हैं।"`
    - `te-IN`: `"రమేష్ ఖాతాలో ₹500 జోడించబడింది."`

### 2.3 Modular Speech Recognition (STT) & Speech Synthesis (TTS) Provider Architecture

Because browser Web Speech API has critical limitations for Indian Kirana stores, **both STT and TTS must sit behind replaceable provider interfaces**:

#### Provider Evaluation for Multilingual Indian Code-Switching Speech

| Provider / Approach | Mixed-Language / Code-Switching | Regional Coverage (11 Locales) | Latency | Cost | Data Privacy | Verdict |
|---|---|---|---|---|---|---|
| **Browser Web Speech API (`SpeechRecognition`)** | Poor (locks to one `lang`; mangles Hinglish/Tenglish into wrong script) | Inconsistent (good `en-IN`/`hi-IN` in Chrome; weak/missing `or-IN`/`pa-IN`; absent in Firefox/iOS Safari) | Low | Free | Audio sent to browser vendor (Google/Apple) | Keep as **zero-cost browser mode** for supported single-language Chrome sessions; **cannot be sole provider**. |
| **Sarvam AI (`Saaras` / `Saarika` STT + `Bulbul` TTS)** | **Strong** (purpose-built for Indian English + Hindi/Dravidian/Indo-Aryan code-switching) | Covers 10+ major Indian languages (check Odia/Punjabi release support at integration time) | Low–Medium (~300–700 ms) | Pay-per-minute API | Indian cloud residency; configurable retention | **Recommended Primary Cloud STT/TTS Adapter** for production code-switching. |
| **AI4Bharat `IndicConformer` / `IndicWhisper` + `IndicTTS` (Self-Hosted)** | Good (especially with domain fine-tuning/vocabulary biasing) | **Strongest open-weight coverage across all 11 Indian languages** | Low on GPU; High on CPU | Infra/GPU cost only (₹0/min API) | **100% on-prem / VPC private** | **Recommended Self-Hosted / Privacy-First Adapter** when GPU hosting is available. |
| **OpenAI Whisper (`whisper-large-v3` / `gpt-4o-transcribe`)** | Good for `en` + `hi`; weaker on regional Telugu/Tamil/Odia Kirana terms | Uneven across smaller Dravidian/Odia scripts | Medium (~500–1200 ms) | Pay-per-minute API | Cloud US/EU unless Azure/enterprise | **Secondary fallback adapter** for Hinglish/English auto-detect. |
| **Google Cloud STT v2 (`Chirp 2`)** | Moderate (phrase hints help, still struggles with mid-sentence script switching) | Broadest official BCP-47 support including `or-IN`, `pa-IN` | Low–Medium | Higher per-minute cost | Cloud regional endpoints | Viable enterprise fallback for under-served locales (`or-IN`). |

#### Modular Integration Design
- **Frontend (`voice.js`):** Abstract `VoiceInputTransport` supporting two modes:
  1. `BrowserWebSpeechTransport`: fast streaming transcripts when `voice_input_language` is supported and user selects local browser mode.
  2. `AudioCaptureTransport` (`MediaRecorder` Opus/WebM): records utterance (with silence/VAD stop) and uploads to `POST /api/v1/voice/transcribe` (passing `input_lang` or `"auto"` and active store vocabulary hints).
  3. **Manual Text / Wispr Flow Input:** Always enabled alongside mic input.
- **Backend (`services/stt/` & `services/tts/`):**
  - `STTProvider` protocol: `transcribe(audio_bytes, mime_type, language_hint, domain_hints) -> TranscriptResult(text, detected_language, confidence, alternatives)`.
  - `TTSProvider` protocol: browser `speechSynthesis` when a matching OS voice exists, falling back to `POST /api/v1/voice/speak` (server TTS audio stream) or text display when unavailable.

### 2.4 Hybrid Multilingual & Code-Switching Command Orchestrator

Upgrade `backend/app/interpreter.py` into a 4-stage `VoiceOrchestrator` pipeline:

1. **Stage 1 — Multilingual Normalization & Number/Unit Parser:**
   - Normalizes Unicode (`NFC`), Devanagari/Telugu/Tamil numerals (`५००` -> `500`), spoken Indian number words across languages (`ek`/`one`/`ఒకటి`, `do`/`two`/`రెండు`, `aadha`/`half`/`అర`, `dedh`/`1.5`, `dhai`/`2.5`, `sau`/`100`, `hazaar`/`1000`, `వంద`), and Kirana units (`kg`/`kilo`/`కిలో`, `g`/`gm`/`gram`, `l`/`litre`, `ml`, `pcs`/`packet`/`dabba`).
2. **Stage 2 — Deterministic Fast-Path Parser:**
   - Recognizes high-frequency patterns in English, native scripts, and transliteration (`add karo`, `likh do`, `jama`, `diya`, `kharcha`, `stock mein add karo`, `expire`, `అయ్యాయి`, `ఎంత`, etc.) in <10 ms with zero external API calls.
3. **Stage 3 — Store-Grounded Entity & Alias Resolver:**
   - Matches against active store DB tables:
     - `customers` & `households` (including phonetic/transliterated variants stored or indexed with trigram/Jaro-Winkler similarity).
     - `products` + `product_aliases` (multi-script & transliterated aliases per SKU: e.g., `["atta", "aata", "आटा", "గోధుమ పిండి"]`, `["milk", "doodh", "పాలు", "பால்"]`, `["sugar", "cheeni", "చక్కెర", "சர்க்கரை"]`).
     - `suppliers`, `expense_categories`, payment keywords (`UPI`, `Cash`, `GPay`, `PhonePe`, `Paytm`, `udhaar`).
   - **Strict Grounding Invariant:** Never invents customer IDs, household IDs, or product IDs. Unmatched or multi-match entities trigger structured `Clarify` options.
4. **Stage 4 — Optional LLM Structured Intent Extractor:**
   - Triggered only when Stages 2–3 cannot unambiguously classify a complex code-switched utterance (e.g., `"Ramesh bought 2 kilo atta aur 1 litre doodh"` or `"Kal expire hone wale products show karo"`).
   - Prompt includes **only** the top candidate DB entity records (IDs + names/aliases) from Stage 3 and enforces a strict Pydantic JSON output schema (`VoiceIntent` union: `BillDraftIntent`, `LedgerEntryIntent`, `PaymentIntent`, `StockArrivalIntent`, `ExpenseIntent`, `QueryIntent`, `ClarifyIntent`).
   - All prices, FEFO batch deductions, discounts, and GST totals are computed **deterministically by backend domain services**, never by the LLM.

### 2.5 Mandatory 8-Step Safety Pipeline

Every financial or stock-changing voice/text command enforces the exact flow:
1. **Transcribe** audio/speech or accept manual text (`transcript`, `detected_language`).
2. **Interpret** intent (`action`, `kind`, `items`, `payment_method`, `expiry_date`, etc.).
3. **Resolve** `customer_id`, `household_id`, `product_id`, `supplier_id` against active `store_id`.
4. **Display** structured editable preview (`ReviewCard` / `POS Draft Cart` / `Stock Arrival Draft`) showing exact resolved entities and INR impact.
5. **Clarify** when customer, product, quantity, amount, or intent is ambiguous (`action: "clarify"` with clickable choices—**never auto-save**).
6. **Authorize & Confirm** explicitly by an authenticated user with sufficient store role (`owner`/`manager`/`cashier`) before calling write APIs with an `idempotency_key`.
7. **Execute** deterministically inside an atomic database transaction.
8. **Respond** with localized confirmation text and optional TTS playback in `voice_response_language`.

### 2.6 Multilingual Test Dataset & Honest Coverage Tracking

Maintain a versioned benchmark suite (`backend/tests/datasets/multilingual_commands.json`) covering all 10 required categories:
1. English-only commands
2. Hindi-only commands (Devanagari)
3. Telugu-only commands (Telugu script)
4. Tamil-only commands (Tamil script)
5. Mixed English-Hindi (Hinglish) commands
6. Mixed English-Telugu (Tenglish) commands
7. Regional-language transliteration in Latin script
8. Native-script inputs across additional supported locales
9. Spoken Indian number & fraction variations (`sau`, `hazaar`, `dedh`, `aadha`, `paav`)
10. Ambiguous customer, household, and product names

Every release must generate a **Verified Language Coverage Matrix** separating:
- **Verified End-to-End** (tested UI dictionary + STT + NLU + TTS),
- **Text/NLU Verified Only** (dictionary + parser tested; browser/cloud STT limited), and
- **UI Fallback Only** (partial translations falling back to `en-IN`).

---

## 3. Recommended Target System Architecture

### 3.1 High-Level Diagram

```mermaid
flowchart TB
  subgraph Client["Frontend (React 19 + Vite + React Router + i18next)"]
    UI["Localized Pages: Dashboard, POS Billing, Customers/Households,<br/>Catalogue & Inventory, Batches & Expiry, Suppliers,<br/>Expenses, Reports/GST, Analytics, Settings"]
    VoiceUI["Modular Voice Bar & Draft Confirmation<br/>(Web Speech / MediaRecorder + Multilingual TTS)"]
    StoreCtx["Auth, Store Context & 3-Language Preferences"]
  end

  subgraph API["Backend Modular Monolith (FastAPI)"]
    MW["Auth, StoreContext, Locale & RateLimit Middleware"]
    Routers["Versioned Routers (/api/v1/*)<br/>auth, stores, customers, households, products,<br/>inventory, batches, suppliers, billing, payments,<br/>expenses, notifications, reports, analytics, voice"]
    Services["Deterministic Domain Services (Unit of Work)"]
    VoiceOrch["Hybrid Multilingual Voice Orchestrator<br/>(Normalizer + Deterministic + Entity Resolver + Optional LLM)"]
    SpeechSvc["Pluggable STT / TTS Provider Adapters"]
    ExpiryJob["Expiry & Discount Scanner Service"]
  end

  subgraph Data["Persistence Layer"]
    Repos["Tenant-Scoped Repositories (SQLAlchemy)"]
    Migrations["Alembic Migrations"]
    DB[("SQLite WAL (Local/Docker)<br/>or PostgreSQL (Cloud/Multi-Store)")]
  end

  VoiceUI -->|Audio / Transcript + Lang Prefs| Routers
  UI -->|JSON + Idempotency-Key| Routers
  Routers --> MW --> Services
  Routers --> VoiceOrch --> Repos
  Routers --> SpeechSvc
  Services --> Repos --> DB
  ExpiryJob --> Repos
  Migrations --> DB
```

### 3.2 Backend Folder Structure (Modular Monolith)

Keep a clean single deployable FastAPI service (no unnecessary microservices):

```text
backend/app/
├── main.py                 # App factory, exception handlers, router registration
├── core/
│   ├── config.py           # Typed settings (DB URL, JWT secret, STT/LLM keys, CORS)
│   ├── database.py         # SQLAlchemy engine/session (SQLite WAL + Postgres), UoW helper
│   ├── security.py         # Password hashing, JWT tokens, RBAC, write rate limiter
│   └── money.py            # Integer paise helpers, ROUND_HALF_UP GST & discount math
├── i18n/                   # Localized response & error templates (en-IN + regional JSON)
├── models/                 # SQLAlchemy ORM / Table definitions + Alembic env
├── schemas/                # Pydantic v2 request/response DTOs (incl. VoiceIntent)
├── repositories/           # Store-scoped data access & fuzzy alias queries
├── services/
│   ├── ledger_service.py   # Customer, household, supplier double-entry/append-only ledger
│   ├── inventory_service.py# Stock arrivals, batches, FEFO allocation, adjustments
│   ├── billing_service.py  # Atomic POS billing, split tender, returns
│   ├── expiry_service.py   # Expiry classification, notifications, discount recommendations
│   ├── expense_service.py  # Categorized shop expenses
│   ├── report_service.py   # Daybook, P&L, Udhaar aging, GST slabs, CSV/PDF exports
│   ├── analytics_service.py# Sales velocity, margins, dead stock, credit metrics
│   ├── voice_service.py    # Hybrid multilingual & code-switching command orchestrator
│   └── speech/             # Pluggable STTProvider & TTSProvider adapters (Web/Sarvam/Indic/Whisper)
└── routers/                # Thin FastAPI route handlers per domain
```

### 3.3 Core Target Database Schema (Entity Overview)

| Domain | Tables | Key Columns & Purpose |
|---|---|---|
| **Tenancy, Auth & Language** | `stores`, `users`, `store_memberships` | Store profile, GSTIN, state code, UPI VPA, `display_language`, `voice_input_language`, `voice_response_language`, role (`owner`/`manager`/`cashier`) |
| **Customers & Households** | `households`, `customers` | Optional `household_id` on `customers`, phonetic/transliterated aliases, shared vs individual credit limits, phone, address |
| **Catalogue & Inventory** | `categories`, `products`, `product_aliases`, `stock_arrivals`, `product_batches`, `stock_movements` | SKU, barcode, base unit, GST bps, HSN, `product_aliases(product_id, locale, alias, script_type)`, batch expiry date, cost/MRP/selling paise, `qty_remaining`, immutable movement audit |
| **Sales & Billing** | `sales_invoices`, `sales_invoice_items`, `sales_returns` | Invoice number, customer/household, subtotal/discount/tax/total paise, `batch_id` & `unit_cost` snapshot |
| **Suppliers & Expenses** | `suppliers`, `expense_categories`, `expenses` | Supplier GSTIN/terms, purchase payables, categorized shop expenses with payment mode |
| **Payments & Ledger** | `payments`, `payment_allocations`, `ledger_entries`, `idempotency_keys` | Unified Cash/UPI/Card/Credit tracking, customer/household/supplier balance ledger, reversals, store-scoped idempotency |
| **Intelligence & Alerts** | `notifications`, `discount_recommendations`, `voice_command_logs` | Near-expiry/expired/low-stock alerts, read/snooze state, clearance discount proposals, voice audit & accuracy telemetry |

### 3.4 Frontend Target Architecture (`frontend/src/`)

Refactor the monolithic `App.jsx` into feature modules while preserving the clean forest-green/warm-neutral visual design system:
- **Routing & i18n:** Add `react-router-dom` and `i18next`/`react-i18next` with persistent `AppShell` (Sidebar + Topbar + Global Voice Bar/Drawer + Notification Bell).
- **Locale Bundles (`frontend/src/i18n/locales/`):** Structured JSON dictionaries for `en-IN` (baseline) plus all 10 Indian target languages, with `Intl` currency/date formatters.
- **State & Data:** Query/cache hooks over `api.js` client + `AuthContext` (user, active `store_id`, 3 language settings).
- **Feature Modules:**
  - `features/auth/` — Login, onboarding, store switcher.
  - `features/voice/` — Modular `VoiceBar` (Web Speech + `MediaRecorder` audio capture + language/auto badge), `speech.js` (multi-locale TTS + server audio fallback), `DraftReviewModal` (single ledger entry, multi-item POS cart draft, stock arrival draft, or clarification).
  - `features/dashboard/` — Localized KPI cards, alerts widget, quick actions.
  - `features/billing/` — POS bill builder, barcode/search/voice item add, FEFO batch indicator, split payment, localized receipt print/share.
  - `features/customers/` — Customer directory, Household management, Customer/Household ledger & purchase history.
  - `features/inventory/` — Product catalogue (with multi-language alias editor), stock levels, GRN stock arrivals, batch & expiry tracker, discount recommendations.
  - `features/suppliers/` — Supplier directory, purchase bills, supplier ledger & payouts.
  - `features/expenses/` — Categorized expenses & filters.
  - `features/reports/` — Daybook, P&L, Udhaar aging, GST summary & export, Business Analytics charts.
  - `features/settings/` — Store profile, GSTIN, UPI VPA, **3 independent language selectors** (Display, Voice Input, Voice Response), staff roles, backup.

### 3.5 Backward Compatibility & Migration Note
- Keep existing `/api/dashboard`, `/api/customers`, `/api/transactions`, `/api/interpret`, and `/health` working (aliased under `/api/v1/*` with thin compatibility adapters) during transition phases so existing regression/property test invariants remain verifiable at every milestone.
