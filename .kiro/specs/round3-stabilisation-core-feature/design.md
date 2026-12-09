# Design Document: Round 3 Stabilisation of the Voice-to-Ledger Flow

## Overview

BolHisab is a voice-first udhaar ledger for small shops. It has a FastAPI backend with SQLite (`backend/app/main.py`), a Vite and React single page app (`frontend/src/App.jsx`), and two deployment targets: Docker Compose (`docker-compose.yml`, `frontend/nginx.conf`) and Vercel (`vercel.json`, `api/index.py`).

This design covers the requirements in `requirements.md`. The stack stays the same. The design adds no AI or LLM component. Voice input uses the browser Web Speech API. Wispr Flow reaches the app only as desktop dictation typed into the command box.

The design fixes the defects in the audit table (F-01 to F-22), and turns the voice flow into a state machine with exactly-once saves and a 30-second undo. The main changes are:

1. The command interpreter moves into a pure module (`backend/app/interpreter.py`) that receives the customer names as an argument. The module no longer reads a hardcoded name list, and tests can run it without a database.
2. Saves carry a client-generated idempotency key. The backend stores each key in its own table, so a repeated save returns the stored transaction and creates no new row.
3. The frontend review flow becomes an explicit reducer (`frontend/src/reviewMachine.js`). The reducer owns the states Idle, Interpreting, Reviewing, Saving, and Saved.
4. Every API response is checked for shape and status before the UI uses it. Errors are reported as one readable string.

Requirements that this design changes or that need a decision are listed in "Open Questions and Requirement Conflicts". No requirement was edited.

## Architecture

```mermaid
flowchart LR
  subgraph Browser
    UI[App.jsx] --> RM[reviewMachine.js]
    UI --> API[api.js: fetchWithTimeout, parsers]
    UI --> VO[voice.js: SpeechRecognition session]
    UI --> SP[speech.js: speechSynthesis, spokenAmount]
  end
  API -->|HTTP JSON| NGINX[nginx :3000 Docker]
  API -->|HTTP JSON| VERCEL[Vercel route /api/* to api/index.py]
  NGINX --> BE[FastAPI app.main]
  VERCEL --> MW[VercelPathRewriteMiddleware] --> BE
  BE --> LIM[security.py: CORS config, write rate limiter]
  BE --> INT[interpreter.py: pure parser]
  BE --> STORE[store.py: SQLite connection, schema, ledger queries]
  STORE --> DB[(SQLite file)]
```

### Module layout

| Path | Status | Responsibility |
|------|--------|----------------|
| `backend/app/main.py` | Modified | Routes, exception handlers, request and response models. Wires the other modules. |
| `backend/app/interpreter.py` | New | Pure function `interpret(text, known_names, today)`. No I/O. |
| `backend/app/store.py` | New | `connect()` context manager, schema creation and migration, balances, save, undo, customer lookup. |
| `backend/app/security.py` | New | CORS origin parsing, sliding-window rate limiter, client IP resolution. |
| `api/index.py` | Unchanged | Vercel adapter and path rewrite middleware. |
| `frontend/src/App.jsx` | Modified | Composes panels and calls the modules below. |
| `frontend/src/api.js` | New | `requestJson` with timeout and one GET retry, response shape guards, error messages. |
| `frontend/src/voice.js` | New | Recognition session factory with session tokens and error mapping. |
| `frontend/src/reviewMachine.js` | New | Reducer for the review flow, plus `validateDraftEdit`. |
| `frontend/src/speech.js` | New | `spokenRupees(amount)` and a `speak` wrapper that respects the mute setting. |
| `frontend/src/ErrorBoundary.jsx` | New | Last-resort boundary so a render error shows a message instead of a blank page. |
| `frontend/vite.config.js` | New | Enables `@vitejs/plugin-react`. Proxies `/api` and `/health` to `http://localhost:8000` in dev. |

Splitting the backend modules does not change any import path that `api/index.py` depends on. That file still imports `app.main.app`.

## Components and Interfaces

### Backend: interpreter (`backend/app/interpreter.py`)

The interpreter takes a command and a list of known customer names. It returns one of five result types. It never raises for user input. Out-of-range amounts are returned as a `RangeError` result, and the route turns that into HTTP 422.

```python
@dataclass(frozen=True)
class Draft:            kind: str; amount: Decimal; customer: str | None; customer_is_new: bool; note: str
@dataclass(frozen=True)
class Clarify:          message: str; options: list[str]
@dataclass(frozen=True)
class BalanceQuery:     customers: list[str]          # known names, in order of first appearance
@dataclass(frozen=True)
class SummaryQuery:     pass
@dataclass(frozen=True)
class RangeError:       message: str

def interpret(text: str, known_names: list[str]) -> Draft | Clarify | BalanceQuery | SummaryQuery | RangeError
```

**Amount extraction.** The parser reads candidate tokens from the lowercased text. A candidate can use:
- digits with comma grouping, international (`1,500`) or Indian (`1,50,000`);
- an optional decimal part of one or two digits;
- a currency marker before the number (`₹`, `rs`, `rs.`, `rupees`) or after it (`rupees`, `rs`).

The comma is only a grouping separator when it sits between digit groups of 2 or 3 digits. The parser drops commas and converts the result with `Decimal`. It never uses float.

Illustrative pattern (the test suite pins the behaviour, not this exact text):

```python
AMOUNT_RE = re.compile(
    r"(?<![\w.,])(?:(?:₹|rs\.?|rupees)\s*)?"
    r"(?P<num>\d{1,3}(?:,\d{2,3})+|\d+)"
    r"(?:\.(?P<dec>\d{1,2})(?!\d))?"
    r"(?:\s*(?:rupees|rs)\b)?"
    r"(?![\w.,]?\d)"
)
```

Rules that follow from the pattern:
- Zero candidates: `Clarify` that asks for the amount (Req 2.5).
- Two or more distinct candidates: `Clarify` listing them, with no `Draft` (Req 2.4). This also covers a phrase such as "credit 500 for 2 items".
- Candidate outside `(0, 10,000,000]`: `RangeError` (Req 2.6).
- A number with more than two decimals fails the pattern. The parser returns `Clarify` asking for an amount with up to two decimals.

**Kind classification.** Keyword sets come from Req 3.1 to 3.3.

1. Collect the kinds whose keywords appear in the text: `credit`, `payment`, `expense`.
2. If a customer is present, drop `expense`. If no customer is present, drop `credit` and `payment`. This resolves "bought": "Ramesh bought 500 on credit" leaves only `credit`, and "bought 500 stock" leaves only `expense`. This fixes F-02.
3. Exactly one kind left: that kind. Zero left: `Clarify` with example commands (Req 3.5). Two or more left: `Clarify` asking the user to choose (Req 3.4).

**Balance and summary routing.** The order is fixed.
1. If an amount is present and a transaction kind is classified, go to the transaction path. This means "owes 500" is a credit.
2. If a balance keyword (`balance`, `owe`, `owes`, `outstanding`) or "how much does … owe" appears and no amount is present, return `BalanceQuery` with every known customer named in the text. If none is named, return `Clarify` asking for the name (Req 5.5). This fixes F-09.
3. If a summary keyword (`summary`, `today's report`, `sales report`) appears, or "how much" appears with no name and no amount, return `SummaryQuery`.
4. Otherwise return `Clarify` with example commands.

**Customer resolution.**
1. Find every known name that appears in the text as a whole word, case-insensitively. Use `(?<![^\W_])` and `(?![^\W_])` around each escaped name, so that "Ram" does not match "Ramesh". Sort matches by first position. This fixes F-03 and F-04.
2. For `credit` or `payment` with two or more known matches: `Clarify` listing them, with no draft (Req 4.3).
3. For `credit` or `payment` with exactly one known match: that customer, `customer_is_new=False`.
4. For `credit` or `payment` with no known match: extract a new name (Req 4.4). The rule takes the words between the verb and the keyword, or the words after "to" or "from" that follow the amount. It skips numbers, filler words (`to`, `from`, `for`, `the`, `on`), and command verbs. It accepts at most three words, and each name must pass the rule in Requirement 9.2. If the rule finds no name, return `Clarify` asking "Who is this for?" The interpreter never writes to the database.
5. For `expense`: no customer, and the note is the text with the amount, verbs, and keywords removed, and leading prepositions dropped. "Record 250 expense for vegetables" gives the note `vegetables`. This fixes F-20.

The interpreter returns only values taken from the text or the database (Req 4.6). A draft and a balance result never include a name that is absent from the command (Req 4.7).

### Backend: store (`backend/app/store.py`)

```python
IST = timezone(timedelta(hours=5, minutes=30))   # fixed offset, IST has no DST

@contextmanager
def connect() -> Iterator[sqlite3.Connection]    # opens, yields, commits or rolls back, always closes (Req 11.5)
def ensure_schema(path: str) -> None             # idempotent, runs once per path, sets PRAGMA user_version
def known_customer_names(conn) -> list[str]
def list_customers(conn) -> list[dict]           # id, name, phone, balance
def balance_for(conn, customer_id: int) -> Decimal
def save_transaction(conn, req: SaveRequest, key: str | None, payload_hash: str, now: datetime) -> SaveResult
def undo_transaction(conn, tx_id: int, now: datetime) -> UndoResult
def dashboard(conn, today: date) -> dict
```

Notes on these functions:
- `connect()` uses `timeout=5` so a writer that holds the lock is waited for, not reported as a failure.
- `save_transaction` and `undo_transaction` open a write transaction with `BEGIN IMMEDIATE`. Two concurrent saves with the same key serialise on the database lock. The second one reads the stored key and returns a replay.
- Customer names are matched with `lower(name) = lower(?)`. A unique index `ux_customers_name_nocase ON customers(name COLLATE NOCASE)` backs this at the database level. The save code stores the trimmed name as typed, not `.title()` as today (Req 9.8).

### Backend: security (`backend/app/security.py`)

- `cors_origins()` reads `CORS_ORIGINS`, a comma-separated list. The default is an empty list, which means same-origin only. The CORS middleware is added only when the list is not empty, and `allow_credentials=False` (Req 12.1).
- `WriteRateLimiter(limit=60, window_s=60)` keeps a `deque` of timestamps per IP behind a `threading.Lock`. It applies to `POST` and `DELETE` requests (Req 12.2). Empty deques are removed on each check. When the limit is reached it returns 429 with a `Retry-After` header.
- `client_ip(request)` returns the first `X-Forwarded-For` entry only when `TRUST_PROXY_HEADERS` is true. The default is `auto`: true when `VERCEL` is set, false otherwise. Without this, every visitor on Vercel would share one proxy address and one rate bucket.

### Backend: HTTP API

All error responses have the form `{"detail": "<one readable string>"}`.

| Method and path | Request | Success response | Errors |
|---|---|---|---|
| `GET /health` | none | `{status, app, storage_mode}` where `storage_mode` is `persistent` or `ephemeral` | none |
| `GET /api/customers` | none | `[{id, name, phone, balance}]` | 500 |
| `GET /api/transactions?limit=` | none | `[{id, customer_id, customer_name, kind, amount, note, created_at}]` | 500 |
| `GET /api/dashboard` | none | `{total_outstanding, collected_today, credit_today, expenses_today}` | 500 |
| `GET /api/summary` | none | dashboard fields plus `date` and `message` | 500 |
| `POST /api/interpret` | `{text}` with 2 to 500 characters | `200`, `action` is `transaction`, `balance`, `summary`, or `clarify` (see below) | `422` detail string |
| `POST /api/transactions` | `{kind, amount, customer?, note?, idempotency_key?}` | `200 {id, kind, amount, customer, balance, message, created_at, replayed}` | `409` (see Error Handling), `422` |
| `DELETE /api/transactions/{id}` | none | `200 {deleted_id, customer, balance}` | `404`, `409` undo window passed |

`POST /api/interpret` response by `action`:
- `transaction`: `kind`, `amount`, `customer`, `customer_is_new`, `note`, `message`, `requires_confirmation: true`, `transcript`, and when the customer exists `current_balance` and `new_balance`. The Round 2 fields stay.
- `balance`: `customers: [{name, balance}]` in the order the names appear in the text.
- `summary`: the same body as `/api/summary`.
- `clarify`: `message` and `options`. This response uses HTTP 200. In Round 2 it used 422 (see Open Questions).

`POST /api/transactions` validation:
- `kind` is a `Literal["credit", "payment", "expense"]` (Req 9.1).
- `customer` is trimmed. It must be 1 to 60 characters and match `(?:[^\W_]|[ .'-])+` (Req 9.2). Unicode letters and digits pass. Combining marks (Unicode category `M`) are also allowed, so Devanagari vowel signs are not rejected. The implementation checks this with `unicodedata`.
- `note` is at most 200 characters (Req 9.3).
- `expense` with a customer returns 422 (Req 9.4).
- `amount` is greater than 0 and at most 10,000,000, then rounded to 2 decimals with `ROUND_HALF_UP` (Req 9.7).
- `idempotency_key` is optional for compatibility with Round 2 clients. When present it must match `[A-Za-z0-9-]{8,64}`. The new frontend always sends one.

## Data Models

### Existing tables (kept)

```sql
customers(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, phone TEXT DEFAULT '')
transactions(id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id INTEGER REFERENCES customers(id),
             kind TEXT NOT NULL, amount REAL NOT NULL, note TEXT DEFAULT '', created_at TEXT NOT NULL)
```

The `transactions` table does not change. Amounts stay as `REAL` with values rounded to 2 decimals. Balance queries apply `ROUND(…, 2)` in SQL and in Python. Paise as integers would give exact sums, but that needs a data migration of every existing row. This design takes the simpler path and lists paise storage as a later option.

### New objects

```sql
CREATE UNIQUE INDEX IF NOT EXISTS ux_customers_name_nocase ON customers(name COLLATE NOCASE);

CREATE TABLE IF NOT EXISTS idempotency_keys (
  key TEXT PRIMARY KEY,
  payload_hash TEXT NOT NULL,          -- sha256 of canonical JSON of kind, lower(trim(customer)), amount, note
  transaction_id INTEGER,              -- NULL after undo
  saved_at TEXT NOT NULL,              -- ISO 8601 with IST offset
  undone INTEGER NOT NULL DEFAULT 0
);
```

Using a separate table keeps the `transactions` table unchanged, so a later undo can delete the transaction row without losing the record that the key was used.

`ensure_schema` sets `PRAGMA user_version = 2`. Version 1 is the Round 2 schema. The migration runs `CREATE … IF NOT EXISTS` for the two objects above, then sets the version. Existing data is not rewritten.

### Timestamps

New rows are written as `datetime.now(IST).isoformat(timespec="milliseconds")`, which gives a string like `2025-03-14T10:22:05.123+05:30`. Legacy rows from Round 2 have no offset. The code reads a naive value as IST. Date grouping uses `substr(created_at, 1, 10)` for both forms, which is correct because the date is the first ten characters in both forms. "Today" means `datetime.now(IST).date()` (Req 5.6, F-16).

### Idempotency state machine (backend)

```mermaid
stateDiagram-v2
  [*] --> NoKey
  NoKey --> Stored: POST with new key, row inserted
  Stored --> Stored: POST same key and same hash, replayed=true
  Stored --> Conflict409: POST same key, different hash
  Stored --> Undone: DELETE within 30 s
  Undone --> Undone: POST same key, 409 already undone
```

## Frontend Design

### Review flow state machine

The review flow lives in `reviewMachine.js` as a reducer. The App component dispatches events to it, and it never calls `fetch` itself.

```mermaid
stateDiagram-v2
  [*] --> Idle
  Idle --> Interpreting: SUBMIT (text non-empty), VOICE_FINAL
  Reviewing --> Interpreting: SUBMIT (replaces pending draft, Req 6.8)
  Interpreting --> Reviewing: INTERPRET_OK kind=transaction
  Interpreting --> Idle: INTERPRET_OK balance or summary or clarify, INTERPRET_ERR
  Reviewing --> Reviewing: EDIT (fields change, validation recomputed)
  Reviewing --> Idle: CANCEL (message "Cancelled. No changes were made.")
  Reviewing --> Saving: CONFIRM (only when canConfirm)
  Saving --> Saved: SAVE_OK (refresh data, speak result)
  Saving --> Reviewing: SAVE_ERR (keep draft, show reason, same idempotency key)
  Saved --> Idle: UNDO_OK, or window expires after 30 s
```

Rules:
- In `Interpreting` and `Saving`, `SUBMIT`, `CONFIRM`, and `CANCEL` are ignored (Req 10.7, 8.1).
- `VOICE_FINAL` with a session token that is not the current token is dropped (Req 6.9).
- `EDIT` in `Saving` is ignored.
- The reducer stores `draft.idempotencyKey`. The key is created when a draft arrives from the server. It changes only when the user edits a field, or when the server answers 409 or 422. A timeout or 5xx keeps the key, so a second confirm of the same draft is safe (see Error Handling).

### Validation (`validateDraftEdit`)

```js
validateDraftEdit({ kind, amountText, customer }) -> { amount, errors: {amount?, customer?}, canConfirm }
```
- `amountText` must match `^\d+(\.\d{1,2})?$`. The value must be greater than 0 and at most 10,000,000 (Req 7.3).
- `credit` and `payment` need a non-empty trimmed customer (Req 7.4).
- `canConfirm` is true only when there are no errors.

### Projected balance (Req 7.2)

The review card shows `projected = currentBalance ± amount`, where `currentBalance` comes from the customer list loaded for that card. The card loads `GET /api/customers` when a draft opens. The projection is labelled "as of last refresh". The server's returned balance after a save is the authoritative value.

### Voice (`voice.js`)

- `createVoiceSession(onEvent)` returns an object with `start()`, `stop()`, and a numeric `token`. Every callback checks the token before it calls `onEvent`.
- `stop()` calls `abort()`, clears the handlers, and drops results from that token (Req 6.9).
- Error mapping:
  - `no-speech` or an empty final transcript: "I didn't catch that", with a retry control. The command box stays editable (Req 6.4).
  - `not-allowed` or `service-not-allowed`: instructions to allow microphone access, with a pointer to the command box (Req 6.5).
  - `network`: voice needs an internet connection, with a pointer to the command box (Req 6.6).
- If `window.SpeechRecognition` and `window.webkitSpeechRecognition` are both missing, the mic button is disabled and labelled. The label says voice is unavailable and that typing or Wispr Flow dictation into the command box works (Req 6.7).
- Recognition is set to `lang = "en-IN"`, `interimResults = true`, `continuous = false`. The existing settings stay.

### Requests (`api.js`)

```js
requestJson(url, { method, body, headers, idempotencyKey }, { timeoutMs = 10000, retryGet = false })
  -> Promise<data>   // throws ApiError { kind: 'timeout'|'network'|'http'|'shape'|'parse', status, message }
```
- Uses `AbortController`. The timeout is 10 seconds (Req 10.2).
- Retries a GET once, and only after a `network` or `timeout` error (Req 10.3). Saves are never retried (Req 10.4).
- Reads the body as text first, then parses JSON. If parsing fails, `message` is the generic server error text, not the parser error (Req 10.8).
- Each parser (`parseDashboard`, `parseCustomers`, `parseTransactions`, `parseInterpret`, `parseSaveResult`) checks the types it needs. A failed check is a `shape` error. The last valid data stays on screen (Req 10.1).
- Status code mapping for messages: 429 gives a wait message, 5xx gives "Server error. Please try again.", and a `detail` string is shown as is when it exists.

### Status indicator and storage notice

- `loadAll()` requests dashboard, customers, transactions, and health. If all three data requests pass, the top bar shows "Ledger synced". Otherwise it shows "Offline – data may be out of date" in the warning style (Req 10.5, 10.6). Health is not part of that status.
- When `/health` returns `storage_mode: "ephemeral"`, the page shows a persistent notice: "Demo data may reset. This deployment keeps the ledger in temporary storage." (Req 11.3).

### Speech (`speech.js`)

`spokenRupees(amount)`: `paise = Math.round(amount * 100)`. If `paise % 100 === 0`, speak "N rupees". Otherwise speak "N rupees and P paise" (Req 5.10). Every spoken total goes through this function, so the current raw floats are no longer spoken.

### Rendering safety

Customer names, notes, and transcripts are rendered as React text children only. The code does not use HTML injection (Req 12.4). `ErrorBoundary` wraps the main content, so a render error shows a short message and a reload control.

## Key Flows

### Save with exactly-once semantics

```mermaid
sequenceDiagram
  participant U as Shopkeeper
  participant F as Frontend reducer
  participant B as Backend
  participant D as SQLite
  U->>F: Confirm (draft has idempotencyKey K)
  F->>F: state Saving, confirm and submit disabled
  F->>B: POST /api/transactions {…, idempotency_key K}
  B->>D: BEGIN IMMEDIATE, select key K
  alt K not found
    B->>D: insert transaction and key row, COMMIT
    B-->>F: 200 replayed=false
  else K found, same hash, not undone
    B-->>F: 200 stored transaction, replayed=true
  else K found, different hash
    B-->>F: 409 different details
  end
  alt timeout or 5xx
    F->>F: state Reviewing, keep draft and K, show reason
    U->>F: Confirm again
    F->>B: same K, same payload, returns stored row if first attempt committed
  end
```

## Error Handling

| Condition | Backend response | Frontend behaviour |
|---|---|---|
| Request body fails Pydantic validation | 422, `detail` joins each `loc: msg` as one string (Req 9.5) | Shows the string in the message bar |
| Interpreter range error | 422, "Amount must be between ₹0.01 and ₹1,00,00,000." | Shows the message, no draft |
| Clarification | 200, `action: clarify` | Shows the question and options, no draft |
| Expense with customer, bad name, long note | 422 with a readable string | Shows the string, keeps the draft for editing |
| Same key, different payload | 409 "This entry was already saved with different details. Refresh and check the list." | Shows the message. Clears the key so a new draft gets a new key |
| Same key after undo | 409 "This entry was already undone." | Shows the message, clears the draft |
| Undo after 30 s | 409 "The 30-second undo window has passed." | Hides the undo control and shows the message |
| Undo on unknown id | 404 "Transaction not found." | Shows the message, refreshes data |
| Rate limit exceeded | 429 with `Retry-After`, "Too many requests. Wait a minute and try again." | Shows the message. Save stays in Reviewing with the draft kept |
| Unhandled exception | 500, "Something went wrong on the server. Please try again." Full traceback logged on the server only (Req 9.6) | Shows the generic message |
| SQLite locked for more than 5 s | Treated as unhandled: 500, logged | Shows the generic message |
| Browser timeout (10 s) | none | "The server took too long to respond." GET retries once. Save keeps the draft and key (Req 10.2, 8.8) |
| Network failure | none | "Can't reach the ledger. Check your connection." GET retries once |
| Non-JSON body (for example an nginx 502 page) | any | "Server error. Please try again." Raw text is never shown (Req 10.8) |
| Wrong response shape | any | Treated as a failure. The last valid data stays on screen (Req 10.1) |

**Timeout on a save is an unknown outcome.** The server may have stored the entry before the browser timed out. The design handles this in two steps. The first confirm after a timeout reuses the same key, so a second confirm returns the stored row and does not create a duplicate. The message after a timeout tells the user to check the transaction list before confirming again. If the user edits any field, the key is replaced, and that edit cannot be deduplicated against the earlier attempt. This residual risk is in "Open Questions".

## Deployment and Configuration

### Environment variables (`.env.example` lists each one with its default)

| Variable | Default | Used by |
|---|---|---|
| `DATABASE_PATH` | `backend/data/bolhisab.db` when neither Docker nor Vercel is detected. `/tmp/bolhisab.db` when `VERCEL` is set | Backend |
| `CORS_ORIGINS` | empty (same-origin only) | Backend |
| `TRUST_PROXY_HEADERS` | `auto` (true when `VERCEL` is set) | Backend rate limiter |
| `VERCEL` | set by Vercel at runtime | Backend |

Docker Compose sets `DATABASE_PATH=/app/data/bolhisab.db` and `TRUST_PROXY_HEADERS=true`. The nginx config adds `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;` so the rate limiter sees each visitor's address. The backend port in `docker-compose.yml` changes from `ports` to `expose`, so visitors reach the API only through nginx. Otherwise a visitor could send a forged `X-Forwarded-For` header to avoid the limit.

The Dockerfile for the frontend changes `npm install` to `npm ci`, so the build uses the committed `package-lock.json` (Req 13.2).

### Storage modes (Req 11)

- Docker Compose, with `DATABASE_PATH` on a named volume: `persistent`.
- Vercel, with the database under `/tmp`: `ephemeral`. Each serverless instance has its own copy, and copies are discarded when the instance goes idle. The backend reports the mode through `/health`, and the frontend shows the notice.
- Local `uvicorn` without `DATABASE_PATH`: `persistent`, stored in `backend/data/`. The directory is created at schema setup time, not at import time.

Recommended deployment for the finale: Docker Compose on the presenter's laptop, because it persists data and the port is reachable on the local network. Vercel can serve as a backup. It shows the ephemeral notice, and its data may reset.

### Dependencies (Req 13)

- `frontend/package.json`: pin every entry to an exact version, with no `latest`. The versions are the ones resolved at implementation time and recorded in `package-lock.json`. Dependencies become `react`, `react-dom`, `vite`, `@vitejs/plugin-react`, and `lucide-react`. The existing caret range on `lucide-react` is kept because it is a range, not `latest`.
- Frontend development dependencies, all new and listed under `devDependencies`: `vitest`, `@testing-library/react`, `@testing-library/user-event`, `jsdom`, `eslint`, `@eslint/js`, `eslint-plugin-react-hooks`, `globals`, and `fast-check`. `fast-check` is needed only for the frontend properties P17 and P18. If that is rejected, those two properties move to example tables.
- `backend/requirements.txt` and the root `requirements.txt` stay identical and keep their current runtime pins (Req 13.5).
- `backend/requirements-dev.txt` is new and lists `-r requirements.txt`, `pytest`, `hypothesis`, `httpx` (required by FastAPI's `TestClient`), and `ruff`. Runtime files do not change.

### Vite config

`frontend/vite.config.js` enables `@vitejs/plugin-react`. Its dev server proxies `/api` and `/health` to `http://localhost:8000`, so the same relative `fetch` paths work in dev, Docker, and Vercel without CORS.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

Prework covered every acceptance criterion in Requirements 2 to 12. Properties that repeated the same rule were merged in the reflection step. For example, the rules for "credit" and "payment" keyword routing were merged into one kind-classification property, and the two no-fabrication checks were merged into one. Criteria that are one-time UI behaviour, voice error states, layout, or timing with a fixed clock are tested as examples and are not listed here.

### Property 1: Amount round trip

For any amount `a` between 0.01 and 10,000,000 with at most 2 decimals, formatting `a` with Indian digit grouping and interpreting `"<K> credit <formatted a>"`, where K is a known customer, returns a Draft whose `amount` equals `a` exactly.

**Validates: Requirements 2.1, 2.7**

### Property 2: Currency markers and decimals are ignored

For any amount `a` with 0 to 2 decimals and any marker `m` from {`₹`, `rs`, `rs.`, `rupees`} placed before or after the number, interpreting the command with `m` returns the same amount as interpreting it without `m`, and that amount equals `a`.

**Validates: Requirements 2.2, 2.3**

### Property 3: Several amounts never produce a draft

For any transaction command that contains two or more distinct amount tokens, the interpreter returns `Clarify` with those amounts in its options and returns no Draft.

**Validates: Requirements 2.4**

### Property 4: Out-of-range amounts are rejected

For any amount `a` that is less than or equal to 0, or greater than 10,000,000, the interpreter returns `RangeError` and no Draft.

**Validates: Requirements 2.6**

### Property 5: Kind follows keywords and customer presence

For any command that contains keywords from exactly one kind after the customer rule is applied, the Draft's `kind` equals that kind. When a known customer is present, `expense` is never returned. When no customer is present, `credit` and `payment` are never returned.

**Validates: Requirements 3.1, 3.2, 3.3**

### Property 6: Conflicting kinds are never guessed

For any command whose keywords leave two or more candidate kinds after the customer rule, the interpreter returns `Clarify` and no Draft.

**Validates: Requirements 3.4**

### Property 7: Customer matching is whole-word and case-insensitive

For any set of known customer names and any name N in that set, a command that contains N once as a whole word in any letter case resolves to exactly N. A command that contains N only as part of a longer word (for example "Ram" inside "Ramesh") does not resolve to N.

**Validates: Requirements 4.1, 4.2**

### Property 8: No fabricated customer names

For any command, every customer name on the returned Draft or balance result appears in the command as a whole word, compared case-insensitively. The Draft's `customer` is `null` for `expense`.

**Validates: Requirements 4.4, 4.6, 4.7**

### Property 9: Balance query returns the named set with ledger sums

For any ledger with generated transactions and any non-empty subset S of known customers named in a balance command, the result contains exactly the customers in S, ordered by their first appearance in the command, and each balance equals the sum of that customer's credit amounts minus the sum of that customer's payment amounts.

**Validates: Requirements 5.2, 5.3, 5.9**

### Property 10: Ledger invariant holds across save and undo sequences

For any sequence of saves (credit, payment, or expense, with generated customers and amounts) and undos within the window, after every step each customer's stored balance equals the sum of that customer's stored credit amounts minus the sum of that customer's stored payment amounts.

**Validates: Requirements 8.9, 5.9**

### Property 11: Repeated saves with one key store one transaction

For any valid save request and any N ≥ 1, sending that request N times with the same idempotency key stores exactly one transaction, every response carries the same `id`, and only the first response has `replayed=false`. Sending the same key with a different payload stores nothing new and returns 409.

**Validates: Requirements 8.2, 8.3, 8.4**

### Property 12: Amounts are stored rounded to two decimals

For any amount `a` in (0, 10,000,000] with any number of decimals, the stored amount equals `a` rounded half-up to 2 decimal places.

**Validates: Requirements 9.7**

### Property 13: Invalid names and notes are rejected, valid names are trimmed

For any customer string that is empty after trimming, longer than 60 characters, or contains a character outside the allowed set, a save request returns 422 and stores nothing. For any valid string, the stored name equals the trimmed input.

**Validates: Requirements 9.2, 9.8**

### Property 14: Customer names are reused case-insensitively

For any name and any set of case variants of that name, saving a transaction under each variant creates one customer row, and that row keeps the first trimmed spelling.

**Validates: Requirements 9.8, 4.4**

### Property 15: Error bodies are readable strings and never leak internals

For any request that fails validation or triggers an unhandled exception, the response body is JSON with `detail` as a single string, and that string contains no traceback, file path, or SQL text.

**Validates: Requirements 9.5, 9.6**

### Property 16: Spoken amounts round to rupees unless paise are present

For any amount `a` in (0, 10,000,000], `spokenRupees(a)` contains no paise part when `round(a × 100)` is a multiple of 100, and contains a paise part otherwise.

**Validates: Requirements 5.10**

### Property 17: Confirm is enabled exactly when the edited draft is valid

For any edited draft with `kind`, `amountText`, and `customer`, `canConfirm` is true if and only if `amountText` is a number in (0, 10,000,000] with at most 2 decimals and, for `credit` or `payment`, the trimmed customer is non-empty.

**Validates: Requirements 7.3, 7.4**

## Testing Strategy

### Dual approach

- Property tests check the properties above across many generated inputs.
- Example tests check fixed behaviour: the no-result suggestion, the Vercel ephemeral flag, the rate limit boundaries, the undo window at 30 s, and the voice error states.
- Integration tests use a real temporary SQLite file and the real FastAPI app, through `TestClient`.

No ledger, parser, or database behaviour is mocked. The only mocks are the browser `SpeechRecognition` and `speechSynthesis` objects, which jsdom does not provide, and the clock when a test needs to move past the 30-second window.

### Backend: pytest and Hypothesis

Runner: **pytest**. It is the standard Python test runner, with fixtures for a temporary database per test, and it reads `backend/pytest.ini`.

Property library: **Hypothesis**. It is the standard Python property-based testing library. It generates the inputs for properties 1 to 15, shrinks failing examples, and stores them in its example database. Each property runs with `@settings(max_examples=100)` at minimum.

HTTP client: **httpx**, used by FastAPI's `TestClient`.

Lint: **ruff**. It is one tool for lint and import order, and it checks the backend with zero errors (Req 14.6).

Each property test carries a comment in this form:
`# Feature: round3-stabilisation-core-feature, Property N: <property text>`

Test files:
- `tests/test_interpreter_properties.py`: properties 1 to 9, using the pure `interpret` function. No database.
- `tests/test_ledger_properties.py`: properties 10 to 15, using a temporary database.
- `tests/test_api_examples.py`: examples for each route, the 409 and 404 cases, the 422 messages, the rate limiter boundary (60 allowed, the 61st rejected, reset after 60 s with an injected clock), the `/health` storage mode, and the CORS default.
- `tests/test_regressions.py`: one test per P1 finding F-01 to F-08. Each test is written first and must fail against commit `05f83ad` (Req 14.1).

Test isolation: `conftest.py` sets `DATABASE_PATH` to a `tmp_path` file before `app.main` is imported. `ensure_schema` runs lazily on first use, so importing the app does not create a file under `backend/data/`. The developer database is never opened (Req 14.4).

Commands:
- `cd backend && python -m pytest`
- `cd backend && python -m ruff check .`

### Frontend: Vitest and Testing Library

Runner: **Vitest**. It shares the Vite config and needs no second bundler. It is the Vite-native test runner.

Rendering and interaction: **@testing-library/react** and **@testing-library/user-event**, with **jsdom** as the DOM. They test what a user sees and clicks, not component internals.

Property library: **fast-check**, for properties 16 and 17 only.

Frontend test coverage:
- API failure rendering: a 500 with a `detail` string, a 502 with HTML, a body with the wrong shape, and a network error. Each shows a message, keeps the last valid data, and does not blank the page (Req 10.1, 10.8).
- Timeout: fake timers, a request that never resolves. The request is aborted at 10 s and the timeout message appears (Req 10.2). A GET is retried once, and a save is not (Req 10.3, 10.4).
- Duplicate-confirm prevention: two fast clicks on Confirm send exactly one `POST /api/transactions`, and the button is disabled while saving (Req 8.1).
- Voice error states: `no-speech`, `not-allowed`, `network`, and a missing `SpeechRecognition` each produce the required message and keep the command box editable. A stop discards late results (Req 6.4 to 6.9).
- Review card validation: the example table plus property 17.
- Undo control: visible for 30 s after a save, and gone after the window (Req 8.6).

Commands:
- `npm run test` (runs `vitest run`, a single run and not watch mode)
- `npm run lint` (runs `eslint .`)
- `npm run build` (runs `vite build`)

### Lint commands

- Backend: `ruff check .`
- Frontend: `eslint .` with the flat config. It includes `react-hooks` rules, which catch the stale-closure bugs in the current `App.jsx` voice code.

### Manual checks

Req 14.8 requires a layout check at 375, 768, and 1440 pixels. The check is manual and is recorded in the final report. Automated tests do not cover it.

## Delivery Plan (Branch-Based)

1. Confirm the starting point. `main` and `origin/main` are at `05f83ad` (checked with `git log`). The untracked `.kiro/` folder and `thumbnail.jpg` are not part of the code change.
2. Create the branch from that commit: `git switch -c round3-stabilisation`. Untracked files carry over. Do not commit `thumbnail.jpg` unless the user asks.
3. Commit in this order, so each commit has one purpose:
   1. Spec files (`.kiro/specs/round3-stabilisation-core-feature/`).
   2. Failing regression tests for F-01 to F-08, and a note that they fail at `05f83ad`.
   3. Backend: interpreter, store, security modules, validation, error handlers, idempotency, undo.
   4. Frontend: api, voice, review reducer, speech, error boundary, App wiring, Vite config, pinned `package.json`, `package-lock.json`.
   5. Deployment: Dockerfile `npm ci`, nginx header, compose `expose`, `.env.example`.
   6. `ROUND3_REPORT.md` with the command results.
4. Verify the regression tests fail on the old code. Create a separate worktree with `git worktree add ../bolhisab-r2 05f83ad`, copy only the new test files into it, and run pytest there. Record the failing tests in the report.
5. Push only the branch: `git push -u origin round3-stabilisation`. Do not push `main`, and do not force-push.
6. Merging into `main` happens only when the user asks.

## Open Questions and Requirement Conflicts

No requirement has been changed. These items need a decision from the user.

1. **"owes" is in both lists.** Req 3.1 lists `owes` as a credit keyword, and Req 3.6 lists it as a balance keyword. This design uses the amount to decide: "Ramesh owes 500" is a credit, and "How much does Ramesh owe" is a balance query. Confirm this rule.
2. **Clarification status code changes.** Round 2 returned 422 for a clarification. This design returns 200 with `action: clarify`, because a clarification is a valid answer and not an error. Req 1.4 asks for backward-compatible fields. The field names are kept, but the status code changes. Confirm this.
3. **Idempotency key reused with different details.** Req 8.3 covers only a repeated key with the same request. This design returns 409 for a different payload with the same key. Confirm this.
4. **Undo window enforced on the server.** Req 8.7 gives the window only as a frontend concept. This design also rejects undo after 30 s on the server, using the stored `created_at`. Confirm this.
5. **Rate limit scope.** Req 12.2 names `POST`. This design also counts `DELETE` (undo). Each serverless instance on Vercel keeps its own counter, so the 60-per-minute limit applies per instance, not across the whole deployment. Req 12.2 wording allows this, but it is weaker than a shared limit. A shared limit needs a store such as Redis, which is a new dependency and is not in scope.
6. **Timestamps from Round 2.** Req 5.7 requires an IST offset. Round 2 rows have no offset. This design leaves them unchanged and reads them as IST. The Round 2 server time was local to whichever machine ran it. If Round 2 ran on Docker (UTC), some old rows are 5.5 hours off. Confirm whether that matters for the demo data.
7. **Comma ambiguity.** Input such as `500,200` could mean five hundred thousand two hundred under Indian grouping, or two numbers. This design reads it as one grouped number, which can give a wrong amount if the speaker meant two numbers. The prework does not resolve this. The clarification for multiple amounts covers only spaced numbers.
8. **Name characters.** Req 9.2 says "letters". This design also accepts Unicode combining marks, so names in Devanagari with vowel signs are not rejected. Confirm this is intended.
9. **Lost idempotency after a timeout.** If a save times out and the user edits the draft before confirming again, the new key cannot match the earlier attempt. A full fix needs a server-side draft ID. This is listed as a residual risk for the final report.
10. **Paise storage.** Amounts stay as `REAL` in this design. Integer paise would make the ledger invariant exact by construction. The change needs a data migration, so it is a next step, not part of this spec.

## Summary of Design Decisions

The design keeps FastAPI, SQLite, Vite, and React, and adds no AI component. The parser moves into a pure module that takes the customer names as input. This lets property tests run without a database, and it removes the hardcoded name list that caused F-03 and F-04. Saves carry a client idempotency key that is stored in a separate table, so a retry after a timeout returns the original row, and an undo records that the key was used. The review flow is a reducer with explicit states, so duplicate clicks, stale voice results, and failed saves are handled by the transition rules, not by timing. The UI reads only data that passed a shape check. Rate limiting and CORS are configured through environment variables. The storage warning comes from `/health`, so Docker and Vercel report their own state. Delivery stays on a `round3-stabilisation` branch created from `05f83ad`, with `main` untouched. The new dependencies are test runners and lint tools, listed in development files. Two open items need the user's decision before implementation: the "owes" rule and whether the clarify status code may change.
