// Typed access to the BolHisab API. Every response is checked before the UI uses it.

export const GENERIC_SERVER_ERROR = "Server error. Please try again.";
export const TIMEOUT_MESSAGE = "The server took too long to respond.";
export const NETWORK_MESSAGE = "Can't reach the ledger. Check your connection.";
export const RATE_LIMIT_MESSAGE = "Too many requests. Wait a minute and try again.";
export const SHAPE_MESSAGE = "The server sent an unexpected response.";
export const DEFAULT_TIMEOUT_MS = 10000;

export class ApiError extends Error {
  constructor(kind, message, status = null) {
    super(message);
    this.name = "ApiError";
    this.kind = kind; // 'timeout' | 'network' | 'http' | 'shape' | 'parse'
    this.status = status;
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

async function attempt(url, opts, timeoutMs) {
  const { method = "GET", body, headers = {}, idempotencyKey } = opts;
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
        headers: {
          ...(payload !== undefined ? { "Content-Type": "application/json" } : {}),
          ...headers,
        },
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
      // Only a plain string `detail` is shown. Pydantic lists are not.
      const detail = isObject(data) && typeof data.detail === "string" ? data.detail : null;
      throw new ApiError("http", detail || "The request could not be completed.", response.status);
    }
    return data;
  } finally {
    clearTimeout(timer);
  }
}

/**
 * Send one request with a timeout. A GET is retried once after a network or timeout
 * error. A save (any non-GET) is never retried, because the first attempt may already
 * have been stored.
 */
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
// Parsers: each returns the value it checked, or throws a shape ApiError.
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
    return { id: c.id, name: c.name, phone: typeof c.phone === "string" ? c.phone : "", balance: c.balance };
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
      id: t.id,
      kind: t.kind,
      amount: t.amount,
      note: typeof t.note === "string" ? t.note : "",
      created_at: t.created_at,
      customer_name: typeof t.customer_name === "string" ? t.customer_name : null,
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
  return { ...data, storage_mode: mode === "ephemeral" ? "ephemeral" : "persistent" };
}

export function parseUndoResult(data) {
  if (!isObject(data) || !isNumber(data.deleted_id)) throw shapeError();
  if (data.balance !== null && data.balance !== undefined && !isNumber(data.balance)) {
    throw shapeError();
  }
  return data;
}

// ---------------------------------------------------------------------------
// Endpoint helpers
// ---------------------------------------------------------------------------

const READ = { retryGet: true };

export async function getDashboard() {
  return parseDashboard(await requestJson("/api/dashboard", {}, READ));
}

export async function getCustomers() {
  return parseCustomers(await requestJson("/api/customers", {}, READ));
}

export async function getTransactions(limit = 20) {
  return parseTransactions(await requestJson(`/api/transactions?limit=${Number(limit)}`, {}, READ));
}

export async function getHealth() {
  return parseHealth(await requestJson("/health", {}, READ));
}

export async function interpretText(text) {
  return parseInterpret(
    await requestJson("/api/interpret", { method: "POST", body: { text } })
  );
}

export async function saveTransaction(body, idempotencyKey) {
  return parseSaveResult(
    await requestJson("/api/transactions", { method: "POST", body, idempotencyKey })
  );
}

export async function undoTransaction(id) {
  return parseUndoResult(
    await requestJson(`/api/transactions/${encodeURIComponent(id)}`, { method: "DELETE" })
  );
}
