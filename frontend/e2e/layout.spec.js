import { test, expect } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SCREENSHOT_DIR = path.resolve(here, "../../.kiro/specs/round3-stabilisation-core-feature/screenshots");
const WIDTHS = [375, 768, 1440];

const DASHBOARD = { total_outstanding: 750, collected_today: 0, credit_today: 0, expenses_today: 0 };
const CUSTOMERS = [{ id: 1, name: "Ramesh", phone: "", balance: 750 }];
const TRANSACTIONS = [];
const INTERPRET_CREDIT = {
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
};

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
const TEST_STORES = [
  {
    id: 1,
    name: "Sai's General Store",
    owner_name: "Shopkeeper",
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

// Replaces every API call with a fixture, so the layout depends only on the frontend.
async function mockApi(page) {
  await page.addInitScript(() => {
    localStorage.setItem("bolhisab.auth_token", "e2e-token");
    localStorage.setItem("bolhisab.active_store_id", "1");
    localStorage.setItem("bolhisab.display_language", "en-IN");
  });
  await page.route("**/api/**", (route) => {
    const request = route.request();
    const { pathname } = new URL(request.url());
    const method = request.method();
    const json = (body, status = 200) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

    if (pathname === "/api/v1/auth/me") return json(TEST_USER);
    if (pathname === "/api/v1/stores") return json(TEST_STORES);
    if (pathname === "/api/dashboard" || pathname === "/api/v1/dashboard") return json(DASHBOARD);
    if (pathname === "/api/customers" || pathname === "/api/v1/customers") return json(CUSTOMERS);
    if ((pathname === "/api/transactions" || pathname === "/api/v1/transactions") && method === "GET") {
      return json(TRANSACTIONS);
    }
    if (pathname === "/api/interpret" || pathname === "/api/v1/interpret") return json(INTERPRET_CREDIT);
    return json({ detail: "not found" }, 404);
  });
  await page.route("**/health", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ status: "ok", app: "BolHisab", storage_mode: "persistent" }),
    })
  );
}

async function expectNoHorizontalScroll(page) {
  const { scrollWidth, clientWidth } = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    clientWidth: document.documentElement.clientWidth,
  }));
  expect(scrollWidth, "page is wider than the viewport").toBeLessThanOrEqual(clientWidth + 1);
}

function screenshotPath(name) {
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
  return path.join(SCREENSHOT_DIR, name);
}

for (const width of WIDTHS) {
  test.describe(`${width}px`, () => {
    test.use({ viewport: { width, height: 900 } });

    test("main screen loads and has no horizontal scroll", async ({ page }) => {
      await mockApi(page);
      await page.goto("/");
      await expect(page.getByText("Ledger synced")).toBeVisible();
      await expect(page.getByRole("button", { name: /Process command/ })).toBeVisible();
      await expectNoHorizontalScroll(page);
      await page.screenshot({ path: screenshotPath(`main-${width}.png`), fullPage: true });
    });

    test("sidebar content stays inside the sidebar and the breadcrumb is not covered", async ({ page }) => {
      await mockApi(page);
      await page.goto("/");
      await expect(page.getByText("Ledger synced")).toBeVisible();

      const result = await page.evaluate(() => {
        const sidebar = document.querySelector(".sidebar").getBoundingClientRect();
        const overflowing = [];
        for (const el of document.querySelectorAll(".sidebar *")) {
          const r = el.getBoundingClientRect();
          if (r.width > 0 && r.right > sidebar.right + 1) {
            overflowing.push(`${el.tagName}.${String(el.className)}`);
          }
        }
        const crumb = document.querySelector(".breadcrumb").getBoundingClientRect();
        const topmost = document.elementFromPoint(crumb.left + 4, crumb.top + crumb.height / 2);
        return { overflowing, coveredBy: topmost ? topmost.className : null, inBreadcrumb: Boolean(topmost && topmost.closest(".breadcrumb")) };
      });

      expect(result.overflowing, "sidebar elements that spill past its edge").toEqual([]);
      expect(result.inBreadcrumb, `breadcrumb is covered by ${result.coveredBy}`).toBe(true);
    });

    test("review card has no horizontal scroll and its controls are visible", async ({ page }) => {
      await mockApi(page);
      await page.goto("/");
      await expect(page.getByText("Ledger synced")).toBeVisible();

      await page.getByLabel("Command").fill("Ramesh credit 500");
      await page.getByRole("button", { name: /Process command/ }).click();
      const confirm = page.getByRole("button", { name: /Confirm & save/ });
      await expect(confirm).toBeVisible();
      await expect(page.getByRole("button", { name: /Cancel/ })).toBeVisible();
      await expect(page.getByLabel("AMOUNT", { exact: true })).toBeVisible();
      await expectNoHorizontalScroll(page);

      const box = await confirm.boundingBox();
      expect(box, "confirm button has a layout box").not.toBeNull();
      expect(box.x + box.width, "confirm button is inside the viewport").toBeLessThanOrEqual(width);
      expect(box.x, "confirm button starts inside the viewport").toBeGreaterThanOrEqual(0);

      await page.screenshot({ path: screenshotPath(`review-${width}.png`), fullPage: true });
    });
  });
}
