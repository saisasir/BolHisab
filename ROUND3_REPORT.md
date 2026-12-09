# Round 3 Stabilisation Report: BolHisab

Branch: `round3-stabilisation`, created from Round 2 commit `05f83ad`. `main` and `origin/main` are unchanged at `05f83ad`.
Date: December 9, 2026.

## 1. Original architecture (Round 2)

- **Backend:** one FastAPI module, `backend/app/main.py`, on SQLite. It created tables and seeded demo data at import time. Endpoints: `/health`, `/api/customers`, `/api/transactions`, `/api/dashboard`, `/api/summary`, `/api/interpret`, `/api/transactions` (POST).
- **Command handling:** keyword and regex matching in `interpret_command()`. The customer names were a hard-coded list of five. There was no LLM, no API key, and no Wispr Flow SDK.
- **Voice:** browser Web Speech API (`en-IN`) for input and `speechSynthesis` for replies. Wispr Flow worked only through its desktop dictation typing into the text box.
- **Frontend:** Vite and React, one component file (`App.jsx`). Dependencies were `"latest"` with no lockfile.
- **Deployment:** Docker Compose (backend on 8000, nginx frontend on 3000) and Vercel (`api/index.py` wrapping the same app, database under `/tmp`).

## 2. Issues discovered

Audit findings are listed in the requirements (`.kiro/specs/round3-stabilisation-core-feature/requirements.md`, table of F-01 to F-22). Priority levels: P0 critical, P1 high, P2 medium, P3 low. No issue was P0. P1 issues were:

| ID | Finding | Status |
|----|---------|--------|
| F-01 | `Ramesh credit 1,500` recorded as 1 | Fixed. Test passes. |
| F-02 | `Ramesh bought 500 on credit` recorded as an expense | Fixed. Test passes. |
| F-03 | Customers added later could not be matched by voice | Fixed. Matching uses the database. Test passes. |
| F-04 | `Kiran credit 200 Suresh` silently credited Suresh | Fixed. Two names produce a question. Test passes. |
| F-05 | A non-array customers response crashed the page | Fixed. Parsers check shape. Vitest test passes. |
| F-06 | "Ledger synced" shown after a failed load | Fixed. Vitest test passes. |
| F-07 | Double-click saved the same entry twice | Fixed with idempotency keys and a single-flight guard. Test passes. |
| F-08 | Vercel storage is temporary, with no warning | Fixed. `/health` reports `storage_mode`, and the UI shows the notice. Test passes. |

P2 and P3 findings (F-09 to F-22) were fixed as part of the requirements. Each is noted in the source code and the design.

## 3. Critical bugs fixed

All eight P1 regressions were written before the fix and run against `05f83ad` first. The run result is in `regression-baseline.md`. All eight failed on the Round 2 code. All eight now pass.

## 4. Stability improvements

- **Storage:** `backend/app/store.py` opens a connection per request, closes it, and adds a unique case-insensitive customer index. Saves run in `BEGIN IMMEDIATE`. Amounts are rounded half-up to 2 decimals. Times are IST, and Round 2 rows without an offset are read as IST.
- **Interpreter:** `backend/app/interpreter.py` is pure. It has no I/O. It asks a question rather than guessing when the command is ambiguous.
- **Security:** CORS is off by default. Writes are limited to 60 per minute per client IP. Validation errors return one readable string. Unexpected errors return a generic 500 and log the traceback on the server only.
- **Frontend API layer:** `frontend/src/api.js` sets a 10-second timeout, retries a GET once, never retries a save, checks every response shape, and never shows raw parser text.
- **Review flow:** `frontend/src/reviewMachine.js` is a pure reducer with explicit states. Duplicate confirms and stale voice results are ignored by the transition rules.
- **Voice:** `frontend/src/voice.js` tags each session with a token. Late results from stopped sessions are dropped. Each error maps to a user message.
- **Build:** frontend dependencies are pinned, the lockfile is committed, and the Dockerfile uses `npm ci`.

## 5. Core feature: voice-to-ledger flow

**Selected because** it is the product. It is the place a wrong number does real harm, and it is what judges will try live.

**Before:** the parser guessed customers and transaction types. Confirm could save twice. A failed request could blank the screen or show "Ledger synced". The transcript was sent straight through with no chance to correct it.

**After:**
- The shopkeeper speaks once, and the card shows "You said" with the transcript.
- The card shows the transaction type, customer, amount and note as editable fields, with inline validation. Confirm stays disabled until the draft is valid.
- Confirm saves exactly once, with an idempotency key, and the button is disabled while the save is in flight.
- An undo control appears for 30 seconds after a save, on the server and in the UI.
- Balance and summary answers come from the server, are shown on screen, and are spoken with paise handled correctly.
- Voice errors (no speech, microphone blocked, no internet, no browser support) each have a clear message and a retry. Typing and Wispr Flow dictation into the command box remain a full alternative.

## 6. Files

**Created**
- Backend: `app/store.py`, `app/interpreter.py`, `app/security.py`, `requirements-dev.txt`, `pytest.ini`, `ruff.toml`, `mypy.ini`, `tests/conftest.py`, `tests/test_regressions.py`, `tests/test_regressions_save.py`, `tests/test_interpreter_properties.py`, `tests/test_ledger_properties.py`, `tests/test_api_examples.py`.
- Frontend: `src/api.js`, `src/reviewMachine.js`, `src/voice.js`, `src/speech.js`, `src/ErrorBoundary.jsx`, `vite.config.js`, `eslint.config.js`, `package-lock.json`, `playwright.config.js`, `e2e/layout.spec.js`, `.dockerignore`, and tests under `src/__tests__/` (`regressions`, `api`, `api-failures`, `reviewMachine`, `voice`, `speech`, `App.flow`).
- Spec: `.kiro/specs/round3-stabilisation-core-feature/` (requirements, design, tasks, regression baseline, six screenshots).
- This report.

**Modified**
- `backend/app/main.py`: routes now use the modules above. Import-time database writes are removed.
- `frontend/src/App.jsx`: voice-to-ledger screen, data loading, status indicator, and error states.
- `frontend/src/main.jsx`: wrapped in `ErrorBoundary`.
- `frontend/src/style.css`: review-card layout, collapsed sidebar on small screens, and styles for the new notices.
- `frontend/package.json`: pinned versions, test, lint and e2e scripts, `engines` for Node 20.19 or later.
- `frontend/Dockerfile`: `npm ci` instead of `npm install`.
- `frontend/nginx.conf`: sets `X-Forwarded-For` from `$remote_addr`.
- `docker-compose.yml`: backend exposed to nginx only, with `DATABASE_PATH` and `TRUST_PROXY_HEADERS`.
- `.env.example`: every variable and its default.
- `.gitignore`: adds `.venv/`, `.pytest_cache/`, `playwright-report/`, `test-results/`, `coverage/`.

**Deleted:** none.

## 7. Tests executed and results

Commands were run on Windows with Python 3.10 (backend venv, pinned `requirements-dev.txt`) and Node 22.24.0.

| Check | Command | Result |
|-------|---------|--------|
| Backend tests | `pytest` | 34 passed, 0 failed |
| Backend lint | `ruff check .` | exit 0 |
| Backend types | `mypy app` | exit 0 (no issues in 5 files) |
| Frontend unit tests | `npm run test` | 95 passed, 0 failed (7 files) |
| Frontend lint | `npm run lint` | exit 0 |
| Production build | `npm run build` | exit 0 |
| Layout check | `npx playwright test` | 9 passed, 0 failed (375, 768, 1440 px) |
| Secret scan | pattern search over repo and `frontend/dist` | no matches in 88 files |
| Regression baseline on `05f83ad` | pytest and vitest | 8 of 8 failed (expected) |

Property tests run 100 generated cases each: amount round trip, no fabricated names, ledger balance query, ledger invariant across save and undo, and exactly-once save.

**Not run:** the Docker build (the Docker daemon is not running on this machine), and the nginx config syntax check (nginx is not installed here). The Playwright layout check uses a mocked API.

**Human review pending (task 20.1):** the screenshots in `.kiro/specs/round3-stabilisation-core-feature/screenshots/`. The 375 px main screen and review card have been reviewed. The 768 and 1440 px screenshots have not.

## 8. Remaining limitations

- **Docker and nginx unverified.** Build and run the compose stack before the finale.
- **Real speech unverified.** Voice has been tested only with a mocked recogniser. The browser's Web Speech API, and Wispr Flow dictation, need a live test on the presenter's device.
- **Rate limit scope.** The limit is 60 writes per minute per client IP, and each voice command uses two writes. On Vercel the counter is per serverless instance. Under Docker Desktop, all visitors may appear as one address, so the limit would be shared. Test this on the venue network.
- **Ephemeral storage on Vercel.** Data may reset. The UI shows a notice. Use Docker Compose for the finale.
- **No authentication.** Anyone with the URL can change the ledger. This is acceptable for a local demo, not for public use.
- **Keyword interpreter.** There is no AI model. Unusual phrasing is answered with a question, not interpreted.
- **Comma grouping.** `500,200` is read as 500200 (design decision D7). A speaker who meant two numbers gets a wrong amount.
- **Residual duplicate risk.** If a save times out and the user edits the draft before confirming again, the edit gets a new key, so a duplicate is possible (design decision D9).
- **Amounts are stored as floating point,** rounded to 2 decimals. Integer paise would be exact, and needs a data migration.
- **English only** for speech recognition (`en-IN`). Hinglish keywords work when typed or dictated as text.
- **Optional tests not written:** property tests 2 to 7 (interpreter), 12 to 15 (ledger and API), and 16 to 17 (frontend). Required tests are all written and passing.

## 9. Environment and deployment changes

| Item | Change |
|------|--------|
| `DATABASE_PATH` | Optional. Defaults to `backend/data/bolhisab.db` locally, `/app/data/bolhisab.db` in compose, `/tmp/bolhisab.db` on Vercel. |
| `CORS_ORIGINS` | New. Empty by default (same origin only). |
| `TRUST_PROXY_HEADERS` | New. `auto` by default, which trusts the header only on Vercel. Compose sets `true`. |
| `VERCEL` | Set by Vercel at runtime. Do not set it yourself. |
| Compose port 8000 | **Changed.** The backend is now `expose`, not published. Use `http://localhost:3000` for the app and API. |
| Node version | Node 22 for local frontend work. The machine default of 20.9 is too old for Vite 8. |
| Lockfile | `frontend/package-lock.json` is required by `npm ci`. Regenerate it only with Node 22. |

No secrets are required. The app runs without API keys.

## 10. Deviations from the plan

- **nginx header:** the plan said `$proxy_add_x_forwarded_for`. That appends to the visitor's header, and the backend reads the first entry, so a visitor could spoof an address. The config uses `$remote_addr`, which overwrites the header.
- **F-07 test:** it sends the same request with the same `idempotency_key` twice. The design keeps the key optional for Round 2 clients, so identical requests without a key still create two rows.
- **Added tools:** mypy (type check) and Playwright (layout check). Both are development dependencies, as the requirements allow.
- **Frontend tests for F-05 and F-06** are in Vitest, not pytest, because the defects are in the React code.
- **`.dockerignore` added.** Without it, `COPY . .` copies the host's Windows `node_modules` into the Linux build.
- **Welcome text fixed.** The status line now uses the same time-of-day greeting as the heading. It previously always said "Good morning".

## 11. Recommended next steps before the finale

1. Build and run the compose stack on the presenter's laptop. Confirm `http://localhost:3000` loads and a save persists after a restart.
2. Test voice end to end in Chrome on the presenter's device, with the venue network, including Wispr Flow dictation into the command box.
3. Check the rate limit on the venue network. If visitors share one address, raise the limit before the demo.
4. Review the 768 and 1440 px screenshots.
5. Write the optional property tests if time allows, starting with the interpreter tests 2 to 7.
6. Consider integer paise storage after the finale. It removes the floating-point rounding question.
