const AMOUNT_CORRECTION =
  /^(?:(?:no|actually)[,.]?\s*)?(?:make(?: it| that)?|change (?:it |the amount |amount |the quantity |quantity )?to|set (?:the )?(?:amount|quantity) to|(?:amount|quantity) (?:is|should be)|it(?:'s| is| should be))\s+(.+)$/i;
const NO_PREFIX = /^(?:no|actually)[,.]?\s+(.+)$/i;
const UNIT_RE = /\b(kgs?|kilos?|gms?|grams?|g|ltr|litres?|liters?|l|ml|pcs?|pieces?|packets?|dozen)\b/i;
const UNIT_CODES = {
  kg: "kg", kgs: "kg", kilo: "kg", kilos: "kg", g: "g", gm: "g", gms: "g", gram: "g",
  grams: "g", l: "l", ltr: "l", litre: "l", litres: "l", liter: "l", liters: "l", ml: "ml",
  pc: "pcs", pcs: "pcs", piece: "pcs", pieces: "pcs", packet: "packet", packets: "packet",
  dozen: "dozen",
};

function clean(text) {
  return String(text ?? "").trim().replace(/[.!?]+$/, "");
}

/** Return the spoken amount phrase from "make it 600", or null. */
export function parseAmountCorrection(text) {
  const match = clean(text).match(AMOUNT_CORRECTION);
  return match ? match[1].trim() : null;
}

function itemIndexFor(lower, items) {
  const full = items.map((it, i) => (lower.includes(String(it.product_name).toLowerCase()) ? i : -1));
  let hits = full.filter((i) => i >= 0);
  if (hits.length === 0) {
    hits = items
      .map((it, i) =>
        String(it.product_name).toLowerCase().split(/\s+/).some((w) => w.length >= 4 && lower.includes(w)) ? i : -1
      )
      .filter((i) => i >= 0);
  }
  if (hits.length === 1) return hits[0];
  if (hits.length === 0 && items.length === 1) return 0;
  return -1;
}

/**
 * Parse "make it two kg" / "make rice 2 kg" / "no, 2 kg" against a sale draft's items.
 * Returns {index, phrase, unit} or {error: "item"} or null when it is not a correction.
 */
export function parseQuantityCorrection(text, items) {
  if (!items?.length) return null;
  const sentence = clean(text);
  const match = sentence.match(AMOUNT_CORRECTION) || sentence.match(NO_PREFIX);
  if (!match) return null;
  let rest = match[1].trim();
  const index = itemIndexFor(rest.toLowerCase(), items);
  if (index < 0) return { error: "item" };
  const name = String(items[index].product_name);
  const words = [name, ...name.split(/\s+/)];
  for (const word of words) {
    const re = new RegExp(`\\b${word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\b`, "i");
    if (re.test(rest)) {
      rest = rest.replace(re, " ");
      break;
    }
  }
  let unit = null;
  const unitMatch = rest.match(UNIT_RE);
  if (unitMatch) {
    unit = UNIT_CODES[unitMatch[0].toLowerCase()];
    rest = rest.replace(UNIT_RE, " ");
  }
  rest = rest.replace(/\b(?:to|of)\b/gi, " ").replace(/\s+/g, " ").trim();
  return rest ? { index, phrase: rest, unit } : null;
}

const CUSTOMER_CORRECTION =
  /^(?:(?:no|actually)[,.]?\s*)?(?:the\s+)?(?:customer|name)\s+(?:is|should be)\s+(.+)$|^(?:change|set) (?:the )?customer to\s+(.+)$/i;
const PAYMENT_CORRECTION =
  /^(?:(?:no|actually)[,.]?\s*)?(?:change|make|set)\s+(?:the\s+)?(cash|upi|card)(?:\s+payment)?(?:\s+amount)?\s+(?:to\s+)?(.+)$/i;

/** "No, the customer is Suresh" -> "Suresh", or null. */
export function parseCustomerCorrection(text) {
  const match = clean(text).match(CUSTOMER_CORRECTION);
  const name = match ? (match[1] || match[2] || "").trim() : "";
  return name || null;
}

/** "Change cash payment to 200" -> {method: "cash", phrase: "200"}, or null. */
export function parsePaymentCorrection(text) {
  const match = clean(text).match(PAYMENT_CORRECTION);
  return match ? { method: match[1].toLowerCase(), phrase: match[2].trim() } : null;
}

/** Match a spoken name to saved customers: {customer} | {ambiguous: [names]} | {none: true}. */
export function resolveCustomerName(spoken, customers) {
  const wanted = String(spoken).trim().toLowerCase();
  const exact = customers.filter((c) => c.name.toLowerCase() === wanted);
  if (exact.length === 1) return { customer: exact[0] };
  const partial = customers.filter((c) => c.name.toLowerCase().split(/\s+/).includes(wanted));
  if (exact.length === 0 && partial.length === 1) return { customer: partial[0] };
  const many = exact.length > 1 ? exact : partial;
  return many.length > 1 ? { ambiguous: many.map((c) => c.name) } : { none: true };
}

/** Sale total in paise, from quantity x price less discounts. Never float rupees. */
export function saleTotalPaise(draft) {
  const lines = (draft.items || []).reduce(
    (sum, it) =>
      sum + Math.round(Number(it.quantity || 0) * Math.round(Number(it.selling_price || 0) * 100)) -
      Math.round(Number(it.line_discount || 0) * 100),
    0
  );
  return lines - Math.round(Number(draft.discount || 0) * 100);
}

const rupees = (paise) => {
  const r = Math.floor(paise / 100);
  const p = paise % 100;
  return p ? `${r} rupees and ${p} paise` : `${r} rupees`;
};

/** Spoken read-back before saving a sale: who, what, total, and how it is paid. */
export function saleSpeech(draft) {
  const total = saleTotalPaise(draft);
  const items = (draft.items || []).map((it) => `${it.quantity} ${it.unit_code} ${it.product_name}`);
  const paid = (draft.payments || [])
    .map((p) => ({ method: p.method, paise: Math.round(Number(p.amount || 0) * 100) }))
    .filter((p) => p.paise > 0);
  const paidTotal = paid.reduce((s, p) => s + p.paise, 0);
  const parts = paid.map((p) => `${rupees(p.paise)} paid by ${p.method}`);
  if (total - paidTotal > 0) parts.push(`${rupees(total - paidTotal)} credit`);
  const who = draft.customer_name || "Walk-in customer";
  return `${who}, ${items.join(" and ")}, total ${rupees(total)}. ${parts.join(" and ")}. Say yes to save, or no to cancel.`;
}
