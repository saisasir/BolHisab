import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, fireEvent, cleanup, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import App from "../App.jsx";
import { setAuthSession } from "../api.js";

function json(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const OWNER_USER = {
  id: 1,
  name: "Shop Owner",
  email: "owner@bolhisab.in",
  phone: "9876543210",
  display_language: "en-IN",
  voice_input_language: "auto",
  voice_response_language: "en-IN",
  active_store_id: 1,
  stores: [{ store_id: 1, store_name: "Lakshmi Kirana", role: "owner" }],
};

beforeEach(() => {
  localStorage.clear();
  setAuthSession({
    token: "test-jwt-token",
    storeId: 1,
    locale: "en-IN",
  });
});

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

describe("Phase 2 Frontend: Customers, Households, Statements & Voice Attribution", () => {
  it("supports customer creation with duplicate warning, detail view, statement, and payment", async () => {
    const customers = [
      {
        id: 1,
        store_id: 1,
        customer_code: "CUST-0001",
        name: "Ramesh Kumar",
        phone: "9876543210",
        alternate_phone: "",
        address: "MG Road",
        notes: "",
        account_type: "household",
        status: "active",
        balance_paise: 35000,
        balance: 350,
        outstanding_paise: 35000,
        outstanding: 350,
        advance_paise: 0,
        advance: 0,
        balance_status: "due",
        transaction_count: 1,
        household_id: 10,
        household_name: "Ramesh Family",
        household_role: "primary",
        aliases: [{ id: 1, customer_id: 1, alias: "Ramesh anna", locale: "en-IN", created_at: "2026-12-10T10:00:00+05:30" }],
        created_at: "2026-12-10T10:00:00+05:30",
        updated_at: "2026-12-10T10:00:00+05:30",
      },
    ];
    let createdCount = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init = {}) => {
      const path = new URL(url, "http://localhost").pathname;
      const search = new URL(url, "http://localhost").search;
      const method = (init.method || "GET").toUpperCase();

      if (path === "/api/v1/auth/me") return json(OWNER_USER);
      if (path === "/api/v1/stores") return json([{ id: 1, name: "Lakshmi Kirana", owner_name: "Shop Owner" }]);
      if (path === "/health") return json({ status: "ok", storage_mode: "persistent" });
      if (path === "/api/v1/dashboard") {
        return json({ total_outstanding: 350, collected_today: 0, credit_today: 350, expenses_today: 0 });
      }
      if (path === "/api/v1/transactions" && method === "GET") return json([]);
      if (path === "/api/v1/customers" && method === "GET") {
        if (search.includes("paginated=true")) {
          return json({ items: customers, total: customers.length, page: 1, page_size: 20 });
        }
        return json(customers);
      }
      if (path === "/api/v1/customers" && method === "POST") {
        const body = JSON.parse(init.body);
        if (!body.confirm_duplicate && body.name === "Ramesh Kumar") {
          return json(
            {
              detail: "Potential duplicate customer found. Confirm to create a separate record.",
              code: "duplicate_customer",
              duplicates: [customers[0]],
            },
            409
          );
        }
        createdCount += 1;
        const created = {
          ...customers[0],
          id: 2,
          customer_code: "CUST-0002",
          name: body.name,
          phone: body.phone || "",
          account_type: "individual",
          household_id: null,
          household_name: null,
          balance: 0,
          outstanding: 0,
          aliases: [],
        };
        customers.push(created);
        return json(created, 201);
      }
      if (path === "/api/v1/customers/2" && method === "GET") {
        return json(customers[1]);
      }
      if (path === "/api/v1/customers/2/statement") {
        return json({
          customer: customers[1],
          opening_balance: 0,
          closing_balance: 150,
          outstanding: 150,
          advance: 0,
          total_purchases: 350,
          total_payments: 200,
          entries: [
            {
              id: 11,
              reference_id: "TX-000011",
              transaction_type: "credit",
              amount: 350,
              signed_amount_paise: 35000,
              running_balance: 350,
              customer_name: "Ramesh Kumar",
              purchased_by_name: "Ravi",
              paid_by_name: null,
              recorded_by_name: "Shop Owner",
              description: "Groceries",
              created_at: "2026-12-10T11:00:00+05:30",
              is_reversed: false,
            },
            {
              id: 12,
              reference_id: "TX-000012",
              transaction_type: "payment",
              amount: 200,
              signed_amount_paise: -20000,
              running_balance: 150,
              customer_name: "Ramesh Kumar",
              purchased_by_name: null,
              paid_by_name: "Priya",
              recorded_by_name: "Shop Owner",
              description: "UPI",
              created_at: "2026-12-10T12:00:00+05:30",
              is_reversed: false,
            },
          ],
        });
      }
      return json({ detail: "Not mocked" }, 404);
    });

    render(
      <MemoryRouter initialEntries={["/customers"]}>
        <App />
      </MemoryRouter>
    );

    await waitFor(() => expect(screen.getByTestId("customers-page")).toBeTruthy());
    await waitFor(() => expect(screen.getByText(/CUST-0001/)).toBeTruthy());

    fireEvent.click(screen.getByRole("button", { name: /add customer/i }));
    fireEvent.change(screen.getByPlaceholderText("Ramesh Kumar"), { target: { value: "Ramesh Kumar" } });
    fireEvent.click(screen.getByRole("button", { name: /create customer/i }));

    await waitFor(() =>
      expect(screen.getByText(/possible duplicate customer found/i)).toBeTruthy()
    );
    fireEvent.click(screen.getByRole("button", { name: /create separate customer anyway/i }));

    await waitFor(() => expect(createdCount).toBe(1));
    await waitFor(() => expect(screen.getByTestId("customer-detail-page")).toBeTruthy());
    expect(screen.getByText("Individual account")).toBeTruthy();
    expect(screen.getByTestId("statement-panel")).toBeTruthy();
    expect(screen.getByText(/Buyer: Ravi/)).toBeTruthy();
    expect(screen.getByText(/Payer: Priya/)).toBeTruthy();
  });

  it("renders household detail, member management, and household voice review attribution", async () => {
    const households = [
      {
        id: 10,
        store_id: 1,
        primary_customer_id: 1,
        primary_customer_name: "Ramesh",
        primary_customer_code: "CUST-0001",
        household_name: "Ramesh Family",
        notes: "Monthly family khata",
        status: "active",
        balance: 150,
        outstanding: 150,
        advance: 0,
        member_count: 2,
        members: [
          {
            id: 100,
            customer_id: 1,
            customer_name: "Ramesh",
            customer_code: "CUST-0001",
            relationship: "primary",
            role: "primary",
            can_make_purchases: true,
            can_make_payments: true,
            status: "active",
          },
          {
            id: 101,
            customer_id: 2,
            customer_name: "Ravi",
            customer_code: "CUST-0002",
            relationship: "son",
            role: "family_member",
            can_make_purchases: true,
            can_make_payments: true,
            status: "active",
          },
        ],
      },
    ];
    let lastTxBody = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init = {}) => {
      const path = new URL(url, "http://localhost").pathname;
      const method = (init.method || "GET").toUpperCase();

      if (path === "/api/v1/auth/me") return json(OWNER_USER);
      if (path === "/api/v1/stores") return json([{ id: 1, name: "Lakshmi Kirana", owner_name: "Shop Owner" }]);
      if (path === "/health") return json({ status: "ok", storage_mode: "persistent" });
      if (path === "/api/v1/dashboard") {
        return json({ total_outstanding: 150, collected_today: 0, credit_today: 150, expenses_today: 0 });
      }
      if (path === "/api/v1/customers") {
        return json([
          { id: 1, customer_code: "CUST-0001", name: "Ramesh", phone: "", balance: 150 },
          { id: 2, customer_code: "CUST-0002", name: "Ravi", phone: "", balance: 0 },
          { id: 3, customer_code: "CUST-0003", name: "Priya", phone: "", balance: 0 },
        ]);
      }
      if (path === "/api/v1/transactions" && method === "GET") return json([]);
      if (path === "/api/v1/households" && method === "GET") return json(households);
      if (path === "/api/v1/households/10" && method === "GET") return json(households[0]);
      if (path === "/api/v1/households/10/statement") {
        return json({
          household: households[0],
          opening_balance: 0,
          closing_balance: 150,
          outstanding: 150,
          advance: 0,
          total_purchases: 350,
          total_payments: 200,
          entries: [],
        });
      }
      if (path === "/api/v1/households/10/members/101" && method === "DELETE") {
        households[0].members[1].status = "inactive";
        return json(households[0].members[1]);
      }
      if (path === "/api/v1/interpret" && method === "POST") {
        return json({
          action: "transaction",
          kind: "credit",
          amount: 300,
          customer: "Ramesh",
          customer_id: 1,
          household_id: 10,
          household_name: "Ramesh Family",
          purchased_by_customer_id: 2,
          purchased_by_name: "Ravi",
          customer_is_new: false,
          note: "Groceries",
          message: "Add ₹300 to Ramesh's account (purchased by Ravi).",
          response_language: "en-IN",
          requires_confirmation: true,
        });
      }
      if (path === "/api/v1/transactions" && method === "POST") {
        lastTxBody = JSON.parse(init.body);
        return json({
          id: 55,
          kind: "credit",
          amount: 300,
          customer: "Ramesh",
          balance: 450,
          message: "₹300 has been added to Ramesh's account.",
          replayed: false,
          created_at: "2026-12-10T12:15:00+05:30",
        });
      }
      return json({ detail: "Not mocked" }, 404);
    });

    render(
      <MemoryRouter initialEntries={["/households/10"]}>
        <App />
      </MemoryRouter>
    );

    await waitFor(() => expect(screen.getByTestId("household-detail-page")).toBeTruthy());
    expect(screen.getByText("Ramesh Family")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /deactivate/i }));
    await waitFor(() => expect(screen.getByText(/Inactive \(history preserved\)/i)).toBeTruthy());

    // Submit a household member voice purchase from Overview
    fireEvent.click(screen.getByRole("button", { name: /overview/i }));
    const cmdInput = await screen.findByLabelText("Command");
    fireEvent.change(cmdInput, { target: { value: "Ravi bought 300 rupees on Ramesh's account." } });
    fireEvent.click(screen.getByRole("button", { name: /process command/i }));

    await waitFor(() => expect(screen.getByText("Review before saving")).toBeTruthy());
    const reviewSection = screen.getByRole("region", { name: "Review before saving" });
    expect(within(reviewSection).getByText("Ramesh Family")).toBeTruthy();
    expect(within(reviewSection).getByText("Ravi")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /confirm & save/i }));
    await waitFor(() => expect(lastTxBody).not.toBeNull());
    expect(lastTxBody.customer_id).toBe(1);
    expect(lastTxBody.household_id).toBe(10);
    expect(lastTxBody.purchased_by_customer_id).toBe(2);
  });
});
