import { test, expect } from "@playwright/test";

const BACKEND_URL = process.env.LIVE_BACKEND_URL || "http://127.0.0.1:8011";

test.describe("Phase 5 Live Full-Stack E2E (Real FastAPI + Real SQLite DB + Real React UI)", () => {
  test("performs mixed-condition partial return, retains advance, applies advance at checkout, and persists across reload", async ({
    page,
    request,
  }) => {
    const email = `owner_p5_${Date.now()}@livep5.in`;
    const password = "StrongLivePassword123";

    const regRes = await request.post(`${BACKEND_URL}/api/v1/auth/register`, {
      data: {
        name: "Live P5 Owner",
        email,
        password,
        store_name: "Phase5 Live Kirana",
      },
    });
    expect(regRes.ok()).toBeTruthy();
    const regData = await regRes.json();
    const headers = {
      Authorization: `Bearer ${regData.access_token}`,
      "X-Store-Id": String(regData.user.active_store_id),
    };

    const units = await (await request.get(`${BACKEND_URL}/api/v1/units`, { headers })).json();
    const pcs = units.find((u) => u.code === "pcs");
    expect(pcs).toBeTruthy();

    const prodRes = await request.post(`${BACKEND_URL}/api/v1/products`, {
      headers,
      data: {
        name: "Aashirvaad Atta",
        primary_unit_id: pcs.id,
        purchase_price: "80.00",
        selling_price: "100.00",
        opening_stock: "20.000",
        reorder_level: "2.000",
      },
    });
    expect(prodRes.status()).toBe(201);
    const atta = await prodRes.json();

    const ramesh = await (
      await request.post(`${BACKEND_URL}/api/v1/customers`, {
        headers,
        data: { name: "Ramesh Live", phone: "9876543299" },
      })
    ).json();

    // 1. Log in through real React UI
    await page.goto("/");
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password").fill(password);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByText("Phase5 Live Kirana")).toBeVisible();

    // 2. Create Sale #1: 5 pcs Atta (₹500), ₹200 UPI + ₹300 Credit
    await page.getByRole("button", { name: /POS Billing/i }).click();
    await page.getByText("Aashirvaad Atta").click();
    await page.getByLabel("Qty Aashirvaad Atta").fill("5");
    await page.getByRole("button", { name: /Proceed to Checkout/i }).click();

    await page.getByRole("button", { name: /^Customer$/i }).click();
    await page.getByLabel("Select Customer").selectOption(String(ramesh.id));
    await page.getByLabel("Payment method 1").selectOption("upi");
    await page.getByLabel("Payment amount 1").fill("200");
    await page.getByRole("button", { name: /Confirm & Post Sale/i }).click();
    const s1Notice = page.getByText(/Sale SAL-\d+ saved/i);
    await expect(s1Notice).toBeVisible();
    const sale1Ref = (await s1Notice.textContent()).match(/SAL-\d+/)[0];

    // 3. Open sale1Ref -> Return Items (1 resalable + 1 damaged) -> verify RET- & stock = 16
    await page.getByRole("button", { name: /Sales history/i }).click();
    await page.locator("tr", { hasText: sale1Ref }).getByRole("button", { name: /Detail/i }).click();
    await expect(page.getByTestId("sale-detail-view")).toBeVisible();
    await page.getByRole("button", { name: /Return Items/i }).click();

    await page.getByLabel("Return Qty 1").fill("1");
    await page.getByRole("button", { name: /Add Condition \/ Item Split/i }).click();
    await page.getByLabel("Return Qty 2").fill("1");
    await page.getByLabel("Return Condition 2").selectOption("damaged");
    await page.getByLabel("Return Loss Reason 2").fill("Torn packet");
    await page.getByLabel("Partial Return Reason").fill("1 unopened, 1 torn");
    await page.getByRole("button", { name: /Confirm Partial Return/i }).click();

    await expect(page.getByTestId("partial-returns-history").getByText(/RET-\d+/)).toBeVisible();
    await expect(page.getByRole("button", { name: /Reverse sale/i })).toHaveCount(0);

    const prodAfterMix = await (
      await request.get(`${BACKEND_URL}/api/v1/products/${atta.id}`, { headers })
    ).json();
    expect(Number(prodAfterMix.current_stock)).toBe(16);

    // 4. Create Sale #2: 2 pcs Atta (₹200 UPI), then return all 2 pcs as customer advance
    await page.getByRole("button", { name: /POS Billing/i }).click();
    await page.getByText("Aashirvaad Atta").click();
    await page.getByLabel("Qty Aashirvaad Atta").fill("2");
    await page.getByRole("button", { name: /Proceed to Checkout/i }).click();
    await page.getByRole("button", { name: /^Customer$/i }).click();
    await page.getByLabel("Select Customer").selectOption(String(ramesh.id));
    await page.getByLabel("Payment method 1").selectOption("upi");
    await page.getByLabel("Payment amount 1").fill("200");
    await page.getByRole("button", { name: /Confirm & Post Sale/i }).click();
    const s2Notice = page.getByText(/Sale SAL-\d+ saved/i);
    await expect(s2Notice).toBeVisible();
    const sale2Ref = (await s2Notice.textContent()).match(/SAL-\d+/)[0];

    await page.getByRole("button", { name: /Sales history/i }).click();
    await page.locator("tr", { hasText: sale2Ref }).getByRole("button", { name: /Detail/i }).click();
    await page.getByRole("button", { name: /Return Items/i }).click();
    await page.getByLabel("Return Qty 1").fill("2");
    await page.getByLabel("Return Outcome").selectOption("advance");
    await page.getByLabel("Partial Return Reason").fill("Retain advance for next bill");
    await page.getByRole("button", { name: /Confirm Partial Return/i }).click();
    await expect(page.getByTestId("partial-returns-history").getByText(/RET-\d+/)).toBeVisible();

    // 5. Create Sale #3: 5 pcs Atta (₹500 on credit), apply ₹200 advance at checkout, verify persistence
    await page.getByRole("button", { name: /POS Billing/i }).click();
    await page.getByText("Aashirvaad Atta").click();
    await page.getByLabel("Qty Aashirvaad Atta").fill("5");
    await page.getByRole("button", { name: /Proceed to Checkout/i }).click();
    await page.getByRole("button", { name: /^Customer$/i }).click();
    await page.getByLabel("Select Customer").selectOption(String(ramesh.id));

    await expect(page.getByLabel("Apply Customer Advance")).toBeVisible();
    await page.getByRole("button", { name: "Full Credit" }).click();
    await page.getByLabel("Apply Customer Advance").check();
    await page.getByLabel("Checkout Advance Amount").fill("200");
    await page.getByRole("button", { name: /Confirm & Post Sale/i }).click();
    const s3Notice = page.getByText(/Sale SAL-\d+ saved/i);
    await expect(s3Notice).toBeVisible();
    const sale3Ref = (await s3Notice.textContent()).match(/SAL-\d+/)[0];

    await page.reload();
    await page.getByRole("button", { name: /Sales history/i }).click();
    const sale3Row = page.locator("tr", { hasText: sale3Ref });
    await expect(sale3Row).toBeVisible();
    await sale3Row.getByRole("button", { name: /Detail/i }).click();
    await expect(page.getByText(/Adv Applied: ₹200\.00/i)).toBeVisible();
    await expect(page.getByText(/Outstanding sale credit: ₹300\.00/i)).toBeVisible();
  });
});
