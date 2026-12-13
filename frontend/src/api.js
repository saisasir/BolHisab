// Typed access to the BolHisab API with auth tokens, store context,
// Accept-Language header, and runtime response shape checks.

export const GENERIC_SERVER_ERROR = "Server error. Please try again.";
export const TIMEOUT_MESSAGE = "The server took too long to respond.";
export const NETWORK_MESSAGE = "Can't reach the ledger. Check your connection.";
export const RATE_LIMIT_MESSAGE = "Too many requests. Wait a minute and try again.";
export const SHAPE_MESSAGE = "The server sent an unexpected response.";
export const DEFAULT_TIMEOUT_MS = 10000;

const TOKEN_STORAGE_KEY = "bolhisab.auth_token";
const STORE_STORAGE_KEY = "bolhisab.active_store_id";
const LOCALE_STORAGE_KEY = "bolhisab.display_language";

let authHandlers = {
  onUnauthorized: null,
};

export function setAuthHandlers(handlers = {}) {
  authHandlers = { ...authHandlers, ...handlers };
}

function storage() {
  try {
    return typeof localStorage !== "undefined" ? localStorage : null;
  } catch {
    return null;
  }
}

export function getAuthToken() {
  return storage()?.getItem(TOKEN_STORAGE_KEY) || null;
}

export function getActiveStoreId() {
  const raw = storage()?.getItem(STORE_STORAGE_KEY);
  if (!raw) return null;
  const num = Number(raw);
  return Number.isInteger(num) && num > 0 ? num : null;
}

export function getDisplayLocaleHeader() {
  return storage()?.getItem(LOCALE_STORAGE_KEY) || "en-IN";
}

export function setAuthSession({ token, storeId, locale } = {}) {
  const s = storage();
  if (!s) return;
  if (token !== undefined) {
    if (token) s.setItem(TOKEN_STORAGE_KEY, token);
    else s.removeItem(TOKEN_STORAGE_KEY);
  }
  if (storeId !== undefined) {
    if (storeId) s.setItem(STORE_STORAGE_KEY, String(storeId));
    else s.removeItem(STORE_STORAGE_KEY);
  }
  if (locale !== undefined && locale) {
    s.setItem(LOCALE_STORAGE_KEY, locale);
  }
}

export function clearAuthSession() {
  const s = storage();
  if (!s) return;
  s.removeItem(TOKEN_STORAGE_KEY);
  s.removeItem(STORE_STORAGE_KEY);
}

export class ApiError extends Error {
  constructor(kind, message, status = null, data = null) {
    super(message);
    this.name = "ApiError";
    this.kind = kind; // 'timeout' | 'network' | 'http' | 'shape' | 'parse'
    this.status = status;
    this.data = data;
  }
}

function shapeError() {
  return new ApiError("shape", SHAPE_MESSAGE);
}

function isObject(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function isNumber(value) {
  return typeof value === "number" && Number.isFinite(value);
}

function buildHeaders(extraHeaders = {}, hasPayload = false) {
  const token = getAuthToken();
  const storeId = getActiveStoreId();
  const locale = getDisplayLocaleHeader();
  return {
    ...(hasPayload ? { "Content-Type": "application/json" } : {}),
    ...(locale ? { "Accept-Language": locale } : {}),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(token && storeId ? { "X-Store-Id": String(storeId) } : {}),
    ...extraHeaders,
  };
}

async function attempt(url, opts, timeoutMs) {
  const { method = "GET", body, headers = {}, idempotencyKey, skipAuthHandler = false } = opts;
  const payload =
    body === undefined
      ? undefined
      : { ...body, ...(idempotencyKey ? { idempotency_key: idempotencyKey } : {}) };
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    let response;
    try {
      response = await fetch(url, {
        method,
        headers: buildHeaders(headers, payload !== undefined),
        body: payload === undefined ? undefined : JSON.stringify(payload),
        signal: controller.signal,
      });
    } catch (err) {
      if (err && err.name === "AbortError") throw new ApiError("timeout", TIMEOUT_MESSAGE);
      throw new ApiError("network", NETWORK_MESSAGE);
    }

    let text;
    try {
      text = await response.text();
    } catch (err) {
      if (err && err.name === "AbortError") throw new ApiError("timeout", TIMEOUT_MESSAGE);
      throw new ApiError("network", NETWORK_MESSAGE);
    }

    if (response.status === 429) throw new ApiError("http", RATE_LIMIT_MESSAGE, 429);
    if (response.status >= 500) {
      throw new ApiError("http", GENERIC_SERVER_ERROR, response.status);
    }

    let data;
    try {
      data = JSON.parse(text);
    } catch {
      throw new ApiError("parse", GENERIC_SERVER_ERROR, response.status);
    }

    if (!response.ok) {
      const detail = isObject(data) && typeof data.detail === "string" ? data.detail : null;
      if (response.status === 401 && !skipAuthHandler && typeof authHandlers.onUnauthorized === "function") {
        authHandlers.onUnauthorized();
      }
      throw new ApiError("http", detail || "The request could not be completed.", response.status, data);
    }
    return data;
  } finally {
    clearTimeout(timer);
  }
}

export async function requestJson(url, opts = {}, { timeoutMs = DEFAULT_TIMEOUT_MS, retryGet = false } = {}) {
  const method = (opts.method || "GET").toUpperCase();
  try {
    return await attempt(url, { ...opts, method }, timeoutMs);
  } catch (err) {
    const retryable = err instanceof ApiError && (err.kind === "network" || err.kind === "timeout");
    if (retryGet && method === "GET" && retryable) {
      return await attempt(url, { ...opts, method }, timeoutMs);
    }
    throw err;
  }
}

// ---------------------------------------------------------------------------
// Parsers
// ---------------------------------------------------------------------------

export function parseDashboard(data) {
  const keys = ["total_outstanding", "collected_today", "credit_today", "expenses_today"];
  if (!isObject(data) || !keys.every((k) => isNumber(data[k]))) throw shapeError();
  return Object.fromEntries(keys.map((k) => [k, data[k]]));
}

export function parseCustomers(data) {
  if (!Array.isArray(data)) throw shapeError();
  return data.map((c) => {
    if (!isObject(c) || !isNumber(c.id) || typeof c.name !== "string" || !isNumber(c.balance)) {
      throw shapeError();
    }
    return {
      ...c,
      id: c.id,
      name: c.name,
      phone: typeof c.phone === "string" ? c.phone : "",
      balance: c.balance,
    };
  });
}

const KINDS = ["credit", "payment", "expense"];

export function parseTransactions(data) {
  if (!Array.isArray(data)) throw shapeError();
  return data.map((t) => {
    if (!isObject(t) || !isNumber(t.id) || !KINDS.includes(t.kind) || !isNumber(t.amount)) {
      throw shapeError();
    }
    if (typeof t.created_at !== "string") throw shapeError();
    return {
      ...t,
      id: t.id,
      kind: t.kind,
      amount: t.amount,
      note: typeof t.note === "string" ? t.note : "",
      created_at: t.created_at,
      customer_name: typeof t.customer_name === "string" ? t.customer_name : null,
      is_reversed: Boolean(t.is_reversed),
    };
  });
}

export function parseInterpret(data) {
  if (!isObject(data) || typeof data.action !== "string") throw shapeError();
  if (data.action === "transaction") {
    if (!KINDS.includes(data.kind) || !isNumber(data.amount) || typeof data.message !== "string") {
      throw shapeError();
    }
    if (data.customer !== null && data.customer !== undefined && typeof data.customer !== "string") {
      throw shapeError();
    }
    return data;
  }
  if (data.action === "balance") {
    if (!Array.isArray(data.customers)) throw shapeError();
    data.customers.forEach((c) => {
      if (!isObject(c) || typeof c.name !== "string" || !isNumber(c.balance)) throw shapeError();
    });
    return data;
  }
  if (data.action === "summary") {
    parseDashboard(data);
    return data;
  }
  if (data.action === "clarify") {
    if (typeof data.message !== "string") throw shapeError();
    return { ...data, options: Array.isArray(data.options) ? data.options.map(String) : [] };
  }
  if (
    data.action === "inventory_draft" ||
    data.action === "sale_draft" ||
    data.action === "return_draft" ||
    data.action === "stock_query" ||
    data.action === "low_stock"
  ) {
    if (typeof data.message !== "string") throw shapeError();
    return data;
  }
  throw shapeError();
}

export function parseSaveResult(data) {
  if (!isObject(data) || !isNumber(data.id) || !KINDS.includes(data.kind)) throw shapeError();
  if (!isNumber(data.amount) || typeof data.message !== "string") throw shapeError();
  if (typeof data.replayed !== "boolean") throw shapeError();
  if (data.balance !== null && data.balance !== undefined && !isNumber(data.balance)) {
    throw shapeError();
  }
  return data;
}

export function parseHealth(data) {
  if (!isObject(data) || typeof data.status !== "string") throw shapeError();
  const mode = data.storage_mode;
  return {
    ...data,
    storage_mode: mode === "ephemeral" ? "ephemeral" : mode === "postgres" ? "postgres" : "persistent",
  };
}

export function parseUndoResult(data) {
  if (!isObject(data) || !isNumber(data.deleted_id)) throw shapeError();
  if (data.balance !== null && data.balance !== undefined && !isNumber(data.balance)) {
    throw shapeError();
  }
  return data;
}

// ---------------------------------------------------------------------------
// Endpoint helpers (v1 when authenticated, legacy compat fallback otherwise)
// ---------------------------------------------------------------------------

const READ = { retryGet: true };

function ledgerPrefix() {
  return getAuthToken() ? "/api/v1" : "/api";
}

export async function getDashboard() {
  return parseDashboard(await requestJson(`${ledgerPrefix()}/dashboard`, {}, READ));
}

export async function getCustomers() {
  return parseCustomers(await requestJson(`${ledgerPrefix()}/customers`, {}, READ));
}

export async function getTransactions(limit = 20) {
  return parseTransactions(
    await requestJson(`${ledgerPrefix()}/transactions?limit=${Number(limit)}`, {}, READ)
  );
}

export async function getHealth() {
  return parseHealth(await requestJson("/health", {}, READ));
}

export async function interpretText(text, { inputLanguage, responseLanguage } = {}) {
  const body = { text };
  if (inputLanguage) body.input_language = inputLanguage;
  if (responseLanguage) body.response_language = responseLanguage;
  return parseInterpret(
    await requestJson(`${ledgerPrefix()}/interpret`, { method: "POST", body })
  );
}

export async function saveTransaction(body, idempotencyKey) {
  return parseSaveResult(
    await requestJson(`${ledgerPrefix()}/transactions`, { method: "POST", body, idempotencyKey })
  );
}

export async function undoTransaction(id) {
  return parseUndoResult(
    await requestJson(`${ledgerPrefix()}/transactions/${encodeURIComponent(id)}`, { method: "DELETE" })
  );
}

export async function reverseTransaction(id, reason = "Manual reversal") {
  return requestJson(`/api/v1/transactions/${encodeURIComponent(id)}/reverse`, {
    method: "POST",
    body: { reason },
  });
}

// ---------------------------------------------------------------------------
// Auth, Preferences & Multi-Store Endpoints
// ---------------------------------------------------------------------------

export async function registerUser(payload) {
  return requestJson("/api/v1/auth/register", { method: "POST", body: payload, skipAuthHandler: true });
}

export async function loginUser(payload) {
  return requestJson("/api/v1/auth/login", { method: "POST", body: payload, skipAuthHandler: true });
}

export async function logoutUser() {
  return requestJson("/api/v1/auth/logout", { method: "POST", skipAuthHandler: true });
}

export async function getCurrentUser() {
  return requestJson("/api/v1/auth/me", {}, READ);
}

export async function updateMyPreferences(preferences) {
  return requestJson("/api/v1/users/me/preferences", { method: "PATCH", body: preferences });
}

export async function getStores() {
  return requestJson("/api/v1/stores", {}, READ);
}

export async function createStore(payload) {
  return requestJson("/api/v1/stores", { method: "POST", body: payload });
}

export async function updateStore(storeId, payload) {
  return requestJson(`/api/v1/stores/${encodeURIComponent(storeId)}`, {
    method: "PATCH",
    body: payload,
  });
}

// ---------------------------------------------------------------------------
// Phase 2: Customers, Aliases, Statements & Households
// ---------------------------------------------------------------------------

export async function searchCustomers({
  q = "",
  status = "active",
  accountType = "",
  page = 1,
  pageSize = 25,
} = {}) {
  const params = new URLSearchParams();
  params.set("paginated", "true");
  params.set("page", String(page));
  params.set("page_size", String(pageSize));
  if (q.trim()) params.set("q", q.trim());
  if (status) params.set("status", status);
  if (accountType) params.set("account_type", accountType);
  return requestJson(`/api/v1/customers?${params.toString()}`, {}, READ);
}

export async function createCustomer(payload) {
  return requestJson("/api/v1/customers", { method: "POST", body: payload });
}

export async function getCustomerDetail(customerId) {
  return requestJson(`/api/v1/customers/${encodeURIComponent(customerId)}`, {}, READ);
}

export async function getDailySummary(language) {
  return requestJson("/api/v1/insights/daily-summary", { method: "POST", body: { language } });
}

export async function getCustomersDue(days = 7) {
  return requestJson(`/api/v1/customers/dues?days=${encodeURIComponent(days)}`, {}, READ);
}

export async function getCustomerReminder(customerId, language) {
  return requestJson(`/api/v1/customers/${encodeURIComponent(customerId)}/reminder`, {
    method: "POST",
    body: { language },
  });
}

export async function updateCustomer(customerId, payload) {
  return requestJson(`/api/v1/customers/${encodeURIComponent(customerId)}`, {
    method: "PATCH",
    body: payload,
  });
}

export async function addCustomerAlias(customerId, payload) {
  return requestJson(`/api/v1/customers/${encodeURIComponent(customerId)}/aliases`, {
    method: "POST",
    body: payload,
  });
}

export async function deleteCustomerAlias(customerId, aliasId) {
  return requestJson(
    `/api/v1/customers/${encodeURIComponent(customerId)}/aliases/${encodeURIComponent(aliasId)}`,
    { method: "DELETE" }
  );
}

export async function getCustomerStatement(customerId, { startDate = "", endDate = "" } = {}) {
  const params = new URLSearchParams();
  if (startDate) params.set("start_date", startDate);
  if (endDate) params.set("end_date", endDate);
  const qs = params.toString();
  return requestJson(
    `/api/v1/customers/${encodeURIComponent(customerId)}/statement${qs ? `?${qs}` : ""}`,
    {},
    READ
  );
}

export async function getHouseholds({ q = "", status = "active" } = {}) {
  const params = new URLSearchParams();
  if (q.trim()) params.set("q", q.trim());
  if (status) params.set("status", status);
  const qs = params.toString();
  return requestJson(`/api/v1/households${qs ? `?${qs}` : ""}`, {}, READ);
}

export async function createHousehold(payload) {
  return requestJson("/api/v1/households", { method: "POST", body: payload });
}

export async function getHouseholdDetail(householdId) {
  return requestJson(`/api/v1/households/${encodeURIComponent(householdId)}`, {}, READ);
}

export async function updateHousehold(householdId, payload) {
  return requestJson(`/api/v1/households/${encodeURIComponent(householdId)}`, {
    method: "PATCH",
    body: payload,
  });
}

export async function addHouseholdMember(householdId, payload) {
  return requestJson(`/api/v1/households/${encodeURIComponent(householdId)}/members`, {
    method: "POST",
    body: payload,
  });
}

export async function updateHouseholdMember(householdId, memberId, payload) {
  return requestJson(
    `/api/v1/households/${encodeURIComponent(householdId)}/members/${encodeURIComponent(memberId)}`,
    { method: "PATCH", body: payload }
  );
}

export async function removeHouseholdMember(householdId, memberId) {
  return requestJson(
    `/api/v1/households/${encodeURIComponent(householdId)}/members/${encodeURIComponent(memberId)}`,
    { method: "DELETE" }
  );
}

export async function getHouseholdStatement(householdId, { startDate = "", endDate = "" } = {}) {
  const params = new URLSearchParams();
  if (startDate) params.set("start_date", startDate);
  if (endDate) params.set("end_date", endDate);
  const qs = params.toString();
  return requestJson(
    `/api/v1/households/${encodeURIComponent(householdId)}/statement${qs ? `?${qs}` : ""}`,
    {},
    READ
  );
}

// ---------------------------------------------------------------------------
// Phase 3: Categories, Units, Products, Inventory & Stock Arrivals
// ---------------------------------------------------------------------------

export async function getCategories(status = "") {
  const qs = status ? `?status=${encodeURIComponent(status)}` : "";
  return requestJson(`/api/v1/categories${qs}`, {}, READ);
}

export async function createCategory(payload) {
  return requestJson("/api/v1/categories", { method: "POST", body: payload });
}

export async function updateCategory(categoryId, payload) {
  return requestJson(`/api/v1/categories/${encodeURIComponent(categoryId)}`, {
    method: "PATCH",
    body: payload,
  });
}

export async function getUnits() {
  return requestJson("/api/v1/units", {}, READ);
}

export async function createUnit(payload) {
  return requestJson("/api/v1/units", { method: "POST", body: payload });
}

export async function getProducts({
  q = "",
  categoryId = "",
  status = "",
  stockFilter = "",
  page = 1,
  pageSize = 50,
} = {}) {
  const params = new URLSearchParams();
  params.set("page", String(page));
  params.set("page_size", String(pageSize));
  if (q.trim()) params.set("q", q.trim());
  if (categoryId) params.set("category_id", String(categoryId));
  if (status) params.set("status", status);
  if (stockFilter) params.set("stock_filter", stockFilter);
  return requestJson(`/api/v1/products?${params.toString()}`, {}, READ);
}

export async function createProduct(payload) {
  return requestJson("/api/v1/products", { method: "POST", body: payload });
}

export async function getProductDetail(productId) {
  return requestJson(`/api/v1/products/${encodeURIComponent(productId)}`, {}, READ);
}

export async function updateProduct(productId, payload) {
  return requestJson(`/api/v1/products/${encodeURIComponent(productId)}`, {
    method: "PATCH",
    body: payload,
  });
}

export async function addProductAlias(productId, payload) {
  return requestJson(`/api/v1/products/${encodeURIComponent(productId)}/aliases`, {
    method: "POST",
    body: payload,
  });
}

export async function deleteProductAlias(productId, aliasId) {
  return requestJson(
    `/api/v1/products/${encodeURIComponent(productId)}/aliases/${encodeURIComponent(aliasId)}`,
    { method: "DELETE" }
  );
}

export async function addProductConversion(productId, payload) {
  return requestJson(`/api/v1/products/${encodeURIComponent(productId)}/conversions`, {
    method: "POST",
    body: payload,
  });
}

export async function getInventoryOverview() {
  return requestJson("/api/v1/inventory", {}, READ);
}

export async function getLowStockProducts() {
  return requestJson("/api/v1/inventory/low-stock", {}, READ);
}

export async function getOutOfStockProducts() {
  return requestJson("/api/v1/inventory/out-of-stock", {}, READ);
}

export async function getInventoryMovements({
  productId = "",
  movementType = "",
  startDate = "",
  endDate = "",
  limit = 100,
} = {}) {
  const params = new URLSearchParams();
  params.set("limit", String(limit));
  if (productId) params.set("product_id", String(productId));
  if (movementType && movementType !== "all") params.set("movement_type", movementType);
  if (startDate) params.set("start_date", startDate);
  if (endDate) params.set("end_date", endDate);
  return requestJson(`/api/v1/inventory/movements?${params.toString()}`, {}, READ);
}

export async function createInventoryAdjustment(payload) {
  return requestJson("/api/v1/inventory/adjustments", { method: "POST", body: payload });
}

export async function getStockArrivals(limit = 50) {
  return requestJson(`/api/v1/stock-arrivals?limit=${Number(limit)}`, {}, READ);
}

export async function createStockArrival(payload, idempotencyKey) {
  return requestJson("/api/v1/stock-arrivals", {
    method: "POST",
    body: payload,
    idempotencyKey,
  });
}

export async function getStockArrivalDetail(arrivalId) {
  return requestJson(`/api/v1/stock-arrivals/${encodeURIComponent(arrivalId)}`, {}, READ);
}

export async function reverseStockArrival(arrivalId, reason = "Arrival cancelled") {
  return requestJson(`/api/v1/stock-arrivals/${encodeURIComponent(arrivalId)}/reverse`, {
    method: "POST",
    body: { reason },
  });
}

export async function getVoiceCapabilities() {
  return requestJson("/api/v1/voice/capabilities", {}, READ);
}

export async function getSales({
  q = "",
  customerId = "",
  householdId = "",
  status = "",
  paymentMethod = "",
  startDate = "",
  endDate = "",
  minAmount = "",
  maxAmount = "",
  page = 1,
  pageSize = 25,
} = {}) {
  const params = new URLSearchParams();
  params.set("page", String(page));
  params.set("page_size", String(pageSize));
  if (q) params.set("q", q);
  if (customerId) params.set("customer_id", String(customerId));
  if (householdId) params.set("household_id", String(householdId));
  if (status && status !== "all") params.set("status", status);
  if (paymentMethod && paymentMethod !== "all") params.set("payment_method", paymentMethod);
  if (startDate) params.set("start_date", startDate);
  if (endDate) params.set("end_date", endDate);
  if (minAmount !== "") params.set("min_amount", String(minAmount));
  if (maxAmount !== "") params.set("max_amount", String(maxAmount));
  return requestJson(`/api/v1/sales?${params.toString()}`, {}, READ);
}

export async function createSale(payload, idempotencyKey) {
  return requestJson("/api/v1/sales", {
    method: "POST",
    body: payload,
    idempotencyKey,
  });
}

export async function getSaleDetail(saleId) {
  return requestJson(`/api/v1/sales/${encodeURIComponent(saleId)}`, {}, READ);
}

export async function getSaleReceipt(saleId) {
  return requestJson(`/api/v1/sales/${encodeURIComponent(saleId)}/receipt`, {}, READ);
}

export async function collectSaleCredit(saleId, payload, idempotencyKey) {
  return requestJson(`/api/v1/sales/${encodeURIComponent(saleId)}/payments`, {
    method: "POST",
    body: payload,
    idempotencyKey,
  });
}

export async function reverseSale(saleId, payload) {
  return requestJson(`/api/v1/sales/${encodeURIComponent(saleId)}/reverse`, {
    method: "POST",
    body: payload,
  });
}

export async function refundSalePayment(saleId, payload) {
  return requestJson(`/api/v1/sales/${encodeURIComponent(saleId)}/refund`, {
    method: "POST",
    body: payload,
  });
}

export async function confirmSaleRefund(saleId, refundId) {
  return requestJson(
    `/api/v1/sales/${encodeURIComponent(saleId)}/refunds/${encodeURIComponent(refundId)}/confirm`,
    { method: "POST" }
  );
}

export async function failSaleRefund(saleId, refundId, failureReason) {
  return requestJson(
    `/api/v1/sales/${encodeURIComponent(saleId)}/refunds/${encodeURIComponent(refundId)}/fail`,
    { method: "POST", body: { failure_reason: failureReason } }
  );
}

export async function retrySaleRefund(saleId, refundId) {
  return requestJson(
    `/api/v1/sales/${encodeURIComponent(saleId)}/refunds/${encodeURIComponent(refundId)}/retry`,
    { method: "POST" }
  );
}

export async function cancelSaleRefund(saleId, refundId, reason) {
  return requestJson(
    `/api/v1/sales/${encodeURIComponent(saleId)}/refunds/${encodeURIComponent(refundId)}/cancel`,
    { method: "POST", body: { reason } }
  );
}

export async function getReturnEligibility(saleId) {
  return requestJson(
    `/api/v1/sales/${encodeURIComponent(saleId)}/return-eligibility`,
    {},
    READ
  );
}

export async function listSaleReturns(saleId) {
  return requestJson(`/api/v1/sales/${encodeURIComponent(saleId)}/returns`, {}, READ);
}

export async function createPartialReturn(saleId, payload, idempotencyKey) {
  return requestJson(`/api/v1/sales/${encodeURIComponent(saleId)}/returns`, {
    method: "POST",
    body: payload,
    idempotencyKey,
  });
}

export async function applyAdvanceToSale(saleId, payload, idempotencyKey) {
  return requestJson(`/api/v1/sales/${encodeURIComponent(saleId)}/apply-advance`, {
    method: "POST",
    body: payload,
    idempotencyKey,
  });
}

export async function getCustomerSpendableAdvance(customerId) {
  return requestJson(
    `/api/v1/customers/${encodeURIComponent(customerId)}/spendable-advance`,
    {},
    READ
  );
}
