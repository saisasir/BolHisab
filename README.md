# BolHisab — Multilingual Voice-First Kirana Store Ledger & POS

BolHisab is a voice-first business ledger, inventory, and POS billing platform for Indian kirana shops:

- **Phase 1 & 1.1:** Modular FastAPI + SQLAlchemy 2.0 + Alembic backend (`owner` / `manager` / `cashier` RBAC, JWT session revocation, multi-store isolation, integer-paise financial storage, 11-locale i18n foundation with 3 independent language settings).
- **Phase 2 & 2.1:** Customer directory, duplicate confirmation, store-scoped voice aliases, household & family accounts with purchaser/payer permissions, and integer-paise opening/running/closing statements with advance credit tracking.
- **Phase 3 & 3.1:** Product catalogue, hierarchical categories, store-scoped units with explicit per-product conversions, append-only milli-unit `stock_movements` ledger, multi-item `stock_arrivals` (GRN) with idempotency & atomic reversal, low-stock/out-of-stock alerts, and voice inventory drafts.
- **Phase 4:** Full-featured **POS Billing & Sales Management** (`sales`, `sale_items`, `payments`, `sale_refunds`), split Cash/UPI/Card + Credit checkout, household attribution, owner/manager discounts & owner-only price overrides, the five-field credit accounting model, full-sale reversal (**Outcome A** advance retention vs **Outcome B** collection refund), operator-controlled refund lifecycle (`pending` -> `processed` / `failed` / `cancelled`), paired return-condition stock movements (`resalable`, `damaged`, `expired`, `sample`), printable receipts, and text-based voice `sale_draft` review confirmation.

## Run with Docker

```bash
docker compose up --build
```

Open http://localhost:3000

- Frontend: port 3000
- API: port 8000 (internal to compose network; proxied via Nginx)
- SQLite database persists in the `bolhisab_data` Docker volume (WAL mode + foreign keys enabled).

## Local Development

### Backend

```bash
cd backend
pip install -r requirements-dev.txt
alembic upgrade head   # upgrades cleanly through 0005_phase4_pos_billing
uvicorn app.main:app --reload --port 8000
```

### Frontend (Node >= 22.24.0; v24.15.0 LTS verified)

> Note: `vite 8` / `vitest 5` / `undici` use `node:util.styleText` and `zlib.createZstdDecompress`, which fail on Node `v20.9.0`, `v20.19.6`, and `v22.12.0` on Windows. Verified working on Node `v22.24.0` and `v24.15.0` via `nvm`.

```bash
cd frontend
npm ci
npm run dev
```

## POS Billing, Credit & Refund Accounting Rules

- **Payment vs Credit Separation:**
  - Actual money collected uses `payments` (`cash`, `upi`, `card` only) classified as `payment_type`: `initial` (checkout), `collection` (subsequent credit collection), or negative `refund_audit` (completed refund).
  - Unpaid bill balance (`original_credit_paise`) is recorded in `customers` / `transactions` / `ledger_entries` via `ledger_service.py` as `credit`.
- **Five-Field Credit Model on `Sale`:**
  - `original_credit_paise`, `credit_collected_paise`, `credit_reversed_paise`, `credit_retained_advance_paise`, `credit_refunded_paise` (plus derived `net_credit_position_paise`, `outstanding_credit_paise`, `sale_advance_paise`).
  - Customer balances remain governed by the store's `transactions` / `ledger_entries` ledger.
- **Full-Sale Reversal Outcomes (`POST /api/v1/sales/{id}/reverse`):**
  - **Outcome A (`advance`):** Reverses original credit (`credit_reversal`), preserves `collection` ledger payments, and converts collected credit into retained customer advance (`credit_retained_advance_paise`).
  - **Outcome B (`refund`):** Reverses original credit and initiates refunds for collected payments; each collection's ledger transaction is reversed (`payment_reversal`) **only when its `SaleRefund` reaches `processed`**.
- **Refund Lifecycle & Pending Exclusion:**
  - Cash refunds execute immediately (`processed` + negative `refund_audit` payment).
  - UPI / Card refunds start as `pending` (`pending -> processed | failed | cancelled`; `failed -> pending | cancelled`).
  - **Pending, failed, and cancelled refunds are NEVER counted as completed money returned** and reserve refundable capacity while `pending` or `failed`. Cancelling a `pending` refund releases capacity cleanly (and retains customer advance when applicable).
- **Return Conditions on Reversal:**
  - `resalable` restores sellable stock (`sale_reversal_stock_in`).
  - `damaged` / `expired` (requires item reason) / `sample` create paired audit movements (`sale_reversal_stock_in` + `damaged_stock` / `lost_stock` / `stock_adjustment_out`), keeping sellable stock net zero (deducted originally via `sale_stock_out`).

## Multilingual & Voice Support

- **11 Target Locales:** `en-IN`, `hi-IN`, `te-IN`, `ta-IN`, `kn-IN`, `mr-IN`, `gu-IN`, `bn-IN`, `ml-IN`, `pa-IN`, `or-IN`.
- **Three Independent Language Preferences (Settings -> Language & Voice Preferences):**
  1. **Application Display Language**
  2. **Voice Input Language** (`auto` or any of the 11 locales)
  3. **Voice Response Language**
- **Current Coverage (Phase 4):** Text/NLU interpreter supports ledger, inventory, and POS billing (`sale_draft`) commands across English, Hindi (Devanagari + Hinglish), and Telugu (Telugu script + Tenglish) with customer/household/product disambiguation and **mandatory confirmation (`SaleReviewCard`) before checkout**. Cloud STT/TTS across all 11 locales remains deferred to Phase 7.
- **App-wide voice controls:** The microphone is available on workspace pages and login/register. Speak navigation commands such as “open customers”, search for a value, fill a labeled field, or say “click” plus a visible button name. Button activation asks for a separate “yes”; “no” cancels. For a reviewed ledger entry, sale, stock change, or return, say “yes” to confirm or “no” to discard. Browser Speech Recognition and speech synthesis remain the current providers.
- **Future speech providers:** `frontend/src/voice.js` exposes a provider injection point with a stable event contract, so a Wispr Flow adapter can be connected later without rewriting the app command and confirmation flows. Provider credentials and authenticated API requests belong on the backend. No Wispr Flow credentials or API documentation are currently configured, so this repo does not claim a live Wispr integration.

## API Overview (`/api/v1`)

### Phase 1–3 Endpoints
- Auth & Stores: `/api/v1/auth/register|login|logout|me`, `/api/v1/users/me/preferences`, `/api/v1/stores`
- Customers & Households: `/api/v1/customers`, `/api/v1/customers/{id}/ledger|statement|aliases`, `/api/v1/households`, `/api/v1/households/{id}/members|ledger|statement`
- Ledger & Voice: `/api/v1/transactions`, `/api/v1/transactions/{id}/reverse`, `/api/v1/dashboard`, `/api/v1/summary`, `/api/v1/interpret`, `/api/v1/voice/capabilities`
- Catalogue & Inventory: `/api/v1/products`, `/api/v1/products/{id}/aliases`, `/api/v1/categories`, `/api/v1/units`, `/api/v1/inventory`, `/api/v1/inventory/low-stock|out-of-stock|movements|adjustments`, `/api/v1/stock-arrivals`, `/api/v1/stock-arrivals/{id}/reverse`

### Phase 4 POS Billing & Sales Endpoints
- `GET /api/v1/sales` — paginated, store-scoped filterable sales list (`q`, `customer_id`, `household_id`, `status`, `payment_method`, date range, amount range)
- `POST /api/v1/sales` (`owner`/`manager`/`cashier`) — atomic multi-line checkout with repeated-line stock aggregation, `BEGIN IMMEDIATE` (SQLite) / row locking (PostgreSQL), RBAC discount/price override checks, payments, and credit posting
- `GET /api/v1/sales/{id}` — full sale detail, 5-field credit summary, payment summary (`net_completed_payments`, `pending_refunds`, `refundable_remaining`), items, and refunds
- `GET /api/v1/sales/{id}/receipt` — receipt payload with store GSTIN/UPI details and payment breakdown
- `POST /api/v1/sales/{id}/payments` (`owner`/`manager`/`cashier`) — idempotent credit collection with household payer attribution
- `POST /api/v1/sales/{id}/reverse` (`owner`/`manager`) — full-sale reversal with explicit `outcome` (`advance` | `refund`) and per-item `return_conditions`
- `POST /api/v1/sales/{id}/refund` (`owner`/`manager`) — initiate payment refund (`cash` immediate, `upi`/`card` `pending`)
- `POST /api/v1/sales/{id}/refunds/{refund_id}/confirm` (`owner`/`manager`) — confirm pending refund as `processed`, emit `refund_audit`, reverse collection ledger entry if applicable
- `POST /api/v1/sales/{id}/refunds/{refund_id}/fail` (`owner`/`manager`) — mark pending refund `failed` with failure reason
- `POST /api/v1/sales/{id}/refunds/{refund_id}/retry` (`owner`/`manager`) — retry `failed` refund back to `pending` (same payment method)
- `POST /api/v1/sales/{id}/refunds/{refund_id}/cancel` (`owner`/`manager`) — cancel `pending`/`failed` refund and release refundable capacity

## Verification & Testing Commands

```bash
# Backend lint, typecheck & full suite (Phases 1-4)
cd backend
python -m ruff check app alembic/versions/0005_phase4_pos_billing.py tests/test_phase4_pos_billing.py
python -m mypy app
python -m pytest tests/ -p no:asyncio --tb=short

# Frontend lint, unit tests, production build & Playwright suites (using Node >= 22.24.0, e.g. v24.15.0)
cd frontend
npm run lint
npm test -- --run
npm run build
npm run e2e             # runs maintained mocked Playwright specs (excludes ad-hoc probe-buttons.spec.js)
# Optional ad-hoc screenshot probe against a live dev server on port 5173:
# npm run e2e:probe
```

### PostgreSQL Staging / CI Verification Plan

Live PostgreSQL runtime testing requires a PostgreSQL test server (`DATABASE_URL=postgresql+psycopg://...`). In CI or staging with PostgreSQL 15+:

```bash
cd backend
export DATABASE_URL="postgresql+psycopg://postgres:postgres@127.0.0.1:5432/bolhisab_test"
alembic upgrade head
alembic downgrade base
alembic upgrade head
pytest tests/test_phase4_pos_billing.py tests/test_phase4_1_audit.py -p no:asyncio -v
```

Verify concurrent checkout (`SELECT ... FOR UPDATE NOWAIT` 409 lock contention) and full `pytest tests/ -p no:asyncio` against PostgreSQL before deploying to production PostgreSQL.

## Known Limitations (Phase 4.2)

1. **PostgreSQL runtime verification:** `FOR UPDATE NOWAIT` and PostgreSQL DDL compatibility are implemented by design, but live PostgreSQL execution was not run locally (no local `psql`/`postgres` service or running Docker daemon).
2. **External payment gateway integration:** Refunds use an explicit operator-controlled lifecycle (`confirm`/`fail`/`retry`/`cancel`) without Razorpay/Paytm/bank gateway webhooks.
3. **Partial returns:** Deferred to Phase 5 (`reverse` performs full-sale reversal only).
4. **Live multilingual speech audio STT/TTS:** Voice billing commands are verified via `/api/v1/interpret` text NLU + UI confirmation; cloud speech pipelines remain deferred to Phase 7.
5. **Alternate-unit `unit_selling_price_paise` display column:** Schema preserves integer paise per unit; `line_total_paise` is exact via base-unit line-boundary rounding (`ROUND_HALF_UP`), while `unit_selling_price_paise` stores the nearest rounded integer paisa for sub-paisa alternate units (e.g., `2` for `1.5 paise/g`).
