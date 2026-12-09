import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, waitFor, fireEvent, cleanup } from "@testing-library/react";
import App from "../App.jsx";
import ErrorBoundary from "../ErrorBoundary.jsx";

const DASHBOARD_OK = { total_outstanding: 750, collected_today: 0, credit_today: 0, expenses_today: 0 };
const CUSTOMERS_OK = [{ id: 1, name: "Ramesh", phone: "", balance: 750 }];

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

// `routes[path]` is either { body, status } or a function returning a Response
// (or throwing). The function receives the call count for that path.
function mockApi(routes) {
  const calls = {};
  globalThis.fetch = vi.fn(async (url) => {
    const path = String(url).split("?")[0];
    calls[path] = (calls[path] || 0) + 1;
    const route = routes[path];
    if (!route) return jsonResponse({ detail: "not found" }, 404);
    if (typeof route === "function") return route(calls[path]);
    return jsonResponse(route.body, route.status ?? 200);
  });
  return calls;
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("App data loading under API failures", () => {
  it("shows Ledger synced only when every data request passes", async () => {
    mockApi({
      "/api/dashboard": { body: DASHBOARD_OK },
      "/api/customers": { body: CUSTOMERS_OK },
      "/api/transactions": { body: [] },
    });
    render(<App />);
    await waitFor(() => expect(screen.getByText("Ledger synced")).toBeTruthy());
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("shows the offline status and a readable message when the dashboard returns 500", async () => {
    mockApi({
      "/api/dashboard": { body: { detail: "database is locked" }, status: 500 },
      "/api/customers": { body: CUSTOMERS_OK },
      "/api/transactions": { body: [] },
    });
    render(<App />);
    await waitFor(() => expect(screen.getByText(/Offline – data may be out of date/)).toBeTruthy());
    expect(screen.getByRole("alert").textContent).toContain("Server error. Please try again.");
    expect(screen.queryByText("database is locked")).toBeNull();
  });

  it("renders without crashing when customers returns the wrong shape", async () => {
    mockApi({
      "/api/dashboard": { body: DASHBOARD_OK },
      "/api/customers": { body: { detail: "unexpected" } },
      "/api/transactions": { body: [] },
    });
    render(<App />);
    await waitFor(() => expect(screen.getByText(/Offline – data may be out of date/)).toBeTruthy());
    expect(screen.getByText("No customers found.")).toBeTruthy();
  });

  it("retries a failed GET once, then reports the failure", async () => {
    const calls = mockApi({
      "/api/dashboard": { body: DASHBOARD_OK },
      "/api/customers": { body: CUSTOMERS_OK },
      "/api/transactions": () => {
        throw new TypeError("Failed to fetch");
      },
    });
    render(<App />);
    await waitFor(() => expect(screen.getByText(/Offline – data may be out of date/)).toBeTruthy());
    expect(calls["/api/transactions"]).toBe(2);
    expect(screen.getByRole("alert").textContent).toContain("Can't reach the ledger");
  });

  it("recovers when the user selects Try again", async () => {
    const calls = mockApi({
      "/api/dashboard": { body: DASHBOARD_OK },
      "/api/customers": { body: CUSTOMERS_OK },
      "/api/transactions": (count) => {
        // Fail the initial load (two attempts), succeed afterwards.
        if (count <= 2) throw new TypeError("Failed to fetch");
        return jsonResponse([]);
      },
    });
    render(<App />);
    await waitFor(() => expect(screen.getByText("Try again")).toBeTruthy());

    fireEvent.click(screen.getByText("Try again"));
    await waitFor(() => expect(screen.getByText("Ledger synced")).toBeTruthy());
    expect(calls["/api/transactions"]).toBe(3);
  });
});

describe("ErrorBoundary", () => {
  function Broken() {
    throw new Error("render exploded");
  }

  it("shows a short message and a reload control instead of a blank page", () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    render(
      <ErrorBoundary>
        <Broken />
      </ErrorBoundary>
    );
    expect(screen.getByRole("alert").textContent).toContain("Something went wrong on this screen.");
    expect(screen.getByText("Reload")).toBeTruthy();
    expect(screen.queryByText("render exploded")).toBeNull();
  });

  it("renders children when nothing fails", () => {
    render(
      <ErrorBoundary>
        <p>all good</p>
      </ErrorBoundary>
    );
    expect(screen.getByText("all good")).toBeTruthy();
  });
});
