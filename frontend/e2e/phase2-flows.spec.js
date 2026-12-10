import { test, expect } from "@playwright/test";

test.describe("Phase 2 Customer & Household E2E Flows", () => {
  test("customers, duplicate confirmation, households, statements, and voice attribution", async ({
    page,
  }) => {
    const ownerUser = {
      id: 1,
      name: "Sai Owner",
      email: "sai@bolhisab.in",
      phone: "9876543210",
      display_language: "en-IN",
      voice_input_language: "auto",
      voice_response_language: "en-IN",
      active_store_id: 1,
      stores: [{ store_id: 1, store_name: "Sai's General Store", role: "owner" }],
    };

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
        balance_paise: 15000,
        balance: 150,
        outstanding_paise: 15000,
        outstanding: 150,
        advance_paise: 0,
        advance: 0,
        balance_status: "due",
        transaction_count: 2,
        household_id: 10,
        household_name: "Ramesh Family",
        household_role: "primary",
        aliases: [],
        created_at: "2026-12-10T10:00:00+05:30",
        updated_at: "2026-12-10T10:00:00+05:30",
      },
      {
        id: 2,
        store_id: 1,
        customer_code: "CUST-0002",
        name: "Ravi Kumar",
        phone: "9876500002",
        alternate_phone: "",
        address: "",
        notes: "",
        account_type: "household",
        status: "active",
        balance_paise: 0,
        balance: 0,
        outstanding_paise: 0,
        outstanding: 0,
        advance_paise: 0,
        advance: 0,
        balance_status: "settled",
        transaction_count: 1,
        household_id: 10,
        household_name: "Ramesh Family",
        household_role: "family_member",
        aliases: [],
        created_at: "2026-12-10T10:00:00+05:30",
        updated_at: "2026-12-10T10:00:00+05:30",
      },
    ];

    const household = {
      id: 10,
      store_id: 1,
      primary_customer_id: 1,
      primary_customer_name: "Ramesh Kumar",
      primary_customer_code: "CUST-0001",
      household_name: "Ramesh Family",
      notes: "Monthly household",
      status: "active",
      balance_paise: 15000,
      balance: 150,
      outstanding_paise: 15000,
      outstanding: 150,
      advance_paise: 0,
      advance: 0,
      balance_status: "due",
      member_count: 2,
      members: [
        {
          id: 100,
          store_id: 1,
          household_id: 10,
          customer_id: 1,
          customer_name: "Ramesh Kumar",
          customer_code: "CUST-0001",
          phone: "9876543210",
          relationship: "primary",
          role: "primary",
          can_make_purchases: true,
          can_make_payments: true,
          status: "active",
          created_at: "2026-12-10T10:00:00+05:30",
          updated_at: "2026-12-10T10:00:00+05:30",
        },
        {
          id: 101,
          store_id: 1,
          household_id: 10,
          customer_id: 2,
          customer_name: "Ravi Kumar",
          customer_code: "CUST-0002",
          phone: "9876500002",
          relationship: "son",
          role: "family_member",
          can_make_purchases: true,
          can_make_payments: false,
          status: "active",
          created_at: "2026-12-10T10:00:00+05:30",
          updated_at: "2026-12-10T10:00:00+05:30",
        },
      ],
      created_at: "2026-12-10T10:00:00+05:30",
      updated_at: "2026-12-10T10:00:00+05:30",
    };

    const statement = {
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
          purchased_by_name: "Ravi Kumar",
          paid_by_name: null,
          recorded_by_name: "Sai Owner",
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
          paid_by_name: "Ramesh Kumar",
          recorded_by_name: "Sai Owner",
          description: "UPI payment",
          created_at: "2026-12-10T12:00:00+05:30",
          is_reversed: false,
        },
      ],
    };

    await page.route("**/api/**", async (route) => {
      const request = route.request();
      const urlObj = new URL(request.url());
      const { pathname, searchParams } = urlObj;
      const method = request.method();
      const json = (body, status = 200) =>
        route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

      if (method === "POST" && pathname === "/api/v1/auth/login") {
        return json({ access_token: "e2e-jwt", token_type: "bearer", user: ownerUser });
      }
      if (pathname === "/api/v1/auth/me") return json(ownerUser);
      if (pathname === "/api/v1/stores") {
        return json([{ id: 1, name: "Sai's General Store", owner_name: "Sai Owner" }]);
      }
      if (pathname === "/api/v1/dashboard") {
        return json({ total_outstanding: 150, collected_today: 200, credit_today: 350, expenses_today: 0 });
      }
      if (pathname === "/api/v1/transactions" && method === "GET") return json([]);
      if (pathname === "/api/v1/customers" && method === "GET") {
        if (searchParams.get("paginated") === "true") {
          return json({ items: customers, total: customers.length, page: 1, page_size: 20 });
        }
        return json(customers);
      }
      if (pathname === "/api/v1/customers/1" && method === "GET") return json(customers[0]);
      if (pathname === "/api/v1/customers/1/statement") return json({ customer: customers[0], ...statement });
      if (pathname === "/api/v1/households" && method === "GET") return json([household]);
      if (pathname === "/api/v1/households/10" && method === "GET") return json(household);
      if (pathname === "/api/v1/households/10/statement") return json({ household, ...statement });
      if (pathname === "/api/v1/interpret" && method === "POST") {
        return json({
          action: "transaction",
          kind: "credit",
          amount: 300,
          customer: "Ramesh Kumar",
          customer_id: 1,
          household_id: 10,
          household_name: "Ramesh Family",
          purchased_by_customer_id: 2,
          purchased_by_name: "Ravi Kumar",
          customer_is_new: false,
          note: "Groceries",
          message: "Add ₹300 credit to Ramesh Kumar's account (purchased by Ravi Kumar).",
          response_language: "en-IN",
          requires_confirmation: true,
        });
      }
      if (pathname === "/api/v1/transactions" && method === "POST") {
        const body = request.postDataJSON();
        return json({
          id: 99,
          kind: body.kind,
          amount: body.amount,
          customer: body.customer || "Ramesh Kumar",
          balance: 450,
          message: "₹300 has been added to Ramesh Kumar's account.",
          created_at: "2026-12-10T12:30:00+05:30",
          replayed: false,
        });
      }
      return json({ detail: "Not mocked" }, 404);
    });

    await page.route("**/health", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ status: "ok", storage_mode: "persistent" }),
      })
    );

    await page.goto("/");
    await page.getByLabel("Email").fill("sai@bolhisab.in");
    await page.getByLabel("Password").fill("Pass12345");
    await page.getByRole("button", { name: "Sign in" }).click();

    await expect(page.getByRole("button", { name: "Households", exact: true })).toBeVisible();

    // Navigate to Customers -> open Ramesh Kumar detail & statement
    await page.getByRole("button", { name: "Customers", exact: true }).click();
    await expect(page.getByTestId("customers-page")).toBeVisible();
    await page.getByText("Ramesh Kumar").first().click();
    await expect(page.getByTestId("customer-detail-page")).toBeVisible();
    await expect(page.getByTestId("statement-panel")).toBeVisible();
    await expect(page.getByText("Buyer: Ravi Kumar")).toBeVisible();

    // Navigate to Households -> verify household detail & family member permissions
    await page.getByRole("button", { name: "Households", exact: true }).click();
    await expect(page.getByTestId("households-page")).toBeVisible();
    await page.getByText("Ramesh Family").first().click();
    await expect(page.getByTestId("household-detail-page")).toBeVisible();
    await expect(page.getByText("Purchases allowed · No payments")).toBeVisible();

    // Navigate back to Overview -> voice command with household & buyer attribution
    await page.getByRole("button", { name: "Overview", exact: true }).click();
    await page.getByLabel("Command").fill("Ravi bought 300 rupees on Ramesh's account.");
    await page.getByRole("button", { name: /Process command/i }).click();
    const reviewRegion = page.getByRole("region", { name: "Review before saving" });
    await expect(reviewRegion).toBeVisible();
    await expect(reviewRegion.getByText("Ramesh Family")).toBeVisible();
    await expect(reviewRegion.getByText("Ravi Kumar")).toBeVisible();
    await reviewRegion.getByRole("button", { name: /Confirm & save/i }).click();
    await expect(page.getByText(/Ramesh Kumar's account is updated\./).first()).toBeVisible();
  });
});
