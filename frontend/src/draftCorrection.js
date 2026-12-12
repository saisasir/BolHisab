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
