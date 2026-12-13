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

function makeUser(role = "owner") {
  return {
    id: 1,
    name: role === "owner" ? "Shop Owner" : "Store Cashier",
    email: `${role}@bolhisab.in`,
    phone: "9876543210",
    display_language: "en-IN",
    voice_input_language: "auto",
    voice_response_language: "en-IN",
    active_store_id: 1,
    stores: [{ store_id: 1, store_name: "Lakshmi Kirana", role }],
  };
}

const UNITS = [
  { id: 1, code: "kg", name: "Kilogram" },
  { id: 2, code: "pkt", name: "Packet" },
];

const PRODUCTS = [
  {
    id: 10,
    store_id: 1,
    product_code: "PROD-0001",
    name: "Basmati Rice",
    primary_unit_id: 1,
    primary_unit_name: "Kilogram",
    primary_unit_code: "kg",
    purchase_price: 90,
    selling_price: 200,
    current_stock: 25,
    reorder_level: 5,
    stock_status: "in_stock",
    sku: "RICE-1",
    barcode: "8901",
    status: "active",
    aliases: [],
    unit_conversions: [],
  },
];

const CUSTOMERS = [
  {
    id: 1,
    name: "Ramesh Kumar",
    customer_code: "CUST-0001",
    phone: "9900112233",
    account_type: "household",
    balance: 0,
    status: "active",
  },
  {
    id: 2,
    name: "Ravi Kumar",
    customer_code: "CUST-0002",
    phone: "9900112244",
    account_type: "individual",
    balance: 0,
    status: "active",
  },
  {
    id: 3,
    name: "Priya Kumar",
    customer_code: "CUST-0003",
    phone: "9900112255",
    account_type: "individual",
    balance: 0,
    status: "active",
  },
];

const HOUSEHOLDS = [
  {
    id: 5,
    household_name: "Ramesh Family",
    primary_customer_id: 1,
    primary_customer_name: "Ramesh Kumar",
    members: [
      {
        id: 51,
        customer_id: 1,
        customer_name: "Ramesh Kumar",
        role: "primary",
        can_make_purchases: true,
        can_make_payments: true,
        status: "active",
      },
      {
        id: 52,
        customer_id: 2,
        customer_name: "Ravi Kumar",
        role: "family_member",
        can_make_purchases: true,
        can_make_payments: false,
        status: "active",
      },
      {
        id: 53,
        customer_id: 3,
        customer_name: "Priya Kumar",
        role: "family_member",
        can_make_purchases: false,
        can_make_payments: true,
        status: "active",
      },
    ],
  },
];

beforeEach(() => {
  localStorage.clear();
  setAuthSession({ token: "jwt-test", storeId: 1, locale: "en-IN" });
});

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

describe("Phase 4 Frontend: POS Billing, Checkout, History, Refunds, RBAC & Voice SaleDraft", () => {
  it("creates split household sale with repeated lines and verifies payload", async () => {
    const createdPayloads = [];
    const salesList = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init = {}) => {
      const parsed = new URL(url, "http://localhost");
      const path = parsed.pathname;
      const method = (init.method || "GET").toUpperCase();

      if (path === "/api/v1/auth/me") return json(makeUser("owner"));
      if (path === "/api/v1/stores") return json([{ id: 1, name: "Lakshmi Kirana", role: "owner" }]);
      if (path === "/health") return json({ status: "ok", storage_mode: "persistent" });
      if (path === "/api/v1/dashboard") {
        return json({ total_outstanding: 600, collected_today: 400, credit_today: 600, expenses_today: 0 });
      }
      if (path === "/api/v1/transactions") return json([]);
      if (path === "/api/v1/products") return json({ items: PRODUCTS, total: 1 });
      if (path === "/api/v1/units") return json(UNITS);
      if (path === "/api/v1/customers") {
        return parsed.searchParams.get("paginated") === "true"
          ? json({ items: CUSTOMERS, total: 3 })
          : json(CUSTOMERS);
      }
      if (path === "/api/v1/households") return json({ items: HOUSEHOLDS, total: 1 });
      if (path === "/api/v1/households/5") return json(HOUSEHOLDS[0]);
      if (path === "/api/v1/sales" && method === "GET") return json({ items: salesList, total: salesList.length });
      if (path === "/api/v1/sales" && method === "POST") {
        const body = JSON.parse(init.body);
        createdPayloads.push(body);
        const created = {
          id: 901,
          reference_id: "SALE-0001",
          sale_number: "SALE-0001",
          total: 1000,
          subtotal: 1000,
          discount: 0,
          original_credit: 600,
          credit_collected: 0,
          credit_reversed: 0,
          credit_retained_advance: 0,
          credit_refunded: 0,
          outstanding_credit: 600,
          outstanding_credit_paise: 60000,
          sale_advance: 0,
          initial_paid: 400,
          status: "posted",
          is_reversed: false,
          customer_id: 1,
          customer_name: "Ramesh Kumar",
          household_id: 5,
          household_name: "Ramesh Family",
          purchased_by_name: "Ravi Kumar",
          created_at: "2026-12-10T12:00:00+05:30",
        };
        salesList.push(created);
        return json(created, 201);
      }
      return json({});
    });

    render(
      <MemoryRouter initialEntries={["/billing"]}>
        <App />
      </MemoryRouter>
    );

    const riceTile = await screen.findByText("Basmati Rice");
    fireEvent.click(riceTile);
    fireEvent.click(riceTile);

    const qtyInputs = await screen.findAllByLabelText("Qty Basmati Rice");
    expect(qtyInputs).toHaveLength(2);
    fireEvent.change(qtyInputs[0], { target: { value: "3" } });
    fireEvent.change(qtyInputs[1], { target: { value: "2" } });

    expect(await screen.findByText(/₹1,000(\.00)?/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /Proceed to Checkout/i }));

    fireEvent.click(await screen.findByRole("button", { name: /^Household$/i }));
    fireEvent.change(screen.getByLabelText("Select Household"), { target: { value: "5" } });
    const purchaserSelect = await screen.findByLabelText("Purchased By");
    await waitFor(() => expect(screen.getByText(/Ravi Kumar/i)).toBeTruthy());
    fireEvent.change(purchaserSelect, { target: { value: "2" } });

    fireEvent.change(screen.getByLabelText("Payment method 1"), { target: { value: "upi" } });
    fireEvent.change(screen.getByLabelText("Payment amount 1"), { target: { value: "400" } });

    expect(screen.getByText(/Credit to Account:/i)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Confirm & Post Sale/i }));

    await waitFor(() => expect(createdPayloads).toHaveLength(1));
    expect(createdPayloads[0].items).toHaveLength(2);
    expect(createdPayloads[0].customer_id).toBe(1);
    expect(createdPayloads[0].household_id).toBe(5);
    expect(createdPayloads[0].purchased_by_customer_id).toBe(2);
    expect(createdPayloads[0].payments).toEqual([
      { method: "upi", amount: "400.00", reference_no: null },
    ]);
    expect(await screen.findByText(/SALE-0001/i)).toBeTruthy();
  });

  it("displays sale detail, collects credit, confirms/fails/retries refunds, and renders receipt", async () => {
    let detailState = {
      id: 901,
      reference_id: "SALE-0001",
      sale_number: "SALE-0001",
      store_name: "Lakshmi Kirana",
      status: "posted",
      is_reversed: false,
      reversal_outcome: null,
      subtotal: 1000,
      discount: 0,
      total: 1000,
      initial_paid: 400,
      original_credit: 600,
      credit_collected: 0,
      credit_reversed: 0,
      credit_retained_advance: 0,
      credit_refunded: 0,
      outstanding_credit: 600,
      outstanding_credit_paise: 60000,
      sale_advance: 0,
      customer_id: 1,
      customer_name: "Ramesh Kumar",
      household_id: 5,
      household_name: "Ramesh Family",
      purchased_by_name: "Ravi Kumar",
      recorded_by_name: "Shop Owner",
      created_at: "2026-12-10T12:00:00+05:30",
      items: [
        {
          id: 71,
          product_id: 10,
          product_name_snapshot: "Basmati Rice",
          product_code_snapshot: "PROD-0001",
          unit_code_snapshot: "kg",
          quantity: 5,
          unit_selling_price: 200,
          line_discount: 0,
          line_total: 1000,
        },
      ],
      payments: [
        {
          id: 81,
          payment_type: "initial",
          method: "upi",
          amount: 400,
          available_refundable: 250,
          reference_no: "UPI-123",
          created_at: "2026-12-10T12:00:00+05:30",
        },
      ],
      refunds: [
        {
          id: 91,
          original_payment_id: 81,
          method: "upi",
          amount: 100,
          status: "pending",
          reason: "Partial UPI return",
          refund_reference_no: "RFND-PEND-1",
          failure_reason: null,
        },
        {
          id: 92,
          original_payment_id: 81,
          method: "upi",
          amount: 50,
          status: "failed",
          reason: "Retryable UPI refund",
          refund_reference_no: null,
          failure_reason: "NPCI timeout",
        },
      ],
      payment_summary: {
        net_completed_payments: 400,
        completed_refunds: 0,
        pending_refunds: 100,
        pending_refunds_total: 100,
        refundable_remaining_total: 250,
      },
    };

    const calls = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init = {}) => {
      const path = new URL(url, "http://localhost").pathname;
      const method = (init.method || "GET").toUpperCase();
      calls.push(`${method} ${path}`);

      if (path === "/api/v1/auth/me") return json(makeUser("owner"));
      if (path === "/api/v1/stores") return json([{ id: 1, name: "Lakshmi Kirana", role: "owner" }]);
      if (path === "/health") return json({ status: "ok", storage_mode: "persistent" });
      if (path === "/api/v1/dashboard") return json({ total_outstanding: 600, collected_today: 400, credit_today: 600, expenses_today: 0 });
      if (path === "/api/v1/transactions") return json([]);
      if (path === "/api/v1/customers") return json(CUSTOMERS);
      if (path === "/api/v1/households") return json({ items: HOUSEHOLDS, total: 1 });
      if (path === "/api/v1/households/5") return json(HOUSEHOLDS[0]);
      if (path === "/api/v1/sales/901" && method === "GET") return json(detailState);
      if (path === "/api/v1/sales/901/payments" && method === "POST") {
        detailState = {
          ...detailState,
          credit_collected: 200,
          outstanding_credit: 400,
          outstanding_credit_paise: 40000,
          payments: [
            ...detailState.payments,
            {
              id: 82,
              payment_type: "collection",
              method: "cash",
              amount: 200,
              available_refundable: 200,
              payer_name: "Priya Kumar",
              reference_no: null,
              created_at: "2026-12-10T12:15:00+05:30",
            },
          ],
        };
        return json(
          {
            sale: detailState,
            payment: {
              id: 82,
              payment_type: "collection",
              method: "cash",
              amount: 200,
              payer_name: "Priya Kumar",
            },
            balance: 400,
          },
          201
        );
      }
      if (path === "/api/v1/sales/901/refunds/91/confirm" && method === "POST") {
        detailState = {
          ...detailState,
          refunds: [
            { ...detailState.refunds[0], status: "processed" },
            detailState.refunds[1],
          ],
          payment_summary: {
            net_completed_payments: 300,
            completed_refunds: 100,
            pending_refunds: 0,
            pending_refunds_total: 0,
            refundable_remaining_total: 300,
          },
        };
        return json({ refund: detailState.refunds[0], sale: detailState });
      }
      if (path === "/api/v1/sales/901/receipt") {
        return json({
          store: {
            name: "Lakshmi Kirana",
            address: "MG Road",
            phone: "9876543210",
            gstin: "",
            upi_vpa: "lakshmi@upi",
          },
          sale: detailState,
        });
      }
      return json({});
    });

    render(
      <MemoryRouter initialEntries={["/sales/901"]}>
        <App />
      </MemoryRouter>
    );

    expect(await screen.findByText(/SALE-0001/)).toBeTruthy();
    expect(screen.getByText("pending")).toBeTruthy();
    expect(screen.getByText("failed")).toBeTruthy();
    expect(screen.getByTestId("pending-refunds-readout").textContent).toMatch(/Pending refunds:/i);

    fireEvent.change(screen.getByLabelText("Collection Amount"), { target: { value: "200" } });
    fireEvent.click(screen.getByRole("button", { name: /Record Credit Payment/i }));
    await waitFor(() => expect(calls).toContain("POST /api/v1/sales/901/payments"));
    expect(await screen.findByText(/Collected .* via CASH/i)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /^Confirm$/i }));
    await waitFor(() => expect(calls).toContain("POST /api/v1/sales/901/refunds/91/confirm"));
    expect(await screen.findByText("processed")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /View receipt/i }));
    const receiptView = await screen.findByTestId("receipt-view");
    expect(within(receiptView).getByText(/Lakshmi Kirana/i)).toBeTruthy();
    expect(within(receiptView).getByText(/SALE-0001/)).toBeTruthy();

    // Return back to sale detail and test RefundModal reversal validation (damaged requires reason)
    fireEvent.click(within(receiptView).getByRole("button", { name: /Back to Sale/i }));
    fireEvent.click(await screen.findByRole("button", { name: /Reverse sale/i }));
    const condSelect = await screen.findByLabelText(/Condition Basmati Rice/i);
    fireEvent.change(condSelect, { target: { value: "damaged" } });
    fireEvent.click(screen.getByRole("button", { name: /Confirm Sale Reversal/i }));
    expect(await screen.findByText(/Enter a reason for every damaged or expired return item/i)).toBeTruthy();
  });

  it("requires confirmation before saving voice sale_draft", async () => {
    let postSaleCount = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init = {}) => {
      const path = new URL(url, "http://localhost").pathname;
      const method = (init.method || "GET").toUpperCase();

      if (path === "/api/v1/auth/me") return json(makeUser("cashier"));
      if (path === "/api/v1/stores") return json([{ id: 1, name: "Lakshmi Kirana", role: "cashier" }]);
      if (path === "/health") return json({ status: "ok", storage_mode: "persistent" });
      if (path === "/api/v1/dashboard") return json({ total_outstanding: 0, collected_today: 0, credit_today: 0, expenses_today: 0 });
      if (path === "/api/v1/transactions") return json([]);
      if (path === "/api/v1/products") return json({ items: PRODUCTS, total: 1 });
      if (path === "/api/v1/units") return json(UNITS);
      if (path === "/api/v1/customers") {
        return url.includes("paginated=true") ? json({ items: CUSTOMERS, total: 3 }) : json(CUSTOMERS);
      }
      if (path === "/api/v1/households") return json({ items: HOUSEHOLDS, total: 1 });
      if (path === "/api/v1/interpret" && method === "POST") {
        return json({
          action: "sale_draft",
          items: [
            {
              product_id: 10,
              product_name: "Basmati Rice",
              product_code: "PROD-0001",
              quantity: 2,
              unit_id: 1,
              unit_code: "kg",
              unit_name: "Kilogram",
              selling_price: 200,
              primary_unit_code: "kg",
              line_discount: 0,
              line_total: 400,
            },
          ],
          customer_id: 1,
          customer_name: "Ramesh Kumar",
          household_id: 5,
          household_name: "Ramesh Family",
          purchased_by_customer_id: 2,
          purchased_by_name: "Ravi Kumar",
          paid_by_customer_id: null,
          paid_by_name: null,
          payments: [{ method: "upi", amount: 400, reference_no: null }],
          discount: 0,
          estimated_total: 400,
          estimated_credit: 0,
          notes: "Voice POS sale",
          message: "Prepared bill for Basmati Rice ₹400. Confirm to save.",
          requires_confirmation: true,
          transcript: "Ravi bought 2 kg Basmati Rice on Ramesh account paid UPI 400",
        });
      }
      if (path === "/api/v1/sales" && method === "POST") {
        postSaleCount += 1;
        return json({ id: 902, reference_id: "SAL-000002", total: 600, outstanding_credit: 200 }, 201);
      }
      return json({});
    });

    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>
    );

    const input = await screen.findByLabelText("Command");
    fireEvent.change(input, {
      target: { value: "Ravi bought 2 kg Basmati Rice on Ramesh account paid UPI 400" },
    });
    fireEvent.click(screen.getByRole("button", { name: /process command/i }));

    const reviewCard = await screen.findByTestId("sale-review-card");
    expect(postSaleCount).toBe(0);

    // Edit quantity to 1 (< paid 400 -> overpaid error, Confirm disabled)
    const draftQty = within(reviewCard).getByDisplayValue("2");
    fireEvent.change(draftQty, { target: { value: "1" } });
    expect(await screen.findByText(/Payment total exceeds updated bill total/i)).toBeTruthy();

    // Edit quantity to 3 (total 600, paid 400, credit 200) and double-click Confirm & Save
    fireEvent.change(draftQty, { target: { value: "3" } });
    const confirmBtn = screen.getByRole("button", { name: /Confirm & Save/i });
    fireEvent.click(confirmBtn);
    fireEvent.click(confirmBtn);
    await waitFor(() => expect(postSaleCount).toBe(1));
    expect(await screen.findByText(/SAL-000002 saved/i)).toBeTruthy();

    // Wait for post-save reload to finish so Process command button returns to enabled state
    const processBtn = await screen.findByRole("button", { name: /process command/i });
    fireEvent.change(input, { target: { value: "Ravi bought 2 kg Basmati Rice" } });
    fireEvent.click(processBtn);
    await screen.findByTestId("sale-review-card");
    fireEvent.click(within(screen.getByTestId("sale-review-card")).getByRole("button", { name: /Cancel/i }));
    expect(screen.queryByTestId("sale-review-card")).toBeNull();
    expect(postSaleCount).toBe(1);
  });

  it("spoken quantity correction edits the sale draft, refuses a different unit, and 'yes' saves once", async () => {
    let interpretCalls = 0;
    const saleBodies = [];
    const draft = {
      action: "sale_draft",
      items: [
        {
          product_id: 10, product_name: "Basmati Rice", product_code: "PROD-0001", quantity: 12,
          unit_id: 1, unit_code: "kg", unit_name: "Kilogram", selling_price: 200,
          primary_unit_code: "kg", line_discount: 0, line_total: 2400,
        },
      ],
      customer_id: 1, customer_name: "Ramesh Kumar", payments: [], discount: 0,
      estimated_total: 2400, estimated_credit: 2400, notes: "Voice POS sale",
      message: "Review sale", requires_confirmation: true, transcript: "Ramesh bought twelve kg Basmati Rice",
    };
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init = {}) => {
      const path = new URL(url, "http://localhost").pathname;
      const method = (init.method || "GET").toUpperCase();
      if (path === "/api/v1/auth/me") return json(makeUser("cashier"));
      if (path === "/api/v1/stores") return json([{ id: 1, name: "Lakshmi Kirana", role: "cashier" }]);
      if (path === "/health") return json({ status: "ok", storage_mode: "persistent" });
      if (path === "/api/v1/dashboard") return json({ total_outstanding: 0, collected_today: 0, credit_today: 0, expenses_today: 0 });
      if (path === "/api/v1/transactions") return json([]);
      if (path === "/api/v1/products") return json({ items: PRODUCTS, total: 1 });
      if (path === "/api/v1/units") return json(UNITS);
      if (path === "/api/v1/customers") return json(CUSTOMERS);
      if (path === "/api/v1/households") return json({ items: HOUSEHOLDS, total: 1 });
      if (path === "/api/v1/interpret" && method === "POST") {
        interpretCalls += 1;
        return json(
          interpretCalls === 1
            ? draft
            : { action: "transaction", kind: "expense", amount: 2, customer: null, note: "", message: "x" }
        );
      }
      if (path === "/api/v1/sales" && method === "POST") {
        saleBodies.push(JSON.parse(init.body));
        return json({ id: 903, reference_id: "SAL-000003", total: 400, outstanding_credit: 400 }, 201);
      }
      return json({});
    });

    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>
    );
    const input = await screen.findByLabelText("Command");
    fireEvent.change(input, { target: { value: "Ramesh bought twelve kg Basmati Rice" } });
    fireEvent.click(screen.getByRole("button", { name: /process command/i }));
    const card = await screen.findByTestId("sale-review-card");
    expect(within(card).getByDisplayValue("12")).toBeTruthy();

    fireEvent.change(input, { target: { value: "make it 500 g" } });
    fireEvent.click(screen.getByRole("button", { name: /process command/i }));
    expect(await screen.findByText(/is sold in kg/)).toBeTruthy();
    expect(within(card).getByDisplayValue("12")).toBeTruthy();
    expect(interpretCalls).toBe(1);

    fireEvent.change(input, { target: { value: "make it two kg" } });
    fireEvent.click(screen.getByRole("button", { name: /process command/i }));
    await waitFor(() => expect(within(screen.getByTestId("sale-review-card")).getByDisplayValue("2")).toBeTruthy());
    expect(saleBodies.length).toBe(0);

    fireEvent.change(input, { target: { value: "yes" } });
    fireEvent.click(screen.getByRole("button", { name: /process command/i }));
    await waitFor(() => expect(saleBodies.length).toBe(1));
    expect(Number(saleBodies[0].items[0].quantity)).toBe(2);
  });

  it("spoken payment correction sets cash, refuses more than the bill, and saves the split", async () => {
    let amount = 100;
    const saleBodies = [];
    const draft = {
      action: "sale_draft",
      items: [
        {
          product_id: 10, product_name: "Basmati Rice", product_code: "PROD-0001", quantity: 2,
          unit_id: 1, unit_code: "kg", unit_name: "Kilogram", selling_price: 200,
          primary_unit_code: "kg", line_discount: 0, line_total: 400,
        },
      ],
      customer_id: 1, customer_name: "Ramesh Kumar", payments: [], discount: 0,
      estimated_total: 400, estimated_credit: 400, notes: "Voice POS sale",
      message: "Review sale", requires_confirmation: true, transcript: "Ramesh bought two kg Basmati Rice",
    };
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init = {}) => {
      const path = new URL(url, "http://localhost").pathname;
      const method = (init.method || "GET").toUpperCase();
      if (path === "/api/v1/auth/me") return json(makeUser("cashier"));
      if (path === "/api/v1/stores") return json([{ id: 1, name: "Lakshmi Kirana", role: "cashier" }]);
      if (path === "/health") return json({ status: "ok", storage_mode: "persistent" });
      if (path === "/api/v1/dashboard") return json({ total_outstanding: 0, collected_today: 0, credit_today: 0, expenses_today: 0 });
      if (path === "/api/v1/transactions") return json([]);
      if (path === "/api/v1/products") return json({ items: PRODUCTS, total: 1 });
      if (path === "/api/v1/units") return json(UNITS);
      if (path === "/api/v1/customers") return json(CUSTOMERS);
      if (path === "/api/v1/households") return json({ items: HOUSEHOLDS, total: 1 });
      if (path === "/api/v1/interpret" && method === "POST") {
        const body = JSON.parse(init.body);
        return json(
          body.text.startsWith("expense")
            ? { action: "transaction", kind: "expense", amount, customer: null, note: "", message: "x" }
            : draft
        );
      }
      if (path === "/api/v1/sales" && method === "POST") {
        saleBodies.push(JSON.parse(init.body));
        return json({ id: 904, reference_id: "SAL-000004", total: 400, outstanding_credit: 300 }, 201);
      }
      return json({});
    });

    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>
    );
    const input = await screen.findByLabelText("Command");
    const say = async (text) => {
      fireEvent.change(input, { target: { value: text } });
      fireEvent.click(screen.getByRole("button", { name: /process command/i }));
    };
    await say("Ramesh bought two kg Basmati Rice");
    await screen.findByTestId("sale-review-card");

    amount = 900;
    await say("change cash payment to 900");
    expect(await screen.findByText(/more than the bill total/)).toBeTruthy();
    expect(saleBodies.length).toBe(0);

    amount = 100;
    await say("change cash payment to 100");
    expect(await screen.findByText(/100 rupees paid by cash and 300 rupees credit/)).toBeTruthy();

    await say("yes");
    await waitFor(() => expect(saleBodies.length).toBe(1));
    expect(saleBodies[0].payments).toEqual([{ method: "cash", amount: 100, reference_no: null }]);
  });

  it("renders SaleHistoryPage Paid column without NaN using net_completed_payments", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
      const path = new URL(url, "http://localhost").pathname;
      if (path === "/api/v1/auth/me") return json(makeUser("owner"));
      if (path === "/api/v1/stores") return json([{ id: 1, name: "Lakshmi Kirana", role: "owner" }]);
      if (path === "/health") return json({ status: "ok", storage_mode: "persistent" });
      if (path === "/api/v1/dashboard") return json({ total_outstanding: 600, collected_today: 0, credit_today: 600, expenses_today: 0 });
      if (path === "/api/v1/customers") return json(CUSTOMERS);
      if (path === "/api/v1/transactions") return json([]);
      if (path === "/api/v1/sales") {
        return json({
          items: [
            {
              id: 901,
              reference_id: "SAL-000001",
              customer_name: "Ramesh Kumar",
              total: 1000,
              initial_paid: 400,
              credit_collected: 200,
              credit_refunded_paise: 0,
              net_completed_payments: 600,
              outstanding_credit: 400,
              sale_advance: 0,
              sale_advance_paise: 0,
              status: "posted",
              is_reversed: false,
              created_at: "2026-12-10T12:00:00+05:30",
            },
          ],
          total: 1,
          page: 1,
          page_size: 50,
        });
      }
      return json({});
    });

    render(
      <MemoryRouter initialEntries={["/sales"]}>
        <App />
      </MemoryRouter>
    );

    expect(await screen.findByText("SAL-000001")).toBeTruthy();
    expect(screen.queryByText(/NaN/)).toBeNull();
    expect(screen.getByText(/₹600(\.00)?/)).toBeTruthy();
  });

  it("hides owner/manager-only controls from cashiers in Billing and SaleDetail", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
      const path = new URL(url, "http://localhost").pathname;
      if (path === "/api/v1/auth/me") return json(makeUser("cashier"));
      if (path === "/api/v1/stores") return json([{ id: 1, name: "Lakshmi Kirana", role: "cashier" }]);
      if (path === "/health") return json({ status: "ok", storage_mode: "persistent" });
      if (path === "/api/v1/dashboard") return json({ total_outstanding: 0, collected_today: 0, credit_today: 0, expenses_today: 0 });
      if (path === "/api/v1/transactions") return json([]);
      if (path === "/api/v1/products") return json({ items: PRODUCTS, total: 1 });
      if (path === "/api/v1/units") return json(UNITS);
      if (path === "/api/v1/customers") {
        return url.includes("paginated=true") ? json({ items: CUSTOMERS, total: 3 }) : json(CUSTOMERS);
      }
      if (path === "/api/v1/households") return json({ items: HOUSEHOLDS, total: 1 });
      if (path === "/api/v1/sales/901") {
        return json({
          id: 901,
          reference_id: "SALE-0001",
          sale_number: "SALE-0001",
          status: "posted",
          is_reversed: false,
          subtotal: 200,
          discount: 0,
          total: 200,
          initial_paid: 200,
          original_credit: 0,
          credit_collected: 0,
          credit_reversed: 0,
          credit_retained_advance: 0,
          credit_refunded: 0,
          outstanding_credit: 0,
          outstanding_credit_paise: 0,
          sale_advance: 0,
          items: [],
          payments: [
            {
              id: 81,
              payment_type: "initial",
              method: "cash",
              amount: 200,
              available_refundable: 200,
              created_at: "2026-12-10T12:00:00+05:30",
            },
          ],
          refunds: [],
          payment_summary: {
            net_completed_payments: 200,
            completed_refunds: 0,
            pending_refunds: 0,
            pending_refunds_total: 0,
            refundable_remaining_total: 200,
          },
        });
      }
      return json({});
    });

    const { unmount } = render(
      <MemoryRouter initialEntries={["/billing"]}>
        <App />
      </MemoryRouter>
    );
    const tile = await screen.findByText("Basmati Rice");
    fireEvent.click(tile);
    expect(screen.queryByLabelText("Price Basmati Rice")).toBeNull();
    expect(screen.queryByLabelText("Discount Basmati Rice")).toBeNull();
    unmount();

    render(
      <MemoryRouter initialEntries={["/sales/901"]}>
        <App />
      </MemoryRouter>
    );
    expect(await screen.findByText(/SALE-0001/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Reverse sale/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /Issue refund/i })).toBeNull();
  });

  it("computes alternate-unit sub-paise line totals from base ratio without intermediate rounding", async () => {
    const unitsWithGram = [...UNITS, { id: 3, code: "g", name: "Gram" }];
    const productsWithSalt = [
      {
        id: 20,
        store_id: 1,
        product_code: "PROD-0002",
        name: "Table Salt",
        primary_unit_id: 1,
        primary_unit_name: "Kilogram",
        primary_unit_code: "kg",
        purchase_price: 10,
        selling_price: 15,
        current_stock: 20,
        reorder_level: 2,
        stock_status: "in_stock",
        sku: "SALT-1",
        barcode: "8902",
        status: "active",
        aliases: [],
        unit_conversions: [{ unit_id: 3, unit_code: "g", unit_name: "Gram", multiplier: 0.001 }],
      },
    ];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (url) => {
      const path = new URL(url, "http://localhost").pathname;
      if (path === "/api/v1/auth/me") return json(makeUser("owner"));
      if (path === "/api/v1/stores") return json([{ id: 1, name: "Lakshmi Kirana", role: "owner" }]);
      if (path === "/health") return json({ status: "ok", storage_mode: "persistent" });
      if (path === "/api/v1/dashboard") return json({ total_outstanding: 0, collected_today: 0, credit_today: 0, expenses_today: 0 });
      if (path === "/api/v1/transactions") return json([]);
      if (path === "/api/v1/products") return json({ items: productsWithSalt, total: 1 });
      if (path === "/api/v1/units") return json(unitsWithGram);
      if (path === "/api/v1/customers") {
        return url.includes("paginated=true") ? json({ items: CUSTOMERS, total: 3 }) : json(CUSTOMERS);
      }
      if (path === "/api/v1/households") return json({ items: HOUSEHOLDS, total: 1 });
      return json({});
    });

    render(
      <MemoryRouter initialEntries={["/billing"]}>
        <App />
      </MemoryRouter>
    );

    const tile = await screen.findByText("Table Salt");
    fireEvent.click(tile);
    const unitSelect = await screen.findByLabelText("Unit Table Salt");
    fireEvent.change(unitSelect, { target: { value: "3" } });
    const qtyInput = screen.getByLabelText("Qty Table Salt");
    fireEvent.change(qtyInput, { target: { value: "100" } });

    const matches = await screen.findAllByText("₹1.50");
    expect(matches.length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByText("₹2.00")).toBeNull();
  });
});
