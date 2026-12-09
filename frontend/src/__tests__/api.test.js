import { describe, it, expect, vi, afterEach } from "vitest";
import {
  requestJson,
  saveTransaction,
  ApiError,
  GENERIC_SERVER_ERROR,
  TIMEOUT_MESSAGE,
  RATE_LIMIT_MESSAGE,
  parseCustomers,
  parseDashboard,
  parseTransactions,
  parseInterpret,
  parseSaveResult,
} from "../api.js";

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function rawResponse(text, status = 200) {
  return new Response(text, { status, headers: { "Content-Type": "text/html" } });
}

function networkFailure() {
  return new TypeError("Failed to fetch");
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("requestJson response handling", () => {
  it("returns parsed JSON on success", async () => {
    globalThis.fetch = vi.fn(async () => jsonResponse({ a: 1 }));
    await expect(requestJson("/api/x")).resolves.toEqual({ a: 1 });
  });

  it("shows the generic message for a non-JSON body instead of the parser error", async () => {
    globalThis.fetch = vi.fn(async () => rawResponse("<html>bad gateway</html>"));
    const error = await requestJson("/api/x").catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.kind).toBe("parse");
    expect(error.message).toBe(GENERIC_SERVER_ERROR);
    expect(error.message).not.toContain("Unexpected token");
  });

  it("maps 5xx to the generic message even when the body has a detail", async () => {
    globalThis.fetch = vi.fn(async () => jsonResponse({ detail: "database is locked" }, 500));
    const error = await requestJson("/api/x").catch((e) => e);
    expect(error.kind).toBe("http");
    expect(error.status).toBe(500);
    expect(error.message).toBe(GENERIC_SERVER_ERROR);
  });

  it("maps 429 to the wait message", async () => {
    globalThis.fetch = vi.fn(async () => jsonResponse({ detail: "slow down" }, 429));
    const error = await requestJson("/api/x").catch((e) => e);
    expect(error.message).toBe(RATE_LIMIT_MESSAGE);
  });

  it("shows a string detail from a 4xx response as it is", async () => {
    globalThis.fetch = vi.fn(async () =>
      jsonResponse({ detail: "Amount must be more than 0 and at most 10,000,000." }, 422)
    );
    const error = await requestJson("/api/x").catch((e) => e);
    expect(error.message).toBe("Amount must be more than 0 and at most 10,000,000.");
  });

  it("does not display a list-shaped detail", async () => {
    globalThis.fetch = vi.fn(async () =>
      jsonResponse({ detail: [{ loc: ["body", "text"], msg: "too short" }] }, 422)
    );
    const error = await requestJson("/api/x").catch((e) => e);
    expect(error.message).toBe("The request could not be completed.");
    expect(error.message).not.toContain("[object Object]");
  });

  it("aborts a slow request and reports a timeout", async () => {
    globalThis.fetch = vi.fn(
      (_url, init) =>
        new Promise((_resolve, reject) => {
          init.signal.addEventListener("abort", () => {
            const abort = new Error("aborted");
            abort.name = "AbortError";
            reject(abort);
          });
        })
    );
    const error = await requestJson("/api/x", {}, { timeoutMs: 20 }).catch((e) => e);
    expect(error.kind).toBe("timeout");
    expect(error.message).toBe(TIMEOUT_MESSAGE);
  });
});

describe("requestJson retries", () => {
  it("retries a GET once after a network error", async () => {
    const fetchMock = vi
      .fn()
      .mockRejectedValueOnce(networkFailure())
      .mockResolvedValueOnce(jsonResponse({ ok: true }));
    globalThis.fetch = fetchMock;
    await expect(requestJson("/api/x", {}, { retryGet: true })).resolves.toEqual({ ok: true });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("does not retry a GET when retryGet is not set", async () => {
    const fetchMock = vi.fn().mockRejectedValue(networkFailure());
    globalThis.fetch = fetchMock;
    const error = await requestJson("/api/x").catch((e) => e);
    expect(error.kind).toBe("network");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("never retries a save, even after a network error", async () => {
    const fetchMock = vi.fn().mockRejectedValue(networkFailure());
    globalThis.fetch = fetchMock;
    const error = await saveTransaction({ kind: "credit", customer: "Ramesh", amount: "5" }, "key-abcdefgh").catch(
      (e) => e
    );
    expect(error.kind).toBe("network");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("does not retry a GET after an HTTP error", async () => {
    const fetchMock = vi.fn(async () => jsonResponse({ detail: "nope" }, 404));
    globalThis.fetch = fetchMock;
    await requestJson("/api/x", {}, { retryGet: true }).catch(() => {});
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

describe("saves carry an idempotency key", () => {
  it("sends the key in the request body", async () => {
    let sent = null;
    globalThis.fetch = vi.fn(async (_url, init) => {
      sent = JSON.parse(init.body);
      return jsonResponse({
        id: 1,
        kind: "credit",
        amount: 5,
        message: "ok",
        replayed: false,
        balance: 5,
      });
    });
    await saveTransaction({ kind: "credit", customer: "Ramesh", amount: 5 }, "key-abcdefgh");
    expect(sent.idempotency_key).toBe("key-abcdefgh");
    expect(sent.customer).toBe("Ramesh");
  });
});

describe("response parsers reject the wrong shape", () => {
  it("rejects a customers response that is not an array", () => {
    expect(() => parseCustomers({ detail: "oops" })).toThrow(ApiError);
    try {
      parseCustomers({ detail: "oops" });
    } catch (e) {
      expect(e.kind).toBe("shape");
    }
  });

  it("accepts a valid customers array", () => {
    expect(parseCustomers([{ id: 1, name: "Ramesh", balance: 750 }])[0].name).toBe("Ramesh");
  });

  it("rejects a dashboard with a missing number", () => {
    expect(() =>
      parseDashboard({ total_outstanding: 1, collected_today: 0, credit_today: 0 })
    ).toThrow(ApiError);
  });

  it("rejects a transaction with an unknown kind", () => {
    expect(() =>
      parseTransactions([{ id: 1, kind: "refund", amount: 5, created_at: "2025-01-01T00:00:00" }])
    ).toThrow(ApiError);
  });

  it("rejects an interpret result with an unknown action", () => {
    expect(() => parseInterpret({ action: "delete_everything" })).toThrow(ApiError);
  });

  it("returns options for a clarify result", () => {
    expect(parseInterpret({ action: "clarify", message: "Which?", options: ["A", "B"] }).options).toEqual([
      "A",
      "B",
    ]);
  });

  it("rejects a save result without replayed", () => {
    expect(() =>
      parseSaveResult({ id: 1, kind: "credit", amount: 5, message: "ok", balance: 5 })
    ).toThrow(ApiError);
  });
});
