# Implementation Plan: Round 3 Stabilisation of the Voice-to-Ledger Flow

## Overview

This plan implements `requirements.md` and `design.md` on a new branch, `round3-stabilisation`, created from commit `05f83ad`. The order is:

1. Create the branch and commit the spec.
2. Add test, lint, and build tooling.
3. Write regression tests for the P1 findings first, and confirm they fail on `05f83ad`.
4. Fix the backend: storage, pure interpreter, security, API routes, and the ledger property tests.
5. Fix the frontend data layer and build the voice-to-ledger flow.
6. Update deployment configuration.
7. Run the production build, lint, type check, tests, and layout check.
8. Write `ROUND3_REPORT.md`.

Each task lists the requirement IDs it covers (`_Requirements:_`) and the design section it follows (`_Design:_`). Property numbers refer to the "Correctness Properties" section of `design.md`.

Paths are relative to the workspace root `c:\Users\karth\Downloads\bolhisab`.

## Open Decisions and Defaults

The design leaves the items below open. Each task uses the default listed here. Change any default before execution. Tasks that depend on a changed default must be updated first.

| # | Decision | Default used in this plan | Affects |
|---|----------|---------------------------|---------|
| D1 | "owes" is both a credit keyword (Req 3.1) and a balance keyword (Req 3.6) | An amount decides it. "Ramesh owes 500" is a `credit`. "How much does Ramesh owe" (no amount) is a balance query. | 6.2, 6.4 |
| D2 | Clarification responses use HTTP 422 in Round 2 | HTTP 200 with `action: "clarify"`. Range errors (Req 2.6) stay HTTP 422. | 8.3, 10.1 |
| D3 | Same idempotency key with a different payload | HTTP 409 with a readable message. No row is written. | 8.4, 9.3 |
| D4 | Undo window | Enforced on the server (30 seconds from the stored `created_at`) as well as in the UI. | 5.5, 8.5 |
| D5 | Rate limit scope | Per process or per Vercel instance. Counts `POST` and `DELETE`. 60 requests per 60 seconds per client IP. | 7.2, 8.1 |
| D6 | Round 2 timestamps without a time zone offset | Read as IST. New rows get an IST offset. | 5.3 |
| D7 | Comma grouping (for example `500,200`) | Read as one grouped number (500200), following the Indian grouping pattern in design. | 6.1 |
| D8 | Names with Unicode combining marks (for example Devanagari vowel signs) | Allowed. Letters, digits, marks, spaces, `.`, `'`, and `-` pass. | 8.4 |
| D9 | Save timeout, then the user edits the draft before confirming again | The new edit gets a new idempotency key. The residual duplicate risk is recorded in `ROUND3_REPORT.md`. | 15.3, 20.1 |
| D10 | `interpret` signature | `interpret(text, known_names, today=None)`. `today` defaults to the current IST date. The design gives two signatures, and this keeps the one in the Overview. | 6.4, 8.3 |

Changes this plan makes beyond the design text. Confirm each one.

| # | Addition | Reason |
|---|----------|--------|
| A1 | `mypy` in `backend/requirements-dev.txt` and `backend/mypy.ini` (type check, task 2.1, 2.3, 18.2) | The user asked for a type check. The design has none. Req 13.6 allows test and lint dependencies only. Type checking is treated as a lint-class tool. |
| A2 | `@playwright/test` as a frontend dev dependency (tasks 2.4, 18.6, 18.7) | The design has no layout check tool. Req 14.8 asks for one at three widths. Playwright is a test dependency, so Req 13.6 allows it. |
| A3 | F-05 and F-06 regression tests are in Vitest (task 3.4), not pytest | Both defects are in `App.jsx` and `load()`. Req 14.1 says "backend pytest suite", which cannot reach the render path. |
| A4 | The regression worktree for `05f83ad` is created under the system temp directory (`%TEMP%\bolhisab-r2`), not `..\bolhisab-r2` as the design says | Keeps every write inside the workspace and the system temp area. |
| A5 | Test file names under `frontend/src/__tests__/` and `frontend/e2e/` | The design names the frontend test areas but not the files. |
| A6 | Property 16 and 17 use `fast-check` (task 14.7, 14.8) | Design lists `fast-check` for these two properties. If rejected, convert them to example tables. |

## Requirement and Design Coverage Notes

- Required sub-tasks (no `*`) cover every requirement that names a specific test in Req 14. The critical properties are Property 1 (amount round trip, Req 2.7), Property 8 (no fabricated names, Req 4.7), Property 11 (exactly-once save, Req 8.4), Property 9 (balance correctness, Req 5.9), and Property 10 (ledger invariant, Req 8.9).
- Other property tests (Properties 2 to 7, 12 to 17) and route example tests are optional (`*`). The implementation rules say optional tasks are not implemented unless the user changes the mark.
- Requirement 14.8 requires a manual layout check. The automated check in task 18.7 covers overflow and captures screenshots. A person still needs to view the screenshots. Task 20.1 records that step as pending until the user confirms it.

## Tasks

- [x] 1. Create the Round 3 branch and commit the spec
  - [x] 1.1 Create `round3-stabilisation` from commit `05f83ad`
    - Run `git switch -c round3-stabilisation 05f83ad` from the workspace root. Do not switch `main`.
    - Confirm `main` and `origin/main` still point to `05f83ad`.
    - Do not commit `thumbnail.jpg` or other untracked files that are not part of this spec.
    - _Requirements: 1.1, 1.3_
    - _Design: Delivery Plan, steps 1 and 2_

  - [x] 1.2 Commit the spec folder on the new branch
    - Stage only `.kiro/specs/round3-stabilisation-core-feature/`.
    - Commit with a message that names the spec.
    - _Requirements: 1.2_
    - _Design: Delivery Plan, commit 1_

- [x] 2. Add test, lint, type check, and build tooling
  - [x] 2.1 Create `backend/requirements-dev.txt`
    - Add `-r requirements.txt`, `pytest`, `hypothesis`, `httpx`, `ruff`, and `mypy`, each with a pinned version.
    - Confirm `backend/requirements.txt` and the root `requirements.txt` list the same runtime dependencies. Make no change to runtime files.
    - _Requirements: 13.5, 13.6_
    - _Design: Deployment and Configuration, Dependencies; A1_

  - [x] 2.2 Create `backend/pytest.ini`
    - Set `testpaths = tests` and register the `hypothesis` settings profile name used in later tasks.
    - _Requirements: 14.4_
    - _Design: Testing Strategy, Backend: pytest and Hypothesis_

  - [x] 2.3 Create `backend/ruff.toml` and `backend/mypy.ini`
    - `ruff.toml`: enable the default rules plus import sorting. Set `target-version` to the Python version in the Dockerfile.
    - `mypy.ini`: check `app/`. Set `ignore_missing_imports = True` for third-party packages that ship no stubs. Set `disallow_untyped_defs = True` for `app/interpreter.py` and `app/store.py`.
    - _Requirements: 14.6_
    - _Design: Testing Strategy, Lint commands; A1_

  - [x] 2.4 Pin frontend dependencies and add dev dependencies in `frontend/package.json`
    - Status: done. Frontend tooling must run on Node 22 (`engines` requires 20.19+). The machine default is Node 20.9.0, so run `nvm use 22` before `npm` commands. `npm run build` passes on Node 22.24.0. The lockfile was regenerated under Node 22 to fix an npm optional-dependency bug that dropped the Windows rolldown binding.
    - Replace every `latest` with an exact version. Keep `lucide-react` as it is.
    - Add `vitest`, `@testing-library/react`, `@testing-library/user-event`, `jsdom`, `eslint`, `@eslint/js`, `eslint-plugin-react-hooks`, `globals`, `fast-check`, and `@playwright/test` under `devDependencies`.
    - Add scripts: `build` (`vite build`), `test` (`vitest run`, not watch mode), `lint` (`eslint .`), and `e2e` (`playwright test`).
    - Run `npm install` in `frontend/` to create `frontend/package-lock.json`. Commit the lockfile with the package file.
    - _Requirements: 13.1, 13.2, 13.6_
    - _Design: Deployment and Configuration, Dependencies; Testing Strategy, Frontend; A2_

  - [x] 2.5 Create `frontend/vite.config.js`
    - Enable `@vitejs/plugin-react`. Set the Vitest environment to `jsdom`.
    - Proxy `/api` and `/health` to `http://localhost:8000` for the dev server.
    - _Requirements: 13.3_
    - _Design: Vite config_

  - [x] 2.6 Create `frontend/eslint.config.js`
    - Use the flat config with `@eslint/js`, `globals`, and `eslint-plugin-react-hooks`.
    - Apply it to `src/` and `e2e/`.
    - _Requirements: 14.6_
    - _Design: Testing Strategy, Lint commands_

- [x] 3. Write regression tests before the fixes
  - [x] 3.1 Create `backend/tests/conftest.py`
    - Set `DATABASE_PATH` to a file under pytest's `tmp_path` before `app.main` is imported.
    - Provide a `client` fixture that uses FastAPI's `TestClient`, and a fixture that resets the database file per test.
    - Assert in a session fixture that `backend/data/` is not opened.
    - _Requirements: 14.4_
    - _Design: Testing Strategy, Test isolation_

  - [x] 3.2 Create `backend/tests/test_regressions.py` for F-01 to F-04
    - F-01: `POST /api/interpret` with `Ramesh credit 1,500` must return an amount of `1500`.
    - F-02: `Ramesh bought 500 on credit` must return a `credit` draft for Ramesh, not an expense.
    - F-03: create `Mohan` with `POST /api/transactions`, then `Mohan credit 300` must match Mohan.
    - F-04: `Kiran credit 200 Suresh` must not return a draft for Suresh.
    - Use the public HTTP endpoints only, so the same tests run against `05f83ad`.
    - _Requirements: 14.1, 2.1, 3.1, 4.1, 4.3_
    - _Design: Testing Strategy, tests/test_regressions.py; Correctness Properties (regression scope)_

  - [x] 3.3 Create `backend/tests/test_regressions_save.py` for F-07 and F-08
    - F-07: send the same valid `POST /api/transactions` body twice. The test expects one stored row. It fails on `05f83ad`.
    - F-08: with `DATABASE_PATH` under `/tmp` and `VERCEL=1`, `GET /health` must report `storage_mode: "ephemeral"`. It fails on `05f83ad`.
    - _Requirements: 14.1, 8.4, 11.1, 11.2_
    - _Design: Error Handling; Deployment and Configuration, Storage modes_

  - [x] 3.4 Create `frontend/src/__tests__/regressions.test.jsx` for F-05 and F-06
    - F-05: mock `/api/customers` to return a non-array object. The app must not crash to a blank screen.
    - F-06: mock `/api/dashboard` to return HTTP 500. The top bar must not show "Ledger synced".
    - Render `App` with `fetch` mocked. The tests fail on `05f83ad`.
    - _Requirements: 14.1, 10.1, 10.5, 10.6_
    - _Design: Status indicator and storage notice; A3_

  - [x] 3.5 Run the regression tests against `05f83ad` and record the result
    - Create a git worktree at `%TEMP%\bolhisab-r2` from `05f83ad`. Copy the three regression test files, `frontend/vite.config.js`, and `frontend/eslint.config.js` into it. Install the frontend dependencies there from the pinned `package.json`.
    - Run `python -m pytest tests/test_regressions.py tests/test_regressions_save.py` and `npm run test -- regressions` in the worktree.
    - Write each test name with its pass or fail result to `.kiro/specs/round3-stabilisation-core-feature/regression-baseline.md`. The expected result is that every test fails.
    - Stop and report to the user if any test passes on `05f83ad`. That test does not reproduce its defect.
    - _Requirements: 14.1_
    - _Design: Delivery Plan, step 4_

- [x] 4. Commit tooling and regression tests
  - Stage the files from tasks 2.1 to 2.6, 3.1 to 3.5 (except the worktree, which is outside the repository).
  - Commit on `round3-stabilisation`. Run `git worktree remove` only in task 20.2.
  - _Requirements: 1.2_
  - _Design: Delivery Plan, commit 2_

- [x] 5. Storage layer: `backend/app/store.py`
  - [x] 5.1 Add `connect()`, `ensure_schema()`, and the idempotency table
    - `connect()` is a context manager with `timeout=5`. It commits or rolls back, and it always closes the connection.
    - `ensure_schema(path)` runs once per path. It creates the unique `NOCASE` index on `customers(name)` and the `idempotency_keys` table, then sets `PRAGMA user_version = 2`. It does not rewrite existing rows.
    - _Requirements: 11.5, 9.8, 8.2, 14.4_
    - _Design: Backend: store; Data Models, New objects; Data Models, Existing tables_

  - [x] 5.2 Add storage mode and database path resolution
    - Default path: `backend/data/bolhisab.db` outside Docker and Vercel. `/tmp/bolhisab.db` when `VERCEL` is set. Create the directory at schema setup time, not at import time.
    - Report `persistent` or `ephemeral` with a function that the health route can call. `ephemeral` applies when the path starts with `/tmp`.
    - _Requirements: 11.1, 11.2, 11.4, 14.4_
    - _Design: Deployment and Configuration, Storage modes; Error Handling_

  - [x] 5.3 Add IST timestamp helpers
    - `IST = timezone(timedelta(hours=5, minutes=30))`. New rows use `datetime.now(IST).isoformat(timespec="milliseconds")`.
    - Read a timestamp with no offset as IST (D6). Group by date with `substr(created_at, 1, 10)`.
    - _Requirements: 5.6, 5.7_
    - _Design: Data Models, Timestamps; Backend: store_

  - [x] 5.4 Add parameterised read queries
    - `known_customer_names(conn)`, `list_customers(conn)`, `balance_for(conn, customer_id)`, and `dashboard(conn, today)`.
    - Balance is `ROUND(SUM(credit) - SUM(payment), 2)` computed from `transactions`.
    - Use `?` placeholders for every user-provided value.
    - _Requirements: 5.1, 5.6, 5.9, 12.5, 8.9_
    - _Design: Backend: store; Data Models, Existing tables_

  - [x] 5.5 Add `save_transaction()` and `undo_transaction()`
    - Use `BEGIN IMMEDIATE`. Check the idempotency key. Return a replay when the key and the payload hash match. Return 409 when the hash differs (D3).
    - Store the trimmed customer name. Reuse an existing customer whose name matches case-insensitively.
    - Store amounts with `ROUND_HALF_UP` to 2 decimals.
    - `undo_transaction()` deletes the row and marks the key `undone = 1`. It refuses after 30 seconds from `created_at` (D4).
    - _Requirements: 8.2, 8.3, 8.7, 9.7, 9.8, 5.9_
    - _Design: Backend: store; Idempotency state machine; Key Flows, Save with exactly-once semantics; D3, D4_

- [ ] 6. Pure interpreter: `backend/app/interpreter.py`
  - [x] 6.1 Add result types and amount extraction (F-01)
    - Define `Draft`, `Clarify`, `BalanceQuery`, `SummaryQuery`, and `RangeError` as frozen dataclasses.
    - Use the amount regex from the design. Use `Decimal`, never `float`.
    - Zero candidates: `Clarify` that asks for an amount. Two or more distinct candidates: `Clarify` that lists them. Amounts outside `(0, 10,000,000]`: `RangeError`. More than two decimals: `Clarify`.
    - Apply D7 for comma grouping.
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6_
    - _Design: Backend: interpreter, Amount extraction; D7_

  - [x] 6.2 Add kind classification (F-02)
    - Collect the kinds whose keywords appear. If a customer is present, drop `expense`. If no customer is present, drop `credit` and `payment`.
    - One kind: use it. None: `Clarify` with example commands. Two or more: `Clarify` that asks the user to choose.
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5_
    - _Design: Backend: interpreter, Kind classification_

  - [x] 6.3 Add customer resolution, new-customer extraction, and expense notes (F-03, F-04, F-20)
    - Match known names as whole words, case-insensitively, sorted by first position. Use the lookbehind and lookahead from the design.
    - `credit` or `payment` with two or more matches: `Clarify` (no draft). One match: that customer. No match: extract a new name (max three words, each passing the Req 9.2 rule), or return `Clarify` asking "Who is this for?".
    - `expense`: note is the text with amount, verbs, and keywords removed, leading prepositions dropped.
    - Never return a name that is absent from the command text.
    - Add the `known_names` and `today` parameters as in D10.
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.6, 4.7_
    - _Design: Backend: interpreter, Customer resolution; D10_

  - [x] 6.4 Add balance and summary routing (F-09, F-10 backend side)
    - Order: (1) amount plus a classified kind goes to the transaction path (D1). (2) Balance keyword, or "how much does … owe", with no amount: `BalanceQuery` with every known name in first-appearance order. No name: `Clarify` asking for the name. (3) Summary keyword, or "how much" with no name and no amount: `SummaryQuery`. (4) Otherwise `Clarify`.
    - _Requirements: 3.6, 3.7, 5.5, 5.2, 5.3_
    - _Design: Backend: interpreter, Balance and summary routing; D1_

  - [x] 6.5 Write Property 1 test: amount round trip (required)
    - Create `backend/tests/test_interpreter_properties.py`.
    - **Property 1: Amount round trip**. For amounts in [0.01, 10,000,000] with at most 2 decimals, format with Indian grouping, interpret `"<Known> credit <amount>"`, and check the draft amount equals the input.
    - Tag the test with `# Feature: round3-stabilisation-core-feature, Property 1: Amount round trip`. Use `@settings(max_examples=100)`.
    - **Validates: Requirements 2.1, 2.7**
    - _Design: Correctness Properties, Property 1_

  - [ ]* 6.6 Write Property 2 test: currency markers and decimals are ignored
    - **Property 2: Currency markers and decimals are ignored**. Markers `₹`, `rs`, `rs.`, `rupees` before or after the number give the same amount.
    - **Validates: Requirements 2.2, 2.3**
    - _Design: Correctness Properties, Property 2_

  - [ ]* 6.7 Write Property 3 test: several amounts never produce a draft
    - **Property 3: Several amounts never produce a draft**. Two or more distinct amounts give `Clarify` with those amounts in its options and no draft.
    - **Validates: Requirements 2.4**
    - _Design: Correctness Properties, Property 3_

  - [ ]* 6.8 Write Property 4 test: out-of-range amounts are rejected
    - **Property 4: Out-of-range amounts are rejected**. Amounts `<= 0` or `> 10,000,000` return `RangeError` and no draft.
    - **Validates: Requirements 2.6**
    - _Design: Correctness Properties, Property 4_

  - [ ]* 6.9 Write Property 5 test: kind follows keywords and customer presence
    - **Property 5: Kind follows keywords and customer presence**. With a known customer, `expense` is never returned. Without one, `credit` and `payment` are never returned.
    - **Validates: Requirements 3.1, 3.2, 3.3**
    - _Design: Correctness Properties, Property 5_

  - [ ]* 6.10 Write Property 6 test: conflicting kinds are never guessed
    - **Property 6: Conflicting kinds are never guessed**. Two or more candidate kinds give `Clarify` and no draft.
    - **Validates: Requirements 3.4**
    - _Design: Correctness Properties, Property 6_

  - [ ]* 6.11 Write Property 7 test: customer matching is whole-word and case-insensitive
    - **Property 7: Customer matching is whole-word and case-insensitive**. A name used once as a whole word in any case resolves to that name. A name used only inside a longer word (for example "Ram" in "Ramesh") does not.
    - **Validates: Requirements 4.1, 4.2**
    - _Design: Correctness Properties, Property 7_

  - [x] 6.12 Write Property 8 test: no fabricated customer names (required)
    - **Property 8: No fabricated customer names**. Every customer name on a draft or balance result appears in the command as a whole word, case-insensitively. A draft for `expense` has `customer = None`.
    - Add this to `backend/tests/test_interpreter_properties.py`.
    - **Validates: Requirements 4.4, 4.6, 4.7**
    - _Design: Correctness Properties, Property 8_

- [x] 7. Security module: `backend/app/security.py`
  - [x] 7.1 Add `cors_origins()` and CORS wiring (F-15)
    - Read `CORS_ORIGINS` as a comma-separated list. Default is an empty list (same-origin only).
    - Add the CORS middleware only when the list is not empty, with `allow_credentials=False`.
    - _Requirements: 12.1_
    - _Design: Backend: security_

  - [x] 7.2 Add `WriteRateLimiter` and `client_ip()`
    - `WriteRateLimiter(limit=60, window_s=60)` with a `threading.Lock`, a `deque` per IP, and an injectable clock. It applies to `POST` and `DELETE` (D5). Return 429 with `Retry-After` when the limit is reached.
    - `client_ip(request)` reads the first `X-Forwarded-For` entry only when `TRUST_PROXY_HEADERS` is true. Default is `auto`, which is true when `VERCEL` is set.
    - _Requirements: 12.2_
    - _Design: Backend: security; Deployment and Configuration, Environment variables; D5_

- [x] 8. Wire the API: `backend/app/main.py`
  - [x] 8.1 Remove import-time schema creation and seeding, and wire the stores and middleware
    - Remove the table creation and seed code from import time. Call `ensure_schema` on the first request.
    - Keep the Round 2 paths and response fields for `GET /health`, `/api/customers`, `/api/transactions`, `/api/dashboard`, and `/api/summary`. Use `connect()` in each route.
    - `GET /health` returns `{status, app, storage_mode}`. Register the middleware from `security.py`.
    - _Requirements: 1.4, 5.6, 5.8, 11.2, 11.4, 11.5, 12.1, 12.2_
    - _Design: Backend: HTTP API; Module layout; Backend: store_

  - [x] 8.2 Add exception handlers (F-11)
    - Pydantic 422 responses: `detail` is one readable string made from each `loc: msg`.
    - Unhandled exceptions: log the traceback on the server. Return 500 with "Something went wrong on the server. Please try again." No file path or SQL text.
    - _Requirements: 9.5, 9.6_
    - _Design: Error Handling; Backend: HTTP API_

  - [x] 8.3 Implement `POST /api/interpret`
    - Validate `text` as 2 to 500 characters. Call `interpreter.interpret(text, known_names, today)`.
    - Return `action`: `transaction` (with `kind`, `amount`, `customer`, `customer_is_new`, `note`, `message`, `requires_confirmation: true`, `transcript`, and `current_balance` and `new_balance` for existing customers), `balance` (with `customers: [{name, balance}]` from `store.balance_for`), `summary`, or `clarify` (HTTP 200, D2).
    - `RangeError` returns 422 with the allowed range text.
    - _Requirements: 2.4, 2.5, 2.6, 3.4, 3.5, 3.6, 3.7, 4.5, 5.1, 5.2, 5.3, 5.5, 5.6_
    - _Design: Backend: HTTP API, POST /api/interpret response; Error Handling; D2_

  - [x] 8.4 Implement `POST /api/transactions` with validation and idempotency (F-07, F-13)
    - Body: `kind` as `Literal["credit", "payment", "expense"]`. `customer` trimmed, 1 to 60 characters, matching the allowed set (D8). `note` up to 200 characters. `expense` with a customer returns 422. `amount` > 0 and <= 10,000,000.
    - `idempotency_key` optional, matching `[A-Za-z0-9-]{8,64}`. When present, call `store.save_transaction`. Return `replayed` in the response.
    - Return 409 with readable text for a key reused with a different payload (D3).
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.7, 9.8, 8.2, 8.3, 8.4, 4.4_
    - _Design: Backend: HTTP API, POST /api/transactions validation; Data Models; Key Flows; D3, D8_

  - [x] 8.5 Implement `DELETE /api/transactions/{id}` (undo)
    - Delete the row and mark the key undone. Return `{deleted_id, customer, balance}`.
    - 404 for an unknown id. 409 with "The 30-second undo window has passed." when the window has closed (D4).
    - _Requirements: 8.7, 8.9, 12.2_
    - _Design: Backend: HTTP API; Error Handling; D4_

- [ ] 9. Ledger property tests: `backend/tests/test_ledger_properties.py`
  - [x] 9.1 Write Property 9 test: balance query returns the named set with ledger sums (required)
    - Create the file. Generate transactions and a non-empty subset of named customers. The balance result must contain exactly that subset, in first-appearance order, with balances equal to credits minus payments.
    - Tag with `# Feature: round3-stabilisation-core-feature, Property 9: Balance query returns the named set with ledger sums`.
    - **Validates: Requirements 5.2, 5.3, 5.9**
    - _Design: Correctness Properties, Property 9_

  - [x] 9.2 Write Property 10 test: ledger invariant across save and undo (required)
    - Generate sequences of saves (credit, payment, expense) and undos within the window. After each step, every customer's balance equals credits minus payments.
    - **Validates: Requirements 8.9, 5.9**
    - _Design: Correctness Properties, Property 10_

  - [x] 9.3 Write Property 11 test: repeated saves with one key store one transaction (required)
    - For any valid request and N >= 1, send N requests with the same key. Exactly one row exists, every response has the same `id`, only the first has `replayed=false`. A different payload with the same key returns 409 and stores nothing.
    - **Validates: Requirements 8.2, 8.3, 8.4**
    - _Design: Correctness Properties, Property 11_

  - [ ]* 9.4 Write Property 12 test: amounts are stored rounded to two decimals
    - **Property 12: Amounts are stored rounded to two decimals**. Stored amount equals the input rounded half-up to 2 decimals.
    - **Validates: Requirements 9.7**
    - _Design: Correctness Properties, Property 12_

  - [ ]* 9.5 Write Property 13 test: invalid names and notes are rejected, valid names are trimmed
    - **Property 13: Invalid names and notes are rejected, valid names are trimmed**. Invalid customer strings return 422 and store nothing. Valid strings are stored trimmed.
    - **Validates: Requirements 9.2, 9.8**
    - _Design: Correctness Properties, Property 13_

  - [ ]* 9.6 Write Property 14 test: customer names are reused case-insensitively
    - **Property 14: Customer names are reused case-insensitively**. Saving under each case variant creates one customer row that keeps the first trimmed spelling.
    - **Validates: Requirements 9.8, 4.4**
    - _Design: Correctness Properties, Property 14_

  - [ ]* 9.7 Write Property 15 test: error bodies are readable strings and never leak internals
    - **Property 15: Error bodies are readable strings and never leak internals**. Validation and unhandled-exception responses have `detail` as one string with no traceback, path, or SQL text.
    - **Validates: Requirements 9.5, 9.6**
    - _Design: Correctness Properties, Property 15_

- [x] 10. API example tests: `backend/tests/test_api_examples.py`
  - [x] 10.1 Write the Req 14.3 edge-case examples (required)
    - Cover: empty text, text over 500 characters, missing amounts, a transaction naming two customers, a balance query naming two customers, invalid kinds, names over 60 characters, notes over 200 characters, and `expense` with a customer.
    - _Requirements: 14.3, 2.5, 4.3, 5.2, 9.1, 9.2, 9.3, 9.4_
    - _Design: Testing Strategy, tests/test_api_examples.py_

  - [x]* 10.2 Write route, status-code, and rate-limit examples
    - Route examples for each endpoint. Examples for 404 on undo, 409 on undo after the window, 409 on a different payload with the same key, 422 messages, `/health` storage mode, the CORS default, and the rate limiter boundary (60 allowed, 61st rejected with 429, reset after 60 seconds with the injected clock).
    - _Requirements: 1.4, 8.7, 9.5, 11.2, 12.1, 12.2_
    - _Design: Testing Strategy, tests/test_api_examples.py; Error Handling_

- [x] 11. Checkpoint: Ensure all backend tests pass, ask the user if questions arise.
  - Ensure all tests pass, ask the user if questions arise.
  - _Requirements: 14.7_

- [ ] 12. Commit backend work
  - Stage `backend/app/` and `backend/tests/`, and the backend config files from task 2.
  - Commit on `round3-stabilisation`.
  - _Requirements: 1.2_
  - _Design: Delivery Plan, commit 3_

- [ ] 13. Frontend data layer and P1 fixes
  - [ ] 13.1 Create `frontend/src/api.js`
    - `requestJson(url, opts, {timeoutMs: 10000, retryGet})` uses `AbortController`. It reads the body as text, then parses JSON. A parse failure returns "Server error. Please try again.", never the parser text.
    - Retry a GET once after a `network` or `timeout` error. Never retry a save.
    - Add parsers for dashboard, customers, transactions, interpret, and save results. A wrong shape throws `ApiError` with `kind: "shape"`.
    - Map 429 to a wait message and 5xx to "Server error. Please try again.". Show a `detail` string as it is.
    - _Requirements: 10.2, 10.3, 10.4, 10.8, 10.1, 9.5_
    - _Design: Requests (api.js); Error Handling_

  - [ ] 13.2 Create `frontend/src/ErrorBoundary.jsx`
    - Show a short message and a reload control when a render error happens.
    - _Requirements: 10.1_
    - _Design: Module layout; Rendering safety_

  - [ ] 13.3 Fix `load()` in `frontend/src/App.jsx` (F-05, F-06)
    - Check `response.ok` and the body shape before setting state. Keep the last valid data when a request fails.
    - Status indicator: "Ledger synced" only when dashboard, customers, and transactions all pass. Otherwise "Offline – data may be out of date" in the warning style.
    - _Requirements: 10.1, 10.5, 10.6_
    - _Design: Status indicator and storage notice_

  - [ ] 13.4 Wrap the app in `ErrorBoundary` and add retry controls in `frontend/src/App.jsx`
    - Show an error message with a retry control for each failed load.
    - _Requirements: 10.1_
    - _Design: Rendering safety; Requests (api.js)_

  - [ ] 13.5 Write `frontend/src/__tests__/api.test.js` (required)
    - Cover: timeout at 10 seconds with fake timers, one GET retry, no save retry, non-JSON body, wrong shape, and HTTP 429 and 5xx messages.
    - _Requirements: 14.5, 10.2, 10.3, 10.4, 10.8_
    - _Design: Testing Strategy, Frontend_

  - [ ] 13.6 Write `frontend/src/__tests__/api-failures.test.jsx` (required)
    - Cover: a 500 with a `detail` string, a 502 with HTML, a body of the wrong shape, and a network error. Each shows a message, keeps the last valid data, and does not blank the page.
    - _Requirements: 14.5, 10.1, 10.8, 10.5, 10.6_
    - _Design: Testing Strategy, Frontend: API failure rendering_

- [ ] 14. Voice-to-ledger core modules
  - [ ] 14.1 Create `frontend/src/reviewMachine.js` reducer
    - States: Idle, Interpreting, Reviewing, Saving, Saved. Events: SUBMIT, VOICE_FINAL, INTERPRET_OK, INTERPRET_ERR, EDIT, CANCEL, CONFIRM, SAVE_OK, SAVE_ERR, UNDO_OK, and window expiry.
    - Ignore SUBMIT, CONFIRM, and CANCEL in Interpreting and Saving. Ignore EDIT in Saving.
    - Store `draft.idempotencyKey`. Create it when a draft arrives. Replace it only when a field is edited or the server returns 409 or 422.
    - _Requirements: 6.2, 6.8, 6.9, 8.1, 8.8, 10.7, 7.5_
    - _Design: Frontend Design, Review flow state machine_

  - [ ] 14.2 Add `validateDraftEdit` to `frontend/src/reviewMachine.js`
    - Amount text must match `^\d+(\.\d{1,2})?$`, be greater than 0, and be at most 10,000,000.
    - `credit` and `payment` need a non-empty trimmed customer.
    - Return `{amount, errors, canConfirm}`.
    - _Requirements: 7.3, 7.4_
    - _Design: Validation (validateDraftEdit)_

  - [ ] 14.3 Create `frontend/src/voice.js`
    - `createVoiceSession(onEvent)` returns `start()`, `stop()`, and a numeric `token`. Every callback checks the token. `stop()` calls `abort()` and drops results from the old token.
    - Map `no-speech` and an empty final transcript to "I didn't catch that". Map `not-allowed` and `service-not-allowed` to microphone instructions. Map `network` to the internet message.
    - Set `lang = "en-IN"`, `interimResults = true`, `continuous = false`.
    - _Requirements: 6.1, 6.4, 6.5, 6.6, 6.9_
    - _Design: Voice (voice.js)_

  - [ ] 14.4 Create `frontend/src/speech.js`
    - `spokenRupees(amount)` rounds to paise with `Math.round(amount * 100)`. It says "N rupees" when paise are zero, and "N rupees and P paise" otherwise.
    - Add a `speak` wrapper that respects the mute setting.
    - _Requirements: 5.10_
    - _Design: Speech (speech.js)_

  - [ ] 14.5 Write `frontend/src/__tests__/reviewMachine.test.js` (required)
    - Cover: each state transition, ignored events in Interpreting and Saving, cancel message "Cancelled. No changes were made.", and the validation examples for amounts `""`, `"abc"`, `"0"`, `"10000001"`, `"12.345"`, and an empty customer for credit.
    - _Requirements: 14.5, 7.3, 7.4, 7.5, 6.9, 8.1_
    - _Design: Testing Strategy, Frontend: review card validation_

  - [ ] 14.6 Write `frontend/src/__tests__/voice.test.js` (required)
    - Use a mock `SpeechRecognition`. Cover: `no-speech`, `not-allowed`, `service-not-allowed`, `network`, a missing `SpeechRecognition` interface, and stop discarding late results.
    - _Requirements: 14.5, 6.4, 6.5, 6.6, 6.7, 6.9_
    - _Design: Testing Strategy, Frontend: voice error states_

  - [ ]* 14.7 Write Property 17 test: confirm is enabled exactly when the edited draft is valid
    - Create `frontend/src/__tests__/reviewMachine.property.test.js`. Use `fast-check`.
    - **Property 17: Confirm is enabled exactly when the edited draft is valid**. `canConfirm` is true if and only if the amount is a number in (0, 10,000,000] with at most 2 decimals, and, for credit or payment, the trimmed customer is non-empty.
    - **Validates: Requirements 7.3, 7.4**
    - _Design: Correctness Properties, Property 17; A6_

  - [ ]* 14.8 Write Property 16 test: spoken amounts round to rupees unless paise are present
    - Create `frontend/src/__tests__/speech.property.test.js`. Use `fast-check`.
    - **Property 16: Spoken amounts round to rupees unless paise are present**. `spokenRupees(a)` has no paise part when `round(a × 100)` is a multiple of 100, and has one otherwise.
    - **Validates: Requirements 5.10**
    - _Design: Correctness Properties, Property 16; A6_

- [ ] 15. Voice-to-ledger UI in `frontend/src/App.jsx`
  - [ ] 15.1 Add the voice input panel
    - Mic shows a listening state. Interim text appears in the command box. A final transcript goes into the command box and is sent to `/api/interpret`.
    - When the browser has no `SpeechRecognition`, disable the mic and show the required label.
    - Show "I didn't catch that" with a retry control for an empty transcript. Keep the command box editable.
    - _Requirements: 6.1, 6.2, 6.4, 6.7, 10.7_
    - _Design: Voice (voice.js); Review flow state machine_

  - [ ] 15.2 Add the review card with editable fields
    - Show "You said" with the transcript. Show editable kind, amount, customer (credit and payment only), and note.
    - Show the "New customer" label for new customers. Label the column "CUSTOMER" for credit and payment, and "TYPE" for expense.
    - Show the projected balance as of the last refresh (`GET /api/customers`).
    - Show inline validation messages and disable confirm when `canConfirm` is false.
    - _Requirements: 6.3, 4.5, 7.1, 7.2, 7.3, 7.4, 7.6_
    - _Design: Projected balance; Validation (validateDraftEdit)_

  - [ ] 15.3 Add confirm, save, and cancel
    - Confirm disables the confirm and command submit controls, then sends one save with the idempotency key. Do not auto-retry.
    - On success, clear the draft, refresh dashboard, customers, and transactions, and speak the result with the new balance.
    - On failure, keep the draft, show the reason, and re-enable confirm.
    - Cancel discards the draft and shows "Cancelled. No changes were made."
    - Enter on the command box is ignored while a request is in flight.
    - _Requirements: 8.1, 8.2, 8.5, 8.8, 10.4, 10.7, 7.5_
    - _Design: Key Flows, Save with exactly-once semantics; Review flow state machine_

  - [ ] 15.4 Add balance and summary results, and IST time display
    - For a balance result, show and speak each customer's name and balance.
    - For a summary, show today's collections, credit, expenses, and outstanding total.
    - Show transaction times in `Asia/Kolkata` with `Intl.DateTimeFormat`.
    - _Requirements: 5.4, 5.8, 5.10_
    - _Design: Speech (speech.js); Key Flows_

  - [ ] 15.5 Add the undo control, empty states, storage notice, and safe rendering
    - Show the undo control for 30 seconds after a save. Restore the displayed balance after undo.
    - Empty state with an example voice command when there are no customers or transactions.
    - Show "Demo data may reset. This deployment keeps the ledger in temporary storage." when `/health` reports `ephemeral`.
    - Render customer names, notes, and transcripts as React text children only. Do not use HTML injection.
    - _Requirements: 8.6, 8.7, 10.9, 11.3, 12.4_
    - _Design: Status indicator and storage notice; Rendering safety_

  - [ ] 15.6 Write `frontend/src/__tests__/App.flow.test.jsx` (required)
    - Cover: two fast confirm clicks send one `POST /api/transactions`, the confirm button is disabled while saving, the undo control appears and then disappears after 30 seconds (fake timers), review validation in the UI, and voice error states in the UI.
    - _Requirements: 14.5, 8.1, 8.6, 6.4, 7.3_
    - _Design: Testing Strategy, Frontend: duplicate-confirm prevention and undo control_

- [ ] 16. Deployment and configuration
  - [ ] 16.1 Update `frontend/Dockerfile`
    - Replace `npm install` with `npm ci`, so the build uses the lockfile.
    - _Requirements: 13.2_
    - _Design: Deployment and Configuration, Dependencies_

  - [ ] 16.2 Update `frontend/nginx.conf`
    - Add `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;` to the `/api/` and `/health` locations.
    - _Requirements: 12.2_
    - _Design: Deployment and Configuration, Environment variables_

  - [ ] 16.3 Update `docker-compose.yml`
    - Set `DATABASE_PATH=/app/data/bolhisab.db` and `TRUST_PROXY_HEADERS=true` on the backend.
    - Change the backend `ports` entry to `expose: ["8000"]`, so visitors reach the API only through nginx.
    - _Requirements: 11.1, 11.4, 12.2_
    - _Design: Deployment and Configuration, Environment variables_

  - [ ] 16.4 Create `.env.example`
    - List every variable with its default: `DATABASE_PATH`, `CORS_ORIGINS`, `TRUST_PROXY_HEADERS`, and `VERCEL` (set by Vercel at runtime, with a note).
    - _Requirements: 11.6, 12.3_
    - _Design: Deployment and Configuration, Environment variables_

- [ ] 17. Commit frontend and deployment work
  - Stage `frontend/` source, config, tests, lockfile, `docker-compose.yml`, `.env.example`, and the nginx config.
  - Commit on `round3-stabilisation`.
  - _Requirements: 1.2_
  - _Design: Delivery Plan, commits 4 and 5_

- [ ] 18. Quality gates: build, lint, type check, tests, secret scan, and layout check
  - [ ] 18.1 Run the production build
    - Run `npm run build` in `frontend/`. Fix any error in the source files. Record the exit code.
    - _Requirements: 13.4, 14.7_
    - _Design: Testing Strategy, commands_

  - [ ] 18.2 Run the backend lint and type check
    - Run `python -m ruff check .` and `python -m mypy app` in `backend/`. Fix every reported error. Record the exit codes.
    - _Requirements: 14.6, 14.7_
    - _Design: Testing Strategy, Lint commands; A1_

  - [ ] 18.3 Run the frontend lint
    - Run `npm run lint` in `frontend/`. Fix every error. Record the exit code.
    - _Requirements: 14.6, 14.7_
    - _Design: Testing Strategy, Lint commands_

  - [ ] 18.4 Run the full backend and frontend test suites
    - Run `python -m pytest` in `backend/` and `npm run test` in `frontend/`. Fix failures in code under test, not in the tests, unless the test contradicts the requirements. Record pass count, fail count, and exit code.
    - _Requirements: 14.7_
    - _Design: Testing Strategy_

  - [ ] 18.5 Scan for secrets
    - Search the repository and `frontend/dist/` for API keys, tokens, and secret-like strings. Confirm `CORS_ORIGINS` and other environment values hold no secrets.
    - _Requirements: 12.3_
    - _Design: Deployment and Configuration_

  - [ ] 18.6 Create the Playwright layout check
    - Create `frontend/playwright.config.js` (serve the built app with `vite preview` on port 4173, with the backend mocked by route interception in tests).
    - Create `frontend/e2e/layout.spec.js`. Check the main screen and the review card at widths 375, 768, and 1440.
    - _Requirements: 14.8, 7.7_
    - _Design: Testing Strategy, Manual checks; A2_

  - [ ] 18.7 Run the layout check and save screenshots
    - Run `npm run e2e` in `frontend/`. Assert no horizontal scroll at each width and that the review card controls are visible at 375 pixels.
    - Save screenshots to `.kiro/specs/round3-stabilisation-core-feature/screenshots/`.
    - Record the results in the final report. A person still needs to view the screenshots (see task 20.1).
    - _Requirements: 14.8, 7.7_
    - _Design: Testing Strategy, Manual checks_

- [ ] 19. Checkpoint: Ensure all tests pass, ask the user if questions arise.
  - Ensure all tests pass, ask the user if questions arise.
  - _Requirements: 14.7_

- [ ] 20. Write the final report and publish the branch
  - [ ] 20.1 Write `ROUND3_REPORT.md` at the repository root
    - Describe the verified architecture, including the absence of an LLM and the Web Speech API use (Req 15.1).
    - List every finding F-01 to F-22 with its ID, priority, status (fixed, deferred, or accepted), and the commit or file (Req 15.2).
    - Give a before-and-after comparison of the voice flow (Req 15.3).
    - List changed files from `git diff --name-status 05f83ad..round3-stabilisation` (Req 15.4).
    - Include the command summaries from tasks 18.1 to 18.7 and the regression baseline from task 3.5 (Req 15.5).
    - List limitations, the environment variables, deployment changes, and recommended deployment for the finale (Req 15.6, 15.7).
    - List next steps by priority, and include D9 as a residual risk (Req 15.8).
    - Record the manual layout check as "pending user review" until the user confirms the screenshots.
    - _Requirements: 15.1, 15.2, 15.3, 15.4, 15.5, 15.6, 15.7, 15.8, 14.8_
    - _Design: Delivery Plan, commit 6; Open Questions and Requirement Conflicts_

  - [ ] 20.2 Remove the regression worktree and commit the report
    - Run `git worktree remove %TEMP%\bolhisab-r2` and `git worktree prune`.
    - Commit `ROUND3_REPORT.md` and the screenshots on `round3-stabilisation`.
    - _Requirements: 1.2, 15.4_
    - _Design: Delivery Plan, commit 6_

  - [ ] 20.3 Push only the `round3-stabilisation` branch after the user confirms
    - Run `git push -u origin round3-stabilisation`. Do not push `main`. Do not force-push.
    - Ask the user for confirmation before running this step.
    - _Requirements: 1.1, 1.3_
    - _Design: Delivery Plan, step 5_

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP. Required sub-tasks cover the critical properties (1, 8, 9, 10, 11), the Req 14.3 examples, and the Req 14.5 frontend tests.
- Top-level tasks are not marked `*`.
- Each task references requirement IDs and design sections for traceability.
- Regression tests (task 3) are written before the fixes they cover (tasks 5 to 8 and 13 to 15).
- Checkpoints (tasks 11, 19) confirm that the test suites pass before the next phase or the report.
- Changes to D1 to D10 or A1 to A6 affect the tasks listed next to each item. Update the affected tasks before execution.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2"] },
    { "id": 2, "tasks": ["2.1", "2.2", "2.3", "2.4", "16.2", "16.3", "16.4"] },
    { "id": 3, "tasks": ["2.5", "2.6", "3.1", "16.1"] },
    { "id": 4, "tasks": ["3.2", "3.3", "3.4"] },
    { "id": 5, "tasks": ["3.5", "13.1", "13.2", "14.1", "14.3", "14.4"] },
    { "id": 6, "tasks": ["4", "5.1", "6.1", "7.1", "13.3", "13.5", "14.2", "14.6", "14.8"] },
    { "id": 7, "tasks": ["5.2", "6.2", "7.2", "13.4", "14.5", "14.7"] },
    { "id": 8, "tasks": ["5.3", "6.3", "13.6", "15.1"] },
    { "id": 9, "tasks": ["5.4", "6.4", "15.2"] },
    { "id": 10, "tasks": ["5.5", "6.5", "8.1", "15.3"] },
    { "id": 11, "tasks": ["6.6", "8.2", "15.4"] },
    { "id": 12, "tasks": ["6.7", "8.3", "15.5"] },
    { "id": 13, "tasks": ["6.8", "8.4", "15.6"] },
    { "id": 14, "tasks": ["6.9", "8.5", "17"] },
    { "id": 15, "tasks": ["6.10", "9.1", "10.1", "18.1", "18.5"] },
    { "id": 16, "tasks": ["6.11", "9.2", "10.2", "18.3", "18.6"] },
    { "id": 17, "tasks": ["6.12", "9.3", "18.7"] },
    { "id": 18, "tasks": ["9.4"] },
    { "id": 19, "tasks": ["9.5"] },
    { "id": 20, "tasks": ["9.6"] },
    { "id": 21, "tasks": ["9.7"] },
    { "id": 22, "tasks": ["11"] },
    { "id": 23, "tasks": ["12"] },
    { "id": 24, "tasks": ["18.2"] },
    { "id": 25, "tasks": ["18.4"] },
    { "id": 26, "tasks": ["19"] },
    { "id": 27, "tasks": ["20.1"] },
    { "id": 28, "tasks": ["20.2"] },
    { "id": 29, "tasks": ["20.3"] }
  ]
}
```
