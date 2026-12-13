import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, fireEvent, act, cleanup } from "@testing-library/react";
import App from "../App.jsx";

const DASHBOARD = { total_outstanding: 750, collected_today: 0, credit_today: 0, expenses_today: 0 };
const CUSTOMERS = [{ id: 1, name: "Ramesh", phone: "", balance: 750 }];
const TEST_USER = {
  id: 1,
  name: "Shop owner",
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
    owner_name: "Shop owner",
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
const SAVE_RESULT = {
  id: 9,
  kind: "credit",
  amount: 500,
  customer: "Ramesh",
  balance: 1250,
  message: "Transaction saved successfully.",
  created_at: "2026-12-09T10:00:00.000+05:30",
  replayed: false,
};

function json(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

// Installs a fetch mock. `overrides` maps "METHOD /path" to a handler returning a Response.
function installFetch(overrides = {}) {
  localStorage.setItem("bolhisab.auth_token", "test-jwt-token");
  localStorage.setItem("bolhisab.active_store_id", "1");
  localStorage.setItem("bolhisab.display_language", "en-IN");
  const calls = [];
  const defaults = {
    "GET /api/v1/auth/me": () => json(TEST_USER),
    "GET /api/v1/stores": () => json(TEST_STORES),
    "GET /api/v1/dashboard": () => json(DASHBOARD),
    "GET /api/v1/customers": () => json(CUSTOMERS),
    "GET /api/v1/transactions": () => json([]),
    "GET /api/dashboard": () => json(DASHBOARD),
    "GET /api/customers": () => json(CUSTOMERS),
    "GET /api/transactions": () => json([]),
    "GET /health": () => json({ status: "ok", app: "BolHisab", storage_mode: "persistent" }),
    "POST /api/v1/interpret": () => json(INTERPRET_CREDIT),
    "POST /api/v1/transactions": () => json(SAVE_RESULT),
    "POST /api/interpret": () => json(INTERPRET_CREDIT),
    "POST /api/transactions": () => json(SAVE_RESULT),
  };
  globalThis.fetch = vi.fn(async (url, init = {}) => {
    const path = String(url).split("?")[0];
    const method = (init.method || "GET").toUpperCase();
    const key = `${method} ${path}`;
    calls.push({ key, body: init.body ? JSON.parse(init.body) : null });
    const handler = overrides[key] || overrides[key.replace("/api/v1", "/api")] || defaults[key];
    if (!handler) return json({ detail: "not found" }, 404);
    return handler(init);
  });
  return calls;
}

function countCalls(calls, key) {
  return calls.filter((c) => c.key === key).length;
}

async function speakCommand(text) {
  fireEvent.change(screen.getByLabelText("Command"), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: /Process command/ }));
}

async function waitForSynced() {
  await waitFor(() => expect(screen.getByText("Ledger synced")).toBeTruthy());
}

// A recogniser that the tests can drive.
class MockRecognition {
  static instances = [];
  constructor() {
    this.lang = "";
    this.interimResults = false;
    this.continuous = true;
    this.onresult = null;
    this.onerror = null;
    this.onend = null;
    MockRecognition.instances.push(this);
  }
  start() {}
  abort() {}
  stop() {}
}

beforeEach(() => {
  MockRecognition.instances = [];
});

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.useRealTimers();
  vi.restoreAllMocks();
  delete globalThis.SpeechRecognition;
  delete globalThis.webkitSpeechRecognition;
});

describe("confirm and save", () => {
  it("two fast confirm clicks send one POST /api/transactions", async () => {
    const calls = installFetch();
    render(<App />);
    await waitForSynced();

    await speakCommand("Ramesh credit 500");
    await waitFor(() => screen.getByRole("button", { name: /Confirm & save/ }));

    const confirm = screen.getByRole("button", { name: /Confirm & save/ });
    fireEvent.click(confirm);
    fireEvent.click(confirm);

    await waitFor(() => expect(screen.getByText(/account is updated/)).toBeTruthy());
    expect(countCalls(calls, "POST /api/v1/transactions")).toBe(1);
  });

  it("disables confirm and shows Saving while the save is in flight", async () => {
    let resolveSave;
    installFetch({
      "POST /api/transactions": () =>
        new Promise((resolve) => {
          resolveSave = () => resolve(json(SAVE_RESULT));
        }),
    });
    render(<App />);
    await waitForSynced();
    await speakCommand("Ramesh credit 500");
    await waitFor(() => screen.getByRole("button", { name: /Confirm & save/ }));

    fireEvent.click(screen.getByRole("button", { name: /Confirm & save/ }));
    await waitFor(() => screen.getByRole("button", { name: /Saving/ }));
    expect(screen.getByRole("button", { name: /Saving/ }).disabled).toBe(true);
    expect(screen.getByRole("button", { name: /Process command/ }).disabled).toBe(true);

    await act(async () => {
      resolveSave();
    });
    await waitFor(() => expect(screen.getByText(/account is updated/)).toBeTruthy());
  });

  it("keeps the draft and re-enables confirm when the save fails with a server error", async () => {
    installFetch({
      "POST /api/transactions": () => json({ detail: "database is locked" }, 500),
    });
    render(<App />);
    await waitForSynced();
    await speakCommand("Ramesh credit 500");
    await waitFor(() => screen.getByRole("button", { name: /Confirm & save/ }));

    fireEvent.click(screen.getByRole("button", { name: /Confirm & save/ }));
    await waitFor(() => expect(screen.getByText("Server error. Please try again.")).toBeTruthy());
    expect(screen.getByRole("button", { name: /Confirm & save/ }).disabled).toBe(false);
    expect(screen.getByText("Review before saving")).toBeTruthy();
    expect(screen.queryByText("database is locked")).toBeNull();
  });

  it("cancel discards the draft and shows the exact message", async () => {
    installFetch();
    render(<App />);
    await waitForSynced();
    await speakCommand("Ramesh credit 500");
    await waitFor(() => screen.getByRole("button", { name: /Cancel/ }));
    fireEvent.click(screen.getByRole("button", { name: /Cancel/ }));
    await waitFor(() => expect(screen.getByText("Cancelled. No changes were made.")).toBeTruthy());
    expect(screen.queryByRole("button", { name: /Confirm & save/ })).toBeNull();
  });
});

describe("undo control", () => {
  it("appears after a save and disappears after 30 seconds", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    installFetch();
    render(<App />);
    await waitForSynced();
    await speakCommand("Ramesh credit 500");
    await waitFor(() => screen.getByRole("button", { name: /Confirm & save/ }));
    fireEvent.click(screen.getByRole("button", { name: /Confirm & save/ }));

    await waitFor(() => expect(screen.getByRole("button", { name: /Undo/ })).toBeTruthy());

    // Flush effects first, so the countdown interval exists before the clock moves.
    await act(async () => {});
    await act(async () => {
      vi.advanceTimersByTime(31000);
    });
    expect(screen.queryByRole("button", { name: /Undo/ })).toBeNull();
  });
});

describe("review validation in the UI", () => {
  it("shows inline messages for a bad amount and a missing customer, and disables confirm", async () => {
    installFetch();
    render(<App />);
    await waitForSynced();
    await speakCommand("Ramesh credit 500");
    await waitFor(() => screen.getByRole("button", { name: /Confirm & save/ }));

    fireEvent.change(screen.getByDisplayValue("500.00"), { target: { value: "0" } });
    expect(screen.getByText("The amount must be more than 0.")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Confirm & save/ }).disabled).toBe(true);

    fireEvent.change(screen.getByDisplayValue("0"), { target: { value: "abc" } });
    expect(screen.getByText(/Enter an amount with up to 2 decimals/)).toBeTruthy();

    fireEvent.change(screen.getByDisplayValue("abc"), { target: { value: "100" } });
    fireEvent.change(screen.getByDisplayValue("Ramesh"), { target: { value: "  " } });
    expect(screen.getByText("Choose or type a customer name.")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Confirm & save/ }).disabled).toBe(true);
  });

  it("labels the second column TYPE for expenses", async () => {
    installFetch({
      "POST /api/interpret": () =>
        json({
          action: "transaction",
          kind: "expense",
          amount: 250,
          customer: null,
          customer_is_new: false,
          note: "vegetables",
          message: "Record a business expense of ₹250.00.",
          requires_confirmation: true,
          transcript: "Record 250 expense for vegetables",
        }),
    });
    render(<App />);
    await waitForSynced();
    await speakCommand("Record 250 expense for vegetables");
    await waitFor(() => screen.getByText("TYPE"));
    expect(screen.queryByText("CUSTOMER")).toBeNull();
  });
});

describe("voice states in the UI", () => {
  it("disables the mic and shows the required label when SpeechRecognition is missing", async () => {
    installFetch();
    render(<App />);
    await waitForSynced();
    const mic = screen.getByRole("button", { name: "Voice unavailable" });
    expect(mic.disabled).toBe(true);
    expect(screen.getByText(/Typing or Wispr Flow dictation into the command box works/)).toBeTruthy();
  });

  it("shows the microphone instructions for not-allowed", async () => {
    installFetch();
    globalThis.SpeechRecognition = MockRecognition;
    render(<App />);
    await waitForSynced();
    fireEvent.click(screen.getByRole("button", { name: "Start voice input" }));
    const recognition = MockRecognition.instances[0];
    await act(async () => {
      recognition.onerror({ error: "not-allowed" });
    });
    expect(screen.getByText(/Microphone access is blocked/)).toBeTruthy();
  });

  it("shows 'I didn't catch that' with a retry control for no-speech", async () => {
    installFetch();
    globalThis.SpeechRecognition = MockRecognition;
    render(<App />);
    await waitForSynced();
    fireEvent.click(screen.getByRole("button", { name: "Start voice input" }));
    await act(async () => {
      MockRecognition.instances[0].onerror({ error: "no-speech" });
    });
    expect(screen.getByText(/I didn't catch that/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
    expect(screen.getByLabelText("Command").disabled).toBe(false);
  });

  it("an empty final transcript shows 'I didn't catch that'", async () => {
    installFetch();
    globalThis.SpeechRecognition = MockRecognition;
    render(<App />);
    await waitForSynced();
    fireEvent.click(screen.getByRole("button", { name: "Start voice input" }));
    const recognition = MockRecognition.instances[0];
    await act(async () => {
      recognition.onresult({ resultIndex: 0, results: [{ 0: { transcript: "" }, isFinal: true }] });
      recognition.onend();
    });
    expect(screen.getByText(/I didn't catch that/)).toBeTruthy();
  });

  it("a final transcript is sent to interpret and shown in the review card", async () => {
    const calls = installFetch();
    globalThis.SpeechRecognition = MockRecognition;
    render(<App />);
    await waitForSynced();
    fireEvent.click(screen.getByRole("button", { name: "Start voice input" }));
    const recognition = MockRecognition.instances[0];
    await act(async () => {
      recognition.onresult({ resultIndex: 0, results: [{ 0: { transcript: "Ramesh credit 500" }, isFinal: true }] });
    });
    await waitFor(() => expect(screen.getByText(/You said/)).toBeTruthy());
    expect(countCalls(calls, "POST /api/v1/interpret")).toBe(1);
  });
});

describe("storage notice", () => {
  it("shows the temporary-storage notice when /health reports ephemeral", async () => {
    installFetch({
      "GET /health": () => json({ status: "ok", app: "BolHisab", storage_mode: "ephemeral" }),
    });
    render(<App />);
    await waitFor(() => expect(screen.getByText(/Demo data may reset/)).toBeTruthy());
  });

  it("does not show the notice when storage is persistent", async () => {
    installFetch();
    render(<App />);
    await waitForSynced();
    expect(screen.queryByText(/Demo data may reset/)).toBeNull();
  });
});

describe("spoken correction and confirmation", () => {
  it("'make it six hundred' fixes the amount, then 'yes' saves the corrected amount once", async () => {
    let interpretCalls = 0;
    const calls = installFetch({
      "POST /api/v1/interpret": () => {
        interpretCalls += 1;
        return json(
          interpretCalls === 1
            ? INTERPRET_CREDIT
            : { action: "transaction", kind: "expense", amount: 600, customer: null, note: "", message: "x" }
        );
      },
    });
    render(<App />);
    await waitForSynced();
    await speakCommand("Ramesh credit 500");
    await waitFor(() => screen.getByRole("button", { name: /Confirm & save/ }));

    await speakCommand("make it six hundred");
    await waitFor(() => expect(screen.getByDisplayValue("600.00")).toBeTruthy());
    expect(countCalls(calls, "POST /api/v1/transactions")).toBe(0);
    expect(calls.filter((c) => c.key === "POST /api/v1/interpret")[1].body.text).toBe("expense six hundred");

    await speakCommand("yes");
    await waitFor(() => expect(countCalls(calls, "POST /api/v1/transactions")).toBe(1));
    const save = calls.find((c) => c.key === "POST /api/v1/transactions");
    expect(save.body.amount).toBe(600);
    expect(save.body.customer).toBe("Ramesh");
  });

  it("an unreadable correction leaves the draft unchanged", async () => {
    let interpretCalls = 0;
    const calls = installFetch({
      "POST /api/v1/interpret": () => {
        interpretCalls += 1;
        return json(
          interpretCalls === 1
            ? INTERPRET_CREDIT
            : { action: "clarify", message: "not understood", options: [] }
        );
      },
    });
    render(<App />);
    await waitForSynced();
    await speakCommand("Ramesh credit 500");
    await waitFor(() => screen.getByRole("button", { name: /Confirm & save/ }));
    await speakCommand("make it banana");
    await waitFor(() => expect(screen.getByText(/couldn't understand that amount/)).toBeTruthy());
    expect(screen.getByDisplayValue("500.00")).toBeTruthy();
    expect(countCalls(calls, "POST /api/v1/transactions")).toBe(0);
  });

  it("'the customer is Suresh' switches to that saved customer and saves under their id", async () => {
    const calls = installFetch({
      "GET /api/v1/customers": () =>
        json([...CUSTOMERS, { id: 2, name: "Suresh", phone: "", balance: 0 }]),
    });
    render(<App />);
    await waitForSynced();
    await speakCommand("Ramesh credit 500");
    await waitFor(() => screen.getByRole("button", { name: /Confirm & save/ }));
    await speakCommand("no, the customer is Suresh");
    await waitFor(() => expect(screen.getByDisplayValue("Suresh")).toBeTruthy());
    await speakCommand("yes");
    await waitFor(() => expect(countCalls(calls, "POST /api/v1/transactions")).toBe(1));
    const save = calls.find((c) => c.key === "POST /api/v1/transactions");
    expect(save.body.customer).toBe("Suresh");
    expect(save.body.customer_id).toBe(2);
  });

  it("an unknown customer name changes nothing", async () => {
    const calls = installFetch();
    render(<App />);
    await waitForSynced();
    await speakCommand("Ramesh credit 500");
    await waitFor(() => screen.getByRole("button", { name: /Confirm & save/ }));
    await speakCommand("the customer is Zed");
    await waitFor(() => expect(screen.getByText(/don't know a customer named Zed/)).toBeTruthy());
    expect(screen.getByDisplayValue("Ramesh")).toBeTruthy();
    expect(countCalls(calls, "POST /api/v1/transactions")).toBe(0);
  });

  it("tapping a name option re-runs the original command with the full name", async () => {
    let calls = 0;
    const seen = installFetch({
      "POST /api/v1/interpret": () => {
        calls += 1;
        return json(
          calls === 1
            ? { action: "clarify", message: "Did you mean Ramesh Kumar? Tap the name, or say the full name.", options: ["Ramesh Kumar"] }
            : { ...INTERPRET_CREDIT, kind: "payment", customer: "Ramesh Kumar", amount: 300 }
        );
      },
    });
    render(<App />);
    await waitForSynced();
    await speakCommand("Ramesh paid 300");
    fireEvent.click(await screen.findByRole("button", { name: "Ramesh Kumar" }));
    await waitFor(() => expect(countCalls(seen, "POST /api/v1/interpret")).toBe(2));
    expect(seen.filter((c) => c.key === "POST /api/v1/interpret")[1].body.text).toBe("Ramesh Kumar paid 300");
  });

  it("tapping '5 rupees' re-runs the command with the unit added", async () => {
    let calls = 0;
    const seen = installFetch({
      "POST /api/v1/interpret": () => {
        calls += 1;
        return json(
          calls === 1
            ? { action: "clarify", message: "What does 5 mean? 5 rupees, 5 kilograms or 5 packets?", options: ["5 rupees", "5 kg"] }
            : INTERPRET_CREDIT
        );
      },
    });
    render(<App />);
    await waitForSynced();
    await speakCommand("Suresh bought 5");
    fireEvent.click(await screen.findByRole("button", { name: "5 rupees" }));
    await waitFor(() => expect(countCalls(seen, "POST /api/v1/interpret")).toBe(2));
    expect(seen.filter((c) => c.key === "POST /api/v1/interpret")[1].body.text).toBe("Suresh bought 5 rupees");
  });

  it("'no' discards the draft without saving", async () => {
    const calls = installFetch();
    render(<App />);
    await waitForSynced();
    await speakCommand("Ramesh credit 500");
    await waitFor(() => screen.getByRole("button", { name: /Confirm & save/ }));
    await speakCommand("no");
    await waitFor(() => expect(screen.queryByRole("button", { name: /Confirm & save/ })).toBeNull());
    expect(countCalls(calls, "POST /api/v1/transactions")).toBe(0);
  });
});
