# BolHisab — Phase 4.3 E2E Runner Verification Report

**Date:** 2026-12-10  
**Scope:** Single-owner preview-server lifecycle correction across [run-e2e.mjs](file:///c:/Users/karth/Downloads/bolhisab/frontend/scripts/run-e2e.mjs), [playwright.config.js](file:///c:/Users/karth/Downloads/bolhisab/frontend/playwright.config.js), and [eslint.config.js](file:///c:/Users/karth/Downloads/bolhisab/frontend/eslint.config.js) (no backend, accounting, inventory, or schema changes; all maintained E2E tests preserved).

**Status:** **PASS**

---

## 1. Root Cause & Lifecycle Ownership Decision

Previously:
- [run-e2e.mjs](file:///c:/Users/karth/Downloads/bolhisab/frontend/scripts/run-e2e.mjs) built the production bundle, started `vite preview` on `127.0.0.1:4173`, invoked Playwright, and tore down the server.
- Simultaneously, [playwright.config.js](file:///c:/Users/karth/Downloads/bolhisab/frontend/playwright.config.js) defined a `webServer` entry with `reuseExistingServer: !process.env.CI`. Under `CI=true`, Playwright would attempt to start a second `vite preview` server on port `4173`, risking port collision and duplicate server ownership.

### Solution
Assigned **single ownership** of the preview-server lifecycle to [run-e2e.mjs](file:///c:/Users/karth/Downloads/bolhisab/frontend/scripts/run-e2e.mjs) and removed the `webServer` block from [playwright.config.js](file:///c:/Users/karth/Downloads/bolhisab/frontend/playwright.config.js).

---

## 2. Files Modified

| File | Change |
|---|---|
| [playwright.config.js](file:///c:/Users/karth/Downloads/bolhisab/frontend/playwright.config.js#L1-L21) | Removed duplicate `webServer` startup block; preserved `testDir: "./e2e"`, `testIgnore: ["**/probe-buttons.spec.js"]`, `baseURL: "http://127.0.0.1:4173"`, and `chromium` project. |
| [run-e2e.mjs](file:///c:/Users/karth/Downloads/bolhisab/frontend/scripts/run-e2e.mjs#L1-L252) | Added full lifecycle handling: async `vite build` with exit propagation, TCP port + HTTP health pre-flight (`isPortOpen` / `isUp`), CI vs non-CI conflict handling, fast fail if preview exits/errors during startup (`waitForServer`), `startedByRunner` ownership flag so external servers are never killed, async Playwright execution, deterministic `stopPreviewServer()` cleanup (`SIGTERM` + `SIGKILL` fallback), and `SIGINT`/`SIGTERM` handlers. |
| [eslint.config.js](file:///c:/Users/karth/Downloads/bolhisab/frontend/eslint.config.js#L8) | Added `"scripts/**/*.mjs"` so `npm run lint` validates the E2E runner script. |
| [PHASE_4_3_E2E_VERIFICATION_REPORT.md](file:///c:/Users/karth/Downloads/bolhisab/PHASE_4_3_E2E_VERIFICATION_REPORT.md) | Verification report (this file). |

---

## 3. Lifecycle Behavior Matrix

| Scenario | Implemented Behavior | Verified? |
|---|---|---|
| Standard `npm run e2e` (`CI` unset, port `4173` free) | Builds bundle, spawns `vite preview`, waits for HTTP `2xx`/`3xx`, runs all 11 Playwright tests, kills `vite preview`, exits `0`. | Yes (runtime) |
| `CI=true npm run e2e` (port `4173` free) | Single preview server started by `run-e2e.mjs` (no duplicate Playwright `webServer`), runs all 11 Playwright tests, kills `vite preview`, exits `0`. | Yes (runtime) |
| Preview server terminated after Playwright failure | `finally` runs `stopPreviewServer()`; preview exits and port `4173` closes while propagating Playwright nonzero exit code (`1`). | Yes (runtime) |
| Build failure | Returns non-zero exit code from `vite build` immediately before port checks or server startup. | Yes (runtime) |
| Preview server startup failure (early exit / crash) | `waitForServer` listens for `"error"` and early `"exit"` events, fails in `< 250 ms` instead of waiting for the 30 s readiness timeout, and surfaces captured `stderr`. | Yes (runtime) |
| Existing external server / TCP listener on `4173` (`CI=true` or non-HTTP `2xx`/`3xx`) | Aborts with explicit `[e2e] Port conflict:` error (`exit 1`) without killing the external process (`startedByRunner === false`). | Yes (runtime) |
| Existing external HTTP preview server on `4173` (`CI` unset) | Logs reuse notice, runs Playwright against it with `startedByRunner = false`, and leaves the external preview server alive on exit. | Yes (runtime) |
| Process interruption (`SIGINT` / `SIGTERM`) | Signal handler kills active child process, awaits `stopPreviewServer()`, and exits `130` (`SIGINT`) / `143` (`SIGTERM`). | By inspection (see Limitations) |

---

## 4. Exact Test Commands & Observed Results (Node `v24.15.0`)

All commands ran in `c:\Users\karth\Downloads\bolhisab\frontend` (unless invoked via absolute script path) after the final edit to [run-e2e.mjs](file:///c:/Users/karth/Downloads/bolhisab/frontend/scripts/run-e2e.mjs).

| Check | Command | Exit Code | Result & Observed Details |
|---|---|---|---|
| `npm run e2e` | `npm run e2e` | `0` | Built bundle (`952ms`), ran `11 passed (5.2s)` (`layout.spec.js` x9, `phase1-flows.spec.js` x1, `phase2-flows.spec.js` x1); `netstat` confirmed port `4173` closed afterward (`PORT4173_LOCAL:False`). |
| `CI=true npm run e2e` | `$env:CI = "true"; npm run e2e` | `0` | Built bundle (`862ms`), no duplicate Playwright `webServer`, ran `11 passed (4.4s)`; `netstat` confirmed port `4173` closed afterward (`PORT4173_CI:False`). |
| Preview teardown on Playwright failure | `node ./scripts/run-e2e.mjs e2e/_tmp_p43_fail.spec.js` (temporary failing spec, removed afterward) | `1` | Propagated `1` from failing Playwright test; `127.0.0.1:4173` TCP check confirmed closed (`TEST_PW_FAIL_PORT4173: false`). |
| Build failure propagation | `E2E_VITE_BIN=_fake_vite_build_fail.mjs node ./scripts/run-e2e.mjs` (stub exiting `3`) | `3` | Propagated exit code `3` cleanly; port `4173` remained closed (`TEST_BUILD_FAIL_PORT4173: false`). |
| Server startup failure | `E2E_VITE_BIN=_fake_vite_preview_fail.mjs node ./scripts/run-e2e.mjs` (preview exiting `4`) | `1` | Failed fast in `237 ms` with `[e2e] Preview server exited before becoming ready (code=4, signal=null). | simulated preview crash`; port `4173` closed. |
| Port conflict under `CI=true` (HTTP listener on `4173`) | External HTTP listener + `CI=true node ./scripts/run-e2e.mjs e2e/phase2-flows.spec.js` | `1` | Emitted `[e2e] Port conflict: CI mode forbids reusing an already-running process on http://127.0.0.1:4173/.`; external server stayed alive (`HTTP 200`). |
| Non-HTTP port conflict (TCP listener on `4173`) | External TCP listener + `node ./scripts/run-e2e.mjs e2e/phase2-flows.spec.js` | `1` | Emitted `[e2e] Port conflict: Port 4173 on 127.0.0.1 is occupied by a process not serving HTTP 2xx/3xx...`; external TCP listener stayed open (`true`). |
| Reuse external preview without killing it (local dev) | External `vite preview` + `node ./scripts/run-e2e.mjs e2e/phase2-flows.spec.js` (`CI` unset) | `0` | Logged `[e2e] Reusing pre-existing preview server at http://127.0.0.1:4173/ (not owned by runner).`; external server remained alive (`HTTP 200`) until test harness stopped it. |
| ESLint | `npm run lint` | `0` | `0` errors, `0` warnings (includes `scripts/**/*.mjs`). |
| Vitest Suite | `npm test -- --run` | `0` | `11` test files passed, `113` tests passed (`8.05s`). |
| Production Build | `npm run build` | `0` | Built `dist/assets/index-ebH_palK.js` (`546.84 kB`) in `881ms`. |

---

## 5. Remaining Limitations

1. **Interactive console signal delivery (`SIGINT`/`SIGTERM`):** The `SIGINT` and `SIGTERM` shutdown handlers in [run-e2e.mjs](file:///c:/Users/karth/Downloads/bolhisab/frontend/scripts/run-e2e.mjs#L162-L178) are verified by inspection rather than an interactive TTY `Ctrl+C` simulation on Windows (where non-interactive `ChildProcess.kill("SIGINT")` uses `TerminateProcess` semantics rather than console signal dispatch).
2. **Direct `npx playwright test` invocation:** Removing `webServer` from [playwright.config.js](file:///c:/Users/karth/Downloads/bolhisab/frontend/playwright.config.js) means invoking `npx playwright test` directly assumes a preview server is already running on `http://127.0.0.1:4173`; standard execution should always use `npm run e2e`.
3. **Environment carry-over from Phase 4.2:** Phase 4.2 noted that live PostgreSQL runtime execution remains unverified locally due to missing local PostgreSQL / running Docker daemon; Phase 4.3 made zero backend or database changes.

---

**Stop Condition Met:** Implementation and verification finished. Stopped cleanly without starting Phase 5.
