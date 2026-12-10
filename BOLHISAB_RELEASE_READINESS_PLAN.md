# BolHisab — Release Readiness Plan

**Target Milestone:** Controlled Hackathon Demonstration → Production Hardening  
**Current Baseline:** Branch `round3-stabilisation`, Alembic `0006_phase5_partial_returns`, 108 backend tests & 116 frontend tests passing.

---

## 1. Prioritized Release-Readiness Checklist

### P0 — Required Before Hackathon Demo
- [ ] **Git Hygiene & Demo Tagging:** Remove temporary log/media artifacts (`debug.log`, `frontend/debug.log`, `thumbnail.jpg` if unused) and commit the verified Phase 1–5 codebase on `round3-stabilisation`.
  - *Verification:* `git status --short` is clean.
- [ ] **Environment Configuration Check:** Ensure `BOLHISAB_ENV=production` is paired with a strong `BOLHISAB_JWT_SECRET` (`>= 32` chars) and `ALLOW_LEGACY_COMPAT=false` when running `docker-compose.yml`, or run locally in `development` mode with persistent `DATABASE_PATH`.
  - *Verification:* App starts cleanly without `InsecureConfigurationError` and `GET /health` returns `200 OK`.
- [ ] **Demo Data Seeding & Browser Rehearsal:** Run `alembic upgrade head`, seed demo store/products/customers, and rehearse in Chrome/Edge with microphone permissions granted (keeping manual text commands ready as fallback).
  - *Verification:* Complete live walkthrough: voice sale draft → POS split sale → credit collection → mixed-condition partial return → advance allocation to next sale.

### P1 — High-Priority Pre-Production (Before Multi-User / Cloud Launch)
- [ ] **PostgreSQL Runtime & `NOWAIT` Validation:** Run `alembic upgrade head` and `pytest tests/test_phase4_pos_billing.py tests/test_phase5_partial_returns.py` against a live PostgreSQL 15/16 instance (`DATABASE_URL=postgresql+psycopg://...`).
  - *Verification:* All migrations, constraints, and concurrent `SELECT ... FOR UPDATE NOWAIT` tests pass; lock-contention errors map cleanly to HTTP `409`.
- [ ] **Live E2E Expansion (`frontend/e2e-live/`):** Add live full-stack Playwright tests for voice `return_draft` (`ReturnReviewCard`), standalone `POST /api/v1/sales/{id}/apply-advance`, cashier `403` RBAC UI enforcement, and partial-return `outcome="refund"` lifecycle (`pending` → `confirm`/`fail` → `retry`).
  - *Verification:* `npx playwright test e2e-live --config=playwright.live.config.js` passes all specs.
- [ ] **Persistent Storage Verification:** Do not deploy production stores on Vercel `/tmp/bolhisab.db` ephemeral SQLite (`storage_mode() == "ephemeral"` in `backend/app/core/config.py`); attach managed PostgreSQL or persistent Docker volume.

### P2 — Non-Blocking Improvements (Post-Hackathon)
- [ ] **Cloud STT/TTS Provider Integration (Phase 7):** Plug a server-side multilingual Indian speech provider into `frontend/src/voice.js` (`MediaRecorder` hook) and `frontend/src/speech.js` (`serverFallback`) for offline/non-Chrome devices and regional code-switching accuracy.
- [ ] **Frontend Code-Splitting:** Lazy-load secondary routes (`ProductsPage`, `InventoryPage`, `SaleDetailView`, `SettingsPage`) to bring the main JS bundle below `500 kB`.
- [ ] **Phase 6 Scope (Deferred):** GST reporting, supplier ledger, expiry/batch tracking.

---

## 2. Hackathon Demo Runbook (Recommended Setup)

1. **Backend:** `cd backend && python -m alembic upgrade head && python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`
2. **Frontend:** `cd frontend && npm run build && npm run preview -- --port 4173` (or `docker compose up --build` with `BOLHISAB_JWT_SECRET` in `.env`)
3. **Browser:** Google Chrome or Microsoft Edge on `http://127.0.0.1:4173` with microphone access allowed.
4. **Fallback:** If demo room Wi-Fi blocks Web Speech API, type commands directly into the `Command` input — all deterministic multilingual NLU and `ReviewCard` confirmation gates work identically.
