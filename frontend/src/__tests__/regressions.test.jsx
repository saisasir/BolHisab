import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, waitFor, act, cleanup } from "@testing-library/react";
import App from "../App.jsx";

const DASHBOARD_OK = { total_outstanding: 0, collected_today: 0, credit_today: 0, expenses_today: 0 };
const TEST_USER = {
  id: 1,
  name: "Shopkeeper",
  email: "owner@bolhisab.in",
  phone: "",
  display_language: "en-IN",
  voice_input_language: "auto",
  voice_response_language: "en-IN",
  active_store_id: 1,
  stores: [{ store_id: 1, store_name: "Sai's General Store", role: "owner" }],
};

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function mockApi(routes) {
  localStorage.setItem("bolhisab.auth_token", "test-jwt-token");
  localStorage.setItem("bolhisab.active_store_id", "1");
  const merged = {
    "/api/v1/auth/me": { body: TEST_USER },
    "/api/v1/stores": { body: [] },
    ...routes,
  };
  const fetchMock = vi.fn(async (url) => {
    const path = String(url).split("?")[0];
    const compatPath = path.replace("/api/v1", "/api");
    const route = merged[path] || merged[compatPath];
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
  localStorage.clear();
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
      expect(screen.getByRole("heading", { name: /Shopkeeper/ })).toBeTruthy();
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
