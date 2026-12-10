# BolHisab — Feature Gap Analysis

**Baseline:** BolHisab repository at `round3-stabilisation` (`640e8bc`)  
**Target:** Comprehensive, voice-first Kirana Store Management System for Indian small grocery stores.

Status legend:
- **Functional:** End-to-end working capability for the target scope.
- **Partially Implemented:** Basic foundation exists, but major Kirana-grade requirements are missing.
- **UI-Only / Placeholder:** Visual element exists in UI with static/hardcoded data and no backend/interaction.
- **Completely Missing:** No backend schema, no API, and no UI exists.

---

## Summary Matrix

| # | Target Feature | Current Status |
|---|---|---|
| 1 | Dashboard | Partially Implemented |
| 2 | Customer Ledger | Partially Implemented |
| 3 | Household and Family Accounts | Completely Missing |
| 4 | Transactions | Partially Implemented |
| 5 | Item-level Billing and Sales | Completely Missing |
| 6 | Product Catalogue | Completely Missing |
| 7 | Inventory Management | Completely Missing |
| 8 | Stock Arrivals and Batch Tracking | Completely Missing |
| 9 | Supplier Ledger | Completely Missing |
| 10 | Shop Expenses | Partially Implemented |
| 11 | Payment Management | Partially Implemented |
| 12 | Expiry Tracking | Completely Missing |
| 13 | Expiry Notifications | Completely Missing |
| 14 | Discount Recommendations | Completely Missing |
| 15 | Customer Purchase History | Completely Missing |
| 16 | Reports and GST | Partially Implemented (minimal daily summary only) |
| 17 | Business Analytics | Completely Missing |
| 18 | Multilingual Voice Assistant | Partially Implemented (`en-IN` + 6 Hinglish keywords) |
| 19 | Settings and Store Management | UI-Only / Placeholder |

---

## Detailed Gap Breakdown (All 19 Features)

### 1. Dashboard
- **Status:** Partially Implemented
- **Existing Files & Components:** `frontend/src/App.jsx` (`Stat`, overview tab panels, `voice-card`), `backend/app/main.py`, `backend/app/store.py`
- **Existing API Endpoints:** `GET /api/dashboard`, `GET /api/customers`, `GET /api/transactions`, `GET /health`
- **Existing Database Tables:** `customers`, `transactions` (aggregated at query time)
- **Missing Backend Functionality:**
  - Today's cash sales vs credit sales vs total revenue and estimated gross profit.
  - Payment-mode breakdown (Cash vs UPI vs Card collected today).
  - Counts/lists of low-stock products, expiring-soon batches, expired stock value, and overdue customers.
  - Store-scoped dashboard queries and date-range comparison (vs yesterday / last 7 days).
- **Missing Frontend Functionality:**
  - Quick-action shortcuts (New Bill, Record Stock Arrival, Add Payment, Add Expense).
  - Expiry & low-stock alert widgets, overdue udhaar list, cash-drawer summary.
  - Interactive drill-downs from KPI cards to filtered views.
- **Dependencies:** Transactions, Item-level Billing, Inventory, Expiry Tracking, Payment Management, Settings/Multi-store.

### 2. Customer Ledger
- **Status:** Partially Implemented
- **Existing Files & Components:** `frontend/src/App.jsx` (`CustomerList`, search filter `query`), `backend/app/store.py` (`list_customers`, `balance_for`, `known_customer_names`), `backend/app/main.py`
- **Existing API Endpoints:** `GET /api/customers`, `POST /api/interpret` (balance query)
- **Existing Database Tables:** `customers(id, name, phone)` + `transactions`
- **Missing Backend Functionality:**
  - `POST /api/customers`, `GET /api/customers/{id}`, `PATCH /api/customers/{id}`, archive/soft-delete.
  - Fields for `phone`, `address`, `credit_limit_paise`, `opening_balance_paise`, `household_id`, `status`, `notes`, `created_at`.
  - Per-customer paginated ledger statement (`GET /api/customers/{id}/ledger`) with running balance and aging (`days_overdue`).
  - Manual customer-specific payment reminder log / WhatsApp link generation.
- **Missing Frontend Functionality:**
  - Create/Edit Customer modal; display/edit phone number (`phone` is currently fetched by `api.js` but never rendered in `App.jsx`).
  - Customer detail drawer/page showing running ledger, credit limit warning, "Collect Payment" shortcut, and purchase history.
  - Filter by "Has Outstanding Balance" / "Overdue" / "Settled".
- **Dependencies:** Household Accounts, Transactions, Payment Management, Customer Purchase History.

### 3. Household and Family Accounts
- **Status:** Completely Missing
- **Existing Files & Components:** None (only flat `customers` exist)
- **Existing API Endpoints:** None
- **Existing Database Tables:** None
- **Missing Backend Functionality:**
  - `households` table (`id`, `store_id`, `name`, `head_customer_id`, `phone`, `address`, `shared_credit_limit_paise`, `billing_cycle`).
  - Linking `customers.household_id` with `relationship_label` (e.g., Head, Spouse, Child) and `can_buy_on_credit` flag.
  - Aggregated household balance, consolidated household ledger statement, and household-level payment settlement (while retaining which family member made each purchase).
  - Voice/search resolution for household names vs individual family member names.
- **Missing Frontend Functionality:**
  - Households view/tab, Create/Manage Household UI, Add/Remove family member controls, consolidated vs member-breakdown toggle in Customer/Household Ledger and POS Billing.
- **Dependencies:** Customer Ledger, Item-level Billing, Payment Management, Store Management.

### 4. Transactions
- **Status:** Partially Implemented
- **Existing Files & Components:** `frontend/src/App.jsx` (`TransactionList`, `ReviewCard`), `frontend/src/reviewMachine.js`, `frontend/src/api.js`, `backend/app/main.py`, `backend/app/store.py`
- **Existing API Endpoints:** `GET /api/transactions?limit=`, `POST /api/transactions`, `DELETE /api/transactions/{id}` (30s undo)
- **Existing Database Tables:** `transactions(id, customer_id, kind, amount, note, created_at)`, `idempotency_keys`
- **Missing Backend Functionality:**
  - Pagination (cursor/offset), filtering by `kind`, `customer_id`, `household_id`, `date_from`/`date_to`, `payment_mode`, and text search (currently hard-capped at `limit <= 100` in `main.py` and `20` in `App.jsx`).
  - Safe post-30s correction via **reversal/void/adjustment entries** (current `DELETE` hard-deletes rows within 30s and blocks any correction afterward).
  - Unified ledger/journal support for sales invoices, sales returns, supplier purchases, supplier payments, and stock adjustments.
  - Integer paise storage (`amount_paise`) instead of SQLite `REAL`.
- **Missing Frontend Functionality:**
  - Filter bar, date-range picker, search box, pagination/"Load more", transaction detail modal, and manual "+ New Transaction" form independent of voice.
- **Dependencies:** Store Management, Item-level Billing, Payment Management, Supplier Ledger, Shop Expenses.

### 5. Item-level Billing and Sales
- **Status:** Completely Missing
- **Existing Files & Components:** None (`credit` transactions only record a lump-sum `amount` and free-text `note` like `"Items sold on credit"`).
- **Existing API Endpoints:** None
- **Existing Database Tables:** None
- **Missing Backend Functionality:**
  - `sales_invoices` and `sales_invoice_items` tables (invoice number, store_id, customer_id, household_id, subtotal, discount, tax/CGST/SGST, grand_total, paid_amount, credit_amount, status).
  - Atomic billing service (`POST /api/bills`): validates prices/quantities, deducts inventory batches (FEFO), creates stock movements, creates invoice + line items, records payment splits, and posts udhaar ledger entry in one DB transaction.
  - Sales returns / partial refunds (`POST /api/bills/{id}/return`) and voiding.
- **Missing Frontend Functionality:**
  - POS / Billing workspace: product search/barcode/voice-add cart, quantity/unit adjustment, line-level & bill-level discount, GST breakdown, customer/household selector, split-payment modal (Cash + UPI + Credit/Udhaar), printable/shareable bill receipt.
- **Dependencies:** Product Catalogue, Inventory Management, Stock Arrivals & Batch Tracking, Customer Ledger, Household Accounts, Payment Management.

### 6. Product Catalogue
- **Status:** Completely Missing
- **Existing Files & Components:** None
- **Existing API Endpoints:** None
- **Existing Database Tables:** None
- **Missing Backend Functionality:**
  - `products` table (SKU, barcode/EAN, name, local/Hinglish aliases for voice matching, category, brand, base unit e.g. `pcs`/`kg`/`g`/`L`/`ml`, `mrp_paise`, `default_selling_price_paise`, `gst_rate_bps`, `hsn_code`, `is_perishable`, `low_stock_threshold`, `active`).
  - `categories` and `product_aliases` (for fuzzy & multilingual voice resolution like `"Aashirvaad atta 5kg"` / `"cheeni"`).
  - CRUD endpoints (`GET/POST/PATCH /api/products`, barcode lookup, fuzzy search).
- **Missing Frontend Functionality:**
  - Product Catalogue page, Add/Edit Product form, category filter, barcode input, alias tags, GST slab selector, quick price update.
- **Dependencies:** Store Management, Inventory Management, Voice Assistant.

### 7. Inventory Management
- **Status:** Completely Missing
- **Existing Files & Components:** None
- **Existing API Endpoints:** None
- **Existing Database Tables:** None
- **Missing Backend Functionality:**
  - `stock_movements` immutable ledger (`arrival`, `sale`, `return`, `adjustment`, `spoilage_writeoff`, `transfer`) and materialized/computed current stock per product (`SUM(quantity_delta)` or `SUM(batches.qty_remaining)`).
  - Low-stock detection (`current_qty <= low_stock_threshold`), manual stock audit/adjustment endpoint (`POST /api/inventory/adjustments`) with reason codes (damage, shrinkage, count correction).
- **Missing Frontend Functionality:**
  - Inventory dashboard showing in-stock, low-stock, and out-of-stock SKUs, stock valuation (cost & retail), adjustment modal, and movement history timeline.
- **Dependencies:** Product Catalogue, Stock Arrivals & Batch Tracking, Item-level Billing.

### 8. Stock Arrivals and Batch Tracking
- **Status:** Completely Missing
- **Existing Files & Components:** None (only a generic expense keyword `"stock"` exists in `interpreter.py`)
- **Existing API Endpoints:** None
- **Existing Database Tables:** None
- **Missing Backend Functionality:**
  - `stock_arrivals` (GRN / purchase bill header: supplier_id, invoice_no, arrival_date, total_cost, payment_status) and `product_batches` (`product_id`, `arrival_id`, `batch_code`, `mfg_date`, `expiry_date`, `qty_received`, `qty_remaining`, `cost_price_paise`, `mrp_paise`, `selling_price_paise`).
  - Atomic `POST /api/stock-arrivals` creating GRN, batches, `stock_movements`, and supplier payable ledger entry.
  - FEFO (First-Expired, First-Out) allocation helper used by Item-level Billing.
- **Missing Frontend Functionality:**
  - Receive Stock / GRN form (pick supplier, scan/select products, enter batch no., qty, cost price, MRP, expiry date), Batch Inspector per product.
- **Dependencies:** Product Catalogue, Supplier Ledger, Inventory Management, Expiry Tracking.

### 9. Supplier Ledger
- **Status:** Completely Missing
- **Existing Files & Components:** None
- **Existing API Endpoints:** None
- **Existing Database Tables:** None
- **Missing Backend Functionality:**
  - `suppliers` table (`name`, `phone`, `gstin`, `address`, `category`, `payment_terms_days`, `opening_balance_paise`).
  - `supplier_transactions` / unified `ledger_entries` tracking purchase payables (`credit` owed to supplier) and payouts (`payment` made to supplier).
  - Endpoints: `GET/POST/PATCH /api/suppliers`, `GET /api/suppliers/{id}/ledger`, `POST /api/suppliers/{id}/payments`.
- **Missing Frontend Functionality:**
  - Suppliers tab/directory, Add/Edit Supplier modal, supplier payable balance list, supplier ledger statement, "Pay Supplier" modal.
- **Dependencies:** Stock Arrivals & Batch Tracking, Payment Management, Store Management.

### 10. Shop Expenses
- **Status:** Partially Implemented
- **Existing Files & Components:** `frontend/src/App.jsx` (renders expense rows in `TransactionList` and `ReviewCard` with `"Shop expense"` / `note`), `backend/app/main.py`, `backend/app/store.py`, `backend/app/interpreter.py` (`EXPENSE_WORDS`)
- **Existing API Endpoints:** `POST /api/transactions` with `kind="expense"` (`customer` forbidden), `GET /api/transactions`
- **Existing Database Tables:** `transactions` (`kind='expense'`, `customer_id=NULL`)
- **Missing Backend Functionality:**
  - Dedicated `expenses` metadata or `expense_categories` (`Rent`, `Electricity`, `Staff Salary`, `Transport/Hamali`, `Packaging`, `Misc`, etc.).
  - Payment mode (`Cash`/`UPI`/`Bank`), vendor/payee name, GST input tax credit flag, attachment/receipt reference, date filtering, and category totals.
- **Missing Frontend Functionality:**
  - Dedicated Expenses view with category breakdown, "+ Add Expense" form, category chips, date/category filters, and edit/reverse capability.
- **Dependencies:** Payment Management, Reports and GST, Store Management.

### 11. Payment Management
- **Status:** Partially Implemented
- **Existing Files & Components:** `frontend/src/App.jsx`, `backend/app/main.py`, `backend/app/store.py`, `backend/app/interpreter.py` (`PAYMENT_WORDS`)
- **Existing API Endpoints:** `POST /api/transactions` with `kind="payment"` (customer udhaar receipt only)
- **Existing Database Tables:** `transactions` (`kind='payment'`)
- **Missing Backend Functionality:**
  - `payments` entity capturing `direction` (`inflow` / `outflow`), `party_type` (`customer` / `household` / `supplier` / `expense`), `method` (`cash` / `upi` / `card` / `bank_transfer`), `reference_id` (UPI UTR/txn ID), `invoice_id` allocation.
  - Split tender support (e.g., ₹200 Cash + ₹300 UPI + ₹150 Udhaar on one ₹650 bill).
  - Store UPI VPA configuration for generating UPI payment links / QR payloads.
- **Missing Frontend Functionality:**
  - Payment mode selector in billing, customer payment collection, supplier payout, and expense entry; UPI QR modal; payment mode filter and Cash vs UPI reconciliation summary.
- **Dependencies:** Customer Ledger, Household Accounts, Item-level Billing, Supplier Ledger, Shop Expenses, Settings.

### 12. Expiry Tracking
- **Status:** Completely Missing
- **Existing Files & Components:** None
- **Existing API Endpoints:** None
- **Existing Database Tables:** None
- **Missing Backend Functionality:**
  - Queries over `product_batches` where `qty_remaining > 0` and `expiry_date IS NOT NULL`, classifying batches into `expired`, `critical` (e.g., `<= 7 days`), `warning` (`<= 30 days`), `watch` (`<= 60 days`), and `safe`.
  - Write-off / disposal workflow (`POST /api/batches/{id}/writeoff`) recording loss in `stock_movements` and P&L shrinkage.
- **Missing Frontend Functionality:**
  - Expiry Tracker view sorted by urgency, batch status badges, value-at-risk totals, and quick "Write off" or "Apply Discount" actions.
- **Dependencies:** Product Catalogue, Stock Arrivals & Batch Tracking, Inventory Management.

### 13. Expiry Notifications
- **Status:** Completely Missing
- **Existing Files & Components:** None
- **Existing API Endpoints:** None
- **Existing Database Tables:** None
- **Missing Backend Functionality:**
  - `notifications` table (`store_id`, `type`, `severity`, `reference_type`, `reference_id`, `title`, `message`, `is_read`, `snoozed_until`, `created_at`).
  - Rule evaluation job / on-demand scanner generating idempotent alerts for expiring batches, expired stock still on shelf, and low stock.
  - Endpoints: `GET /api/notifications`, `POST /api/notifications/{id}/read`, `POST /api/notifications/{id}/snooze`.
- **Missing Frontend Functionality:**
  - Topbar notification bell + unread badge, notification drawer, dashboard critical alert banner, configurable lead-time thresholds in Settings.
- **Dependencies:** Expiry Tracking, Inventory Management, Settings & Store Management.

### 14. Discount Recommendations
- **Status:** Completely Missing
- **Existing Files & Components:** None
- **Existing API Endpoints:** None
- **Existing Database Tables:** None
- **Missing Backend Functionality:**
  - Recommendation engine analyzing batch days-to-expiry, remaining quantity, sales velocity (from `sales_invoice_items`), and batch cost price (`cost_price_paise` margin floor).
  - `discount_recommendations` / `batch_promotions` allowing store owner to approve/customize a clearance discount (`POST /api/discounts/recommendations/{id}/apply`) so POS billing automatically applies the discounted price to that batch.
- **Missing Frontend Functionality:**
  - Discount Recommendations panel showing suggested % off, estimated recovery vs expiry loss, and one-click "Approve & Apply Discount" / "Dismiss".
- **Dependencies:** Expiry Tracking, Stock Arrivals & Batch Tracking, Item-level Billing, Business Analytics.

### 15. Customer Purchase History
- **Status:** Completely Missing
- **Existing Files & Components:** Only flat `transactions` rows with generic strings (`"Items sold on credit"`) are shown in `TransactionList` (`App.jsx`).
- **Existing API Endpoints:** None (`GET /api/transactions` does not filter by customer and has no item detail).
- **Existing Database Tables:** None
- **Missing Backend Functionality:**
  - `GET /api/customers/{id}/purchases` and `GET /api/households/{id}/purchases` returning itemized `sales_invoices` + `sales_invoice_items` + payment status.
  - Summary metrics per customer (last visit, total spend, average basket size, top purchased SKUs for fast reorder/voice context).
- **Missing Frontend Functionality:**
  - "Purchase History" tab inside Customer/Household detail view with expandable bill items, "Repeat Order" button into POS, and receipt reprint.
- **Dependencies:** Customer Ledger, Household Accounts, Item-level Billing & Sales.

### 16. Reports and GST
- **Status:** Partially Implemented
- **Existing Files & Components:** `backend/app/main.py` (`GET /api/summary`, `_summary_payload`), `frontend/src/App.jsx` (`AnswerCard` for `summary` voice query)
- **Existing API Endpoints:** `GET /api/summary` (today's IST totals only)
- **Existing Database Tables:** `transactions`
- **Missing Backend Functionality:**
  - Date-range financial reports: Daybook / Cashbook, Profit & Loss (revenue minus COGS from batch cost minus expenses minus spoilage), Udhaar Aging Report (0-7d, 8-30d, 31-60d, 60+d).
  - GST Reports: Slab-wise tax summary (`0%`, `5%`, `12%`, `18%`, `28%` -> CGST + SGST / IGST), HSN-wise summary, B2C invoice register, Purchase Input Tax Credit summary.
  - Export endpoints (`CSV` / `JSON` / printable PDF HTML).
- **Missing Frontend Functionality:**
  - Reports hub with report selector, date-range picker, GST slab table, print/export buttons.
- **Dependencies:** Item-level Billing, Product Catalogue (HSN/GST rates), Stock Arrivals, Shop Expenses, Payment Management, Store Management (GSTIN/state).

### 17. Business Analytics
- **Status:** Completely Missing
- **Existing Files & Components:** None
- **Existing API Endpoints:** None
- **Existing Database Tables:** None
- **Missing Backend Functionality:**
  - Aggregation endpoints (`/api/analytics/overview`, `/api/analytics/products`, `/api/analytics/credit`) computing revenue & margin trends (daily/weekly/monthly), top-selling & dead-stock SKUs, category mix, udhaar collection velocity, and expiry waste rate.
- **Missing Frontend Functionality:**
  - Analytics dashboard with interactive charts (revenue/profit trend, payment mix, category split, credit collection vs issuance), dead-stock & margin insights.
- **Dependencies:** Item-level Billing, Inventory/Batches, Shop Expenses, Customer Ledger, Expiry Tracking.

### 18. Multilingual & Code-Switching Voice Assistant (Core Requirement)
- **Status:** Partially Implemented (`en-IN` + 6 Hinglish keywords only)
- **Existing Files & Components:** `frontend/src/voice.js` (`createVoiceSession`), `frontend/src/speech.js` (`createSpeaker`, `spokenRupees`), `frontend/src/App.jsx`, `backend/app/interpreter.py`
- **Existing API Endpoints:** `POST /api/interpret`
- **Existing Database Tables:** Reads `customers.name` via `store.known_customer_names()`
- **Missing Backend Functionality:**
  - **Code-Switching & Multilingual NLU:** Current `interpreter.py` is English regex + only 6 transliterated Hindi words (`udhaar`, `udhar`, `liya`, `jama`, `diya`, `kharcha`). Zero support for native scripts (`hi-IN`, `te-IN`, `ta-IN`, `kn-IN`, `mr-IN`, `gu-IN`, `bn-IN`, `ml-IN`, `pa-IN`, `or-IN`), regional transliterations, Indian spoken number words (`sau`, `hazaar`, `aadha`, `రెండు`), or mixed-language sentences (e.g., `"Ramesh bought 2 kilo atta aur 1 litre doodh"`).
  - **Item-Level & Domain Intents:** Cannot parse products, regional product aliases (`atta`/`आटा`/`aata`, `milk`/`doodh`/`పాలు`), quantities/units, payment methods (`UPI`, `Cash`), households/family members, stock arrivals, expiry queries, suppliers, or discounts.
  - **Hybrid Orchestrator:** No fuzzy/phonetic entity resolver against DB aliases and no optional structured LLM extractor for complex mixed-language commands.
  - **Modular Server STT & Auto Language Detection:** No audio transcription endpoint (`POST /api/voice/transcribe`) or pluggable STT provider adapter (needed because browser Web Speech API fails on mixed-language commands, lacks Firefox/iOS Safari support, and has uneven coverage across the 11 target Indian languages).
  - **Localized Voice Responses:** `_draft_message()`, `_summary_payload()`, and validation errors in `main.py` / `interpreter.py` are hardcoded English strings; no localized response templates or `error_code` + `params` contract.
  - **Multilingual Test Dataset:** Zero tests for Hindi, Telugu, Tamil, other regional scripts, transliteration, code-switching, or spoken number words.
- **Missing Frontend Functionality:**
  - **Independent 3-Language Controls:** Both `voice.js` (`recognition.lang = "en-IN"`) and `speech.js` (`utterance.lang = "en-IN"`) are hardcoded. No independent selectors for `display_language`, `voice_input_language` (with auto-detect), and `voice_response_language`.
  - **Full UI i18n Architecture:** All strings in `App.jsx`, `reviewMachine.js`, `api.js`, and `ErrorBoundary.jsx` are hardcoded English; no translation dictionaries, locale formatters, or English fallback resolver.
  - **Audio Recorder Fallback & TTS Fallback:** No `MediaRecorder` audio capture when Web Speech API lacks the requested locale/code-switching, and no server/audio TTS fallback when the OS/browser lacks a regional TTS voice.
  - **Multi-Intent / Cart Review UI:** `ReviewCard` only edits 4 fields (`kind`, `customer`, `amountText`, `note`); cannot display/confirm item-level bills, stock arrivals, or household attribution before execution.
- **Dependencies:** Settings & Store Management (language preferences), Product Catalogue (regional aliases), Customer/Household Ledger, Suppliers, Billing, Expiry Tracking.

### 19. Settings, Store Management & Internationalization (i18n)
- **Status:** UI-Only / Placeholder
- **Existing Files & Components:** `frontend/src/App.jsx` (hardcoded `"Sai's General Store"`, `"Demo shop · India"`, `"Shop owner"`, `"Free prototype"`, non-interactive `.shop-switch` and `"Need a hand?"` elements)
- **Existing API Endpoints:** None
- **Existing Database Tables:** None
- **Missing Backend Functionality:**
  - `users`, `stores`, `store_memberships` (Owner, Manager, Cashier roles), authentication (`/api/v1/auth/*`).
  - Store & user language settings supporting all 11 target locales (`en-IN`, `hi-IN`, `te-IN`, `ta-IN`, `kn-IN`, `mr-IN`, `gu-IN`, `bn-IN`, `ml-IN`, `pa-IN`, `or-IN`) with independent `display_language`, `voice_input_language` (`auto` or locale), and `voice_response_language`, plus English fallback.
  - Store profile & configuration (`name`, `address`, `phone`, `gstin`, `state_code`, `upi_vpa`, `invoice_prefix`, `expiry_alert_days`, `low_stock_default`, `tax_inclusive_pricing`).
  - Multi-store switching and database backup/export.
- **Missing Frontend Functionality:**
  - Language selector in Settings covering all 11 Indian languages independently for Display, Voice Input, and Voice Output.
  - Reusable i18n translation architecture (`t()` dictionaries, locale-aware dates/numbers/currency, zero hardcoded strings across navigation, dashboard, forms, buttons, notifications, reports, and validation).
  - Login / Store Onboarding flow, interactive Store Switcher, Staff/Role management, Store Profile & GST/UPI settings.
- **Dependencies:** Core prerequisite for every other module (tenancy, permissions, and localization).
