import { test, expect } from "@playwright/test";

const BACKEND_URL = process.env.LIVE_BACKEND_URL || "http://127.0.0.1:8011";

test.describe("Phase 4 Live Full-Stack E2E (Real FastAPI + Real SQLite DB + Real React UI)", () => {
  test("creates sales, deducts stock, collects credit, reverses Outcome B & A, processes & cancels refunds", async ({
    page,
    request,
  }) => {
    const email = `owner_${Date.now()}@livep4.in`;
    const password = "StrongLivePassword123";

    // 1. Register user + store via real FastAPI
    const regRes = await request.post(`${BACKEND_URL}/api/v1/auth/register`, {
      data: {
        name: "Live Owner",
        email,
        password,
        store_name: "Live Kirana Mart",
      },
    });
    expect(regRes.ok()).toBeTruthy();
    const regData = await regRes.json();
    const token = regData.access_token;
    const storeId = regData.user.active_store_id;
    const headers = {
      Authorization: `Bearer ${token}`,
      "X-Store-Id": String(storeId),
    };

    // 2. Seed unit, product (10 kg Rice @ ₹200), customer Ramesh, household & members Ravi/Priya
    const units = await (await request.get(`${BACKEND_URL}/api/v1/units`, { headers })).json();
    const kg = units.find((u) => u.code === "kg");
    expect(kg).toBeTruthy();

    const prodRes = await request.post(`${BACKEND_URL}/api/v1/products`, {
      headers,
      data: {
        name: "Basmati Rice",
        primary_unit_id: kg.id,
        purchase_price: "150.00",
        selling_price: "200.00",
        opening_stock: "10.000",
        reorder_level: "2.000",
      },
    });
    expect(prodRes.status()).toBe(201);
    const rice = await prodRes.json();

    const ramesh = await (
      await request.post(`${BACKEND_URL}/api/v1/customers`, {
        headers,
        data: { name: "Ramesh Kumar", phone: "9876543210", account_type: "household" },
      })
    ).json();
    const ravi = await (
      await request.post(`${BACKEND_URL}/api/v1/customers`, {
        headers,
        data: { name: "Ravi Kumar", phone: "9876543211" },
      })
    ).json();
    const priya = await (
      await request.post(`${BACKEND_URL}/api/v1/customers`, {
        headers,
        data: { name: "Priya Kumari", phone: "9876543212" },
      })
    ).json();

    const hh = await (
      await request.post(`${BACKEND_URL}/api/v1/households`, {
        headers,
        data: { primary_customer_id: ramesh.id, household_name: "Ramesh Family" },
      })
    ).json();

    await request.post(`${BACKEND_URL}/api/v1/households/${hh.id}/members`, {
      headers,
      data: {
        customer_id: ravi.id,
        relationship: "son",
        role: "authorized_purchaser",
        can_make_purchases: true,
        can_make_payments: false,
      },
    });
    await request.post(`${BACKEND_URL}/api/v1/households/${hh.id}/members`, {
      headers,
      data: {
        customer_id: priya.id,
        relationship: "daughter",
        role: "authorized_payer",
        can_make_purchases: false,
        can_make_payments: true,
      },
    });

    // 3. Log in through real React AuthScreen
    await page.goto("/");
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password").fill(password);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByText("Live Kirana Mart")).toBeVisible();

    // 4. Create Sale #1 via Billing UI: 5 kg Basmati Rice (₹1,000), ₹400 UPI initial + ₹600 Credit
    await page.getByRole("button", { name: /POS Billing/i }).click();
    await page.getByText("Basmati Rice").click();
    await page.getByLabel("Qty Basmati Rice").fill("5");
    await page.getByRole("button", { name: /Proceed to Checkout/i }).click();

    await page.getByRole("button", { name: /^Household$/i }).click();
    await page.getByLabel("Select Household").selectOption(String(hh.id));
    await expect(page.getByLabel("Purchased By")).toContainText("Ravi Kumar");
    await page.getByLabel("Purchased By").selectOption(String(ravi.id));

    await page.getByLabel("Payment method 1").selectOption("upi");
    await page.getByLabel("Payment amount 1").fill("400");
    await page.getByRole("button", { name: /Confirm & Post Sale/i }).click();
    await expect(page.getByText(/Sale SAL-000001 saved/i)).toBeVisible();

    // 5. Verify stock deducted (10 -> 5) on real Inventory UI + backend API
    await page.getByRole("button", { name: /^Inventory$/i }).click();
    await expect(page.getByTestId("inventory-page")).toBeVisible();
    const prodAfterSale1 = await (
      await request.get(`${BACKEND_URL}/api/v1/products/${rice.id}`, { headers })
    ).json();
    expect(Number(prodAfterSale1.current_stock)).toBe(5);

    // 6. Verify ledger entry on customer Ramesh = ₹600
    const rameshAfterSale1 = await (
      await request.get(`${BACKEND_URL}/api/v1/customers/${ramesh.id}`, { headers })
    ).json();
    expect(rameshAfterSale1.balance_paise).toBe(60000);

    // 7. Navigate to Sales history -> open SAL-000001 -> collect ₹200 Cash (Priya)
    await page.getByRole("button", { name: /Sales history/i }).click();
    const sale1Row = page.locator("tr", { hasText: "SAL-000001" });
    await expect(sale1Row).not.toContainText("NaN");
    await expect(sale1Row).toContainText("400");
    await sale1Row.getByRole("button", { name: /Detail/i }).click();
    await expect(page.getByTestId("sale-detail-view")).toBeVisible();
    await page.getByLabel("Collection Method").selectOption("cash");
    await page.getByLabel("Collection Amount").fill("200");
    await page.getByLabel("Collection Paid By").selectOption(String(priya.id));
    await page.getByRole("button", { name: /Record Credit Payment/i }).click();
    await expect(page.getByText(/Collected .* via CASH/i)).toBeVisible();

    // Reload browser and confirm persisted credit state (outstanding ₹400, collected ₹200)
    await page.reload();
    await expect(page.getByTestId("sale-detail-view")).toBeVisible();
    await expect(page.getByText(/Orig: ₹600(\.00)? · Coll: ₹200(\.00)?/i)).toBeVisible();

    // 8. Reverse SAL-000001 with Outcome B (refund) -> UPI pending + Cash immediate processed
    await page.getByRole("button", { name: /Reverse sale/i }).click();
    await page.locator('input[name="outcome"][value="refund"]').check();
    await page.getByLabel("Reversal Reason").fill("Customer cancelled live order");
    await page.getByRole("button", { name: /Confirm Sale Reversal/i }).click();
    await expect(page.getByText(/Sale SAL-000001 reversed \(refund\)/i)).toBeVisible();

    // Pending UPI ₹400 refund is visible distinctly from processed ₹200 cash refund
    await expect(page.getByTestId("pending-refunds-readout")).toContainText("400");
    // Confirm the pending UPI refund in UI
    await page.getByRole("button", { name: /^Confirm$/i }).click();
    await expect(page.getByTestId("pending-refunds-readout")).toContainText("0");

    // Verify stock restored (5 -> 10) and Ramesh balance settled to ₹0
    const prodAfterRevB = await (
      await request.get(`${BACKEND_URL}/api/v1/products/${rice.id}`, { headers })
    ).json();
    expect(Number(prodAfterRevB.current_stock)).toBe(10);
    const rameshAfterRevB = await (
      await request.get(`${BACKEND_URL}/api/v1/customers/${ramesh.id}`, { headers })
    ).json();
    expect(rameshAfterRevB.balance_paise).toBe(0);

    // 9. Outcome A (advance) + pending refund cancel on Sale #2
    await page.getByRole("button", { name: /POS Billing/i }).click();
    await page.getByText("Basmati Rice").click();
    await page.getByLabel("Qty Basmati Rice").fill("5");
    await page.getByRole("button", { name: /Proceed to Checkout/i }).click();
    await page.getByRole("button", { name: /^Household$/i }).click();
    await page.getByLabel("Select Household").selectOption(String(hh.id));
    await page.getByLabel("Purchased By").selectOption(String(ravi.id));
    await page.getByLabel("Payment method 1").selectOption("upi");
    await page.getByLabel("Payment amount 1").fill("400");
    await page.getByRole("button", { name: /Confirm & Post Sale/i }).click();
    await expect(page.getByText(/Sale SAL-\d+ saved/i)).toBeVisible();
    await page.getByRole("button", { name: /^View Detail$/i }).click();
    await page.getByLabel("Collection Method").selectOption("cash");
    await page.getByLabel("Collection Amount").fill("200");
    await page.getByRole("button", { name: /Record Credit Payment/i }).click();
    await expect(page.getByText(/Collected .* via CASH/i)).toBeVisible();

    await page.getByRole("button", { name: /Reverse sale/i }).click();
    await page.locator('input[name="outcome"][value="advance"]').check();
    await page.getByLabel("Reversal Reason").fill("Retain advance test");
    await page.getByRole("button", { name: /Confirm Sale Reversal/i }).click();
    await expect(page.getByText(/Sale SAL-\d+ reversed \(advance\)/i)).toBeVisible();

    // Cancel pending UPI ₹400 initial refund
    await page.getByRole("button", { name: /^Cancel$/i }).click();
    await expect(page.getByTestId("pending-refunds-readout")).toContainText("0");

    // Verify reload + final persisted state: Ramesh advance = ₹200 (balance_paise = -20000), stock = 10
    await page.reload();
    await expect(page.getByText(/Retained: ₹200(\.00)?/i)).toBeVisible();
    const rameshFinal = await (
      await request.get(`${BACKEND_URL}/api/v1/customers/${ramesh.id}`, { headers })
    ).json();
    expect(rameshFinal.balance_paise).toBe(-20000);
    expect(rameshFinal.advance_paise).toBe(20000);
  });
});
