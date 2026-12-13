// Review flow as a pure reducer. It never calls fetch or speech APIs. Anything random
// (idempotency keys) or time-based (undo deadline) is passed in with the event.

export const STATUS = Object.freeze({
  IDLE: "Idle",
  INTERPRETING: "Interpreting",
  REVIEWING: "Reviewing",
  SAVING: "Saving",
  SAVED: "Saved",
});

export const UNDO_WINDOW_MS = 30000;
export const CANCEL_MESSAGE = "Cancelled. No changes were made.";
export const NOT_HEARD_MESSAGE = "I didn't catch that.";
const EDITABLE_FIELDS = [
  "kind",
  "amountText",
  "customer",
  "note",
  "customerId",
  "householdId",
  "purchasedByCustomerId",
  "purchasedByName",
  "paidByCustomerId",
  "paidByName",
];

const AMOUNT_PATTERN = /^\d+(\.\d{1,2})?$/;
const MAX_AMOUNT = 10000000;

export function newIdempotencyKey() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `k${Date.now().toString(36)}${Math.random().toString(36).slice(2, 12)}`;
}

export function initialState() {
  return {
    status: STATUS.IDLE,
    draft: null,
    message: "",
    answer: null,
    saved: null,
    undoUntil: null,
    restoredBalance: null,
    lastText: "",
    voiceToken: null,
  };
}

/**
 * Validate the editable draft fields.
 * `amountText` is trimmed, then must match ^\d+(\.\d{1,2})?$ and be in (0, 10,000,000].
 * Credit and payment need a non-empty trimmed customer.
 */
export function validateDraftEdit({ kind, amountText, customer }) {
  const errors = {};
  const text = String(amountText ?? "").trim();
  let amount = null;

  if (!AMOUNT_PATTERN.test(text)) {
    errors.amount = "Enter an amount with up to 2 decimals, for example 250.50.";
  } else {
    amount = Number(text);
    if (!(amount > 0)) {
      errors.amount = "The amount must be more than 0.";
    } else if (amount > MAX_AMOUNT) {
      errors.amount = "The amount must be at most 10,000,000.";
    }
  }

  const needsCustomer = kind === "credit" || kind === "payment";
  if (needsCustomer && String(customer ?? "").trim() === "") {
    errors.customer = "Choose or type a customer name.";
  }

  return { amount, errors, canConfirm: Object.keys(errors).length === 0 };
}

function draftFromResult(result, key, transcript) {
  return {
    kind: result.kind,
    amountText: Number(result.amount).toFixed(2),
    customer: result.customer ?? "",
    customerId: result.customer_id ?? null,
    householdId: result.household_id ?? null,
    householdName: result.household_name ?? null,
    purchasedByCustomerId: result.purchased_by_customer_id ?? null,
    purchasedByName: result.purchased_by_name ?? null,
    paidByCustomerId: result.paid_by_customer_id ?? null,
    paidByName: result.paid_by_name ?? null,
    customerIsNew: Boolean(result.customer_is_new),
    note: result.note ?? "",
    transcript,
    message: result.message,
    currentBalance: result.current_balance ?? null,
    newBalance: result.new_balance ?? null,
    idempotencyKey: key,
  };
}

/**
 * Events:
 *  VOICE_START {token}                       record the active voice session token
 *  SUBMIT {text}                             typed or edited command
 *  VOICE_FINAL {text, token}                 final transcript; dropped unless token is current
 *  INTERPRET_OK {result, key}                server answer to a command
 *  INTERPRET_ERR {message}                   interpretation failed
 *  EDIT {field, value, key}                  change one draft field; new key
 *  CANCEL                                    discard the draft
 *  CONFIRM                                   save the draft (only when valid)
 *  SAVE_OK {result, now}                     save succeeded; undo window starts at `now`
 *  SAVE_ERR {message, httpStatus, key, discard}
 *  UNDO_OK {message, balance}                undo succeeded
 *  UNDO_EXPIRED                              undo window closed
 */
export function reviewReducer(state, event) {
  switch (event.type) {
    case "VOICE_START":
      return { ...state, voiceToken: event.token };

    case "SUBMIT": {
      if (state.status === STATUS.INTERPRETING || state.status === STATUS.SAVING) return state;
      const text = String(event.text ?? "");
      if (text.trim() === "") return state;
      return {
        ...state,
        status: STATUS.INTERPRETING,
        draft: null,
        answer: null,
        message: "Working on it…",
        lastText: text.trim(),
      };
    }

    case "VOICE_FINAL": {
      if (event.token !== state.voiceToken) return state;
      if (state.status === STATUS.INTERPRETING || state.status === STATUS.SAVING) return state;
      const text = String(event.text ?? "").trim();
      if (text === "") return { ...state, message: NOT_HEARD_MESSAGE };
      return reviewReducer(state, { type: "SUBMIT", text });
    }

    case "INTERPRET_OK": {
      if (state.status !== STATUS.INTERPRETING) return state;
      const result = event.result;
      if (result.action === "transaction") {
        return {
          ...state,
          status: STATUS.REVIEWING,
          draft: draftFromResult(result, event.key, state.lastText),
          answer: null,
          message: result.message,
        };
      }
      return {
        ...state,
        status: STATUS.IDLE,
        draft: null,
        answer: result,
        message: typeof result.message === "string" ? result.message : "",
      };
    }

    case "INTERPRET_ERR":
      if (state.status !== STATUS.INTERPRETING) return state;
      return { ...state, status: STATUS.IDLE, draft: null, answer: null, message: event.message };

    case "EDIT": {
      if (state.status !== STATUS.REVIEWING || !state.draft) return state;
      if (!EDITABLE_FIELDS.includes(event.field)) return state;
      const draft = { ...state.draft, [event.field]: event.value, idempotencyKey: event.key };
      // A new typed name must not keep the old customer's id; the server then resolves the name.
      if (event.field === "customer" && event.value !== state.draft.customer) {
        Object.assign(draft, { customerId: null, householdId: null, purchasedByCustomerId: null, paidByCustomerId: null });
      }
      return { ...state, draft };
    }

    case "CANCEL":
      if (state.status !== STATUS.REVIEWING) return state;
      return { ...state, status: STATUS.IDLE, draft: null, answer: null, message: CANCEL_MESSAGE };

    case "CONFIRM": {
      if (state.status !== STATUS.REVIEWING || !state.draft) return state;
      if (!validateDraftEdit(state.draft).canConfirm) return state;
      return { ...state, status: STATUS.SAVING, message: "Saving…" };
    }

    case "SAVE_OK":
      if (state.status !== STATUS.SAVING) return state;
      return {
        ...state,
        status: STATUS.SAVED,
        draft: null,
        saved: event.result,
        undoUntil: event.now + UNDO_WINDOW_MS,
        message: event.message ?? event.result.message,
      };

    case "SAVE_ERR": {
      if (state.status !== STATUS.SAVING) return state;
      if (event.discard) {
        return { ...state, status: STATUS.IDLE, draft: null, message: event.message };
      }
      // 409 (key reused with other details) and 422 (invalid input) need a new key.
      // Timeouts and 5xx keep the key, so a second confirm is safe.
      const replaceKey = event.httpStatus === 409 || event.httpStatus === 422;
      return {
        ...state,
        status: STATUS.REVIEWING,
        draft: replaceKey && state.draft ? { ...state.draft, idempotencyKey: event.key } : state.draft,
        message: event.message,
      };
    }

    case "UNDO_OK":
      if (state.status !== STATUS.SAVED) return state;
      return {
        ...state,
        status: STATUS.IDLE,
        saved: null,
        undoUntil: null,
        message: event.message,
        restoredBalance: event.balance ?? null,
      };

    case "UNDO_EXPIRED":
      if (state.status !== STATUS.SAVED) return state;
      return { ...state, status: STATUS.IDLE, saved: null, undoUntil: null };

    default:
      return state;
  }
}
