# BolHisab — Phase 5 Closure & Release Readiness Audit

**Date:** 2026-12-10  
**Branch:** `round3-stabilisation` (based on `640e8bc Mark task 20 complete: branch published to origin`, ahead of `main` `05f83ad`)  
**Scope:** Independent readiness & closure audit after Phase 5 (Partial Returns), Phase 5.1 (Audit Corrections), and Phase 5.2 (Standalone Advance Lock-Order Test).  
**Strictly Read-Only Audit:** No application code, schemas, or migrations were modified.

---

## 1. Executive Verdict — Hackathon Demo Readiness

**Verdict: READY FOR CONTROLLED HACKATHON DEMONSTRATION (SQLite / Local or Docker Compose), NOT YET PRODUCTION-READY FOR MULTI-CONCURRENT POSTGRESQL OR UNATTENDED CLOUD VOICE.**

- **Core Kirana Workflows Verified End-to-End:** Auth & store isolation, customer & household ledgers, product catalogue & unit conversions, stock arrivals & inventory movements, POS billing (split/credit/household), full-sale reversal, refund lifecycle, mixed-condition partial returns, advance retention & allocation, and voice/text confirmation cards all run against real FastAPI + SQLite (`alembic upgrade head` at `0006_phase5_partial_returns`) + React UI.
- **Verified Automated Baseline:**
  - Backend: `108 passed` (`python -m pytest tests/ -p no:asyncio --tb=short`), including `17 passed` in `tests/test_phase5_partial_returns.py`, and `ruff check` (`All checks passed!`).
  - Frontend (from Phase 5.1 verification, no frontend code changed in Phase 5.2): `eslint` (`0 errors`), Vitest (`116 passed` across `12` files), `vite build` (`dist/` built cleanly), mocked Playwright E2E (`11 passed`), and live full-stack Playwright E2E (`2 passed`: `phase4-live.spec.js` and `phase5-live.spec.js`).

---

## 2. Git State & Repository Hygiene Inspection

| Item | Observed State |
| --- | --- |
| Current Branch | `round3-stabilisation` (`640e8bc`) |
| Modified Tracked Files | 36 files (`.env.example`, `docker-compose.yml`, `README.md`, `backend/app/*`, `frontend/src/*`, `frontend/e2e/*`, screenshots) |
| Untracked Files/Dirs | Phase 0–5 reports/plans, `backend/alembic/`, `backend/app/{core,i18n,models,repositories,routers,schemas,services,speech}/`, `backend/tests/test_phase*.py`, `frontend/src/{AuthContext.jsx,components/,i18n/}`, `frontend/e2e-live/`, `frontend/scripts/`, `debug.log`, `frontend/debug.log`, `thumbnail.jpg` |
| Phase 5 Presence | Confirmed: `0006_phase5_partial_returns.py`, `partial_returns_service.py`, `PartialReturnModal.jsx`, `test_phase5_partial_returns.py` (17 tests), `phase5.partial_returns.test.jsx` (3 tests), `phase5-live.spec.js` |

---

## 3. Audit Findings

### Finding 1 — PostgreSQL Runtime & `FOR UPDATE NOWAIT` Concurrency Unverified
- **Severity:** **High (Production Blocker / Non-Blocker for SQLite Demo)**
- **Evidence:** `backend/app/core/config.py` (`resolve_database_url`, lines 86–94) and `backend/app/repositories/sales_repo.py` (`get_customer_for_update`, `get_sales_by_ids`, `list_sale_items_locked`, `list_sale_payments_locked`, `list_sale_refunds_locked`, lines 174–232) emit `.with_for_update(nowait=True)` when `_is_postgres(db)` is true. All 108 backend tests and live E2E tests ran on SQLite (`DATABASE_PATH`); no PostgreSQL instance is configured on this host.
- **User / Business Impact:** Under multi-cashier concurrent load on PostgreSQL, `NOWAIT` lock contention errors (`OperationalError` / `DBAPIError`) could surface as unhandled HTTP 500s if not mapped cleanly to HTTP 409/423, and PostgreSQL DDL constraints in Alembic `0001`–`0006` have not been runtime-executed.
- **Recommended Action:** Run `alembic upgrade head` + `pytest tests/test_phase4_pos_billing.py tests/test_phase5_partial_returns.py` against a live PostgreSQL 15/16 instance in CI/staging, and ensure `NOWAIT` lock failures map to retryable `409 Conflict` responses.
- **Verification Method:** Execute Alembic upgrade/downgrade and multi-threaded `create_sale` / `create_partial_return` / `apply_advance_to_sale` tests against `DATABASE_URL=postgresql+psycopg://...`.

### Finding 2 — Live Microphone STT & Browser/Cloud TTS Unverified in Automated Runs
- **Severity:** **High (Demo Risk on Unsupported Browsers / Offline Networks)**
- **Evidence:** `frontend/src/voice.js` (`getRecognitionConstructor`, `mapVoiceError`, lines 8–36) relies on browser `SpeechRecognition` / `webkitSpeechRecognition` (which requires Chrome/Edge + Google speech servers) and falls back to `VOICE_MESSAGES.unavailable` / `VOICE_MESSAGES.network`. `frontend/src/speech.js` (`createSpeaker`, lines 36–80) relies on browser `window.speechSynthesis` with `serverFallback = null`. `backend/tests/test_phase5_partial_returns.py` (`test_voice_return_draft_never_auto_persists`, lines 791–826) and `frontend/src/__tests__/voice.test.js` test text-NLU and JS wrapper logic, not live audio capture.
- **User / Business Impact:** In non-Chromium browsers, offline demo rooms, or regional locales lacking OS TTS voices, clicking the mic will show a fallback notice rather than transcribing audio; presenters must use Chrome/Edge with mic permissions or the manual command textbox.
- **Recommended Action:** Perform a pre-demo rehearsal in target Chrome/Edge with microphone enabled and verify fallback to manual text input (`Command` box) and `en-IN` / `hi-IN` TTS voices.
- **Verification Method:** Manual live-browser mic + speaker check before demo; keep Chrome/Edge + typed command scripts ready.

### Finding 3 — Dirty Git Working Tree & Temporary Debug Artifacts
- **Severity:** **Medium (Release Hygiene)**
- **Evidence:** `git status --short` shows 36 modified tracked files and untracked artifacts including `debug.log`, `frontend/debug.log`, `thumbnail.jpg`, and `.kiro/specs/...` screenshots, plus all Phase 1–5 source directories uncommitted on `round3-stabilisation`.
- **User / Business Impact:** Accidental cleanups, merges, or Docker builds without `.dockerignore` hygiene risk shipping debug logs or losing uncommitted Phase 1–5 work.
- **Recommended Action:** Remove `debug.log`, `frontend/debug.log`, and `thumbnail.jpg` (if unused), verify `.gitignore`, and commit the verified Phase 1–5 codebase to `round3-stabilisation` (or tag a demo release commit) before presenting.
- **Verification Method:** `git status --short` shows clean working tree after commit.

### Finding 4 — Missing Live E2E Coverage for Voice `return_draft`, Standalone `apply-advance`, & Refund Failure/Retry UI
- **Severity:** **Medium (Coverage Gap)**
- **Evidence:** `frontend/e2e-live/phase4-live.spec.js` and `frontend/e2e-live/phase5-live.spec.js` cover live login, billing, household attribution, stock deduction, credit collection, full reversal, refund cancel/confirm, mixed-condition partial return, and checkout `advance_allocations`. However, `e2e-live/` does not yet automate:
  1. Voice/text `POST /api/v1/interpret` → `ReturnReviewCard` confirmation → `RET-*` creation.
  2. Standalone `POST /api/v1/sales/{id}/apply-advance` via `SaleDetailView`.
  3. Cashier (`403`) UI restrictions on `Return Items` / `ReturnReviewCard` in a live browser.
  4. Pending UPI refund initiated from `PartialReturnModal` (`outcome: "refund"`) → `confirm` / `fail` → `retry` in `SaleDetailView`.
  *(Note: all 4 workflows are covered in backend `pytest` and/or mocked Vitest `phase5.partial_returns.test.jsx`.)*
- **User / Business Impact:** Live regression confidence relies on unit/integration tests for those 4 paths rather than full browser-to-SQLite E2E.
- **Recommended Action:** Add a live E2E spec (or extend `phase5-live.spec.js`) covering voice `return_draft` confirmation, standalone `apply-advance`, and partial-return refund lifecycle.
- **Verification Method:** `npx playwright test e2e-live --config=playwright.live.config.js` passes with expanded assertions.

### Finding 5 — Frontend Production Bundle Chunk Size Warning (`564.99 kB`)
- **Severity:** **Low (Non-Blocking Performance)**
- **Evidence:** `vite build` output during Phase 5.1 verification reported `dist/assets/index-DTh-7n8K.js 564.99 kB │ gzip: 160.20 kB` (`Some chunks are larger than 500 kB after minification`).
- **User / Business Impact:** Minor initial load overhead on slow 3G mobile networks; negligible on local/broadband demo networks (`160.20 kB` gzipped).
- **Recommended Action:** Code-split secondary pages (`ProductsPage`, `InventoryPage`, `SaleDetailView`, `SettingsPage`) with `React.lazy` post-hackathon.
- **Verification Method:** `npm run build` reports chunks `< 500 kB`.

### Finding 6 — Financial & Voice Confirmation Safety — Verified Sound
- **Severity:** **Informational (Verified Control)**
- **Evidence:** `backend/app/routers/ledger.py` (`handle_interpret`, lines 175–240) returns `requires_confirmation: True` drafts (`transaction`, `sale_draft`, `inventory_draft`, `return_draft`) without writing to business tables; `frontend/src/App.jsx` (`ReturnReviewCard`, lines 988–1012) gates confirmation on `canManage` (`owner`/`manager`); `backend/app/services/partial_returns_service.py` (`create_partial_return`, lines 570–660) enforces frozen lock order (`Customer → Sale → AdvanceAllocation → SaleItem → SalePayment → SaleRefund → Product`), idempotency keys, integer-paise arithmetic, and `409` blocking of full reversal after partial returns.
- **User / Business Impact:** Prevents accidental unconfirmed voice mutations, double-spending of retained advances, and negative/drifting accounting balances.

---

## 4. Test Coverage Matrix

| Layer | Suite / Command | Observed Result | Scope Covered |
| --- | --- | --- | --- |
| Backend Phase 5 | `python -m pytest tests/test_phase5_partial_returns.py -p no:asyncio --tb=short` | **17 passed** | All 6 Phase 5.3 scenarios, approved Scenario 4 (`₹350+₹150`) & 6 (`₹200 UPI + ₹450`), mixed conditions, discount proration, RBAC, store isolation, idempotency, concurrent returns & advances, lock ordering, voice `return_draft`, Alembic `0006` |
| Backend Full | `python -m pytest tests/ -p no:asyncio --tb=short` | **108 passed** | Phases 1–5 + Hypothesis property tests + regressions |
| Backend Lint | `python -m ruff check app alembic/versions/0006_phase5_partial_returns.py tests/test_phase5_partial_returns.py` | **All checks passed!** | Backend app, `0006` migration, Phase 5 tests |
| Frontend Lint & Unit | `npm run lint`, `npm test -- --run` (Phase 5.1) | **0 errors; 116 passed (12 files)** | Auth, i18n, customers, households, inventory, POS billing, partial returns, voice/speech |
| Frontend Build & E2E | `npm run build`, `npm run e2e` (Phase 5.1) | **Built; 11 passed** | Production bundle, responsive layout, mocked Phase 1–2 flows |
| Live Full-Stack E2E | `phase4-live.spec.js` + `phase5-live.spec.js` (Phase 5.1) | **2 passed** | Real FastAPI + SQLite (`0006`) + React UI |

---

## 5. Final Conclusion

BolHisab **Phase 5 is ready for formal closure**, and the application is **ready for a controlled hackathon demonstration** using Chrome/Edge + SQLite (local or Docker Compose with `BOLHISAB_JWT_SECRET` set). PostgreSQL runtime validation and cloud/live microphone STT/TTS remain pre-production requirements outside the hackathon demo path.
