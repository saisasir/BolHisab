import { describe, it, expect } from "vitest";
import {
  reviewReducer,
  initialState,
  validateDraftEdit,
  STATUS,
  CANCEL_MESSAGE,
  UNDO_WINDOW_MS,
} from "../reviewMachine.js";

const TRANSACTION = {
  action: "transaction",
  kind: "credit",
  amount: 500,
  customer: "Ramesh",
  customer_is_new: false,
  note: "Items sold on credit",
  message: "Add ₹500.00 credit to Ramesh's account.",
  current_balance: 750,
  new_balance: 1250,
};

function run(events, start = initialState()) {
  return events.reduce((state, event) => reviewReducer(state, event), start);
}

function reviewing() {
  return run([
    { type: "SUBMIT", text: "Ramesh credit 500" },
    { type: "INTERPRET_OK", result: TRANSACTION, key: "key-0001" },
  ]);
}

describe("review flow transitions", () => {
  it("starts Idle with no draft", () => {
    const state = initialState();
    expect(state.status).toBe(STATUS.IDLE);
    expect(state.draft).toBeNull();
  });

  it("SUBMIT moves Idle to Interpreting", () => {
    const state = run([{ type: "SUBMIT", text: "Ramesh credit 500" }]);
    expect(state.status).toBe(STATUS.INTERPRETING);
  });

  it("SUBMIT with empty text is ignored", () => {
    expect(run([{ type: "SUBMIT", text: "   " }]).status).toBe(STATUS.IDLE);
  });

  it("INTERPRET_OK with a transaction moves to Reviewing and stores a key", () => {
    const state = reviewing();
    expect(state.status).toBe(STATUS.REVIEWING);
    expect(state.draft.kind).toBe("credit");
    expect(state.draft.amountText).toBe("500.00");
    expect(state.draft.customer).toBe("Ramesh");
    expect(state.draft.idempotencyKey).toBe("key-0001");
    expect(state.draft.transcript).toBe("Ramesh credit 500");
  });

  it("INTERPRET_OK for a balance answer returns to Idle with the answer", () => {
    const state = run([
      { type: "SUBMIT", text: "Ramesh balance" },
      { type: "INTERPRET_OK", result: { action: "balance", customers: [{ name: "Ramesh", balance: 750 }] } },
    ]);
    expect(state.status).toBe(STATUS.IDLE);
    expect(state.draft).toBeNull();
    expect(state.answer.action).toBe("balance");
  });

  it("INTERPRET_OK for a clarification shows the question and no draft", () => {
    const state = run([
      { type: "SUBMIT", text: "hello" },
      { type: "INTERPRET_OK", result: { action: "clarify", message: "Which?", options: [] } },
    ]);
    expect(state.status).toBe(STATUS.IDLE);
    expect(state.message).toBe("Which?");
  });

  it("INTERPRET_ERR returns to Idle with the message and no draft", () => {
    const state = run([
      { type: "SUBMIT", text: "Ramesh credit 500" },
      { type: "INTERPRET_ERR", message: "Server error. Please try again." },
    ]);
    expect(state.status).toBe(STATUS.IDLE);
    expect(state.message).toBe("Server error. Please try again.");
  });

  it("EDIT changes a field and replaces the key", () => {
    const state = run([{ type: "EDIT", field: "amountText", value: "650", key: "key-0002" }], reviewing());
    expect(state.draft.amountText).toBe("650");
    expect(state.draft.idempotencyKey).toBe("key-0002");
  });

  it("editing the customer name drops the old customer id", () => {
    const start = reviewing();
    const withId = { ...start, draft: { ...start.draft, customerId: 7 } };
    const renamed = run([{ type: "EDIT", field: "customer", value: "Dinesh", key: "k2" }], withId);
    expect(renamed.draft.customer).toBe("Dinesh");
    expect(renamed.draft.customerId).toBeNull();
    const same = run([{ type: "EDIT", field: "customer", value: withId.draft.customer, key: "k3" }], withId);
    expect(same.draft.customerId).toBe(7);
  });

  it("CANCEL discards the draft with the exact message", () => {
    const state = run([{ type: "CANCEL" }], reviewing());
    expect(state.status).toBe(STATUS.IDLE);
    expect(state.draft).toBeNull();
    expect(state.message).toBe("Cancelled. No changes were made.");
    expect(CANCEL_MESSAGE).toBe("Cancelled. No changes were made.");
  });

  it("CONFIRM moves Reviewing to Saving when the draft is valid", () => {
    expect(run([{ type: "CONFIRM" }], reviewing()).status).toBe(STATUS.SAVING);
  });

  it("CONFIRM is ignored when the draft is invalid", () => {
    const state = run([{ type: "EDIT", field: "amountText", value: "0", key: "k" }], reviewing());
    expect(run([{ type: "CONFIRM" }], state).status).toBe(STATUS.REVIEWING);
  });

  it("SAVE_OK moves Saving to Saved with an undo deadline", () => {
    const saving = run([{ type: "CONFIRM" }], reviewing());
    const state = run(
      [{ type: "SAVE_OK", result: { id: 9, message: "Saved" }, now: 1000 }],
      saving
    );
    expect(state.status).toBe(STATUS.SAVED);
    expect(state.draft).toBeNull();
    expect(state.undoUntil).toBe(1000 + UNDO_WINDOW_MS);
  });

  it("SAVE_ERR for a timeout keeps the draft and the same key", () => {
    const saving = run([{ type: "CONFIRM" }], reviewing());
    const state = run(
      [{ type: "SAVE_ERR", message: "The server took too long to respond.", httpStatus: null, key: "new" }],
      saving
    );
    expect(state.status).toBe(STATUS.REVIEWING);
    expect(state.draft.idempotencyKey).toBe("key-0001");
  });

  it("SAVE_ERR 409 keeps the draft but replaces the key", () => {
    const saving = run([{ type: "CONFIRM" }], reviewing());
    const state = run(
      [{ type: "SAVE_ERR", message: "Different details.", httpStatus: 409, key: "key-0003" }],
      saving
    );
    expect(state.status).toBe(STATUS.REVIEWING);
    expect(state.draft.idempotencyKey).toBe("key-0003");
  });

  it("SAVE_ERR with discard clears the draft", () => {
    const saving = run([{ type: "CONFIRM" }], reviewing());
    const state = run(
      [{ type: "SAVE_ERR", message: "This entry was already undone.", discard: true }],
      saving
    );
    expect(state.status).toBe(STATUS.IDLE);
    expect(state.draft).toBeNull();
  });

  it("UNDO_OK returns to Idle with the restored balance", () => {
    const saved = run([{ type: "CONFIRM" }, { type: "SAVE_OK", result: { id: 9 }, message: "Saved", now: 0 }], reviewing());
    const state = run([{ type: "UNDO_OK", message: "Undone.", balance: 750 }], saved);
    expect(state.status).toBe(STATUS.IDLE);
    expect(state.restoredBalance).toBe(750);
    expect(state.undoUntil).toBeNull();
  });

  it("UNDO_EXPIRED returns Saved to Idle", () => {
    const saved = run([{ type: "CONFIRM" }, { type: "SAVE_OK", result: { id: 9 }, message: "Saved", now: 0 }], reviewing());
    expect(run([{ type: "UNDO_EXPIRED" }], saved).status).toBe(STATUS.IDLE);
  });
});

describe("events ignored in Interpreting and Saving", () => {
  it("SUBMIT, CONFIRM and CANCEL are ignored while Interpreting", () => {
    const interpreting = run([{ type: "SUBMIT", text: "Ramesh credit 500" }]);
    expect(run([{ type: "SUBMIT", text: "again" }], interpreting)).toBe(interpreting);
    expect(run([{ type: "CONFIRM" }], interpreting)).toBe(interpreting);
    expect(run([{ type: "CANCEL" }], interpreting)).toBe(interpreting);
  });

  it("SUBMIT, CONFIRM, CANCEL and EDIT are ignored while Saving", () => {
    const saving = run([{ type: "CONFIRM" }], reviewing());
    expect(run([{ type: "SUBMIT", text: "again" }], saving)).toBe(saving);
    expect(run([{ type: "CONFIRM" }], saving)).toBe(saving);
    expect(run([{ type: "CANCEL" }], saving)).toBe(saving);
    expect(run([{ type: "EDIT", field: "amountText", value: "9", key: "x" }], saving)).toBe(saving);
  });
});

describe("voice final events", () => {
  it("drops a final transcript from an old session token", () => {
    const start = run([{ type: "VOICE_START", token: 2 }]);
    expect(run([{ type: "VOICE_FINAL", text: "Ramesh credit 500", token: 1 }], start)).toBe(start);
  });

  it("uses a final transcript from the current token", () => {
    const start = run([{ type: "VOICE_START", token: 2 }]);
    const state = run([{ type: "VOICE_FINAL", text: "Ramesh credit 500", token: 2 }], start);
    expect(state.status).toBe(STATUS.INTERPRETING);
  });

  it("an empty final transcript shows 'I didn't catch that' and keeps the command box", () => {
    const start = run([{ type: "VOICE_START", token: 2 }]);
    const state = run([{ type: "VOICE_FINAL", text: "  ", token: 2 }], start);
    expect(state.status).toBe(STATUS.IDLE);
    expect(state.message).toContain("I didn't catch that");
  });
});

describe("validateDraftEdit", () => {
  it.each([
    ["", "amount"],
    ["abc", "amount"],
    ["0", "amount"],
    ["10000001", "amount"],
    ["12.345", "amount"],
    ["-5", "amount"],
  ])("rejects amount %j", (amountText, field) => {
    const result = validateDraftEdit({ kind: "expense", amountText, customer: "" });
    expect(result.canConfirm).toBe(false);
    expect(result.errors[field]).toBeTruthy();
  });

  it("accepts the largest allowed amount and two decimals", () => {
    expect(validateDraftEdit({ kind: "expense", amountText: "10000000" }).canConfirm).toBe(true);
    expect(validateDraftEdit({ kind: "expense", amountText: "12.34" })).toEqual({
      amount: 12.34,
      errors: {},
      canConfirm: true,
    });
  });

  it("rejects an empty customer for credit", () => {
    const result = validateDraftEdit({ kind: "credit", amountText: "100", customer: "   " });
    expect(result.canConfirm).toBe(false);
    expect(result.errors.customer).toBeTruthy();
  });

  it("rejects an empty customer for payment", () => {
    expect(validateDraftEdit({ kind: "payment", amountText: "100", customer: "" }).canConfirm).toBe(false);
  });

  it("does not need a customer for expense", () => {
    expect(validateDraftEdit({ kind: "expense", amountText: "100", customer: "" }).canConfirm).toBe(true);
  });
});
