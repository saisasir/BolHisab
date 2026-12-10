import { test, expect } from "@playwright/test";

test.describe("Phase 1.1 Browser E2E Flows", () => {
  test("login, protected routes, store switch, settings persistence, tx flow, 401 & logout", async ({
    page,
  }) => {
    let currentUser = {
      id: 1,
      name: "Sai Owner",
      email: "sai@bolhisab.in",
      phone: "9876543210",
      display_language: "en-IN",
      voice_input_language: "auto",
      voice_response_language: "en-IN",
      active_store_id: 1,
      stores: [
        { store_id: 1, store_name: "Sai's General Store", role: "owner" },
        { store_id: 2, store_name: "Branch Two", role: "owner" },
      ],
    };

    const stores = [
      {
        id: 1,
        name: "Sai's General Store",
        owner_name: "Sai Owner",
        phone: "9876543210",
        address: "Hyderabad",
        gstin: "",
        upi_vpa: "sai@upi",
        default_display_language: "en-IN",
        default_voice_input_language: "auto",
        default_voice_response_language: "en-IN",
        role: "owner",
        is_active: true,
      },
      {
        id: 2,
        name: "Branch Two",
        owner_name: "Sai Owner",
        phone: "",
        address: "",
        gstin: "",
        upi_vpa: "",
        default_display_language: "en-IN",
        default_voice_input_language: "auto",
        default_voice_response_language: "en-IN",
        role: "owner",
        is_active: true,
      },
    ];

    let forceUnauthorized = false;

    await page.route("**/api/**", async (route) => {
      const request = route.request();
      const { pathname } = new URL(request.url());
      const method = request.method();
      const headers = request.headers();
      const json = (body, status = 200) =>
        route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

      if (method === "POST" && pathname === "/api/v1/auth/login") {
        return json({ access_token: "e2e-jwt", token_type: "bearer", user: currentUser });
      }
      if (method === "POST" && pathname === "/api/v1/auth/logout") {
        return json({ status: "ok" });
      }

      if (forceUnauthorized) {
        return json({ detail: "Authentication required." }, 401);
      }

      if (pathname === "/api/v1/auth/me") return json(currentUser);
      if (pathname === "/api/v1/stores") return json(stores);
      if (method === "PATCH" && pathname.startsWith("/api/v1/stores/")) {
        const sid = Number(pathname.split("/").pop());
        const body = request.postDataJSON();
        const target = stores.find((s) => s.id === sid);
        if (body.switch_to) currentUser = { ...currentUser, active_store_id: sid };
        if (body.name && target) target.name = body.name;
        return json(target);
      }
      if (method === "PATCH" && pathname === "/api/v1/users/me/preferences") {
        const body = request.postDataJSON();
        currentUser = { ...currentUser, ...body };
        return json(currentUser);
      }
      if (pathname === "/api/v1/dashboard") {
        const sid = Number(headers["x-store-id"] || 1);
        return json(
          sid === 2
            ? { total_outstanding: 150, collected_today: 0, credit_today: 150, expenses_today: 0 }
            : { total_outstanding: 750, collected_today: 0, credit_today: 0, expenses_today: 0 }
        );
      }
      if (pathname === "/api/v1/customers") {
        const sid = Number(headers["x-store-id"] || 1);
        return json(
          sid === 2
            ? [{ id: 20, name: "BranchBuyer", phone: "", balance: 150 }]
            : [{ id: 1, name: "Ramesh", phone: "", balance: 750 }]
        );
      }
      if (pathname === "/api/v1/transactions" && method === "GET") return json([]);
      if (pathname === "/api/v1/interpret" && method === "POST") {
        return json({
          action: "transaction",
          kind: "credit",
          amount: 500,
          customer: "Ramesh",
          customer_is_new: false,
          note: "Items sold on credit",
          message: "Add ₹500.00 credit to Ramesh's account.",
          requires_confirmation: true,
          transcript: "Ramesh credit 500",
          current_balance: 750,
          new_balance: 1250,
        });
      }
      if (pathname === "/api/v1/transactions" && method === "POST") {
        return json({
          id: 99,
          kind: "credit",
          amount: 500,
          customer: "Ramesh",
          balance: 1250,
          message: "Transaction saved successfully.",
          created_at: "2026-12-10T10:00:00.000+05:30",
          replayed: false,
        });
      }
      return json({ detail: "not found" }, 404);
    });

    await page.route("**/health", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ status: "ok", app: "BolHisab", storage_mode: "persistent" }),
      })
    );

    // 1. Unauthenticated protected route redirects to /login.
    await page.goto("/settings");
    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByText("Sign in to BolHisab")).toBeVisible();

    // 2. Sign in and land on Overview with store 1 data.
    await page.getByLabel("Email").fill("sai@bolhisab.in");
    await page.getByLabel("Password").fill("password123");
    await page.getByRole("button", { name: /Sign in/ }).click();
    await expect(page.getByText("Ledger synced")).toBeVisible();
    await expect(page.getByText("Ramesh")).toBeVisible();

    // 3. Existing customer/transaction workflow (interpret -> review -> confirm).
    await page.getByLabel("Command").fill("Ramesh credit 500");
    await page.getByRole("button", { name: /Process command/ }).click();
    await expect(page.getByRole("button", { name: /Confirm & save/ })).toBeVisible();
    await page.getByRole("button", { name: /Confirm & save/ }).click();
    await expect(page.getByText(/Undo/)).toBeVisible();

    // 4. Store switching updates store data cleanly.
    await page.getByLabel("Switch store").selectOption("2");
    await expect(page.getByText("BranchBuyer")).toBeVisible();

    // 5. Settings updates & language preference persistence across reload.
    await page.getByRole("button", { name: "Settings" }).click();
    await expect(page.getByText("Language & Voice Preferences")).toBeVisible();
    await page.getByLabel("Application Display Language").selectOption("hi-IN");
    await page.getByLabel("Voice Input Language").selectOption("auto");
    await page.getByLabel("Voice Response Language").selectOption("te-IN");
    await page.getByRole("button", { name: /Save language preferences/ }).click();

    // UI switches to Hindi navigation after save & reload preserves preferences.
    await expect(page.getByRole("button", { name: "ग्राहक" })).toBeVisible();
    await page.reload();
    await expect(page.getByRole("button", { name: "ग्राहक" })).toBeVisible();

    // 6. Logout clears session and returns to login.
    await page.getByRole("button", { name: "लॉग आउट" }).click();
    await expect(page.getByText("Sign in to BolHisab")).toBeVisible();

    // 7. Re-login (UI is still in Hindi) and trigger 401 unauthorized -> redirects back to /login.
    await page.getByLabel("Email").fill("sai@bolhisab.in");
    await page.getByLabel("Password").fill("password123");
    await page.locator("button[type='submit']").click();
    await expect(page.getByText("खाता सिंक हो गया")).toBeVisible();

    forceUnauthorized = true;
    await page.getByRole("button", { name: "डेटा रीफ़्रेश करें" }).click();
    await expect(page.getByText("Sign in to BolHisab")).toBeVisible();
  });
});
