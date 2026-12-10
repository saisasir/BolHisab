# BolHisab — Phase 4.4 Final E2E Runner Hardening Report

**Date:** 2026-12-10  
**Scope:** Hardening [run-e2e.mjs](file:///c:/Users/karth/Downloads/bolhisab/frontend/scripts/run-e2e.mjs) for (1) bounded process-tree cleanup across `SIGINT`/`SIGTERM` (including Windows process trees) and (2) strict BolHisab frontend identity verification before reusing an external local preview server.

**Status:** **PASS**

---

## 1. Initial Git Status and Pre-Existing Modifications

Before Phase 4.4 edits, the repository (branch `round3-stabilisation`) contained prior Phase 1–4.3 working-tree changes (`README.md`, `frontend/package.json`, `frontend/playwright.config.js`, `frontend/eslint.config.js`, `frontend/src/**`, `backend/app/**`, `backend/tests/**`, and Phase 0–4.3 report files). All pre-existing files and unrelated changes were preserved intact.

---

## 2. Root Cause and Changes Made

1. **Process-tree termination & interruption waiting (`Task 1`):**
   - **Previous issue:** `handleSignal` called `activeChild.kill("SIGTERM")` without awaiting child exit, and on Windows `kill("SIGTERM")` terminates only the direct child PID (`TerminateProcess`), risking orphaned Playwright worker or Chromium descendant processes. Multiple signals or late stage transitions were not explicitly guarded across all steps.
   - **Fix applied:**
     - Added `shuttingDown` / `signalExitCode` guards checked across `runChild`, `waitForServer`, and every `main()` transition so duplicate signals are ignored and no new build/preview/Playwright step starts after interruption.
     - Added `stopOwnedProcesses()` using a shared `cleanupPromise` and bounded timeouts.
     - Added `terminateProcessTree(proc, { gracefulMs: 800, forceMs: 2000 })` (with explicit `"close"` wait via `waitForClose`) plus a 6 s `safetyTimer.unref()` watchdog in `handleSignal`.
     - Preserved exit codes: `130` (`SIGINT`), `143` (`SIGTERM`), original build exit code, and original Playwright exit code.
2. **External preview-server identity check (`Task 2`):**
   - **Previous issue:** `isUp()` accepted any HTTP `2xx`/`3xx` response on port `4173`, allowing an unrelated HTTP `200` or `302` service to be misidentified as the BolHisab preview server in non-CI local mode.
   - **Fix applied:** Replaced raw status check with `verifyBolHisabPreview(url)`, verified directly against the built `frontend/dist/index.html` artifacts before reusing or accepting readiness.

---

## 3. Files Modified

| File | Scope & Summary |
|---|---|
| [run-e2e.mjs](file:///c:/Users/karth/Downloads/bolhisab/frontend/scripts/run-e2e.mjs#L1-L460) | Only workspace file modified in Phase 4.4: added `verifyBolHisabPreview`, `readExpectedFrontendMarkers`, `fetchHttp`, `terminateProcessTree`, `runTaskkill`, `waitForClose`, `stopOwnedProcesses`, `shuttingDown`/`cleanupPromise` re-entrancy guards, and `SIGINT`/`SIGTERM` handlers. |
| [PHASE_4_4_E2E_HARDENING_REPORT.md](file:///c:/Users/karth/Downloads/bolhisab/PHASE_4_4_E2E_HARDENING_REPORT.md) | This Phase 4.4 hardening and verification report. |

`frontend/playwright.config.js` was inspected ([playwright.config.js](file:///c:/Users/karth/Downloads/bolhisab/frontend/playwright.config.js#L1-L21)) and needed no modification; no duplicate `webServer` block exists.

---

## 4. Process Ownership and Cleanup Design

- **`startedByRunner` flag ([run-e2e.mjs](file:///c:/Users/karth/Downloads/bolhisab/frontend/scripts/run-e2e.mjs#L238)):** Set `true` *only* immediately after `run-e2e.mjs` spawns `vite preview` (`serverProc`). Remains `false` when port `4173` is already occupied (whether refused on conflict or reused in local mode).
- **`activeChild` tracking:** Points exclusively to the direct child spawned by `run-e2e.mjs` during step 1 (`vite build`) or step 4 (`playwright test`). Cleared on child `"close"` and in `stopOwnedProcesses()`.
- **Bounded shutdown (`handleSignal` + `finally`):**
  - If interrupted (`SIGINT` -> `130`, `SIGTERM` -> `143`), `handleSignal` prevents further stages via `shuttingDown = true`, stops `activeChild` first, stops runner-owned `serverProc` second, and terminates cleanly under a `6000 ms` safety timer.
  - On normal completion or non-signal failure, `finally` calls `stopOwnedProcesses()`, stopping `serverProc` only if `startedByRunner === true`.
  - Duplicate signals while `shuttingDown === true` return immediately without spawning duplicate cleanup.

---

## 5. Windows-Specific Process-Tree Handling

On Windows (`process.platform === "win32"`), [terminateProcessTree](file:///c:/Users/karth/Downloads/bolhisab/frontend/scripts/run-e2e.mjs#L191-L234) avoids killing the parent PID *before* descendant termination (which would orphan worker/Chromium subtrees):

1. Invokes `taskkill /PID <pid> /T` (without `/F`) via `runTaskkill(pid, false, gracefulMs)` to request tree termination while `<pid>` is alive.
2. Waits via `waitForClose(proc, gentleOk ? gracefulMs : 100)` (`100 ms` fast path when headless processes immediately decline non-forced `WM_CLOSE`, `800 ms` otherwise).
3. If still running, escalates to forced tree kill: `taskkill /PID <pid> /T /F` via `runTaskkill(pid, true, forceMs)` and awaits `waitForClose(proc, forceMs)`.
4. Fallback `proc.kill("SIGKILL")` + `300 ms` close wait if needed.
5. On POSIX (`process.platform !== "win32"`), sends `SIGTERM` -> waits `gracefulMs` -> escalates to `SIGKILL` -> waits `forceMs`.
6. Destroys child `stdout`/`stderr` streams cleanly so the parent Node event loop never hangs on inherited pipes.

---

## 6. External Frontend Identity Verification Strategy & Exact Markers

Inspected the actual Vite production build at [frontend/dist/index.html](file:///c:/Users/karth/Downloads/bolhisab/frontend/dist/index.html#L1-L3), which outputs:
- `<title>BolHisab — Your shop, in your words</title>`
- `<div id="root"></div>`
- `<script type="module" crossorigin src="/assets/index-ebH_palK.js"></script>` (hash generated by the current build)

In [verifyBolHisabPreview](file:///c:/Users/karth/Downloads/bolhisab/frontend/scripts/run-e2e.mjs#L96-L141):
1. Reads `dist/index.html` right after `vite build` completes to extract the live module script path matching `/<script[^>]+src=["'](\/assets\/[^"']+\.js)["']/i`.
2. Sends `GET http://127.0.0.1:${previewPort}/` without redirect-following (`timeout: 1500 ms`):
   - Requires HTTP status strictly `=== 200` (rejects `302`, `301`, `404`, `500`, etc.).
   - Requires `content-type` header containing `text/html`.
   - Requires body to include **all three** markers:
     - `APP_TITLE_MARKER`: `<title>BolHisab — Your shop, in your words</title>`
     - `APP_ROOT_MARKER`: `<div id="root"></div>`
     - Exact built asset path read from `dist/index.html` (observed `/assets/index-ebH_palK.js`).
3. Fetches `GET http://127.0.0.1:${previewPort}${entryAssetPath}` and requires HTTP `200` with a `javascript`/`ecmascript` `content-type`.
4. In `CI=true` mode, any occupied port `4173` continues to abort immediately (`Port conflict: CI mode forbids reusing...`) without inspection reuse or terminating the external process.
5. `E2E_PREVIEW_PORT` remains configurable (`Number(process.env.E2E_PREVIEW_PORT || 4173)`), and port selection never fails over silently to another port.

---

## 7. Test Commands, Actual Exit Codes, and Observed Results (Node `v24.15.0`)

All verification runs executed after the final edit to [run-e2e.mjs](file:///c:/Users/karth/Downloads/bolhisab/frontend/scripts/run-e2e.mjs).

### Sections A, B & E — Standard Runs & Regression Checks (`frontend/`)

| Check | Exact Command | Exit Code | Result & Port State |
|---|---|---|---|
| Section A: `npm run e2e` | `npm run e2e` | `0` | Built bundle (`856ms`), `11 passed (10.8s)` (`layout.spec.js` x9, `phase1-flows.spec.js` x1, `phase2-flows.spec.js` x1); `PORT4173_A:False`. |
| Section B: `CI=true npm run e2e` | `$env:CI = "true"; npm run e2e` | `0` | Built bundle (`969ms`), single preview server owned by runner, `11 passed (4.8s)`; `PORT4173_B:False`. |
| Section E: ESLint | `npm run lint` | `0` | `0` errors, `0` warnings (`eslint.config.js` includes `scripts/**/*.mjs`, covering `run-e2e.mjs`). |
| Section E: Vitest | `npm test -- --run` | `0` | `11` test files passed, `113` tests passed (`8.04s`). |
| Section E: Production Build | `npm run build` | `0` | Built `dist/assets/index-ebH_palK.js` (`546.84 kB`) in `924ms`. |

### Section C — Signal & Windows Process-Tree Cleanup

Signal delivery inside Node on Windows was triggered using `--import` hook calls to `process.emit("SIGINT", "SIGINT")` and `process.emit("SIGTERM", "SIGTERM")` while real child/grandchild processes and Chromium/Playwright ran (also testing simultaneous duplicate `SIGINT`+`SIGTERM` during build `SIGINT`).

| Case | Observed Exit Code | Observed Process / Tree & Port Evidence |
|---|---|---|
| C1: Interrupt during build (`SIGINT`, with descendant process + duplicate `SIGTERM`) | `130` (expected `130`) | `C1_BUILD_SIGINT_CHILD_ALIVE: false`, `C1_BUILD_SIGINT_GRAND_ALIVE: false` |
| C1: Interrupt during build (`SIGTERM`, with descendant process) | `143` (expected `143`) | `C1_BUILD_SIGTERM_CHILD_ALIVE: false`, `C1_BUILD_SIGTERM_GRAND_ALIVE: false` |
| C2: Real `vite preview` + stub Playwright + descendant (`SIGINT`) | `130` (expected `130`) | `PW_ALIVE: false`, `GRAND_ALIVE: false`, `PORT4173: false` |
| C2: Real `vite preview` + stub Playwright + descendant (`SIGTERM`) | `143` (expected `143`) | `PW_ALIVE: false`, `GRAND_ALIVE: false`, `PORT4173: false` |
| C3: Real `vite preview` + real Playwright + real Chromium (`SIGINT`) | `130` (expected `130`) | `CHROME_SIGINT_PORT4173: false`; PowerShell `Get-Process -Name chrome-headless-shell, chrome, node` delta: `none` leaked |
| C3: Real `vite preview` + real Playwright + real Chromium (`SIGTERM`) | `143` (expected `143`) | `CHROME_SIGTERM_PORT4173: false`; PowerShell `Get-Process -Name chrome-headless-shell, chrome, node` delta: `none` leaked |
| C4: External preview survival on runner `SIGTERM` | `143` (expected `143`) | `C4_EXT_SURVIVE_PID_ALIVE: true`, `C4_EXT_SURVIVE_HTTP: 200` (runner killed Playwright only, preserved external preview) |

### Section D — External Server Identity Matrix

| Case | Observed Exit Code | Observed Result & External Server Survival |
|---|---|---|
| D1: Genuine external BolHisab preview (local mode) | `0` | Logged `[e2e] Reusing verified BolHisab preview server at http://127.0.0.1:4173/ (/assets/index-ebH_palK.js; not owned by runner).`; `phase2-flows.spec.js` passed; external server remained `HTTP 200`. |
| D2: Unrelated HTTP `200` server (`<title>Other App</title>`) | `1` | Rejected (`HTML response does not match built BolHisab frontend (/assets/index-ebH_palK.js)`); `D2_HTTP200_PW_RAN: false`; external server stayed `HTTP 200`. |
| D3: Unrelated HTTP `302` redirect | `1` | Rejected (`expected HTTP 200 but received HTTP 302`); external server stayed `HTTP 302`. |
| D4: Non-HTTP TCP listener | `1` | Rejected (`HTTP request failed (socket hang up)`); external TCP listener stayed open (`true`). |
| D5: Genuine external BolHisab preview under `CI=true` | `1` | Rejected (`Port conflict: CI mode forbids reusing an already-running process on http://127.0.0.1:4173/.`); external server stayed `HTTP 200`. |

---

## 8. Port Cleanup Evidence

- After `npm run e2e`: `netstat -ano | Select-String ":4173\s+.*LISTENING"` -> `False`.
- After `CI=true npm run e2e`: `netstat -ano | Select-String ":4173\s+.*LISTENING"` -> `False`.
- After all C2/C3 `SIGINT` and `SIGTERM` interruptions with real `vite preview` and Chromium: `net.createConnection` on `127.0.0.1:4173` -> `false`.

---

## 9. External Process Survival Evidence

- `D1_EXT_STILL_ALIVE: 200` (after local reuse completed).
- `D2_HTTP200_STILL_ALIVE: 200` (after unrelated HTTP 200 rejection).
- `D3_HTTP302_STILL_ALIVE: 302` (after HTTP 302 rejection).
- `D4_TCP_STILL_OPEN: true` (after non-HTTP TCP rejection).
- `D5_EXT_STILL_ALIVE: 200` (after `CI=true` rejection).
- `C4_EXT_SURVIVE_PID_ALIVE: true`, `C4_EXT_SURVIVE_HTTP: 200` (after `SIGTERM` interrupted Playwright while reusing external preview).

---

## 10. Tests That Could Not Be Performed

1. **Interactive Windows TTY `Ctrl+C` (`CTRL_C_EVENT`) console signal:** In this non-interactive shell sandbox, inter-process `child.kill("SIGTERM")` on Windows maps to OS `TerminateProcess` (bypassing userland JS handlers), and `Get-CimInstance Win32_Process` / `tasklist` failed due to sandbox WMI/RPC permissions (`Access to a CIM resource was not available to the client`, `The user name or password is incorrect`). Therefore:
   - `SIGINT` (`130`) / `SIGTERM` (`143`) dispatch was exercised by triggering `process.emit("SIGINT")` / `process.emit("SIGTERM")` in Node against real child/grandchild `vite build`, `vite preview`, Playwright, and Chromium processes.
   - Process survival was verified using `process.kill(pid, 0)`, TCP/HTTP probes, and PowerShell `Get-Process -Name chrome-headless-shell, chrome, node` snapshots.
   - Real hardware interactive keyboard `Ctrl+C` console dispatch in Windows Terminal was not executed here.
2. **Linux/macOS (`POSIX`) runtime execution:** POSIX `SIGTERM`/`SIGKILL` branch in `terminateProcessTree` was verified by inspection on this Windows host.

---

## 11. Remaining Limitations

1. Interactive Windows `CTRL_C_EVENT` TTY behavior and POSIX `terminateProcessTree` execution remain unverified at runtime on non-Windows hosts.
2. External reuse checks confirm `dist/index.html` markers (`<title>`, `<div id="root">`, exact JS entry asset path & JS HTTP `200`). They assume the active built `dist/` on disk corresponds to the intended local server bundle when reusing port `4173` in non-CI mode.

---

## 12. Scope Confirmation

No backend application files, database models or migrations, POS billing/accounting/refund logic, inventory/stock logic, voice interpretation/confirmation logic, React application source code, dependencies, or Phase 5 functionality were modified in Phase 4.4.

Stopped cleanly after Phase 4.4 verification and report creation.
