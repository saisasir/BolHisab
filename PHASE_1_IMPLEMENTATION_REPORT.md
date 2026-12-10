# BolHisab — Phase 1 Implementation Report

**Date:** 2026-12-10  
**Scope:** Phase 1 — Modular Backend, SQLAlchemy + Alembic Migrations, Authentication & RBAC, Multi-Store Foundation, and Multilingual i18n/Voice Infrastructure.

---

## 1. Features Actually Completed

1. **Modular FastAPI Backend Monolith (`backend/app/`)**
   - Refactored monolithic `main.py`, `store.py`, `interpreter.py`, and `security.py` into `core/`, `models/`, `schemas/`, `repositories/`, `services/`, `i18n/`, `speech/`, and `routers/`, while retaining compatibility facades so existing imports and routes continue to work.
2. **SQLAlchemy 2.0 + Alembic Database Foundation & Safe Migrations**
   - Configured SQLite with `PRAGMA journal_mode=WAL`, `PRAGMA foreign_keys=ON`, `PRAGMA busy_timeout=5000`, and `NullPool` (preventing Windows file-handle locks), plus `DATABASE_URL` support for PostgreSQL.
   - Created ORM models and Alembic migration `0001_phase1_foundation` for `stores`, `users`, `store_memberships`, `customers`, `transactions`, `ledger_entries`, and `idempotency_keys`.
   - Migrated monetary storage to integer `amount_paise` (`BigInteger`), computed via `Decimal` with `ROUND_HALF_UP` (preserving a virtual read-only `amount` computed column on `transactions` for backward-compatible raw SQL readers).
   - Implemented non-destructive legacy Round 2/3 SQLite migration in `migration_service.py`: creates timestamped `.bak-*` backup, migrates existing customers/transactions/idempotency keys into `store_id=1`, converts `REAL` amounts into integer paise, backfills `ledger_entries`, and verifies row counts and exact per-customer balances before committing.
   - Added append-only `POST /api/v1/transactions/{id}/reverse` alongside the existing 30-second undo window.
3. **Authentication & Role-Based Access Control (RBAC)**
   - Implemented `bcrypt` password hashing, `HS256` JWT issuance/verification (`PyJWT`), `/api/v1/auth/register`, `/api/v1/auth/login`, `/api/v1/auth/logout`, and `/api/v1/auth/me`.
   - Enforced `owner`, `manager`, and `cashier` roles via `StoreContext` and `require_roles(...)`:
     - `owner`: full store profile configuration + all financial operations.
     - `manager`: operational access + transaction reversals (`POST /api/v1/transactions/{id}/reverse`); blocked (`403`) from editing store profile.
     - `cashier`: customer/transaction/voice operations and 30s undo; blocked (`403`) from reversing finalized transactions and editing store profile.
   - First registered user on a fresh or migrated DB automatically receives `owner` membership on Store 1 (preserving legacy shopkeeper records); subsequent registrations receive isolated stores.
4. **Multi-Store Foundation**
   - Implemented `GET /api/v1/stores`, `POST /api/v1/stores`, `PATCH /api/v1/stores/{id}` (profile updates for owners + `switch_to` active store switching for members).
   - Scoped all customer, transaction, ledger, idempotency, and dashboard queries strictly by `ctx.store_id`, rejecting cross-store `X-Store-Id` or store ID access with HTTP `403` (and rejecting unauthenticated `X-Store-Id` on legacy compat routes with HTTP `401`).
5. **Multilingual Foundation (11 Locales) & Three Independent Language Settings**
   - Configured `i18next` + `react-i18next` in `frontend/src/i18n/` across 8 namespaces (`common`, `navigation`, `dashboard`, `customers`, `transactions`, `voice`, `settings`, `validation`) and all 11 target locales (`en-IN`, `hi-IN`, `te-IN`, `ta-IN`, `kn-IN`, `mr-IN`, `gu-IN`, `bn-IN`, `ml-IN`, `pa-IN`, `or-IN`) with automatic `en-IN` fallback.
   - Added locale-aware INR currency (`Intl.NumberFormat`) and IST (`Asia/Kolkata`) date/time formatting (`frontend/src/i18n/locales.js`).
   - Implemented `PATCH /api/v1/users/me/preferences` persisting independent `display_language`, `voice_input_language` (`auto` or 11 locales), and `voice_response_language` per user.
   - Built backend localization catalog (`backend/app/i18n/`) so voice draft/save confirmations and errors localize cleanly with `en-IN` fallback.
6. **Modular Voice & Speech Foundation**
   - Refactored `frontend/src/voice.js` (`createVoiceSession` with dynamic `setLang(locale | "auto")` + `createAudioCaptureTransport` `MediaRecorder` hook) and `frontend/src/speech.js` (`createSpeaker` with configurable locale, `getVoices()` availability detection returning `"voice-unavailable"` instead of faking speech, and future `serverFallback` hook).
   - Upgraded `backend/app/services/voice_service.py` with Unicode `NFKC` normalization, Indic regional digit normalization (`०-९`, `౦-౯`, etc.), configurable `input_language`/`response_language`, and `GET /api/v1/voice/capabilities`.
7. **Frontend Application Shell, Auth Screens & Settings**
   - Refactored `frontend/src/App.jsx` with `react-router-dom` protected routes (`/`, `/customers`, `/transactions`, `/settings`), `/login` public auth route (`AuthScreen.jsx`), `AuthContext.jsx`, interactive sidebar store switcher, user profile & sign-out button, and `SettingsPage.jsx` (3 independent language controls, store profile editor, and create-store flow).
   - Updated `frontend/src/api.js` to attach `Authorization`, `X-Store-Id`, and `Accept-Language` headers and handle `401`/`403` responses cleanly.

---

## 2. Files Created & Modified

### Backend
- **Created:**
  - `backend/alembic.ini`, `backend/alembic/env.py`, `backend/alembic/script.py.mako`, `backend/alembic/versions/0001_phase1_foundation.py`
  - `backend/app/core/__init__.py`, `config.py`, `database.py`, `money.py`, `security.py`, `dependencies.py`
  - `backend/app/models/__init__.py`, `base.py`, `store.py`, `ledger.py`
  - `backend/app/schemas/__init__.py`, `auth.py`, `store.py`, `ledger.py`
  - `backend/app/repositories/__init__.py`, `user_repo.py`, `store_repo.py`, `customer_repo.py`, `ledger_repo.py`
  - `backend/app/services/__init__.py`, `migration_service.py`, `auth_service.py`, `store_service.py`, `ledger_service.py`, `voice_service.py`
  - `backend/app/i18n/__init__.py` + `backend/app/i18n/locales/*.json` (11 locale files)
  - `backend/app/speech/__init__.py`, `stt.py`, `tts.py`
  - `backend/app/routers/__init__.py`, `health.py`, `auth.py`, `stores.py`, `ledger.py`, `voice.py`, `compat.py`
  - `backend/tests/test_phase1_foundation.py`
- **Modified:**
  - `backend/app/main.py`, `backend/app/store.py`, `backend/app/interpreter.py`, `backend/app/security.py`
  - `backend/requirements.txt`, `backend/ruff.toml`

### Frontend & Root
- **Created:**
  - `frontend/src/i18n/index.js`, `frontend/src/i18n/locales.js`, `frontend/src/i18n/locales/{11 locales}/*.json`
  - `frontend/src/AuthContext.jsx`, `frontend/src/components/AuthScreen.jsx`, `frontend/src/components/SettingsPage.jsx`
  - `frontend/src/__tests__/phase1.i18n.auth.test.jsx`
- **Modified:**
  - `frontend/package.json`, `frontend/package-lock.json` (added `i18next`, `react-i18next`, `react-router-dom`)
  - `frontend/src/main.jsx`, `frontend/src/App.jsx`, `frontend/src/ErrorBoundary.jsx`, `frontend/src/api.js`, `frontend/src/voice.js`, `frontend/src/speech.js`, `frontend/src/style.css`
  - `frontend/src/__tests__/App.flow.test.jsx`, `api-failures.test.jsx`, `regressions.test.jsx`, `frontend/e2e/layout.spec.js`
  - `requirements.txt`, `.env.example`, `README.md`, `PHASE_1_IMPLEMENTATION_REPORT.md`

---

## 3. Database Migrations Performed

- **Alembic Revision:** `0001_phase1_foundation` (base schema for `stores`, `users`, `store_memberships`, `customers`, `transactions`, `ledger_entries`, `idempotency_keys`).
- **Legacy Compatibility & Verification:** Tested automated upgrade of a legacy Round 3 SQLite database (`customers`, `transactions` with `REAL` amounts `125.50` / `25.25` / `500.00` / `75.50`, naive timestamps, and `idempotency_keys`):
  - Verified `.bak-*` backup file creation.
  - Verified exact conversion to `amount_paise` (`12550`, `2525`, `50000`, `7550`), `ledger_entries` backfill, IST timestamp preservation, `store_id = 1` attribution, and repeatable idempotent re-execution.

---

## 4. APIs Created or Modified

- **New Authenticated `/api/v1` Endpoints:**
  - `POST /api/v1/auth/register`
  - `POST /api/v1/auth/login`
  - `POST /api/v1/auth/logout`
  - `GET /api/v1/auth/me`
  - `PATCH /api/v1/users/me/preferences`
  - `GET /api/v1/stores`, `POST /api/v1/stores`, `PATCH /api/v1/stores/{store_id}`
  - `GET /api/v1/customers`, `GET /api/v1/transactions`, `POST /api/v1/transactions`, `DELETE /api/v1/transactions/{transaction_id}`
  - `POST /api/v1/transactions/{transaction_id}/reverse` (`owner` / `manager` only)
  - `GET /api/v1/dashboard`, `GET /api/v1/summary`, `POST /api/v1/interpret`
  - `GET /api/v1/voice/capabilities`
- **Preserved Endpoints:**
  - `GET /health`
  - Legacy `/api/customers`, `/api/transactions`, `/api/dashboard`, `/api/summary`, `/api/interpret`, `DELETE /api/transactions/{id}` preserved via `routers/compat.py` (enforcing JWT if sent, rejecting unauthenticated `X-Store-Id` with `401`, and defaulting to Store 1 when `ALLOW_LEGACY_COMPAT=true`).

---

## 5. Tests Executed and Results

| Suite | Command | Result |
|---|---|---|
| Backend Lint | `cd backend; ruff check .` | **Passed** (`All checks passed!`) |
| Backend Type Check | `cd backend; mypy app` | **Passed** (`Success: no issues found in 41 source files`) |
| Backend Tests | `cd backend; pytest -p no:asyncio` | **54 passed, 0 failed** (34 existing regression/property/API tests + 20 new Phase 1 tests) |
| Frontend Lint | `cd frontend; npm run lint` | **Passed** (0 errors, 0 warnings) |
| Frontend Unit & Integration Tests | `cd frontend; npm run test` (Node `v22.24.0`) | **104 passed, 0 failed** across 8 test files (95 existing + 9 new Phase 1 i18n/auth/voice tests) |
| Frontend Production Build | `cd frontend; npm run build` (Node `v22.24.0`) | **Passed** (`dist/` built in 2.75s) |
| Live FastAPI Smoke Test | `uvicorn app.main:app` against temp SQLite DB | **Passed**: `/health`, `/api/v1/auth/register`, `/api/v1/users/me/preferences`, Hindi `/api/v1/transactions`, `/api/v1/stores` isolation, and legacy `/api/customers` verified |

*(Note: `pytest` requires `-p no:asyncio` on this machine's global Python 3.10.11 environment because globally installed `pytest-asyncio 0.24.0` conflicts with `pytest 9.2.0`; Playwright E2E `e2e/layout.spec.js` was updated for the auth session helper but was not executed in a browser during this run.)*

---

## 6. Existing Functionality Preserved

- All Round 3 voice/text -> `ReviewCard` -> idempotent save -> 30-second undo -> customer balance & dashboard workflows remain intact.
- All 34 existing backend tests (`test_api_examples.py`, `test_interpreter_properties.py`, `test_ledger_properties.py`, `test_regressions.py`, `test_regressions_save.py`) and all 95 existing frontend tests pass after all Phase 1 changes.

---

## 7. Known Limitations (Honest Phase 1 Scope)

1. **Multilingual Coverage:** `en-IN` has complete baseline dictionaries across all 8 frontend namespaces and backend templates. The other 10 locales (`hi-IN`..`or-IN`) have shell/navigation/settings translations and localized transaction confirmation templates, falling back cleanly to `en-IN` for unlocalized strings.
2. **Speech Recognition & TTS:** Currently delegated to browser Web Speech API (`SpeechRecognition`) and `speechSynthesis`. Browser coverage across all 11 Indian locales and mixed-language code-switching varies by OS/browser; `"auto"` currently resolves to the browser's locale or `en-IN` until server-side STT is wired in Phase 7.
3. **NLU Scope:** `voice_service.py` remains deterministic (English + basic Hindi/Hinglish keywords + Indic numeral normalization). Item-level billing, product aliases, households, and complex code-switched NLU belong to Phases 2–7.
4. **Vercel Ephemeral Storage:** When deployed on Vercel without an external `DATABASE_URL` (PostgreSQL), SQLite still resides in `/tmp/bolhisab.db`.

---

## 8. External Credentials Still Required

- **Phase 1 Runtime:** **None** (runs locally or in Docker with zero external API keys; set `BOLHISAB_JWT_SECRET` in `.env` for production deployments and `DATABASE_URL` when connecting PostgreSQL).
- **Future Phases (Phase 7):** API credentials or self-hosted endpoints for multilingual code-switching STT/TTS (e.g., Sarvam AI or self-hosted AI4Bharat/Whisper) and optional LLM structured intent extraction.
