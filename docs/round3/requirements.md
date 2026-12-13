# Requirements Document

## Introduction

BolHisab is an existing Round 2 submission for the Scaler x Wispr Flow AI Hackathon. It is a voice-first customer ledger (udhaar / credit book) for small Indian shopkeepers. This spec prepares the project for the Round 3 in-person Grand Finale. It covers stabilising the current code and improving the single most important user-facing feature. The core concept and the current stack stay the same. Nothing gets rebuilt from scratch.

### Verified current architecture

I verified this architecture by reading the code and running the parser locally. I did not rely on the README alone.

- **Backend**: one FastAPI module, `backend/app/main.py` (fastapi 0.115.12, uvicorn 0.34.0, pydantic 2.10.6). The module creates its SQLite tables and seeds 5 customers and 7 transactions at import time. Endpoints: `GET /health`, `GET /api/customers`, `GET /api/transactions?limit=`, `GET /api/dashboard`, `GET /api/summary`, `POST /api/interpret`, `POST /api/transactions`.
- **Command interpretation**: deterministic regex and keyword matching in `interpret_command()`. The project has **no LLM, no AI provider, no API keys, and no Wispr Flow SDK**. The customer names used for matching are a hardcoded list (`Ramesh, Suresh, Priya, Anita, Kiran`). The helper `find_customer()` reads names from the database but nothing calls it.
- **Voice**: the browser Web Speech API (`SpeechRecognition` / `webkitSpeechRecognition`, `lang="en-IN"`, interim results on, not continuous) handles input. `speechSynthesis` handles spoken replies, which the user can mute. The only Wispr Flow integration is indirect: the text command box is a standard `<input>`, so Wispr Flow desktop dictation can type into it.
- **Frontend**: Vite + React in one component file, `frontend/src/App.jsx`, plus `style.css`. The only icon library is `lucide-react`. The project has no `vite.config.js`, so `@vitejs/plugin-react` is installed but unused, and esbuild's default JSX transform handles JSX. React, Vite, and the plugin are pinned to `"latest"`. The project has no lockfile.
- **Deployment**: (a) Docker Compose: backend on port 8000 with a named volume holding SQLite, and an nginx frontend on port 3000 that proxies `/api/` and `/health`. (b) Vercel: `api/index.py` wraps the FastAPI app with a path-rewrite middleware, and `vercel.json` routes `/api/*` and `/health` to it. On Vercel the database path is `/tmp/bolhisab.db`.
- **Quality tooling**: the project has no automated tests, no lint configuration, and no type checking.
- **Git**: one branch, `main` (tracking `origin/main`), with 3 commits. The Round 2 submission is commit `05f83ad`.

### Audit findings (verified)

Priority meanings: **P0** means a crash or data-loss risk in the live demo. **P1** means wrong financial data, a hidden failure, or a likely demo breakage. **P2** means a robustness or security gap with limited impact. **P3** means polish.

No verified issue reaches P0. A stack upgrade or bad dependency resolution could create one (see F-12). All P1 findings are in scope for fixing. P2 findings are in scope where a requirement below covers them.

| ID | Priority | Area | Verified finding |
|----|----------|------|------------------|
| F-01 | P1 | Parser / data correctness | The amount regex stops at commas. Running `"Ramesh credit 1,500"` produced amount `1.0`. |
| F-02 | P1 | Parser / data correctness | Expense keywords are checked before credit keywords. Running `"Ramesh bought 500 on credit"` produced a shop **expense** with no customer. |
| F-03 | P1 | Parser / data correctness | Customer matching uses a hardcoded list instead of the database. Customers created later can never be matched by voice, so `"Mohan credit 300"` fails. |
| F-04 | P1 | Parser / fabrication | When the command names more than one customer, the parser silently picks the first name in hardcoded list order. Running `"Kiran credit 200 Suresh"` chose Suresh. |
| F-05 | P1 | Frontend resilience | `load()` never checks `response.ok`. If an endpoint returns an error object, `customers` becomes a non-array, and calling `customers.filter` in render crashes the page to a blank screen. |
| F-06 | P1 | Hidden failure | The top bar always shows "Ledger synced", including after `load()` has failed. |
| F-07 | P1 | Duplicate submissions | The confirm button relies on asynchronous `busy` state, so a fast double click can send two `POST /api/transactions` requests. The backend has no idempotency check. |
| F-08 | P1 | Deployment / persistence | On Vercel, SQLite sits in `/tmp`, which is per-instance and temporary. Saved transactions can disappear or differ between requests. The UI gives no indication of this. |
| F-09 | P2 | Parser | `"How much does Ramesh owe"` is classified as the daily summary, because the summary check runs first and the text contains "how much" with no digit. |
| F-10 | P2 | Balance query | The frontend resolves balance queries with a substring match against a customer list that may be stale. The backend never resolves balance queries itself. |
| F-11 | P2 | Error handling | Pydantic 422 responses return `detail` as an array, which the frontend displays as `[object Object]`. A non-JSON error body makes `response.json()` throw a parser error, and that raw text reaches the user. |
| F-12 | P2 | Dependencies / build | Frontend dependencies use `"latest"` with no lockfile, so builds are not reproducible. The React plugin is installed but not configured. |
| F-13 | P2 | Request validation | `TransactionCreate.customer` and `note` have no length limits. `kind` is a free string checked by hand. `POST /api/transactions` auto-creates a customer from any unvalidated name. |
| F-14 | P2 | Network | No frontend fetch has a timeout or a retry, so a hung backend leaves the UI in "Working…" indefinitely. |
| F-15 | P2 | Security | CORS allows `*` with `allow_credentials=True`. There is no rate limiting on the public Vercel deployment. There is no authentication, which is acceptable for a prototype if documented. |
| F-16 | P2 | Time handling | The backend uses `datetime.now()` with no time zone. On Vercel, which runs in UTC, "today" totals are wrong for 00:00–05:30 IST, and displayed times are shifted. |
| F-17 | P2 | Resource leak | `with sqlite3.connect(...) as conn` commits but never closes the connection, so every request leaks one connection. |
| F-18 | P2 | Voice UX | A final voice transcript is sent for interpretation immediately, with no chance to correct it. Only English (`en-IN`) recognition is supported, and Hinglish words like "jama" and "diya" are not understood. |
| F-19 | P2 | Input handling | The Enter key on the command box calls `prepare()` even while a request is in flight. |
| F-20 | P3 | Parser | Expense notes keep the amount and leftover words. `"Record 250 expense for vegetables"` produced the note `"250  for vegetables"`. |
| F-21 | P3 | UX | The draft card shows the label "AMOUNT" in the customer column for expenses. Spoken summaries read raw floats. |
| F-22 | P3 | Config | Running the backend locally without `DATABASE_PATH` creates `/app/data` relative to the drive root. |

The "AI/LLM failure", "rate limit", and "prompt/output validation" audit categories apply here as the **interpreter output contract**. The project calls no LLM, so the requirements treat the deterministic interpreter as the component whose output must be validated and must never be fabricated.

### Selected core feature: Voice-to-Ledger Transaction Flow

**What it does now.** The shopkeeper taps the mic or types a command. The browser transcribes it and `POST /api/interpret` returns a draft. A review card shows the draft, the shopkeeper confirms, the transaction is saved, and the app speaks the new balance.

**What is weak.** The parser produces wrong amounts (F-01) and wrong transaction types (F-02). It guesses customers silently (F-04) and ignores new customers (F-03). The shopkeeper cannot correct the transcript or the draft before saving. Confirming twice creates a duplicate entry (F-07). A failure can blank the screen (F-05) or hide behind "Ledger synced" (F-06). Once something is saved, it cannot be undone.

**Improved experience.** The shopkeeper speaks once and sees exactly what was heard. The draft shows only values the shopkeeper actually said. The shopkeeper can fix the customer, amount, or type in place with one tap or by typing. The app handles unclear or ambiguous input by asking instead of guessing. A confirm saves exactly once. The app speaks the result and offers an undo for the last entry. Every loading, empty, error, and offline state is visible on desktop and mobile. Typing, including Wispr Flow dictation into the text box, stays a full alternative to voice.

**Why it matters.** This flow is the product. It replaces the paper khata, it is what judges will try live, and it is the only place where a wrong number causes real harm to a shopkeeper. Making it accurate, correctable, and honest about failures turns a scripted demo into one that survives unscripted input from judges. That is the main competitive gain for the finale.

## Glossary

- **BolHisab**: The whole application covered by this spec: backend, frontend, and deployment configuration.
- **Backend**: The FastAPI application in `backend/app/main.py`, served by uvicorn (Docker) or by `api/index.py` (Vercel).
- **Frontend**: The React single-page application in `frontend/src`.
- **Interpreter**: The backend component that turns a command text into a Draft or a query result (`interpret_command` and the `POST /api/interpret` endpoint).
- **Command_Text**: A plain-text command typed by the user, dictated into the text box, or produced by Voice_Input.
- **Voice_Input**: The Frontend component that captures speech through the browser Web Speech API and produces a Transcript.
- **Transcript**: The final text that Voice_Input recognised from one listening session.
- **Draft**: A proposed, unsaved transaction with kind, amount, optional customer, and note, returned by the Interpreter for user review.
- **Review_Card**: The Frontend panel that shows a Draft and lets the user edit, confirm, or cancel it.
- **Ledger**: The SQLite-backed store of customers and transactions managed by the Backend.
- **Transaction_Kind**: One of `credit` (customer owes more), `payment` (customer paid), or `expense` (shop spending with no customer).
- **Known_Customer**: A customer whose name exists in the Ledger customers table at the time of interpretation.
- **Idempotency_Key**: A unique client-generated identifier sent with a save request so the Backend stores the transaction at most once.
- **Status_Indicator**: The Frontend element in the top bar that reports the Ledger connection state.
- **Ephemeral_Storage_Mode**: A Backend state in which the Ledger database file sits on temporary per-instance storage (the Vercel `/tmp` path).
- **Business_Timezone**: The time zone used for "today" calculations and timestamps, Asia/Kolkata (IST).
- **Request_Timeout**: The maximum time the Frontend waits for one Backend response, 10 seconds.
- **Undo_Window**: The period after a successful save during which the user can reverse that save, 30 seconds.
- **Round3_Branch**: The Git branch named `round3-stabilisation`, created from commit `05f83ad`, on which all work for this spec is committed.
- **Final_Report**: The Markdown document `ROUND3_REPORT.md` at the repository root that describes the work done under this spec.

## Requirements

### Requirement 1: Preserve Round 2 history

**User Story:** As a hackathon participant, I want all Round 3 work on a separate branch, so that the Round 2 submission stays intact and reviewable.

#### Acceptance Criteria

1. THE BolHisab repository SHALL contain the Round3_Branch created from commit `05f83ad`.
2. THE BolHisab repository SHALL record every change made under this spec as commits on the Round3_Branch.
3. WHILE work under this spec is in progress, THE BolHisab repository SHALL keep the `main` branch and `origin/main` at commit `05f83ad`.
4. THE BolHisab application SHALL keep every Round 2 endpoint path listed in the README (`/health`, `/api/dashboard`, `/api/customers`, `/api/transactions`, `/api/interpret`, `/api/summary`) available with backward-compatible response fields.

### Requirement 2: Correct amount extraction

**User Story:** As a shopkeeper, I want the amount I say to be recorded exactly, so that my ledger shows the right money.

#### Acceptance Criteria

1. WHEN a Command_Text contains an amount written with Indian or international digit grouping (for example `1,500` or `1,50,000`), THE Interpreter SHALL extract the full numeric value.
2. WHEN a Command_Text contains an amount prefixed by `₹`, `rs`, `rs.`, or `rupees`, or followed by `rupees` or `rs`, THE Interpreter SHALL extract the numeric value without the currency marker.
3. WHEN a Command_Text contains an amount with up to 2 decimal places, THE Interpreter SHALL extract the value to 2 decimal places.
4. IF a Command_Text for a transaction contains more than one candidate amount, THEN THE Interpreter SHALL return a clarification response that lists the candidate amounts and SHALL return no Draft.
5. IF a Command_Text for a transaction contains no amount, THEN THE Interpreter SHALL return a clarification response that asks for the amount.
6. IF an extracted amount is 0 or greater than 10,000,000, THEN THE Interpreter SHALL return a validation error stating the allowed range.
7. FOR ALL amounts between 0.01 and 10,000,000 with up to 2 decimals, formatting the amount with Indian digit grouping and then interpreting `"<Known_Customer> credit <formatted amount>"` SHALL produce a Draft whose amount equals the original amount (round-trip property).

### Requirement 3: Correct transaction kind classification

**User Story:** As a shopkeeper, I want the app to understand whether I gave credit, received money, or spent money, so that balances move in the right direction.

#### Acceptance Criteria

1. WHEN a Command_Text names a Known_Customer and contains a credit keyword (`credit`, `udhaar`, `udhar`, `owes`, `sold`, `bought`, `took`, `liya`), THE Interpreter SHALL classify the Draft as `credit` for that customer.
2. WHEN a Command_Text names a Known_Customer and contains a payment keyword (`paid`, `payment`, `received`, `collected`, `gave`, `jama`, `diya`), THE Interpreter SHALL classify the Draft as `payment` for that customer.
3. WHEN a Command_Text names no customer and contains an expense keyword (`expense`, `spent`, `purchase`, `stock`, `bought`, `kharcha`), THE Interpreter SHALL classify the Draft as `expense` with no customer.
4. IF a Command_Text contains keywords from more than one Transaction_Kind and the Interpreter cannot resolve a single kind using criteria 1 to 3, THEN THE Interpreter SHALL return a clarification response that asks the user to choose the kind and SHALL return no Draft.
5. IF a Command_Text contains an amount and no recognised kind keyword, THEN THE Interpreter SHALL return a clarification response that lists example commands.
6. WHEN a Command_Text asks for a balance using `balance`, `owe`, `owes`, `outstanding`, or `how much does <name> owe`, THE Interpreter SHALL classify the request as a balance query.
7. WHEN a Command_Text asks for a summary using `summary`, `today's report`, or `sales report` and contains no customer name, THE Interpreter SHALL classify the request as a summary query.

### Requirement 4: Database-backed, non-fabricated customer matching

**User Story:** As a shopkeeper, I want the app to recognise any customer in my ledger and never guess, so that money goes on the right person's account.

#### Acceptance Criteria

1. WHEN the Interpreter resolves a customer name, THE Interpreter SHALL match against the names of all Known_Customers at the time of the request.
2. WHEN a Command_Text matches exactly one Known_Customer as a whole word, case-insensitively, THE Interpreter SHALL set that customer on the Draft.
3. IF a Command_Text classified as a credit or payment matches more than one Known_Customer, THEN THE Interpreter SHALL return a clarification response that lists the matched customers and SHALL return no Draft. Balance queries that match more than one Known_Customer follow Requirement 5 instead.
4. IF a Command_Text for a credit or payment names a person who is not a Known_Customer, THEN THE Interpreter SHALL return a Draft marked as a new customer, using the name the user said.
5. WHILE a Draft is marked as a new customer, THE Review_Card SHALL display a "New customer" label next to the customer name.
6. THE Interpreter SHALL populate Draft fields only with values present in the Command_Text or read from the Ledger.
7. FOR ALL Command_Texts, every customer name on a returned Draft or balance query result SHALL appear in the Command_Text as a whole word, case-insensitively (no-fabrication property).

### Requirement 5: Server-side balance and summary queries

**User Story:** As a shopkeeper, I want balance and summary answers to come straight from the ledger, so that the spoken answer is always current.

#### Acceptance Criteria

1. WHEN the Interpreter classifies a request as a balance query for exactly one Known_Customer, THE Backend SHALL return that customer's name and current balance computed from the Ledger in the same response.
2. WHEN the Interpreter classifies a request as a balance query that names more than one Known_Customer, THE Backend SHALL return the name and current balance, computed from the Ledger, of every named Known_Customer in a single response.
3. WHEN the Backend returns a balance query result for more than one Known_Customer, THE Backend SHALL list the customers in the order their names first appear in the Command_Text.
4. WHEN the Frontend receives a balance query result for more than one Known_Customer, THE Frontend SHALL display and speak each customer's name with that customer's balance.
5. IF a balance query names no Known_Customer, THEN THE Backend SHALL return a clarification response that asks for the customer name.
6. WHEN the Interpreter classifies a request as a summary query, THE Backend SHALL return today's collections, new credit, expenses, and total outstanding computed for the current date in Business_Timezone.
7. THE Backend SHALL store transaction timestamps as ISO 8601 strings that include the Business_Timezone offset.
8. THE Frontend SHALL display transaction times in Business_Timezone.
9. FOR ALL balance queries that name one or more Known_Customers, the Backend result SHALL contain exactly the set of named Known_Customers, and each returned balance SHALL equal the sum of that customer's credit amounts minus the sum of that customer's payment amounts in the Ledger (balance query property).
10. WHEN the Frontend speaks a monetary amount, THE Frontend SHALL speak the amount rounded to whole rupees, or with paise only when the paise value is non-zero.

### Requirement 6: Visible and correctable voice input

**User Story:** As a shopkeeper, I want to see what the app heard and fix it before anything happens, so that a misheard word does not become a wrong entry.

#### Acceptance Criteria

1. WHILE Voice_Input is listening, THE Frontend SHALL show a listening state on the mic control and display interim recognised text in the command box.
2. WHEN Voice_Input produces a non-empty Transcript, THE Frontend SHALL place the Transcript in the command box and send the Transcript to the Interpreter.
3. WHEN the Interpreter returns a Draft for a Transcript, THE Review_Card SHALL display the Transcript text labelled "You said".
4. IF Voice_Input ends with an empty Transcript or a `no-speech` error, THEN THE Frontend SHALL display "I didn't catch that" with a retry control and SHALL keep the command box editable.
5. IF Voice_Input reports a `not-allowed` or `service-not-allowed` error, THEN THE Frontend SHALL display instructions to allow microphone access and SHALL direct the user to the command box.
6. IF Voice_Input reports a `network` error, THEN THE Frontend SHALL display a message that voice recognition needs an internet connection and SHALL direct the user to the command box.
7. WHERE the browser provides no SpeechRecognition interface, THE Frontend SHALL show the mic control in a disabled state with a label stating that voice is unavailable and that typing or Wispr Flow dictation into the command box works.
8. WHEN the user edits the command box after a Transcript is received and submits the command box, THE Frontend SHALL send the edited text to the Interpreter and SHALL replace any pending Draft.
9. WHEN the user stops listening, THE Frontend SHALL abort the active recognition session and SHALL discard results that arrive from that session.

### Requirement 7: Editable review before saving

**User Story:** As a shopkeeper, I want to fix the customer, amount, or type on the review card, so that I don't have to repeat the whole command.

#### Acceptance Criteria

1. WHILE a Draft is pending, THE Review_Card SHALL provide editable controls for Transaction_Kind, amount, customer (for credit and payment), and note.
2. WHEN the user changes the amount, customer, or Transaction_Kind on the Review_Card, THE Review_Card SHALL recompute and display the resulting balance for the selected Known_Customer.
3. IF an edited amount is empty, non-numeric, 0 or less, or greater than 10,000,000, THEN THE Review_Card SHALL display an inline validation message and SHALL disable the confirm control.
4. IF the edited Transaction_Kind is credit or payment and the customer field is empty, THEN THE Review_Card SHALL display an inline validation message and SHALL disable the confirm control.
5. WHEN the user selects cancel on the Review_Card, THE Frontend SHALL discard the Draft, leave the Ledger unchanged, and display "Cancelled. No changes were made."
6. THE Review_Card SHALL label the customer column "CUSTOMER" for credit and payment Drafts and "TYPE" for expense Drafts.
7. WHERE the viewport width is 375 pixels or more, THE Review_Card SHALL display all fields and the confirm and cancel controls without horizontal scrolling.

### Requirement 8: Exactly-once save and undo

**User Story:** As a shopkeeper, I want one confirm to create exactly one entry and a quick way to undo a mistake, so that my ledger stays accurate.

#### Acceptance Criteria

1. WHEN the user confirms a Draft, THE Frontend SHALL disable the confirm control and the command submit control before sending the save request.
2. WHEN the user confirms a Draft, THE Frontend SHALL send an Idempotency_Key with the save request.
3. WHEN the Backend receives a save request with an Idempotency_Key that it has already stored, THE Backend SHALL return the previously stored transaction and SHALL create no new transaction.
4. FOR ALL valid save requests, sending the same request with the same Idempotency_Key N times (N ≥ 1) SHALL result in exactly one stored transaction (idempotence property).
5. WHEN a save succeeds, THE Frontend SHALL clear the Draft, refresh the dashboard, customer, and transaction data, and display and speak the saved result, including the customer's new balance for credit and payment.
6. WHEN a save succeeds, THE Frontend SHALL display an undo control for the Undo_Window.
7. WHEN the user selects undo within the Undo_Window, THE Backend SHALL delete the saved transaction and THE Frontend SHALL display the restored balance.
8. IF a save request fails, THEN THE Frontend SHALL keep the Draft on the Review_Card, display the failure reason, and re-enable the confirm control.
9. FOR ALL sequences of save operations, each Known_Customer balance SHALL equal the sum of that customer's credit amounts minus the sum of that customer's payment amounts (ledger invariant).

### Requirement 9: Request and input validation at the API boundary

**User Story:** As a maintainer, I want the API to reject malformed input clearly, so that bad data never reaches the ledger.

#### Acceptance Criteria

1. THE Backend SHALL accept only `credit`, `payment`, or `expense` as the Transaction_Kind on a save request.
2. IF a save request contains a customer name that is empty after trimming, longer than 60 characters, or made of characters other than letters, digits, spaces, `.`, `'`, and `-`, THEN THE Backend SHALL reject the request with HTTP 422 and a readable message.
3. IF a save request contains a note longer than 200 characters, THEN THE Backend SHALL reject the request with HTTP 422 and a readable message.
4. IF a save request has kind `expense` and includes a customer, THEN THE Backend SHALL reject the request with HTTP 422 and a readable message.
5. WHEN the Backend returns a validation error, THE Backend SHALL return a JSON body whose `detail` field is a single human-readable string.
6. IF an unhandled exception occurs, THEN THE Backend SHALL log the exception server-side and return HTTP 500 with a generic message that contains no stack trace, file path, or SQL text.
7. THE Backend SHALL store amounts rounded to 2 decimal places.
8. WHEN the Backend creates a new customer from a save request, THE Backend SHALL store the trimmed name and SHALL reuse an existing customer whose name matches case-insensitively.

### Requirement 10: Frontend resilience to API failures

**User Story:** As a shopkeeper, I want the app to keep working and tell me the truth when the server has trouble, so that I'm never misled about my ledger.

#### Acceptance Criteria

1. IF any dashboard, customer, or transaction request fails, times out, or returns a body of the wrong shape, THEN THE Frontend SHALL keep the last valid data, render without crashing, and display an error message with a retry control.
2. THE Frontend SHALL abort any Backend request that exceeds the Request_Timeout and SHALL report a timeout message to the user.
3. WHEN a read-only GET request fails because of a network error or timeout, THE Frontend SHALL retry the request once before reporting the failure.
4. THE Frontend SHALL send each save request at most once per user confirmation, with no automatic retry.
5. WHILE the most recent data load succeeded, THE Status_Indicator SHALL display "Ledger synced".
6. IF the most recent data load failed, THEN THE Status_Indicator SHALL display "Offline – data may be out of date" in a warning style.
7. WHILE an interpret or save request is in flight, THE Frontend SHALL show a loading state and SHALL ignore Enter-key and button submissions of the command box.
8. IF a Backend response body is not valid JSON, THEN THE Frontend SHALL display a generic server error message instead of the parser error text.
9. WHILE the Ledger has no customers or no transactions, THE Frontend SHALL display an empty state with an example voice command.

### Requirement 11: Deployment honesty and persistence

**User Story:** As a demo presenter, I want to know whether saved data will persist, so that I pick the right deployment for the live finale.

#### Acceptance Criteria

1. WHEN the Backend starts with its database path under `/tmp` on Vercel, THE Backend SHALL enter Ephemeral_Storage_Mode.
2. THE Backend SHALL report the storage mode (`persistent` or `ephemeral`) in the `GET /health` response.
3. WHILE the Backend is in Ephemeral_Storage_Mode, THE Frontend SHALL display a persistent notice stating that demo data may reset.
4. WHEN the Backend starts without a `DATABASE_PATH` environment variable outside Docker and Vercel, THE Backend SHALL create the database in a `data` directory inside the backend project folder.
5. THE Backend SHALL close every database connection at the end of the request that opened the connection.
6. THE BolHisab repository SHALL document every supported environment variable with its default value in `.env.example`.

### Requirement 12: Security hardening

**User Story:** As a maintainer, I want the public deployment hardened against basic abuse, so that judges or strangers cannot break the demo.

#### Acceptance Criteria

1. THE Backend SHALL read allowed CORS origins from an environment variable, with a default of same-origin only, and SHALL set `allow_credentials` to false.
2. IF a single client IP sends more than 60 write requests (`POST`) within 60 seconds, THEN THE Backend SHALL reject further write requests from that IP with HTTP 429 until the 60-second window resets.
3. THE BolHisab repository SHALL contain no API keys, tokens, or secrets in source files, configuration files, or the frontend bundle.
4. THE Frontend SHALL render all user-provided text (customer names, notes, transcripts) as React text content without raw HTML injection.
5. THE Backend SHALL use parameterised SQL for every query that includes user-provided values.

### Requirement 13: Reproducible build and dependency hygiene

**User Story:** As a maintainer, I want builds to be reproducible, so that the finale deployment builds the same way as my tested build.

#### Acceptance Criteria

1. THE Frontend `package.json` SHALL pin every dependency to a specific version range, with no `latest` specifiers.
2. THE Frontend SHALL include a committed `package-lock.json` generated from the pinned versions.
3. THE Frontend SHALL include a `vite.config.js` that enables the `@vitejs/plugin-react` plugin.
4. WHEN `npm run build` runs in the Frontend directory, THE Frontend build SHALL complete with exit code 0.
5. THE Backend SHALL keep `backend/requirements.txt` and the root `requirements.txt` identical in their runtime dependency lists.
6. THE BolHisab repository SHALL add only test and lint dependencies as new dependencies, each listed in a development-only dependency section or file.

### Requirement 14: Automated tests and regression checks

**User Story:** As a maintainer, I want automated tests for the fixed defects and the enhanced flow, so that regressions are caught before the finale.

#### Acceptance Criteria

1. THE Backend SHALL include a pytest suite that covers every P1 finding F-01 to F-08 that is fixed in code, with at least one test per finding that fails against commit `05f83ad` behaviour.
2. THE Backend test suite SHALL include property-based tests for the amount round-trip property (Requirement 2.7), the no-fabrication property (Requirement 4.7), the idempotence property (Requirement 8.4), the ledger invariant (Requirement 8.9), and the balance query property (Requirement 5.9).
3. THE Backend test suite SHALL include tests for empty text, text over 500 characters, missing amounts, transactions that name more than one customer, balance queries that name more than one customer, invalid kinds, and oversized names and notes.
4. THE Backend test suite SHALL run against an isolated temporary database and leave the developer database unchanged.
5. THE Frontend SHALL include automated tests for API failure rendering, timeout handling, duplicate-confirm prevention, voice error states, and Review_Card validation.
6. THE BolHisab repository SHALL provide a lint command for the Frontend and the Backend that completes with zero errors.
7. WHEN the Round3_Branch is ready for the finale, THE BolHisab repository SHALL have passing results for the production build, the Backend tests, the Frontend tests, and the lint commands.
8. THE Final_Report SHALL record a manual layout check of the main screen and the Review_Card at viewport widths of 375, 768, and 1440 pixels.

### Requirement 15: Final report

**User Story:** As a hackathon participant, I want a clear report of what changed, so that I can explain the work to judges and plan next steps.

#### Acceptance Criteria

1. THE Final_Report SHALL describe the verified architecture, including the absence of an LLM and the actual voice integration.
2. THE Final_Report SHALL list every audit finding with its ID, priority, status (fixed, deferred, or accepted), and the commit or file that addressed it.
3. THE Final_Report SHALL describe the Voice-to-Ledger Transaction Flow with a before-and-after comparison of steps, states, and handled edge cases.
4. THE Final_Report SHALL list every file added, modified, or deleted on the Round3_Branch.
5. THE Final_Report SHALL include the command output summary (pass count, fail count, exit code) from the actual runs of the build, test, and lint commands.
6. THE Final_Report SHALL list remaining limitations, including browser support for voice, English-only recognition, absence of authentication, and Ephemeral_Storage_Mode on Vercel.
7. THE Final_Report SHALL list every environment variable and deployment configuration change, with the recommended deployment for the live finale.
8. THE Final_Report SHALL list recommended next steps ranked by priority.
