# BolHisab — Phase 1.1 Hardening and Verification Report

**Date:** 2026-12-10  
**Scope:** Independent security, session, multi-store, financial integrity, migration, and browser E2E verification of Phase 1 (`round3-stabilisation` + Phase 1 implementation).

---

## 1. Security Findings

| Severity | Finding | Status | Details & Resolution |
|---|---|---|---|
| **Critical** | Unauthenticated legacy `/api/*` compatibility enabled by default in production | **Fixed** | `allow_legacy_compat()` previously defaulted to `True` unless `ALLOW_LEGACY_COMPAT=false` was manually set, and `docker-compose.yml` did not set it. In production (`BOLHISAB_ENV=production`, `APP_ENV=production`, or `VERCEL=1`), `allow_legacy_compat()` now unconditionally returns `False`, and `validate_runtime_security()` aborts startup (`InsecureConfigurationError`) if `ALLOW_LEGACY_COMPAT=true` is set in production. |
| **Critical** | `POST /api/v1/auth/logout` did not revoke issued JWTs | **Fixed** | Logout previously returned `{"status": "ok"}` while leaving the stateless JWT valid until expiry. Added `user_sessions` table (`0002_phase1_1_hardening`), unique `jti` claim required in all JWTs, DB session check on every `get_current_user()` call, and `jti` revocation on `/api/v1/auth/logout`. |
| **High** | Production startup allowed ephemeral/missing JWT secret | **Fixed** | `jwt_secret()` previously fell back to an ephemeral in-memory secret even when `VERCEL=1` or production env was set. `validate_runtime_security()` and `jwt_secret()` now fail closed (`InsecureConfigurationError`) in production unless `BOLHISAB_JWT_SECRET` / `JWT_SECRET` is configured (`>= 32` chars and not a placeholder). `docker-compose.yml` now mandates `BOLHISAB_JWT_SECRET` and sets `BOLHISAB_ENV=production` + `ALLOW_LEGACY_COMPAT=false`. |
| **Low** | Legacy `X-Store-Id` spoofing check | **Verified Safe** | Confirmed unauthenticated `X-Store-Id` is rejected with HTTP `401` and authenticated cross-store `X-Store-Id` is rejected with HTTP `403`. |
| **Informational** | Password hash exposure & rate limiting | **Verified Safe** | Confirmed `password_hash` is never returned in any auth or store-member response; `WriteRateLimiter` covers `POST`, `PATCH`, `PUT`, `DELETE` (60/min/IP per process). |

---

## 2. Financial Integrity Findings

| Severity | Finding | Status | Details & Resolution |
|---|---|---|---|
| **Critical** | 30-second `undo_transaction` could delete a transaction already reversed by `reverse_transaction` | **Fixed** | `undo_transaction` did not check `tx.is_reversed` or `tx.reverses_tx_id`, allowing a transaction reversed within 30s to be deleted while leaving the compensating reversal row behind (double-reversing the customer's balance). Added `reverses_tx_id` column (`0002_phase1_1_hardening`) and blocked `409 AlreadyReversed` whenever undoing a reversed tx or a reversal tx, and blocked reversing a reversal tx. |
| **High** | `LedgerEntry.reverses_entry_id` was unlinked and `expense` reversals were unsupported | **Fixed** | `reverse_transaction()` now links `LedgerEntry.reverses_entry_id` to the original `LedgerEntry.id`, sets `Transaction.reverses_tx_id`, and supports `expense` reversals (`entry_type="expense_reversal"`, `direction="reversal"`), with `dashboard_paise()` excluding reversed expenses from `expenses_today`. |
| **Medium** | Zero/non-positive `amount_paise` guard on direct service calls | **Fixed** | Added explicit `if amount_paise <= 0: raise ValueError(...)` inside `ledger_service.save_transaction()` beyond Pydantic validation. |
| **Informational** | Integer paise arithmetic & rollback atomicity | **Verified Safe** | Verified `to_paise` uses `Decimal` + `ROUND_HALF_UP`, idempotency conflicts/replays prevent duplicate rows, customer balances reconcile 100% against `SUM(ledger_entries)`, and mid-transaction failures roll back cleanly without partial records. |

---

## 3. Multi-Store Isolation Findings

| Severity | Finding | Status | Details & Resolution |
|---|---|---|---|
| **High** | Missing API endpoint to associate existing users with a store | **Fixed** | Added `GET /api/v1/stores/{store_id}/members` and owner-only `POST /api/v1/stores/{store_id}/members` (`AddStoreMemberRequest` with `owner`/`manager`/`cashier`), preventing duplicate memberships (`409`) and privilege escalation (`403` for non-owners). |
| **Medium** | Potential first-user default-store claim race | **Fixed** | `auth_service.register_user()` now checks both `count_users == 0` AND `not store_repo.store_has_members(db, default_store.id)` before associating Store 1. |
| **Informational** | Cross-store query isolation & orphan checks | **Verified Safe** | Every customer, transaction, ledger, idempotency, and dashboard query filters by `store_id`; cross-store `X-Store-Id` and `PATCH /api/v1/stores/{id}` return `403`. |

---

## 4. Migration Findings

| Severity | Finding | Status | Details & Resolution |
|---|---|---|---|
| **Critical** | Failed legacy SQLite migration left committed DDL/partial tables on disk | **Fixed** | Python's `sqlite3` driver implicitly commits open transactions before `ALTER TABLE`/`CREATE TABLE` DDL, so a `MigrationVerificationError` after Alembic DDL left `_legacy_*` and `stores` tables on disk instead of rolling back. `ensure_database_ready()` now captures the `.bak-*` backup before opening the migration transaction and, on any exception, disposes SQLAlchemy engines, removes `-wal`/`-shm` sidecars, and restores the database byte-for-byte from the `.bak-*` backup. |
| **High** | PostgreSQL incompatibility in `migration_service.py` (`res.lastrowid`) and `Computed` column | **Fixed** | Replaced `res.lastrowid` in `_seed_demo_data()` and `_insert_default_store()` with `INSERT ... RETURNING id` (compatible with both PostgreSQL and SQLite 3.35+), and marked `Transaction.amount` `Computed("amount_paise / 100.0", persisted=True)` (valid `STORED` syntax in both PostgreSQL 12+ and SQLite 3.31+). |
| **Informational** | Migration verification independence & repeatability | **Verified Safe** | Expected pre-migration paise balances are now computed independently with `Decimal` (`ROUND_HALF_UP`), verifying conversions against `to_paise`; repeated runs are no-ops and do not duplicate `ledger_entries`. |

---

## 5. Changes Made & Files Changed

- **Backend Security & Config:** [config.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/core/config.py), [security.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/core/security.py), [dependencies.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/core/dependencies.py), [main.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/main.py)
- **Models & Alembic Migrations:** [store.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/models/store.py), [ledger.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/models/ledger.py), [__init__.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/models/__init__.py), [0001_phase1_foundation.py](file:///c:/Users/karth/Downloads/bolhisab/backend/alembic/versions/0001_phase1_foundation.py), [0002_phase1_1_hardening.py](file:///c:/Users/karth/Downloads/bolhisab/backend/alembic/versions/0002_phase1_1_hardening.py)
- **Repositories, Services & Routers:** [user_repo.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/repositories/user_repo.py), [store_repo.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/repositories/store_repo.py), [ledger_repo.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/repositories/ledger_repo.py), [store.py (schemas)](file:///c:/Users/karth/Downloads/bolhisab/backend/app/schemas/store.py), [auth_service.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/services/auth_service.py), [store_service.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/services/store_service.py), [ledger_service.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/services/ledger_service.py), [migration_service.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/services/migration_service.py), [auth.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/routers/auth.py), [stores.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/routers/stores.py), [ledger.py (router)](file:///c:/Users/karth/Downloads/bolhisab/backend/app/routers/ledger.py)
- **Deployment Config:** [docker-compose.yml](file:///c:/Users/karth/Downloads/bolhisab/docker-compose.yml), [.env.example](file:///c:/Users/karth/Downloads/bolhisab/.env.example)
- **Tests:** [test_phase1_foundation.py](file:///c:/Users/karth/Downloads/bolhisab/backend/tests/test_phase1_foundation.py), [test_phase1_1_hardening.py](file:///c:/Users/karth/Downloads/bolhisab/backend/tests/test_phase1_1_hardening.py), [phase1-flows.spec.js](file:///c:/Users/karth/Downloads/bolhisab/frontend/e2e/phase1-flows.spec.js)

---

## 6. Tests Executed and Actual Results

| Check | Command | Actual Result |
|---|---|---|
| Backend Lint | `cd backend; ruff check .` | **Passed** (`All checks passed!`) |
| Backend Type Check | `cd backend; mypy app` | **Passed** (`Success: no issues found in 41 source files`) |
| Backend Test Suite | `cd backend; pytest -p no:asyncio` | **64 passed, 0 failed** (34 Round 3 + 20 Phase 1 + 10 Phase 1.1 hardening tests) |
| Frontend Lint | `cd frontend; npm run lint` | **Passed** (0 errors, 0 warnings) |
| Frontend Unit & Integration Tests | `cd frontend; npm run test` (Node `v22.24.0`) | **104 passed, 0 failed** (8 files) |
| Frontend Production Build | `cd frontend; npm run build` (Node `v22.24.0`) | **Passed** |
| Playwright Browser E2E | `cd frontend; npx playwright test e2e/layout.spec.js e2e/phase1-flows.spec.js` (Chromium) | **10 passed, 0 failed** (9 responsive layout checks + full Phase 1.1 flow: protected redirect, login, tx interpret/review/save, store switch, 3-language settings + reload persistence, logout, and 401 session expiry redirect; API calls intercepted via Playwright `page.route` fixtures) |

---

## 7. Remaining Risks & Database Limitations

1. **PostgreSQL Runtime Driver:** Migrations and SQL (`RETURNING id`, `Computed(..., persisted=True)`, `lower(name)` index) were audited and updated for PostgreSQL 12+ compatibility, but `psycopg[binary]` is not installed in `backend/requirements.txt` and tests executed against SQLite `3.40.1` only. Live PostgreSQL CI verification should run before cloud PostgreSQL cutover.
2. **In-Memory Rate Limiter:** `WriteRateLimiter` in `core/security.py` remains per-process in memory (sufficient for single-container Compose; requires Redis/shared store for multi-replica deployments).
3. **E2E API Mocking:** Playwright E2E tests exercise the real compiled React bundle in Chromium using `page.route` API fixtures; full-stack live-backend E2E runs belong to Phase 8.
4. **Revoked Session Pruning:** `user_sessions` rows persist after expiry/logout; a periodic cleanup task for expired sessions should be added when user volume grows.

---

## 8. Production Deployment Checklist

- [ ] Set `BOLHISAB_ENV=production` and `ALLOW_LEGACY_COMPAT=false`.
- [ ] Set a cryptographically random `BOLHISAB_JWT_SECRET` (`>= 32` characters).
- [ ] Configure persistent storage: Docker named volume `bolhisab_data` (`DATABASE_PATH=/app/data/bolhisab.db`) or managed PostgreSQL (`DATABASE_URL=postgresql+psycopg://...` + `psycopg[binary]`).
- [ ] Do not deploy to Vercel with `/tmp` SQLite in production (ephemeral across cold starts).
- [ ] Set `CORS_ORIGINS` only if serving frontend from a separate origin; keep empty for same-origin Nginx/Vercel.
- [ ] Verify `TRUST_PROXY_HEADERS` matches your reverse proxy (`true` behind Nginx overwriting `X-Forwarded-For`, `auto` on Vercel).
- [ ] Run `alembic upgrade head` (or let app startup run `ensure_database_ready()`) and verify `/health` reports `persistent` or `postgres`.
