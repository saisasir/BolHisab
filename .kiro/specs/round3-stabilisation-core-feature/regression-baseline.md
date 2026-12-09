# Regression Baseline at commit 05f83ad

Run date: December 9, 2026. Machine: Windows, Python 3.10 venv with pinned `requirements-dev.txt` (pytest 9.2.0), Node 22.24.0 with `npm ci` from the pinned `package-lock.json`.

Each test was run in a detached worktree at `%TEMP%\bolhisab-r2` (commit 05f83ad). The test files and the pinned `package.json`, lockfile and configs were copied in. Application code was not changed.

Expected result: every test fails, because each one reproduces a known defect.

## Backend (pytest): 6 of 6 fail

| Test | Defect | Observed failure |
|------|--------|------------------|
| `test_regressions.py::test_f01_comma_grouped_amount_is_read_in_full` | F-01 | `amount` is `1.0`, not `1500` (comma stops the number) |
| `test_regressions.py::test_f02_credit_with_customer_is_not_an_expense` | F-02 | `kind` is `expense`, not `credit` ("bought" keyword wins) |
| `test_regressions.py::test_f03_customer_added_later_can_be_matched_by_voice` | F-03 | HTTP 422 "Please include a customer name" for Mohan (name list is hard-coded) |
| `test_regressions.py::test_f04_two_customers_never_silently_resolve_to_the_wrong_one` | F-04 | Draft is credited to Suresh, not Kiran |
| `test_regressions_save.py::test_f07_same_save_key_twice_stores_one_transaction` | F-07 | Two rows stored for one idempotency key |
| `test_regressions_save.py::test_f08_health_reports_ephemeral_storage_on_vercel` | F-08 | `/health` returns no `storage_mode` field |

## Frontend (Vitest): 2 of 2 fail

| Test | Defect | Observed failure |
|------|--------|------------------|
| `regressions.test.jsx`: F-05 keeps the shell on screen when `/api/customers` returns a non-array | F-05 | `TypeError: customers.filter is not a function`, app unmounts |
| `regressions.test.jsx`: F-06 does not show "Ledger synced" when `/api/dashboard` returns HTTP 500 | F-06 | "Ledger synced" is still shown |

## Notes

- F-07 test sends the same body with the same `idempotency_key` twice. The design treats the key as optional for Round 2 clients, so a request without a key is not a regression.
- F-08 starts the app in a subprocess with `VERCEL=1` and `DATABASE_PATH=/tmp/...`. The app's `/tmp` directory is created on this Windows machine without error.
- Summary: 8 regression tests, 8 failing, 0 passing. No test passed at `05f83ad`, so every test reproduces its defect.
