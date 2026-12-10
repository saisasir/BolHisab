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
  setAuthSession({ token: "jwt-test", storeId: 1, locale: "en-IN" });
});

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

describe("Phase 3 Frontend: Products, Inventory, Stock Arrivals & Voice Inventory ReviewCard", () => {
  it("supports product catalogue, category creation, inventory metrics, arrivals & voice draft", async () => {
    const units = [
      { id: 1, code: "kg", name: "Kilogram" },
      { id: 2, code: "pkt", name: "Packet" },
    ];
    const categories = [
      {
        id: 1,
        store_id: 1,
        parent_id: null,
        parent_name: null,
        name: "Rice and Grains",
        description: "Staples",
        status: "active",
        active_product_count: 1,
        created_at: "2026-12-10T10:00:00+05:30",
        updated_at: "2026-12-10T10:00:00+05:30",
      },
    ];
    const products = [
      {
        id: 10,
        store_id: 1,
        product_code: "PROD-0001",
        name: "Basmati Rice",
        category_id: 1,
        category_name: "Rice and Grains",
        brand: "India Gate",
        primary_unit_id: 1,
        primary_unit_name: "Kilogram",
        primary_unit_code: "kg",
        purchase_price: 90,
        selling_price: 115,
        current_stock: 4,
        reorder_level: 10,
        suggested_reorder_qty: 6,
        stock_status: "low_stock",
        sku: "RICE-1",
        barcode: "8901",
        status: "active",
        aliases: [],
        unit_conversions: [],
      },
    ];
    let arrivalSaved = false;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (url, init = {}) => {
      const path = new URL(url, "http://localhost").pathname;
      const method = (init.method || "GET").toUpperCase();

      if (path === "/api/v1/auth/me") return json(OWNER_USER);
      if (path === "/api/v1/stores") return json([{ id: 1, name: "Lakshmi Kirana", owner_name: "Owner" }]);
      if (path === "/health") return json({ status: "ok", storage_mode: "persistent" });
      if (path === "/api/v1/dashboard") {
        return json({ total_outstanding: 500, collected_today: 0, credit_today: 0, expenses_today: 0 });
      }
      if (path === "/api/v1/customers") return json([{ id: 1, name: "Ramesh", phone: "", balance: 500 }]);
      if (path === "/api/v1/transactions") return json([]);
      if (path === "/api/v1/units") return json(units);
      if (path === "/api/v1/categories" && method === "GET") return json(categories);
      if (path === "/api/v1/products" && method === "GET") {
        return json({ items: products, total: products.length, page: 1, page_size: 50 });
      }
      if (path === "/api/v1/products/10" && method === "GET") return json(products[0]);
      if (path === "/api/v1/inventory") {
        return json({
          total_active_products: 1,
          total_stock_quantity: 4,
          low_stock_count: 1,
          out_of_stock_count: 0,
          cost_valuation: 360,
          selling_valuation: 460,
          low_stock_products: [products[0]],
          out_of_stock_products: [],
          recent_movements: [],
        });
      }
      if (path === "/api/v1/inventory/movements") {
        return json([
          {
            id: 1,
            reference_id: "MOV-000001",
            product_id: 10,
            product_name: "Basmati Rice",
            movement_type: "opening_stock",
            direction: "in",
            quantity: 4,
            unit_code: "kg",
            signed_quantity_base: 4,
            reason: "Opening",
            recorded_by_name: "Shop Owner",
            created_at: "2026-12-10T10:00:00+05:30",
          },
        ]);
      }
      if (path === "/api/v1/stock-arrivals" && method === "GET") return json([]);
      if (path === "/api/v1/stock-arrivals" && method === "POST") {
        arrivalSaved = true;
        return json(
          {
            id: 50,
            reference_id: "ARR-000050",
            total_cost: 1800,
            item_count: 1,
            items: [],
            status: "posted",
            replayed: false,
          },
          201
        );
      }
      if (path === "/api/v1/interpret" && method === "POST") {
        return json({
          action: "inventory_draft",
          operation: "stock_in",
          movement_type: "stock_in",
          direction: "in",
          product_id: 10,
          product_name: "Basmati Rice",
          product_code: "PROD-0001",
          quantity: 20,
          unit_id: 1,
          unit_code: "kg",
          unit_name: "Kilogram",
          purchase_price: 90,
          current_stock: 4,
          primary_unit_code: "kg",
          reason: "Stock received via voice",
          message: "Add 20 kg of Basmati Rice to stock.",
          requires_confirmation: true,
          transcript: "Add 20 kg Basmati Rice to stock.",
        });
      }
      return json({ detail: "Not mocked" }, 404);
    });

    render(
      <MemoryRouter initialEntries={["/products"]}>
        <App />
      </MemoryRouter>
    );

    await waitFor(() => expect(screen.getByTestId("products-page")).toBeTruthy());
    await waitFor(() => expect(screen.getByText("Basmati Rice")).toBeTruthy());

    // Inventory page shows metrics & low stock alerts
    fireEvent.click(screen.getByRole("button", { name: /^inventory$/i }));
    await waitFor(() => expect(screen.getByTestId("inventory-page")).toBeTruthy());
    expect(screen.getByTestId("low-stock-section")).toBeTruthy();
    expect(screen.getByTestId("movements-history-section")).toBeTruthy();

    // Voice inventory command displays ReviewCard before saving
    fireEvent.click(screen.getByRole("button", { name: /overview/i }));
    const cmdInput = await screen.findByLabelText("Command");
    fireEvent.change(cmdInput, { target: { value: "Add 20 kg Basmati Rice to stock." } });
    fireEvent.click(screen.getByRole("button", { name: /process command/i }));

    await waitFor(() => expect(screen.getByTestId("inventory-review-card")).toBeTruthy());
    expect(arrivalSaved).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: /confirm & save/i }));
    await waitFor(() => expect(arrivalSaved).toBe(true));
  });
});
