# BolHisab — Phase 4.2 Stabilization & Regression Cleanup Report

**Date:** 2026-12-10  
**Scope:** Focused stabilization pass after Phase 4.1 (`CONDITIONAL PASS`), covering Tasks A–D without modifying the approved five-field credit model, refund lifecycle, database schema, or beginning Phase 5.

**Final Status:** **CONDITIONAL PASS** — All actionable code, test, E2E, and documentation issues are resolved and verified; live PostgreSQL runtime execution remains unverified in this local environment because no PostgreSQL instance or running Docker daemon is available locally.

---

## 1. Executive Summary

1. **Task A — Interpreter Property Fix (`voice_service.py`):** Reproduced `test_property_8_no_fabricated_customer_names` failure on `'Mohan to Mohan 500 bought'` (which produced `customer='Mohan Mohan'`). Fixed `_extract_new_name` so filler/keyword/numeric tokens and dropped punctuation/edge punctuation stop name extraction once tokens have been collected in both `anchor` and pre-anchor scans. Added deterministic regression tests (`test_property_8_regression_non_contiguous_filler_span`) and verified `test_interpreter_properties.py` across multiple Hypothesis seeds (`0`, `42`, `1337`, `20261210`).
2. **Task B — PostgreSQL Verification:** Confirmed no local `psql`, `postgres`, `pg_isready`, `DATABASE_URL`, running Docker daemon (`docker_engine` pipe unavailable), or `.github/workflows` CI PostgreSQL runner exists locally. Documented exact unverified PostgreSQL limitations and added a concrete staging/CI PostgreSQL verification command plan in [README.md](file:///c:/Users/karth/Downloads/bolhisab/README.md).
3. **Task C — Alternate-Unit Sub-Paise Pricing (`sales_service.py`, `BillingPage.jsx`):** Fixed intermediate per-unit sub-paise quantization (`1500 paise/kg -> 1.5 paise/g -> 2 paise/g`) for catalog alternate-unit sales by computing `line_gross_paise = calculate_line_cost_paise(base_milli, prod.selling_price_paise)` (single `ROUND_HALF_UP` at the line-total boundary) and updating `BillingPage.jsx::lineTotal` to match. Fixed owner selling-price overrides on alternate units to validate purchase-cost floor against `calculate_line_cost_paise(base_milli, prod.purchase_price_paise)`. Added backend and frontend regression tests without changing database schema or historical records.
4. **Task D — Playwright E2E & Node Documentation (`playwright.config.js`, `package.json`, `scripts/run-e2e.mjs`, `README.md`):** Excluded ad-hoc `probe-buttons.spec.js` from the maintained E2E suite via `testIgnore`, added `npm run e2e:probe`, added `frontend/scripts/run-e2e.mjs` so `npm run e2e` cleanly builds, runs `vite preview`, executes Playwright, and terminates `vite preview` on Windows, and empirically verified Node runtime compatibility (`v20.9.0`, `v20.19.6`, `v22.12.0` fail; `v22.24.0` and `v24.15.0` pass), updating `engines.node` (`>=22.24.0`) and `README.md`.

---

## 2. Initial Git Status and Files Changed

### Git State Observed Before Final Report
Working branch `round3-stabilisation` contained uncommitted Phase 1–4.1 implementation files and untracked Phase 0–4.1 reports/modules. All prior user/phase work was preserved without resetting or discarding unrelated files.

### Phase 4.2 Modified and Created Files

| File | Action | Reason |
|---|---|---|
| [voice_service.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/services/voice_service.py) | Modified | Fix `_extract_new_name` to break on filler words, dropped tokens, and edge punctuation once name tokens start (`Task A`). |
| [test_interpreter_properties.py](file:///c:/Users/karth/Downloads/bolhisab/backend/tests/test_interpreter_properties.py) | Modified | Add `test_property_8_regression_non_contiguous_filler_span` covering `'Mohan to Mohan 500 bought'` and punctuation variants (`Task A`). |
| [sales_service.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/services/sales_service.py) | Modified | Compute alternate-unit `line_gross_paise` once at line boundary from base ratio; check owner override cost floor against base quantity purchase cost (`Task C`). |
| [test_phase4_pos_billing.py](file:///c:/Users/karth/Downloads/bolhisab/backend/tests/test_phase4_pos_billing.py) | Modified | Add `test_alternate_unit_sub_paise_line_total_and_override_cost_floor` (`Task C`). |
| [BillingPage.jsx](file:///c:/Users/karth/Downloads/bolhisab/frontend/src/components/BillingPage.jsx) | Modified | Align `lineTotal(line)` with base-ratio single-round paise arithmetic for alternate units (`Task C`). |
| [phase4.billing.test.jsx](file:///c:/Users/karth/Downloads/bolhisab/frontend/src/__tests__/phase4.billing.test.jsx) | Modified | Add Vitest test verifying `100 g @ ₹15/kg` renders `₹1.50` instead of `₹2.00` (`Task C`). |
| [playwright.config.js](file:///c:/Users/karth/Downloads/bolhisab/frontend/playwright.config.js) | Modified | Add `testIgnore: ["**/probe-buttons.spec.js"]` and direct `vite.js preview` `webServer` command (`Task D`). |
| [run-e2e.mjs](file:///c:/Users/karth/Downloads/bolhisab/frontend/scripts/run-e2e.mjs) | Created | Cross-platform preview server lifecycle wrapper so `npm run e2e` reliably builds, runs Playwright, and stops `vite preview` without hanging on Windows (`Task D`). |
| [package.json](file:///c:/Users/karth/Downloads/bolhisab/frontend/package.json) | Modified | Set `"engines": { "node": ">=22.24.0" }`, `"e2e": "node ./scripts/run-e2e.mjs"`, and `"e2e:probe": "playwright test --config=probe.config.js"` (`Task D`). |
| [README.md](file:///c:/Users/karth/Downloads/bolhisab/README.md) | Modified | Document verified Node requirements (`>=22.24.0`, `v24.15.0` tested), `npm run e2e` vs `npm run e2e:probe`, alternate-unit `unit_selling_price_paise` display caveat, and PostgreSQL staging/CI verification plan (`Tasks B, C, D`). |
| [PHASE_4_2_STABILIZATION_REPORT.md](file:///c:/Users/karth/Downloads/bolhisab/PHASE_4_2_STABILIZATION_REPORT.md) | Created | Required Phase 4.2 verification and stabilization report. |

---

## 3. Root Cause and Fix for the Interpreter Property Failure (Task A)

### Reproduction
Running `interpret('Mohan to Mohan 500 bought', KNOWN)` before editing returned:
`Draft(kind='credit', amount=Decimal('500'), customer='Mohan Mohan', customer_is_new=True, ...)`
which violated `whole_word_in('Mohan Mohan', 'Mohan to Mohan 500 bought')`.

### Root Cause
In [voice_service.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/services/voice_service.py#L402-L450), `_extract_new_name` had two token-collection loops:
- When an `after-amount` anchor (`"to"` / `"from"`) existed, hitting `keywords`, numeric tokens, or `FILLER_WORDS` broke out of the loop once `words` was non-empty (`if words: break`).
- In the `else:` branch (scanning `tokens[:end]` before amount/keyword), `FILLER_WORDS` executed `continue` even when `words` was already non-empty, causing `"Mohan"` + filler `"to"` + `"Mohan"` to collapse into `"Mohan Mohan"`.
- Additionally, iterating over stripped `_tokens(text)` could silently skip standalone punctuation tokens (e.g. `"-"` in `"Mohan - Kiran"`) or trailing commas (`"Mohan, Kiran"`), merging separated spans.

### Fix Applied
Updated `_extract_new_name` to:
1. Track raw whitespace-split tokens alongside edge-stripped tokens and mark whether an empty dropped token preceded a token (`preceded_by_gap`).
2. Break once `words` is non-empty when encountering:
   - `low in keywords or _is_numeric(tok) or low in FILLER_WORDS` (in both `anchor` and pre-anchor scans),
   - `preceded_by_gap` or leading stripped punctuation (`raw != raw.lstrip(TOKEN_EDGE_CHARS)`),
   - or after appending a token that ended with trailing stripped punctuation (`raw != raw.rstrip(TOKEN_EDGE_CHARS)`).
3. With `'Mohan to Mohan 500 bought'`, `_extract_new_name` now stops at `'to'` and extracts `'Mohan'`, matching `whole_word_in('Mohan', text)`.

### Verification
- `python -m pytest tests/test_interpreter_properties.py tests/test_api_examples.py -p no:asyncio -v` -> **26 passed** (exit 0).
- `tests/test_interpreter_properties.py` across seeds `0`, `42`, `1337`, `20261210` -> **3 passed** on every seed (exit 0).
- `test_property_8_no_fabricated_customer_names` was preserved unmodified (`@settings(max_examples=100)`).

---

## 4. PostgreSQL Verification Status & Limitations (Task B)

### Local Environment Inspection
- `psql`, `postgres`, `pg_isready`: not installed on `PATH`.
- `DATABASE_URL` environment variable: unset.
- `.github/` and `.github/workflows/`: not present in workspace.
- Docker (`C:\Program Files\Docker\Docker\resources\bin\docker.exe`): installed, but daemon is not running (`failed to connect to the docker API at npipe:////./pipe/docker_engine`).

### Verified vs. Unverified
- **Verified (SQLite only):** Schema models, SQLAlchemy queries, `BEGIN IMMEDIATE` SQLite locking, concurrent checkout tests, concurrent refund confirmation tests, and Alembic `0005` upgrade/downgrade were exercised on SQLite.
- **Unverified (PostgreSQL runtime):**
  - `alembic upgrade head` / `downgrade` on PostgreSQL DDL.
  - PostgreSQL-specific indexes, constraints, foreign keys, and `BigInteger` types.
  - `SELECT ... FOR UPDATE NOWAIT` lock-contention SQLSTATE `55P03` mapping to HTTP `409` under concurrent PostgreSQL transactions.
  - Full POS billing, credit collection, reversal, and refund tests against PostgreSQL.

### Staging / CI PostgreSQL Verification Plan
Added to [README.md](file:///c:/Users/karth/Downloads/bolhisab/README.md): run `alembic upgrade head`, `alembic downgrade base`, `alembic upgrade head`, `pytest tests/test_phase4_pos_billing.py tests/test_phase4_1_audit.py -p no:asyncio -v`, and full `pytest tests/ -p no:asyncio` against PostgreSQL 15+ (`DATABASE_URL=postgresql+psycopg://...`) prior to production PostgreSQL deployment.

---

## 5. Alternate-Unit Sub-Paise Pricing Investigation & Fix (Task C)

### Price Calculation Trace
1. **Product catalog (`Product.selling_price_paise`):** Stores price per `primary_unit_id` in integer paise (e.g., `1500` paise for ₹15.00/kg).
2. **Previous backend behavior (`sales_service.py::create_sale`):**
   - For alternate units (`used_unit.id != prod.primary_unit_id`), computed `unit_sell_paise = round(1500 * 100 / 100_000) = 2` paise/g (quantizing `1.5` paise/g via `ROUND_HALF_EVEN`), then multiplied `calculate_line_cost_paise(100_000, 2) = 200` paise (`₹2.00` instead of `₹1.50` — a 33.3% overcharge on `100 g`, and `₹20.00` instead of `₹15.00` on `1000 g`).
3. **Previous frontend preview behavior (`BillingPage.jsx`):**
   - `effectiveUnitPrice` rounded `(15 * 0.001).toFixed(2) = 0.02`, causing the UI preview (`lineTotal`) to show `₹2.00` for `100 g @ ₹15/kg`.
4. **Previous owner override floor bug (`sales_service.py`):**
   - Checked `unit_sell_paise < prod.purchase_price_paise` directly without unit conversion, so selling `100 g` of a ₹10/kg-cost product with override `₹0.02/g` (`2 paise/g`, double purchase cost) failed against `1000 paise/kg`.

### Decision & Implementation (No Schema Change Required)
- Preserved integer paise storage (`BigInteger` columns on `sale_items`) and all existing five-field credit / accounting semantics.
- In [sales_service.py](file:///c:/Users/karth/Downloads/bolhisab/backend/app/services/sales_service.py#L657-L680):
  - **Catalog pricing (`item.unit_selling_price is None`):** Compute `line_gross_paise = calculate_line_cost_paise(base_milli, prod.selling_price_paise)` directly using exact `Decimal` integer base units (`ROUND_HALF_UP` once at the line-total boundary). Keep `unit_selling_price_paise` populated as an informational rounded-per-sold-unit integer snapshot (`ROUND_HALF_UP`).
  - **Owner override (`item.unit_selling_price is not None`):** Compute `line_gross_paise = calculate_line_cost_paise(qty_milli, unit_sell_paise)` and verify `line_gross_paise >= calculate_line_cost_paise(base_milli, prod.purchase_price_paise)` (plus primary-unit `unit_sell_paise >= prod.purchase_price_paise` guard).
- In [BillingPage.jsx](file:///c:/Users/karth/Downloads/bolhisab/frontend/src/components/BillingPage.jsx#L170-L185): Updated `lineTotal(line)` to compute catalog gross total directly in integer paise from `qty * mult * catalogPaise` rounded once at the line boundary, matching backend calculations (`₹1.50` for `100 g @ ₹15/kg`).
- **Display caveat documented:** On sub-paisa alternate units (e.g., `1.5 paise/g`), `SaleItem.unit_selling_price_paise` remains a rounded integer snapshot (`2` paise, i.e., `₹0.02`), while authoritative `line_total_paise` (`150` paise / `₹1.50`), sale totals, receipts, and ledger balances reflect the exact base-unit ratio rounded once per line.

### Regression Tests Added
- Backend [test_alternate_unit_sub_paise_line_total_and_override_cost_floor](file:///c:/Users/karth/Downloads/bolhisab/backend/tests/test_phase4_pos_billing.py#L1395-L1552): verifies `100 g @ ₹15/kg -> 150 paise`, `1000 g -> 1500 paise`, `33 g -> 50 paise` (`49.5` half-up), repeated `200 g + 300 g -> 750 paise`, owner alt-unit override accepted at cost (`₹0.01/g` vs `₹10/kg`) and rejected below cost (`₹0.01/g` vs `₹20/kg` returning `422`), plus stock reconciliation (`18.167 kg`).
- Frontend [phase4.billing.test.jsx](file:///c:/Users/karth/Downloads/bolhisab/frontend/src/__tests__/phase4.billing.test.jsx#L662-L716): verifies `BillingPage` cart line shows `₹1.50` (not `₹2.00`) for `100 g` of `₹15/kg`.

---

## 6. Playwright E2E and Node Version Corrections (Task D)

### Playwright E2E Separation & Windows Teardown Fix
- **Problem:** `probe-buttons.spec.js` (an ad-hoc screenshot helper requiring `PROBE_LOG` and port `5173`) sat in `frontend/e2e/` alongside maintained specs (`layout.spec.js`, `phase1-flows.spec.js`, `phase2-flows.spec.js`). On Windows, Playwright's chained `cmd.exe` `webServer` command (`npx vite build && npx vite preview ...`) also left cleanup handles open after tests completed.
- **Fix:**
  - Excluded `**/probe-buttons.spec.js` via `testIgnore` in [playwright.config.js](file:///c:/Users/karth/Downloads/bolhisab/frontend/playwright.config.js) while keeping `probe-buttons.spec.js` intact and exposed via `"e2e:probe": "playwright test --config=probe.config.js"` in [package.json](file:///c:/Users/karth/Downloads/bolhisab/frontend/package.json).
  - Created [run-e2e.mjs](file:///c:/Users/karth/Downloads/bolhisab/frontend/scripts/run-e2e.mjs) and wired `"e2e": "node ./scripts/run-e2e.mjs"` so `npm run e2e` builds once, runs `vite preview` cleanly with `stdio: "ignore"`, runs Playwright (`11 passed`), and terminates the preview server process cleanly with exit code `0`.

### Empirically Tested Node Versions
| Node Version | Vitest (`npm test -- --run`) | Vite Build (`npm run build`) | Failure / Result Observed |
|---|---|---|---|
| `v20.9.0` (system default) | FAIL | — | Startup error in `rolldown`: `styleText` missing from `node:util` |
| `v20.19.6` (nvm) | FAIL | — | Vitest caught `11 unhandled errors` (`undici` / `zlib` incompatibility) |
| `v22.12.0` (nvm) | FAIL | — | Vitest caught unhandled error: `TypeError: Cannot read properties of undefined (reading 'bind')` at `node_modules/undici/lib/interceptor/decompress.js:78:30` (`zlib.createZstdDecompress` absent) |
| `v22.24.0` (nvm) | PASS | PASS | Vitest and Vite build both succeeded |
| `v24.15.0` (nvm) | PASS | PASS | ESLint, Vitest (`113/113`), Vite build, mocked Playwright (`11/11`), and live Playwright (`1/1`) all passed |

Updated `"engines": { "node": ">=22.24.0" }` in [package.json](file:///c:/Users/karth/Downloads/bolhisab/frontend/package.json) and updated [README.md](file:///c:/Users/karth/Downloads/bolhisab/README.md) accurately.

---

## 7. Regression Tests Added

1. [test_property_8_regression_non_contiguous_filler_span](file:///c:/Users/karth/Downloads/bolhisab/backend/tests/test_interpreter_properties.py#L75-L93) — Deterministic regression cases (`Mohan to Mohan 500 bought`, `Mohan for Kiran 500 credit`, `Mohan, Mohan 500 bought`, `Mohan - Kiran 500 credit`, `added 500 to Mohan for Kiran`).
2. [test_alternate_unit_sub_paise_line_total_and_override_cost_floor](file:///c:/Users/karth/Downloads/bolhisab/backend/tests/test_phase4_pos_billing.py#L1395-L1552) — Base-ratio single-round pricing (`100 g`, `1000 g`, `33 g`, repeated lines), owner override purchase floor in alternate units (`422` below cost, `201` at/above cost), and stock ledger reconciliation.
3. [phase4.billing.test.jsx](file:///c:/Users/karth/Downloads/bolhisab/frontend/src/__tests__/phase4.billing.test.jsx#L662-L716) — Cart UI verification for `100 g @ ₹15/kg -> ₹1.50`.

---

## 8. Final Verification Commands and Results (Executed After All Code Edits)

### Backend
| Check | Exact Command (inside `backend/`) | Exit Code | Result |
|---|---|---|---|
| Ruff | `python -m ruff check app alembic/versions/0005_phase4_pos_billing.py tests/test_phase4_pos_billing.py tests/test_phase4_1_audit.py tests/test_interpreter_properties.py` | `0` | `All checks passed!` |
| Mypy | `python -m mypy app` | `0` | `Success: no issues found in 63 source files` |
| Full Pytest Suite | `python -m pytest tests/ -p no:asyncio --tb=short` | `0` | `91 passed, 7 warnings in 178.12s` (includes Phase 1–4 & 4.1 audits, concurrency, migrations, Hypothesis properties) |
| Hypothesis Multi-Seed | `python -m pytest tests/test_interpreter_properties.py -p no:asyncio --hypothesis-seed={0,42,1337,20261210} -q` | `0` (all 4) | `3 passed` on each of seeds `0`, `42`, `1337`, and `20261210` |
| Alembic Phase 4 Upgrade / Downgrade CLI | `alembic upgrade head` -> `alembic downgrade 0004_phase3_catalogue_inventory` -> `alembic upgrade head` (temp SQLite DB) | `0` / `0` / `0` | Clean upgrade `head`, clean downgrade to `0004`, clean re-upgrade to `head` |
| Alembic Full `downgrade base` CLI (observation) | `alembic downgrade base` on temp SQLite DB | `1` (at `0002 -> 0001`) | `0005 -> 0004 -> 0003 -> 0002` downgraded cleanly; `0002 -> 0001` failed on pre-existing SQLite generated column `transactions.amount` (`cannot INSERT into generated column "amount"`) |

### Frontend (Node `v24.15.0` via nvm)
| Check | Exact Command (inside `frontend/`) | Exit Code | Result |
|---|---|---|---|
| ESLint | `npm run lint` | `0` | 0 errors, 0 warnings |
| Vitest Suite | `npm test -- --run` | `0` | `11` test files passed, `113` tests passed (`10.42s`) |
| Production Build | `npm run build` | `0` | Built `dist/assets/index-ebH_palK.js` (`546.84 kB`) in `1.27s` |
| Maintained Mocked Playwright E2E | `npm run e2e` (`node ./scripts/run-e2e.mjs`) | `0` | `11 passed (6.1s)`: `layout.spec.js` (9 viewport checks), `phase1-flows.spec.js` (1), `phase2-flows.spec.js` (1); `probe-buttons.spec.js` excluded |
| Live Full-Stack Playwright E2E | `npx playwright test e2e-live/phase4-live.spec.js --config=playwright.live.config.js` (via live Uvicorn + fresh SQLite migrated via Alembic + Vite dev server) | `0` | `1 passed (8.2s)` against real backend & SQLite DB |

### Database
- **SQLite:** Migration `0004 <-> 0005`, `BEGIN IMMEDIATE` write serialization, concurrency/no-oversell tests, duplicate refund/payment tests, and ledger/stock reconciliation all passed.
- **PostgreSQL:** **Not executed** (no PostgreSQL instance available locally).

---

## 9. Remaining Known Risks

1. **PostgreSQL runtime unverified locally:** DDL, Alembic migrations (`0001`–`0005`), and `SELECT ... FOR UPDATE NOWAIT` lock-contention handling under concurrent PostgreSQL sessions have not been tested against a live PostgreSQL server yet.
2. **Pre-existing SQLite `0002 -> 0001` downgrade limitation:** On SQLite, Alembic `batch_alter_table("transactions")` during `0002_phase1_1_hardening` downgrade attempts `INSERT INTO _alembic_tmp_transactions` including the generated `amount` column and fails; Phase 4 migration `0005 <-> 0004` downgrades and upgrades cleanly.
3. **Sub-paise unit price display column:** Because `sale_items.unit_selling_price_paise` is an integer paise schema column, alternate units whose rate is fractional paise (e.g., `1.5 paise/g`) store a rounded integer display rate (`2` paise / `₹0.02`) even though `line_total_paise` (`₹1.50`) is exact from the base-unit ratio. Resolving this at the per-unit display level would require either a micro-paise unit column or decimal per-unit display metadata in a future approved schema change.
4. **Phase 5+ deferred features:** Partial returns, GST reporting, supplier management, expiry/batch tracking, external payment gateways, and cloud STT/TTS remain intentionally out of scope.

---

## 10. Conclusion & Next Step Gate

- **Phase 4.2 Status:** **CONDITIONAL PASS** (all Tasks A, C, and D code/test/documentation fixes implemented and verified cleanly; Task B PostgreSQL runtime execution remains environment-blocked locally and documented for CI/staging).
- **Stop Condition:** Implementation stopped cleanly after stabilization verification. Waiting for independent review and explicit approval before beginning Phase 5.
