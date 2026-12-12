const AMOUNT_CORRECTION =
  /^(?:(?:no|actually)[,.]?\s*)?(?:make it|make that|change (?:it |the amount |amount )?to|set (?:the )?amount to|amount (?:is|should be)|it(?:'s| is| should be))\s+(.+)$/i;

/** Return the spoken amount phrase from "make it 600", or null. */
export function parseAmountCorrection(text) {
  const match = String(text ?? "").trim().replace(/[.!?]+$/, "").match(AMOUNT_CORRECTION);
  return match ? match[1].trim() : null;
}
