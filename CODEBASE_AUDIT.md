# BolHisab — Codebase Audit

**Audit Date:** 2026-12-10  
**Repository:** `c:\Users\karth\Downloads\bolhisab` (`https://github.com/saisasir/BolHisab`)  
**Checked-out Branch:** `round3-stabilisation` (commit `640e8bc`; `main` is at `05f83ad`)

This document describes what actually exists in the BolHisab codebase today based on direct inspection of every source file, configuration, test suite, and local execution checks.

---

## 1. Repository Structure

BolHisab is a **voice-first credit (udhaar) and expense ledger prototype** built with a FastAPI + SQLite backend and a React + Vite frontend.

```text
bolhisab/
├── .env.example                 # Environment variable template (DATABASE_PATH, CORS_ORIGINS, TRUST_PROXY_HEADERS, VERCEL)
├── .gitignore
├── README.md                    # Setup, voice usage, API overview, prototype limitations
├── ROUND3_REPORT.md             # Stabilisation report from Round 3 (Dec 9, 2026)
├── docker-compose.yml           # Nginx frontend (:3000) + FastAPI backend (exposed :8000) + bolhisab_data volume
├── requirements.txt             # Root Python deps for Vercel (fastapi, uvicorn[standard], pydantic)
├── vercel.json                  # Vercel builds for api/index.py and frontend/package.json
├── thumbnail.jpg                # Hackathon promotional banner ("Scaler x WisprFlow Hackathon")
├── api/
│   └── index.py                 # Vercel ASGI wrapper with VercelPathRewriteMiddleware
├── backend/
│   ├── Dockerfile               # python:3.12-slim running uvicorn app.main:app on :8000
│   ├── mypy.ini                 # Strict typing on app.interpreter and app.store
│   ├── pytest.ini               # testpaths = tests
│   ├── requirements.txt         # fastapi==0.115.12, uvicorn[standard]==0.34.0, pydantic==2.10.6
│   ├── requirements-dev.txt     # pytest==9.2.0, hypothesis==6.168.5, httpx==0.29.0, ruff==0.17.6, mypy==2.4.1
│   ├── ruff.toml                # py312 lint rules
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py              # FastAPI app, Pydantic schemas, exception handlers, 8 HTTP routes
│   │   ├── store.py             # SQLite connection manager, schema v2, demo seeding, ledger queries, idempotent save, 30s undo
│   │   ├── interpreter.py       # Pure deterministic regex/keyword command parser (no LLM, no I/O)
│   │   └── security.py          # CORS config + in-memory per-IP sliding-window write rate limiter
│   └── tests/
│       ├── conftest.py          # Isolated temp SQLite DB & rate limiter fixtures
│       ├── test_api_examples.py # 23 API edge-case, route, rate-limit, and error-handling tests
│       ├── test_interpreter_properties.py # 2 Hypothesis property tests (amount round trip, no fabricated names)
│       ├── test_ledger_properties.py      # 3 Hypothesis property tests (balance query, save/undo invariant, idempotency)
│       ├── test_regressions.py            # 4 tests for interpreter defects F-01..F-04
│       └── test_regressions_save.py       # 2 tests for F-07 (idempotency) and F-08 (Vercel ephemeral storage)
├── frontend/
│   ├── Dockerfile               # Multi-stage node:22-alpine build -> nginx:1.27-alpine
│   ├── nginx.conf               # Proxies /api/ and /health to backend:8000; overwrites X-Forwarded-For
│   ├── eslint.config.js         # ESLint 10 + react-hooks
│   ├── index.html               # Single-page entry
│   ├── package.json             # React 19.3.1, Vite 8.4.2, lucide-react ^0.468.0, Vitest 5.1.2, Playwright 1.65.2
│   ├── package-lock.json
│   ├── playwright.config.js     # Serves preview on :4173 with mocked API
│   ├── probe.config.js          # Untracked local Playwright probe config
│   ├── vite.config.js           # Dev proxy (/api, /health -> http://localhost:8000) & Vitest config
│   ├── e2e/
│   │   ├── layout.spec.js       # 9 layout checks (375, 768, 1440 px) with mocked API
│   │   └── probe-buttons.spec.js# Untracked screenshot probe script
│   └── src/
│       ├── main.jsx             # React root wrapped in ErrorBoundary
│       ├── ErrorBoundary.jsx    # Fallback error UI with Reload button
│       ├── App.jsx              # Entire application UI (451 lines)
│       ├── api.js               # Fetch wrapper (10s timeout, 1 GET retry, no POST retry) & strict shape parsers
│       ├── reviewMachine.js     # Pure state machine reducer (Idle -> Interpreting -> Reviewing -> Saving -> Saved)
│       ├── voice.js             # Browser SpeechRecognition wrapper with session tokens & error mapping
│       ├── speech.js            # Browser speechSynthesis wrapper & paise-safe spokenRupees()
│       ├── style.css            # Global and responsive styles
│       └── __tests__/           # 7 Vitest test files (App.flow, api, api-failures, regressions, reviewMachine, speech, voice)
└── .kiro/specs/round3-stabilisation-core-feature/
    └── ...                      # Requirements, design, tasks, regression baseline, and layout screenshots
```

**Note on Runtime Data Directory:** `backend/data/` does not currently exist in the workspace; it is created lazily on first SQLite connection when running locally without `DATABASE_PATH` or `VERCEL`.

---

## 2. Backend Implementation (`backend/app/`)

### 2.1 Framework & Entry Points
- **Framework:** FastAPI `0.115.12` with Pydantic `2.10.6` and Uvicorn `0.34.0` (`backend/app/main.py`).
- **Vercel Adapter:** `api/index.py` adds `backend/` to `sys.path`, imports `app.main.app`, and registers `VercelPathRewriteMiddleware` to restore `scope["path"]` from the `?__path=` rewrite query parameter defined in `vercel.json`.
- **Exception Handling (`main.py`):**
  - `validation_error_handler`: flattens Pydantic `RequestValidationError` into a single `{"detail": "..."}` string (HTTP `422`).
  - `unhandled_error_handler`: logs full exception server-side and returns generic HTTP `500` `{"detail": "Something went wrong on the server. Please try again."}`.

### 2.2 API Endpoints (`backend/app/main.py`)

| Method & Path | Request Schema / Query | Behaviour | Response Shape |
|---|---|---|---|
| `GET /health` | None | Checks resolved DB path storage mode | `{"status": "ok", "app": "BolHisab", "storage_mode": "persistent" \| "ephemeral"}` |
| `GET /api/customers` | None | Lists all customers ordered by name with computed net balance | `[{"id", "name", "phone", "balance"}]` |
| `GET /api/transactions` | `?limit=20` (clamped `1..100`) | Lists most recent transactions joined with customer name | `[{"id", "customer_id", "customer_name", "kind", "amount", "note", "created_at"}]` |
| `GET /api/dashboard` | None | Computes `total_outstanding` (all time) and today's IST totals | `{"total_outstanding", "collected_today", "credit_today", "expenses_today"}` |
| `GET /api/summary` | None | Same metrics as `/api/dashboard` plus `date` (IST ISO) and English summary `message` | `{"date", ...dashboard, "message"}` |
| `POST /api/interpret` | `InterpretRequest { text: str (2..500) }` | Runs pure `interpreter.interpret()` against known DB customer names; enriches balance/projections | `action`: `"transaction"` \| `"balance"` \| `"summary"` \| `"clarify"` (HTTP `422` on `RangeError`) |
| `POST /api/transactions` | `TransactionCreate { kind, amount, customer?, note?, idempotency_key? }` | Atomically saves `credit`, `payment`, or `expense` in `BEGIN IMMEDIATE`; auto-creates new customer if unknown | `{"id", "kind", "amount", "customer", "balance", "message", "created_at", "replayed"}` (`409` on idempotency conflict or undone key) |
| `DELETE /api/transactions/{transaction_id}` | Path `transaction_id: int` | Deletes transaction if saved within `30` seconds (`UNDO_WINDOW`), marks `idempotency_keys.undone = 1` | `{"deleted_id", "customer", "balance"}` (`404` missing, `409` window expired) |

### 2.3 Database & Schema (`backend/app/store.py`)
- **Engine:** Standard library `sqlite3` (no ORM, no Alembic). Connections are opened per request via `@contextmanager def connect()` with `timeout=5`, `isolation_level=None` (explicit `BEGIN IMMEDIATE` / `COMMIT` / `ROLLBACK`), and `sqlite3.Row`.
- **DB Path Resolution (`resolve_db_path()`):**
  1. `DATABASE_PATH` env var if set;
  2. `/tmp/bolhisab.db` if `VERCEL` env var is set (reported as `"ephemeral"`);
  3. `backend/data/bolhisab.db` otherwise.
- **Schema (`SCHEMA_VERSION = 2`, enforced in `ensure_schema()`):**
  - `customers`:
    - `id INTEGER PRIMARY KEY AUTOINCREMENT`
    - `name TEXT NOT NULL UNIQUE`
    - `phone TEXT DEFAULT ''`
    - Unique index: `ux_customers_name_nocase ON customers(name COLLATE NOCASE)`
  - `transactions`:
    - `id INTEGER PRIMARY KEY AUTOINCREMENT`
    - `customer_id INTEGER REFERENCES customers(id)` (`NULL` for expenses)
    - `kind TEXT NOT NULL` (`"credit"`, `"payment"`, or `"expense"`)
    - `amount REAL NOT NULL` (stored as float, normalized to 2 decimals via `Decimal` + `ROUND_HALF_UP` before insert)
    - `note TEXT DEFAULT ''`
    - `created_at TEXT NOT NULL` (IST ISO-8601 string; legacy Round 2 naive timestamps treated as IST)
  - `idempotency_keys`:
    - `key TEXT PRIMARY KEY`
    - `payload_hash TEXT NOT NULL` (SHA-256 of canonical JSON `{amount, customer, kind, note}`)
    - `transaction_id INTEGER` (`NULL` after undo)
    - `saved_at TEXT NOT NULL`
    - `undone INTEGER NOT NULL DEFAULT 0`
- **Demo Data Seeding (`_seed_demo_data()`):** When `PRAGMA user_version == 0` and `customers` count is `0`, inserts 5 customers (`Ramesh`, `Suresh`, `Priya`, `Anita`, `Kiran`) and 7 transactions totaling ₹2,300.00 outstanding (`credit_today`: ₹2,850, `collected_today`: ₹550, `expenses_today`: ₹650).
- **Financial Precision:** Balances are computed dynamically via `SUM(CASE WHEN kind='credit' THEN amount WHEN kind='payment' THEN -amount END)` with `ROUND(..., 2)` in SQL and `_money()` (`Decimal` `ROUND_HALF_UP`) in Python. Underlying column type in SQLite remains `REAL`.

### 2.4 Command Interpreter (`backend/app/interpreter.py`)
- **Pure deterministic parser:** Zero network calls, zero LLM/AI, zero database I/O.
- **Keyword Lexicon:**
  - `CREDIT_WORDS`: `credit`, `udhaar`, `udhar`, `owes`, `sold`, `bought`, `took`, `liya`
  - `PAYMENT_WORDS`: `paid`, `payment`, `received`, `collected`, `gave`, `jama`, `diya`
  - `EXPENSE_WORDS`: `expense`, `spent`, `purchase`, `stock`, `bought`, `kharcha`
  - `BALANCE_WORDS`: `balance`, `owe`, `owes`, `outstanding`
  - `SUMMARY_PHRASES`: `summary`, `today's report`, `sales report`, plus `"how much"` (when no customer/amount)
- **Capabilities & Rules:**
  - Extracts Indian (`1,50,000`) and international (`1,500`) grouped numbers up to 2 decimals (`(0, 10_000_000]`) with optional `₹`/`rs`/`rupees`.
  - Rejects commands with >1 distinct amount (`Clarify`), >2 decimal places (`Clarify`), or out-of-range amounts (`RangeError` -> `422`).
  - Resolves known customer names via whole-word case-insensitive regex; asks `Clarify` if >1 known customer matches a transaction.
  - Disambiguates `"bought"` by dropping `expense` when a customer is present, and dropping `credit`/`payment` when no customer is found.
  - Extracts new customer names (up to 3 words, Unicode letter/digit/`.'-` validation via `valid_customer_name()`, max 60 chars) using words after `"to"`/`"from"` post-amount or words before the first keyword/amount.
  - Never parses product names, quantities, units, taxes, discounts, suppliers, households, or dates.

### 2.5 Security & Auth (`backend/app/security.py`)
- **Authentication / Authorization:** **None.** All endpoints are completely unauthenticated.
- **Multi-tenancy / Store isolation:** **None.** Single global ledger per SQLite file.
- **CORS:** Disabled by default (`CORS_ORIGINS` env var empty = same-origin only). When configured, allows `GET`, `POST`, `DELETE` with `allow_credentials=False`.
- **Rate Limiting:** In-memory `WriteRateLimiter` (`60` requests per `60` seconds per client IP for `POST` and `DELETE` only; `GET` is unlimited). State is per-process (not shared across Vercel serverless instances). `TRUST_PROXY_HEADERS` controls `X-Forwarded-For` parsing (`auto` -> true on Vercel, `true` in `docker-compose.yml`).

---

## 3. Frontend Implementation (`frontend/src/`)

### 3.1 Stack & Architecture
- **Framework:** React `19.3.1` bundled with Vite `8.4.2`, icons from `lucide-react`.
- **Routing:** **None.** Navigation is controlled by a single `useState("overview")` variable (`tab` in `"overview" | "customers" | "transactions"`).
- **UI Structure (`frontend/src/App.jsx`):** Single 451-line component file containing `App`, `ReviewCard`, `AnswerCard`, `Stat`, `CustomerList`, and `TransactionList`.
  - **Sidebar:**
    - Brand: `"BolHisab — YOUR SHOP, IN YOUR WORDS"`.
    - Static shop switcher card: `"Sai's General Store / Demo shop · India"` (non-interactive `div`, chevron icon has no handler).
    - 3 nav buttons: `Overview`, `Customers`, `Transactions`.
    - Static footer widgets: `"Need a hand?"` (non-interactive) and `"Shop owner / Free prototype"` avatar `SK`.
  - **Topbar:** Breadcrumb, current IST date, sync badge (`Ledger synced` / `Offline – data may be out of date` / `Loading ledger…`).
  - **Overview Tab:**
    - Ephemeral storage warning banner when `/health` reports `storage_mode === "ephemeral"`.
    - Welcome row + `Refresh data` button.
    - Voice Assistant hero card (`voice-card`) with live status line, text command input (`"Process command"`), circular mic button, `"English · en-IN"` caption, static 9-bar wave decoration, and `"Mute voice"` toggle.
    - Conditional `ReviewCard` (editable `kind`, `customer`, `amountText`, `note`, plus live `projectedBalance`, Cancel, Confirm & save).
    - Conditional `saved-card` with live 30-second countdown `Undo (Xs)`.
    - Conditional `AnswerCard` for balance queries, summary queries, and clarification option chips.
    - 4 KPI `Stat` cards (`Total outstanding`, `Collected today`, `New credit today`, `Expenses today`).
    - 2 summary panels (`Recent transactions` slice 5, `Customer accounts` slice 5).
  - **Customers Tab:** Search input filtering by `c.name` and `CustomerList` (`detailed` displays static `"ACTIVE"` badge; `phone` is fetched into state but **not rendered**).
  - **Transactions Tab:** Total count pill (`transactions.length` up to 20 fetched by `getTransactions(20)`) and `TransactionList`.

### 3.2 State Machine & API Client
- **`reviewMachine.js`:** Explicit pure reducer managing `Idle -> Interpreting -> Reviewing -> Saving -> Saved`, validating draft edits (`^\d+(\.\d{1,2})?$`, `(0, 10_000_000]`, non-empty customer for credit/payment), generating UUID idempotency keys (`newIdempotencyKey()`), preserving the idempotency key on timeouts/5xx, rotating it on `EDIT` or `409`/`422`, and dropping stale voice results via `voiceToken`.
- **`api.js`:** `fetch` wrapper with `10,000 ms` `AbortController` timeout, 1 automatic retry for `GET` network/timeout failures, zero retries for `POST`/`DELETE`, and strict runtime shape validators (`parseDashboard`, `parseCustomers`, `parseTransactions`, `parseInterpret`, `parseSaveResult`, `parseHealth`, `parseUndoResult`).

### 3.3 Speech Recognition & Synthesis
- **`voice.js`:** Wraps `window.SpeechRecognition || window.webkitSpeechRecognition`. Configured strictly with `lang = "en-IN"`, `interimResults = true`, `continuous = false`. Maps `no-speech`, `not-allowed`/`service-not-allowed`, `network`, and generic errors to user-facing messages; drops late callbacks via incrementing `token`. If unsupported (e.g., Firefox/Safari without Web Speech), disables the mic button and instructs the user to type or use desktop Wispr Flow dictation into the command `<input>`.
- **`speech.js`:** Wraps `window.speechSynthesis` / `SpeechSynthesisUtterance` with `lang = "en-IN"` and `rate = 0.96`. `spokenRupees()` rounds to integer paise to prevent float speech artifacts (e.g., `0.1 + 0.2`).

---

## 4. Deployment & Infrastructure

- **Docker Compose (`docker-compose.yml`):**
  - `backend`: Built from `backend/Dockerfile` (`python:3.12-slim`), exposes port `8000` internally only, mounts `bolhisab_data:/app/data`, sets `DATABASE_PATH=/app/data/bolhisab.db` and `TRUST_PROXY_HEADERS=true`.
  - `frontend`: Built from `frontend/Dockerfile` (`node:22-alpine` -> `nginx:1.27-alpine`), publishes `3000:80`. `nginx.conf` proxies `/api/` and `/health` to `http://backend:8000` and overwrites `X-Forwarded-For` with `$remote_addr`.
- **Vercel (`vercel.json`, `api/index.py`):** Routes `/api/*` and `/health` to Python serverless function `api/index.py`; serves Vite `frontend/dist`. Uses `/tmp/bolhisab.db` (ephemeral across cold starts).
- **Security / Secrets:** No API keys or `.env` files are required or present.

---

## 5. Verification, Tests & Observed Environment Findings

All verification checks were run **read-only** during this audit (no files modified, temp DB used for live HTTP probe):

| Check | Command / Scope | Observed Result |
|---|---|---|
| Backend Lint | `cd backend; ruff check .` | **Passed** (`All checks passed!`) |
| Backend Type Check | `cd backend; mypy app` | **Passed** (`Success: no issues found in 5 source files`) |
| Backend Unit & Property Tests | `cd backend; pytest` | **Failed at collection** in global Python 3.10.11 because globally installed `pytest-asyncio 0.24.0` is incompatible with `pytest 9.2.0` (`AttributeError: 'FixtureManager' object has no attribute '_arg2fixturedefs'`). |
| Backend Tests (without global `pytest-asyncio`) | `cd backend; pytest -p no:asyncio` | **34 passed, 0 failed** (covers API edge cases, regressions F-01..F-08, Hypothesis property tests P1, P8, P9, P10, P11). |
| Frontend Lint | `cd frontend; npm run lint` | **Passed** (exit 0). |
| Frontend Unit Tests | `cd frontend; npm run test` | **Failed at startup** on this machine because default `node` is `v20.9.0`, whereas `frontend/package.json` requires `node >= 20.19.0` (`rolldown` fails importing `styleText` from `node:util`). *(Note: `ROUND3_REPORT.md` reports 95 passing tests when run on Node 22.24.0; `frontend/dist` was previously built on Dec 9, 2026).* |
| Live Backend Smoke Probe | `uvicorn app.main:app` against temp DB | **Passed**: `/health` returned `{"status":"ok","app":"BolHisab","storage_mode":"persistent"}`, `/api/dashboard` returned seeded totals (`total_outstanding: 2300.0`), `/api/customers` returned the 5 seeded customers. |

---

## 6. Summary Classification of Current Functionality

- **Functional today:** Voice/text input -> `/api/interpret` -> editable `ReviewCard` -> idempotent `POST /api/transactions` (`credit`, `payment`, `expense`) -> 30-second `DELETE /api/transactions/{id}` undo -> live dashboard totals, customer balances, recent transactions list, English (`en-IN`) TTS replies, offline/error banners, ephemeral storage notice.
- **UI-Only / Non-functional placeholders:** Shop switcher (`"Sai's General Store"`), `"Need a hand?"` support card, owner profile (`"Shop owner / Free prototype"`), `"ACTIVE"` customer badge, static `.voice-wave` CSS bars.
- **Completely missing:** Authentication, multi-store isolation, households/families, product catalogue, inventory & batches, stock arrivals, suppliers, expiry tracking/alerts, discount recommendations, item-level POS billing, purchase history, GST/financial reports, business analytics, multilingual speech/NLU beyond `en-IN` + 6 Hinglish keywords, and store settings.
