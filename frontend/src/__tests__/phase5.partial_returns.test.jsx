import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, fireEvent, cleanup } from "@testing-library/react";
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

const UNITS = [{ id: 1, code: "pcs", name: "Piece" }];

const PRODUCTS = [
  {
    id: 10,
    store_id: 1,
    product_code: "PROD-0001",
    name: "Aashirvaad Atta",
    primary_unit_id: 1,
    primary_unit_name: "Piece",
    primary_unit_code: "pcs",
    purchase_price: 80,
    selling_price: 100,
    current_stock: 50,
    reorder_level: 5,
    stock_status: "in_stock",
    sku: "ATTA-1",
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
    account_type: "individual",
    balance: -200,
    status: "active",
  },
];

function makeSale(overrides = {}) {
  return {
    id: 901,
    reference_id: "SALE-000901",
    sale_number: "SALE-000901",
    status: "posted",
    is_reversed: false,
    customer_id: 1,
    customer_name: "Ramesh Kumar",
    subtotal: 500,
    discount: 0,
    total: 500,
    total_paise: 50000,
    returned_total_paise: 0,
    returned_total: 0,
    original_credit: 500,
    original_credit_paise: 50000,
    credit_collected: 0,
    credit_reversed: 0,
    credit_retained_advance: 0,
    credit_refunded: 0,
    advance_applied: 0,
    advance_applied_paise: 0,
    outstanding_credit: 500,
    outstanding_credit_paise: 50000,
    sale_advance: 0,
    initial_paid: 0,
    has_returns: false,
    return_count: 0,
    return_state: "none",
    has_pending_refund: false,
    has_failed_refund: false,
    created_at: "2026-12-10T12:00:00+05:30",
    items: [
      {
        id: 7001,
        product_id: 10,
        product_name: "Aashirvaad Atta",
        product_code: "PROD-0001",
        unit_id: 1,
        unit_code: "pcs",
        unit_name: "Piece",
        quantity: 5,
        quantity_milli: 5000,
        returned_quantity: 0,
        returned_quantity_milli: 0,
        remaining_quantity: 5,
        remaining_quantity_milli: 5000,
        unit_selling_price: 100,
        line_discount: 0,
        line_total: 500,
      },
    ],
    payments: [],
    refunds: [],
    returns: [],
    advance_allocations_in: [],
    advance_allocations_out: [],
    ...overrides,
  };
}

describe("Phase 5 — Partial Returns, Mixed Conditions & Advance Allocations", () => {
  beforeEach(() => {
    localStorage.clear();
    setAuthSession({ token: "jwt-test", storeId: 1, locale: "en-IN" });
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("submits mixed-condition partial return from SaleDetailView and hides Reverse after return", async () => {
    const returnPayloads = [];
    let saleState = makeSale();

    vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init = {}) => {
      const path = String(url);
      const method = (init.method || "GET").toUpperCase();
      if (path.includes("/api/v1/health")) return json({ ok: true });
      if (path.includes("/api/v1/auth/me")) return json(makeUser("owner"));
      if (path.includes("/api/v1/stores")) return json([{ store_id: 1, store_name: "Lakshmi Kirana", role: "owner" }]);
      if (path.includes("/api/v1/dashboard")) return json({ pending: 0, collected_today: 0, active_customers: 1 });
      if (path.includes("/api/v1/customers/1/spendable-advance")) {
        return json({
          customer_id: 1,
          available_spendable_advance_paise: 0,
          available_spendable_advance: 0,
          pending_refund_hold_paise: 0,
          sources: [],
        });
      }
      if (path.includes("/api/v1/customers")) return json(CUSTOMERS);
      if (path.includes("/api/v1/transactions")) return json([]);
      if (path.includes("/api/v1/sales/901/return-eligibility")) {
        return json({
          sale_id: 901,
          reference_id: "SALE-000901",
          can_return: true,
          return_state: saleState.return_state,
          outstanding_credit: saleState.outstanding_credit,
          refundable_remaining: 0,
          items: [
            {
              sale_item_id: 7001,
              product_id: 10,
              product_name: "Aashirvaad Atta",
              unit_code: "pcs",
              sold_quantity: 5,
              returned_quantity: saleState.items[0].returned_quantity,
              remaining_quantity: saleState.items[0].remaining_quantity,
              net_line_after_bill_discount: 500,
              unit_effective_price: 100,
            },
          ],
        });
      }
      if (path.includes("/api/v1/sales/901/returns") && method === "POST") {
        const body = JSON.parse(init.body);
        returnPayloads.push(body);
        saleState = makeSale({
          has_returns: true,
          return_count: 1,
          return_state: "partially_returned",
          returned_total: 200,
          returned_total_paise: 20000,
          credit_reversed: 200,
          outstanding_credit: 300,
          outstanding_credit_paise: 30000,
          items: [
            {
              ...saleState.items[0],
              returned_quantity: 2,
              returned_quantity_milli: 2000,
              remaining_quantity: 3,
              remaining_quantity_milli: 3000,
            },
          ],
          returns: [
            {
              id: 55,
              reference_id: "RET-000055",
              outcome: "credit_adjust",
              returned_total: 200,
              credit_reduced: 200,
              advance_retained: 0,
              advance_restored: 0,
              refund_amount: 0,
              created_at: "2026-12-10T12:15:00+05:30",
              items: [
                { id: 1, product_name: "Aashirvaad Atta", unit_code: "pcs", quantity: 1, return_condition: "resalable", net_return: 100 },
                { id: 2, product_name: "Aashirvaad Atta", unit_code: "pcs", quantity: 1, return_condition: "damaged", net_return: 100 },
              ],
            },
          ],
        });
        return json({ return: saleState.returns[0], refunds: [], sale: saleState }, 201);
      }
      if (path.includes("/api/v1/sales/901")) return json(saleState);
      return json({});
    });

    render(
      <MemoryRouter initialEntries={["/sales/901"]}>
        <App />
      </MemoryRouter>
    );

    const returnBtn = await screen.findByRole("button", { name: /Return Items/i });
    expect(screen.getByRole("button", { name: /Reverse sale/i })).toBeTruthy();
    fireEvent.click(returnBtn);

    const qtyInput = await screen.findByLabelText("Return Qty 1");
    fireEvent.change(qtyInput, { target: { value: "1" } });

    fireEvent.click(screen.getByRole("button", { name: /Add Condition \/ Item Split/i }));
    const qtyInput2 = await screen.findByLabelText("Return Qty 2");
    const condSelect2 = await screen.findByLabelText("Return Condition 2");
    fireEvent.change(qtyInput2, { target: { value: "1" } });
    fireEvent.change(condSelect2, { target: { value: "damaged" } });
    fireEvent.change(await screen.findByLabelText("Return Loss Reason 2"), {
      target: { value: "Torn packet" },
    });
    fireEvent.change(screen.getByLabelText("Partial Return Reason"), {
      target: { value: "1 unopened, 1 torn" },
    });

    fireEvent.click(screen.getByRole("button", { name: /Confirm Partial Return/i }));

    await waitFor(() => expect(returnPayloads).toHaveLength(1));
    expect(returnPayloads[0].items).toEqual([
      { sale_item_id: 7001, quantity: "1", condition: "resalable", reason: "" },
      { sale_item_id: 7001, quantity: "1", condition: "damaged", reason: "Torn packet" },
    ]);

    expect(await screen.findByText("RET-000055")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Reverse sale/i })).toBeNull();
  });

  it("applies customer advance during checkout when spendable advance exists", async () => {
    const createdPayloads = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init = {}) => {
      const path = String(url);
      const method = (init.method || "GET").toUpperCase();
      if (path.includes("/api/v1/health")) return json({ ok: true });
      if (path.includes("/api/v1/auth/me")) return json(makeUser("owner"));
      if (path.includes("/api/v1/stores")) return json([{ store_id: 1, store_name: "Lakshmi Kirana", role: "owner" }]);
      if (path.includes("/api/v1/dashboard")) return json({ pending: 0, collected_today: 0, active_customers: 1 });
      if (path.includes("/api/v1/units")) return json(UNITS);
      if (path.includes("/api/v1/products")) return json({ items: PRODUCTS, total: 1 });
      if (path.includes("/api/v1/customers/1/spendable-advance")) {
        return json({
          customer_id: 1,
          available_spendable_advance_paise: 20000,
          available_spendable_advance: 200,
          pending_refund_hold_paise: 0,
          sources: [{ sale_id: 50, reference_id: "SALE-000050", credit_retained_advance_paise: 20000, credit_retained_advance: 200 }],
        });
      }
      if (path.includes("/api/v1/customers")) return json(CUSTOMERS);
      if (path.includes("/api/v1/households")) return json([]);
      if (path.includes("/api/v1/transactions")) return json([]);
      if (path.includes("/api/v1/sales") && method === "GET") return json({ items: [], total: 0 });
      if (path.includes("/api/v1/sales") && method === "POST") {
        const body = JSON.parse(init.body);
        createdPayloads.push(body);
        return json(makeSale({ id: 902, reference_id: "SALE-000902", advance_applied: 200, outstanding_credit: 300 }), 201);
      }
      return json({});
    });

    render(
      <MemoryRouter initialEntries={["/billing"]}>
        <App />
      </MemoryRouter>
    );

    const attaTile = await screen.findByText("Aashirvaad Atta");
    fireEvent.click(attaTile);
    fireEvent.change(await screen.findByLabelText("Qty Aashirvaad Atta"), { target: { value: "5" } });
    fireEvent.click(screen.getByRole("button", { name: /Proceed to Checkout/i }));

    fireEvent.click(await screen.findByRole("button", { name: /^Customer$/i }));
    fireEvent.change(screen.getByLabelText("Select Customer"), { target: { value: "1" } });

    fireEvent.click(await screen.findByLabelText("Apply Customer Advance"));
    const advInput = await screen.findByLabelText("Checkout Advance Amount");
    fireEvent.change(advInput, { target: { value: "200" } });

    fireEvent.click(screen.getByRole("button", { name: /Confirm & Post Sale/i }));

    await waitFor(() => expect(createdPayloads).toHaveLength(1));
    expect(createdPayloads[0].advance_allocations).toEqual([
      { source_sale_id: 50, amount: "200.00" },
    ]);
  });

  it("renders ReturnReviewCard on voice return_draft and blocks confirmation for cashier", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init = {}) => {
      const path = String(url);
      if (path.includes("/api/v1/health")) return json({ ok: true });
      if (path.includes("/api/v1/auth/me")) return json(makeUser("cashier"));
      if (path.includes("/api/v1/stores")) return json([{ store_id: 1, store_name: "Lakshmi Kirana", role: "cashier" }]);
      if (path.includes("/api/v1/dashboard")) return json({ pending: 0, collected_today: 0, active_customers: 1 });
      if (path.includes("/api/v1/customers")) return json(CUSTOMERS);
      if (path.includes("/api/v1/transactions")) return json([]);
      if (path.includes("/api/v1/interpret") && init.method === "POST") {
        return json({
          action: "return_draft",
          sale_id: 901,
          sale_reference_id: "SALE-000901",
          customer_id: 1,
          customer_name: "Ramesh Kumar",
          items: [
            {
              sale_item_id: 7001,
              product_id: 10,
              product_name: "Aashirvaad Atta",
              product_code: "PROD-0001",
              unit_id: 1,
              unit_code: "pcs",
              unit_name: "Piece",
              quantity: 1,
              max_returnable_quantity: 5,
              return_condition: "damaged",
              estimated_refund: 100,
            },
          ],
          outcome: "credit_adjust",
          estimated_total_refund: 100,
          notes: "Ramesh returned 1 Aashirvaad Atta damaged",
          message: "Prepared return on SALE-000901 for Ramesh Kumar.",
          requires_confirmation: true,
        });
      }
      return json({});
    });

    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>
    );

    const input = await screen.findByLabelText("Command");
    fireEvent.change(input, { target: { value: "Ramesh returned 1 Aashirvaad Atta damaged" } });
    fireEvent.click(screen.getByRole("button", { name: /process command/i }));

    const card = await screen.findByTestId("return-review-card");
    expect(card).toBeTruthy();
    expect(screen.getByText(/Only owners and managers can confirm partial returns/i)).toBeTruthy();
    const confirmBtn = screen.getByRole("button", { name: /Confirm Return/i });
    expect(confirmBtn.disabled).toBe(true);
  });
});
