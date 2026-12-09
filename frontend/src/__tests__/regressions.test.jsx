import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, waitFor, act, cleanup } from "@testing-library/react";
import App from "../App.jsx";

const DASHBOARD_OK = { total_outstanding: 0, collected_today: 0, credit_today: 0, expenses_today: 0 };

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function mockApi(routes) {
  const fetchMock = vi.fn(async (url) => {
    const route = routes[String(url)];
    if (!route) return jsonResponse({ detail: "not found" }, 404);
    return jsonResponse(route.body, route.status ?? 200);
  });
  globalThis.fetch = fetchMock;
  return fetchMock;
}

async function flushEffects() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 50));
  });
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("F-05: unexpected API shape must not blank the app", () => {
  it("keeps the shell on screen when /api/customers returns a non-array object", async () => {
    mockApi({
      "/api/dashboard": { body: DASHBOARD_OK },
      "/api/customers": { body: { detail: "unexpected" } },
      "/api/transactions": { body: [] },
    });

    render(<App />);
    await flushEffects();

    await waitFor(() => {
      expect(screen.getByText(/shopkeeper/)).toBeTruthy();
    });
  });
});

describe("F-06: a failed dashboard request must not show 'Ledger synced'", () => {
  it("does not claim the ledger is synced when /api/dashboard returns HTTP 500", async () => {
    mockApi({
      "/api/dashboard": { body: { detail: "Internal Server Error" }, status: 500 },
      "/api/customers": { body: [] },
      "/api/transactions": { body: [] },
    });

    render(<App />);
    await flushEffects();

    expect(screen.queryByText("Ledger synced")).toBeNull();
  });
});
