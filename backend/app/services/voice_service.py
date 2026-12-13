"""Pure deterministic multilingual command interpreter foundation.

Handles Unicode normalization, Indian regional numeral script normalization,
case normalization, amount extraction, and English/Hinglish deterministic parsing.
Never performs I/O or fabricates customer names.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from app.core.money import to_paise
from app.i18n import resolve_locale, translate
from app.services.number_words import replace_number_words

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

MAX_AMOUNT = Decimal("10000000")
MAX_NAME_LEN = 60
MAX_NAME_WORDS = 3
MAX_NOTE_LEN = 200

CREDIT_WORDS = (
    "credit",
    "credited",
    "credits",
    "borrowed",
    "udhaar",
    "udhar",
    "udhari",
    "owes",
    "sold",
    "bought",
    "took",
    "liya",
    "jodo",
    "likho",
    "khareeda",
    "kharida",
    "teesukunnadu",
    "teesukundi",
    "tesukunnadu",
    "rayandi",
    "raayandi",
    "kalapandi",
    "sarukulu",
    "appu",
    "aruvu",
    "అప్పు",
    "అరువు",
    "ఉధార్",
    "తీసుకున్నాడు",
    "తీసుకుంది",
    "తీసుకున్నారు",
    "రాయండి",
    "రాసుకోండి",
    "కలపండి",
    "उधार",
    "उधारी",
    "जोड़ो",
    "जोड़ें",
    "लिखो",
    "लिखें",
    "लिया",
    "सामान",
)
PAYMENT_WORDS = (
    "paid",
    "pays",
    "paying",
    "repaid",
    "settled",
    "deposited",
    "payment",
    "received",
    "collected",
    "gave",
    "jama",
    "mile",
    "wapas",
    "vapas",
    "wapis",
    "vapis",
    "diya",
    "diye",
    "chukta",
    "vasooli",
    "kattindi",
    "kattadu",
    "ichindi",
    "icchindi",
    "ichadu",
    "icchadu",
    "chellinchindi",
    "chellinchadu",
    "చెల్లించింది",
    "చెల్లించాడు",
    "చెల్లించారు",
    "కట్టింది",
    "కట్టాడు",
    "ఇచ్చింది",
    "ఇచ్చాడు",
    "చెల్లింపు",
    "జమ",
    "जमा",
    "दिया",
    "दिए",
    "भुगतान",
    "चुकता",
)
EXPENSE_WORDS = ("expense", "spent", "purchase", "stock", "bought", "kharcha", "खर्च", "ఖర్చు")
BALANCE_WORDS = (
    "balance",
    "owe",
    "owes",
    "outstanding",
    "बकाया",
    "हिसाब",
    "bakaya",
    "hisab",
    "hisaab",
    "baki",
    "baaki",
    "बाकी",
    "బాకీ",
    "బ్యాలెన్స్",
    "లెక్క",
)
SUMMARY_PHRASES = (
    "summary",
    "today's report",
    "sales report",
    "today's sales",
    "todays sales",
    "aaj ka hisab",
    "aaj ka hisaab",
    "aaj ki bikri",
    "aaj ki sale",
    "आज का हिसाब",
    "आज की बिक्री",
    "ఈ రోజు అమ్మకాలు",
    "ఈరోజు అమ్మకాలు",
)
STRONG_EXPENSE_WORDS = ("kharcha", "kharch", "खर्च", "ఖర్చు")
HOW_MUCH = "how much"

KIND_WORDS = set(CREDIT_WORDS) | set(PAYMENT_WORDS) | set(EXPENSE_WORDS) | set(BALANCE_WORDS)
CURRENCY_WORDS = {
    "rs",
    "rupee",
    "rupees",
    "₹",
    "रुपये",
    "रुपए",
    "रुपया",
    "రూపాయలు",
    "రూపాయల",
    "రూపాయ",
    "rupaye",
    "rupay",
    "rupayalu",
}
COMMAND_WORDS = {
    "add",
    "record",
    "give",
    "take",
    "pay",
    "customer",
    "entry",
    "new",
    "karo",
    "do",
    "kardo",
    "kiya",
    "kiye",
}
FILLER_WORDS = (
    {
        "to", "from", "for", "the", "on", "a", "an", "of", "and", "with", "by", "at", "in",
        "me", "my", "please", "he", "she", "his", "her", "has", "have", "is", "was", "did",
        "does", "how", "much", "what", "whats", "check", "show", "tell", "about", "total",
        "today", "today's", "this", "who", "it", "that", "ke", "mein", "se", "ne", "ko",
        "ki", "ka", "lo", "ku", "cheyyandi", "account", "khata", "khate", "के", "खाते",
        "में", "ने", "का", "को", "से", "ఖాతాలో", "ఖాతాకు", "ఖాతా",
        "కి", "కు", "నుండి", "దగ్గర", "తో", "nundi", "daggara",
    }
    | CURRENCY_WORDS
    | COMMAND_WORDS
)
NOTE_DROP_WORDS = KIND_WORDS | CURRENCY_WORDS | {"record", "add", "new", "entry"}
LEADING_PREPOSITIONS = {"for", "on", "of", "to", "from", "the", "a", "an"}
EXAMPLES = ["Ramesh credit 500", "Ramesh paid 300", "Record 250 expense"]

AMOUNT_RE = re.compile(
    r"(?<![\w.,])(?:(?:₹|rs\.?|rupees)\s*)?"
    r"(?P<num>\d{1,3}(?:,\d{2,3})+|\d+)"
    r"(?:\.(?P<dec>\d{1,2})(?!\d))?"
    r"(?:\s*(?:rupees|rs)\b)?"
    r"(?![\w.,]?\d)"
)
MALFORMED_DECIMAL_RE = re.compile(r"\d\.\d{3,}")
QUANTITY_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:kg|kgs|kilo|kilos|g|gm|gms|gram|grams|l|ltr|litre|litres|liter|liters"
    r"|ml|pcs|pc|piece|pieces|packet|packets|dozen|किलो|ग्राम|लीटर|కిలో|గ్రాములు)(?![\w])"
)
TOKEN_EDGE_CHARS = ".,;:!?\"()[]{}"

# Zero-digit Unicode codepoints for major Indian scripts normalized to ASCII 0-9.
_INDIC_ZERO_BASES = (
    0x0966,  # Devanagari (hi, mr)
    0x09E6,  # Bengali
    0x0A66,  # Gurmukhi (pa)
    0x0AE6,  # Gujarati
    0x0B66,  # Odia
    0x0BE6,  # Tamil
    0x0C66,  # Telugu
    0x0CE6,  # Kannada
    0x0D66,  # Malayalam
)


def normalize_command_text(text: str) -> str:
    """Apply Unicode NFKC normalization, smart-quote cleanup, and Indic digit normalization."""
    normalized = unicodedata.normalize("NFKC", text).replace("\u2019", "'")
    chars: list[str] = []
    for ch in normalized:
        code = ord(ch)
        replaced = ch
        for base in _INDIC_ZERO_BASES:
            if base <= code <= base + 9:
                replaced = chr(ord("0") + (code - base))
                break
        chars.append(replaced)
    return replace_number_words("".join(chars))


@dataclass(frozen=True)
class Draft:
    kind: str
    amount: Decimal
    customer: str | None
    customer_is_new: bool
    note: str
    customer_id: int | None = None
    household_id: int | None = None
    household_name: str | None = None
    purchased_by_customer_id: int | None = None
    purchased_by_name: str | None = None
    paid_by_customer_id: int | None = None
    paid_by_name: str | None = None


@dataclass(frozen=True)
class Clarify:
    message: str
    options: list[str] = field(default_factory=list)
    message_key: str = ""
    message_params: dict[str, object] = field(default_factory=dict)
    candidates: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class BalanceQuery:
    customers: list[str]


@dataclass(frozen=True)
class SummaryQuery:
    pass


@dataclass(frozen=True)
class RangeError:
    message: str


@dataclass(frozen=True)
class InventoryDraft:
    operation: str  # "stock_in" | "adjustment"
    movement_type: str
    direction: str
    product_id: int
    product_name: str
    product_code: str
    quantity: Decimal
    unit_id: int
    unit_code: str
    unit_name: str
    purchase_price: Decimal
    current_stock: float
    primary_unit_code: str
    reason: str


@dataclass(frozen=True)
class PaymentDraft:
    method: str  # "cash" | "upi" | "card"
    amount: Decimal
    reference_no: str | None = None


@dataclass(frozen=True)
class SaleItemDraft:
    product_id: int
    product_name: str
    product_code: str
    quantity: Decimal
    unit_id: int
    unit_code: str
    unit_name: str
    selling_price: Decimal
    primary_unit_code: str
    line_total: Decimal
    line_discount: Decimal = Decimal("0")


@dataclass(frozen=True)
class SaleDraft:
    items: list[SaleItemDraft]
    customer_id: int | None
    customer_name: str | None
    household_id: int | None
    household_name: str | None
    purchased_by_customer_id: int | None
    purchased_by_name: str | None
    paid_by_customer_id: int | None
    paid_by_name: str | None
    payments: list[PaymentDraft]
    discount: Decimal
    estimated_total: Decimal
    estimated_credit: Decimal
    notes: str


@dataclass(frozen=True)
class ReturnItemDraft:
    sale_item_id: int
    product_id: int
    product_name: str
    product_code: str
    unit_id: int
    unit_code: str
    unit_name: str
    quantity: Decimal
    max_returnable_quantity: Decimal
    return_condition: str
    estimated_refund: Decimal


@dataclass(frozen=True)
class ReturnDraft:
    sale_id: int
    sale_reference_id: str
    customer_id: int | None
    customer_name: str | None
    items: list[ReturnItemDraft]
    outcome: str
    estimated_total_refund: Decimal
    notes: str


@dataclass(frozen=True)
class StockQuery:
    products: list[dict[str, Any]]


@dataclass(frozen=True)
class LowStockQuery:
    pass


Result = (
    Draft
    | Clarify
    | BalanceQuery
    | SummaryQuery
    | RangeError
    | InventoryDraft
    | SaleDraft
    | ReturnDraft
    | StockQuery
    | LowStockQuery
)


def valid_customer_name(name: str) -> bool:
    """1 to 60 characters of letters, digits, combining marks, space, . ' -."""
    stripped = name.strip()
    if not 1 <= len(stripped) <= MAX_NAME_LEN:
        return False
    if not any(ch.isalpha() for ch in stripped):
        return False
    return all(
        ch.isalpha() or ch.isdigit() or unicodedata.category(ch).startswith("M") or ch in " .'-"
        for ch in stripped
    )


PHONE_TOKEN_RE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)")


def find_amounts(lower: str) -> list[Decimal]:
    cleaned = PHONE_TOKEN_RE.sub(" ", lower)
    values: list[Decimal] = []
    for match in AMOUNT_RE.finditer(cleaned):
        digits = match.group("num").replace(",", "")
        decimals = match.group("dec")
        values.append(Decimal(f"{digits}.{decimals}" if decimals else digits))
    return values


def _has_word(lower: str, phrase: str) -> bool:
    from app.services.entity_resolution_service import find_phrase_positions

    return bool(find_phrase_positions(lower, phrase.lower()))


def _has_any(lower: str, words: Sequence[str]) -> bool:
    return any(_has_word(lower, word) for word in words)


def _kind_keywords(lower: str) -> list[str]:
    kinds: list[str] = []
    if _has_any(lower, CREDIT_WORDS):
        kinds.append("credit")
    if _has_any(lower, PAYMENT_WORDS):
        kinds.append("payment")
    if _has_any(lower, EXPENSE_WORDS):
        kinds.append("expense")
    return kinds


def _match_known(lower: str, known_names: Sequence[str]) -> list[str]:
    from app.services.entity_resolution_service import find_phrase_positions

    found: list[tuple[int, str]] = []
    seen: set[str] = set()
    for name in known_names:
        stored = name.strip()
        key = stored.lower()
        if not key or key in seen:
            continue
        seen.add(key)
        positions = find_phrase_positions(lower, key)
        if positions:
            found.append((positions[0], stored))
    found.sort(key=lambda item: item[0])
    return [name for _, name in found]


def _is_numeric(token: str) -> bool:
    return any(ch.isdigit() for ch in token)


def _tokens(text: str) -> list[str]:
    cleaned: list[str] = []
    for raw in text.split():
        token = raw.strip(TOKEN_EDGE_CHARS)
        if token:
            cleaned.append(token)
    return cleaned


def _extract_new_name(text: str) -> str | None:
    raw_parts = text.split()
    entries: list[tuple[str, str, bool]] = []
    saw_dropped = False
    for raw in raw_parts:
        cleaned = raw.strip(TOKEN_EDGE_CHARS)
        if not cleaned:
            saw_dropped = bool(entries)
            continue
        entries.append((raw, cleaned, saw_dropped))
        saw_dropped = False

    tokens = [tok for _, tok, _ in entries]
    lowered = [t.lower() for t in tokens]
    keywords = KIND_WORDS
    amount_index = next((i for i, t in enumerate(tokens) if _is_numeric(t)), None)
    keyword_index = next((i for i, t in enumerate(lowered) if t in keywords), None)

    words: list[str] = []
    anchor = None
    if amount_index is not None:
        anchor = next(
            (i for i in range(amount_index + 1, len(tokens)) if lowered[i] in ("to", "from")),
            None,
        )

    start = anchor + 1 if anchor is not None else 0
    if anchor is not None:
        end = len(tokens)
    else:
        stops = [i for i in (amount_index, keyword_index) if i is not None]
        end = min(stops) if stops else len(tokens)

    for raw, tok, preceded_by_gap in entries[start:end]:
        low = tok.lower()
        if low in keywords or _is_numeric(tok) or low in FILLER_WORDS:
            if words:
                break
            continue
        if words and (preceded_by_gap or raw != raw.lstrip(TOKEN_EDGE_CHARS)):
            break
        words.append(tok)
        if len(words) > MAX_NAME_WORDS:
            break
        if raw != raw.rstrip(TOKEN_EDGE_CHARS):
            break

    if not words or len(words) > MAX_NAME_WORDS:
        return None
    name = " ".join(words)
    return name if valid_customer_name(name) else None


def _expense_note(text: str) -> str:
    kept: list[str] = []
    for tok in _tokens(text):
        if _is_numeric(tok) or tok.lower() in NOTE_DROP_WORDS:
            continue
        kept.append(tok)
    while kept and kept[0].lower() in LEADING_PREPOSITIONS:
        kept.pop(0)
    note = " ".join(kept)[:MAX_NOTE_LEN].strip()
    return note or "Business expense"


def _default_note(kind: str, normalized_text: str = "") -> str:
    low = normalized_text.lower()
    if kind == "credit":
        if "groceries" in low or "grocery" in low or "सामान" in low or "సరుకులు" in low:
            return "Groceries"
        return "Items sold on credit"
    return "Payment received"


def _classify_kinds(lower: str, text: str, matches: list[str]) -> list[str]:
    raw = _kind_keywords(lower)
    if not raw and (matches or _extract_new_name(text) is not None):
        has_add = _has_word(lower, "add") or _has_word(lower, "cheyyandi")
        has_acct_cue = any(
            _has_word(lower, w) for w in ("account", "khata", "khate", "karo", "kardo", "lo")
        )
        if has_add and has_acct_cue:
            raw = ["credit"]
    if matches:
        return [k for k in raw if k != "expense"]
    if len(raw) > 1 and "expense" in raw and _has_any(lower, STRONG_EXPENSE_WORDS):
        return ["expense"]
    if ("credit" in raw or "payment" in raw) and _extract_new_name(text) is not None:
        return [k for k in raw if k != "expense"]
    return [k for k in raw if k == "expense"]


def _is_quantity_not_money(lower: str) -> bool:
    """True for "2 kg flour": the number is a quantity, not rupees, and no product matched."""
    if not QUANTITY_RE.search(lower):
        return False
    explicit_money = tuple(CURRENCY_WORDS) + ("expense", "spent") + STRONG_EXPENSE_WORDS
    return not _has_any(lower, explicit_money)


# Words that make a bare number mean rupees ("Suresh credit 500"), unlike "Suresh bought 5".
EXPLICIT_MONEY_WORDS = (
    ("credit", "udhaar", "udhar", "udhari", "owes", "appu", "aruvu")
    + ("అప్పు", "అరువు", "उधार", "उधारी")
    + tuple(CURRENCY_WORDS)
    + ("expense", "spent")
    + STRONG_EXPENSE_WORDS
)


def _is_ambiguous_bare_number(lower: str) -> bool:
    """True for "Suresh bought 5": buy verb plus bare number, so rupees vs quantity is unknown."""
    if not _has_any(lower, BUY_SALE_VERBS):
        return False
    return not _has_any(lower, EXPLICIT_MONEY_WORDS + tuple(PAYMENT_WORDS))


def _amount_clarify(amounts: list[Decimal], locale: str) -> Clarify:
    listed = ", ".join(f"{a:,.2f}" for a in amounts)
    return Clarify(
        message=translate(locale, "clarify_multi_amount", amounts=listed),
        options=[f"{a:,.2f}" for a in amounts],
        message_key="clarify_multi_amount",
        message_params={"amounts": listed},
    )


def interpret(
    text: str,
    known_names: Sequence[str],
    today: date | None = None,
    input_language: str | None = None,
    response_language: str | None = None,
) -> Result:
    """Turn one command into a Draft, query result, or clarification."""
    _ = today
    _ = input_language
    locale = resolve_locale(response_language)
    normalized = normalize_command_text(text)
    lower = normalized.lower()

    if MALFORMED_DECIMAL_RE.search(lower):
        return Clarify(
            message=translate(locale, "clarify_decimal"),
            message_key="clarify_decimal",
        )

    amounts = list(dict.fromkeys(find_amounts(lower)))
    matches = _match_known(lower, known_names)

    if amounts:
        if len(amounts) > 1:
            return _amount_clarify(amounts, locale)
        amount = amounts[0]
        if amount <= 0 or amount > MAX_AMOUNT:
            return RangeError(translate(locale, "error_range"))

        kinds = _classify_kinds(lower, normalized, matches)
        if not kinds:
            return Clarify(
                message=translate(locale, "clarify_unknown_purpose"),
                options=EXAMPLES,
                message_key="clarify_unknown_purpose",
            )
        if len(kinds) > 1:
            joined = " or ".join(kinds)
            return Clarify(
                message=translate(locale, "clarify_ambiguous_kind", kinds=joined),
                options=[f"Say '{k}'" for k in kinds],
                message_key="clarify_ambiguous_kind",
                message_params={"kinds": joined},
            )

        kind = kinds[0]
        if kind == "expense":
            return Draft("expense", amount, None, False, _expense_note(normalized))

        if len(matches) > 1:
            joined_names = ", ".join(matches)
            return Clarify(
                message=translate(locale, "clarify_multi_customer", customers=joined_names),
                options=matches,
                message_key="clarify_multi_customer",
                message_params={"customers": joined_names},
            )
        if matches:
            return Draft(kind, amount, matches[0], False, _default_note(kind))

        name = _extract_new_name(normalized)
        if name is None:
            return Clarify(message=translate(locale, "clarify_who"), message_key="clarify_who")
        return Draft(kind, amount, name, True, _default_note(kind))

    if not matches and _has_any(lower, SUMMARY_PHRASES):
        return SummaryQuery()

    if _has_any(lower, BALANCE_WORDS):
        if not matches:
            return Clarify(
                message=translate(locale, "clarify_balance_who"),
                message_key="clarify_balance_who",
            )
        return BalanceQuery(customers=matches)

    if _has_any(lower, SUMMARY_PHRASES) or HOW_MUCH in lower:
        if not matches:
            return SummaryQuery()
        return Clarify(
            message=translate(locale, "clarify_balance_single"),
            message_key="clarify_balance_single",
        )

    if _kind_keywords(lower):
        return Clarify(
            message=translate(locale, "clarify_missing_amount"),
            message_key="clarify_missing_amount",
        )

    return Clarify(
        message=translate(locale, "clarify_not_understood"),
        options=EXAMPLES,
        message_key="clarify_not_understood",
    )


def draft_message(draft: Draft, response_language: str | None = None) -> str:
    """Format localized confirmation prompt for a transaction draft."""
    from app.core.money import format_rupees_paise

    locale = resolve_locale(response_language)
    amount = format_rupees_paise(to_paise(draft.amount))
    if draft.kind == "expense":
        return translate(locale, "draft_expense", amount=amount)
    if draft.kind == "payment":
        if draft.paid_by_name and draft.customer and draft.paid_by_name != draft.customer:
            return translate(
                locale,
                "draft_household_payment",
                amount=amount,
                customer=draft.customer,
                actor=draft.paid_by_name,
            )
        return translate(locale, "draft_payment", amount=amount, customer=draft.customer or "")
    if draft.purchased_by_name and draft.customer and draft.purchased_by_name != draft.customer:
        return translate(
            locale,
            "draft_household_credit",
            amount=amount,
            customer=draft.customer,
            actor=draft.purchased_by_name,
        )
    return translate(locale, "draft_credit", amount=amount, customer=draft.customer or "")


LOW_STOCK_PHRASES = (
    "low stock",
    "low-stock",
    "out of stock",
    "कम स्टॉक",
    "తక్కువ స్టాక్",
)
INVENTORY_TRIGGER_WORDS = (
    "stock",
    "inventory",
    "available",
    "damage",
    "damaged",
    "lost",
    "loss",
    "reduce",
    "deduct",
    "restock",
    "स्टॉक",
    "आए",
    "हटाओ",
    "नुकसान",
    "స్టాక్",
    "స్టాక్‌లో",
    "వచ్చాయి",
    "చేర్చండి",
    "తగ్గించండి",
    "నష్టం",
    "vachayi",
    "cherchandi",
)
STOCK_QUERY_WORDS = (
    "available",
    "stock",
    "how much",
    "स्टॉक",
    "कितना",
    "स्టాక్",
    "ఎంత",
    "entha",
    "undi",
)
DAMAGE_WORDS = ("damage", "damaged", "नुकसान", "నష్టం")
LOST_WORDS = ("lost", "loss", "missing")
REDUCE_WORDS = ("reduce", "deduct", "minus", "remove", "कम", "तగ్గించండి")
LEDGER_STRONG_WORDS = (
    "credit",
    "udhaar",
    "udhar",
    "paid",
    "payment",
    "jama",
    "expense",
    "kharcha",
    "owe",
    "owes",
    "बकाया",
    "उधार",
    "जमा",
    "खर्च",
    "ఖర్చు",
    "చెల్లింపు",
)
BILL_WORDS = (
    "bill",
    "billing",
    "invoice",
    "sell",
    "sold",
    "sale",
    "checkout",
    "becho",
    "becha",
    "बेचो",
    "बेचा",
    "बिल",
    "बिक्री",
    "అమ్మండి",
    "బిల్లు",
)
PAY_CASH_WORDS = ("cash", "nagad", "नकद", "నగదు")
PAY_UPI_WORDS = ("upi", "gpay", "phonepe", "paytm", "यूपीआई", "యూపీఐ")
PAY_CARD_WORDS = ("card", "कार्ड", "కార్డ్")
PAYMENT_CUE_WORDS = PAY_CASH_WORDS + PAY_UPI_WORDS + PAY_CARD_WORDS
BUY_SALE_VERBS = (
    "bought",
    "took",
    "purchased",
    "khareeda",
    "kharida",
    "teesukunnadu",
    "teesukundi",
)
CLAUSE_SPLIT_RE = re.compile(
    r"(?:,|\band\b|\baur\b|\bmariyu\b|&|\bplus\b|और|మరియు)",
    re.IGNORECASE,
)


def _format_inventory_draft_message(draft: InventoryDraft, locale: str) -> str:
    qty_str = f"{draft.quantity.normalize():f}"
    if "." in qty_str:
        qty_str = qty_str.rstrip("0").rstrip(".")
    if draft.direction == "out":
        return translate(
            locale,
            "draft_stock_out",
            qty=qty_str,
            unit=draft.unit_code,
            product=draft.product_name,
            reason=draft.reason,
        )
    return translate(
        locale,
        "draft_stock_in",
        qty=qty_str,
        unit=draft.unit_code,
        product=draft.product_name,
    )


def _interpret_inventory_command(
    db: Session,
    *,
    store_id: int,
    normalized: str,
    lower: str,
    locale: str,
    amounts: list[Decimal],
    prod_mentions: list[Any],
    unit_hits: list[dict[str, Any]],
) -> InventoryDraft | StockQuery | Clarify | RangeError:
    from app.core.money import paise_to_decimal
    from app.core.quantity import milli_to_float, to_milli
    from app.repositories import inventory_repo
    from app.services import catalogue_service

    # Ambiguity: a mention matched 2+ products (e.g., shared alias) or 2+ distinct products matched.
    for pm in prod_mentions:
        if len(pm.candidates) > 1:
            names = [f"{p.product_name} ({p.product_code})" for p in pm.candidates]
            return Clarify(
                message=f"Multiple products match '{pm.matched_text}': {', '.join(names)}.",
                options=names,
                candidates=[p.to_dict() for p in pm.candidates],
            )
    if len(prod_mentions) > 1:
        cands = [pm.candidates[0] for pm in prod_mentions]
        names = [p.product_name for p in cands]
        return Clarify(
            message=f"Multiple products found: {', '.join(names)}. Which product do you mean?",
            options=names,
            candidates=[p.to_dict() for p in cands],
        )

    if not prod_mentions:
        return Clarify(
            message="Which product in your catalogue is this inventory command for?",
            options=[],
        )

    prod = prod_mentions[0].candidates[0]
    prod_obj = inventory_repo.get_product(db, store_id, prod.product_id)
    assert prod_obj is not None

    if not amounts:
        if _has_any(lower, STOCK_QUERY_WORDS):
            return StockQuery(
                products=[
                    {
                        "id": prod.product_id,
                        "name": prod.product_name,
                        "product_code": prod.product_code,
                        "current_stock": milli_to_float(prod.current_stock_milli),
                        "unit_code": prod.primary_unit_code,
                        "unit_name": prod.primary_unit_name,
                        "reorder_level": milli_to_float(prod.reorder_level_milli),
                    }
                ]
            )
        return Clarify(
            message=f"Please specify the quantity and unit for {prod.product_name}.",
        )

    if len(amounts) > 1:
        return _amount_clarify(amounts, locale)

    qty = amounts[0]
    if qty <= 0 or qty > MAX_AMOUNT:
        return RangeError(translate(locale, "error_range"))

    if len(unit_hits) > 1:
        return Clarify(
            message="Multiple units detected. Which unit should I use?",
            options=[u["unit_code"] for u in unit_hits],
        )

    used_unit_id = unit_hits[0]["unit_id"] if unit_hits else prod.primary_unit_id
    used_unit_code = unit_hits[0]["unit_code"] if unit_hits else prod.primary_unit_code
    used_unit_name = unit_hits[0]["unit_name"] if unit_hits else prod.primary_unit_name

    try:
        catalogue_service.convert_to_primary_milli(
            db,
            store_id=store_id,
            product=prod_obj,
            quantity_milli=to_milli(qty),
            from_unit_id=used_unit_id,
        )
    except (catalogue_service.InvalidUnitConversionError, ValueError) as exc:
        return Clarify(
            message=str(exc),
            options=[prod.primary_unit_code] if prod.primary_unit_code else [],
        )

    if _has_any(lower, DAMAGE_WORDS):
        operation, mov_type, direction, reason = (
            "adjustment",
            "damaged_stock",
            "out",
            "Damaged stock",
        )
    elif _has_any(lower, LOST_WORDS):
        operation, mov_type, direction, reason = (
            "adjustment",
            "lost_stock",
            "out",
            "Lost stock",
        )
    elif _has_any(lower, REDUCE_WORDS):
        operation, mov_type, direction, reason = (
            "adjustment",
            "stock_adjustment_out",
            "out",
            "Stock adjustment reduction",
        )
    else:
        operation, mov_type, direction, reason = (
            "stock_in",
            "stock_in",
            "in",
            "Stock received via voice",
        )

    return InventoryDraft(
        operation=operation,
        movement_type=mov_type,
        direction=direction,
        product_id=prod.product_id,
        product_name=prod.product_name,
        product_code=prod.product_code,
        quantity=qty,
        unit_id=used_unit_id,
        unit_code=used_unit_code,
        unit_name=used_unit_name,
        purchase_price=paise_to_decimal(prod.purchase_price_paise),
        current_stock=milli_to_float(prod.current_stock_milli),
        primary_unit_code=prod.primary_unit_code,
        reason=reason,
    )


def _extract_sale_payments(
    normalized: str, estimated_total_paise: int
) -> tuple[list[PaymentDraft], bool, str | None]:
    """Extract (method, amount) split payments plus explicit-credit flag."""
    from app.core.money import paise_to_decimal
    from app.services.entity_resolution_service import find_phrase_positions

    lower = normalized.lower()
    method_hits: list[tuple[int, int, str]] = []
    for method, vocab in (
        ("cash", PAY_CASH_WORDS),
        ("upi", PAY_UPI_WORDS),
        ("card", PAY_CARD_WORDS),
    ):
        for tok in vocab:
            for pos in find_phrase_positions(lower, tok):
                method_hits.append((pos, pos + len(tok), method))
    method_hits.sort(key=lambda item: item[0])

    # Deduplicate overlapping tokens at same span
    ordered_hits: list[tuple[int, int, str]] = []
    for pos, end, method in method_hits:
        if ordered_hits and pos < ordered_hits[-1][1]:
            continue
        ordered_hits.append((pos, end, method))

    explicit_credit = any(
        find_phrase_positions(lower, tok)
        for tok in ("credit", "udhaar", "udhar", "udhari", "उधार", "ఉధార్", "బాకీ")
    )

    payments: list[PaymentDraft] = []
    for idx, (_pos, end, method) in enumerate(ordered_hits):
        next_pos = ordered_hits[idx + 1][0] if idx + 1 < len(ordered_hits) else len(lower)
        tail = lower[end:next_pos]
        nums = find_amounts(tail)
        if nums:
            amt = nums[0]
            if amt <= 0 or amt > MAX_AMOUNT:
                return [], explicit_credit, "Payment amount is out of valid range."
            payments.append(PaymentDraft(method=method, amount=amt))
        elif len(ordered_hits) == 1 and not explicit_credit:
            if estimated_total_paise > 0:
                payments.append(
                    PaymentDraft(method=method, amount=paise_to_decimal(estimated_total_paise))
                )
        else:
            return (
                [],
                explicit_credit,
                f"Specify the payment amount for {method.upper()}.",
            )

    return payments, explicit_credit, None


def _first_payment_keyword_pos(lower: str) -> int | None:
    from app.services.entity_resolution_service import find_phrase_positions

    positions: list[int] = []
    for tok in PAYMENT_CUE_WORDS + ("credit", "udhaar", "udhar", "paid", "नकद", "నగదు"):
        positions.extend(find_phrase_positions(lower, tok))
    return min(positions) if positions else None


def _interpret_sale_command(
    db: Session,
    *,
    store_id: int,
    normalized: str,
    lower: str,
    locale: str,
    mentions: list[Any],
    prod_mentions: list[Any],
) -> SaleDraft | Clarify | RangeError:
    from app.core.money import paise_to_decimal
    from app.core.quantity import calculate_line_cost_paise, milli_to_float, to_milli
    from app.repositories import inventory_repo
    from app.services import catalogue_service
    from app.services.entity_resolution_service import (
        disambiguate_command_entities,
        scan_command_products,
        scan_command_units,
    )

    if not prod_mentions:
        return Clarify(
            message="Which catalogue product would you like to bill?",
            options=[],
        )

    for pm in prod_mentions:
        if len(pm.candidates) > 1:
            names = [f"{p.product_name} ({p.product_code})" for p in pm.candidates]
            return Clarify(
                message=f"Multiple products match '{pm.matched_text}': {', '.join(names)}.",
                options=names,
                candidates=[p.to_dict() for p in pm.candidates],
            )

    # Resolve optional customer / household attribution
    customer_id: int | None = None
    customer_name: str | None = None
    household_id: int | None = None
    household_name: str | None = None
    purchased_by_customer_id: int | None = None
    purchased_by_name: str | None = None

    if mentions:
        outcome = disambiguate_command_entities(
            db,
            store_id=store_id,
            normalized_text=normalized,
            kind="credit",
            mentions=mentions,
        )
        if outcome.status == "ambiguous":
            names_joined = ", ".join(c.customer_name for c in outcome.candidates)
            return Clarify(
                message=translate(locale, "clarify_multi_customer", customers=names_joined),
                options=outcome.options,
                message_key="clarify_multi_customer",
                message_params={"customers": names_joined},
                candidates=[c.to_dict() for c in outcome.candidates],
            )
        if outcome.status == "permission_denied":
            return Clarify(
                message=outcome.reason,
                options=[],
                candidates=[c.to_dict() for c in outcome.candidates if c is not None],
            )
        if outcome.status == "resolved" and outcome.account_customer is not None:
            customer_id = outcome.account_customer.customer_id
            customer_name = outcome.account_customer.customer_name
            household_id = outcome.household_id
            household_name = outcome.household_name
            if outcome.actor_customer is not None:
                purchased_by_customer_id = outcome.actor_customer.customer_id
                purchased_by_name = outcome.actor_customer.customer_name

    # Split item section before trailing payment keywords so payment amounts aren't read as qty
    pay_cut = _first_payment_keyword_pos(lower)
    last_prod_end = max(pm.position + len(pm.matched_text) for pm in prod_mentions)
    items_text = (
        normalized[:pay_cut] if pay_cut is not None and pay_cut > last_prod_end else normalized
    )

    raw_clauses = [c.strip() for c in CLAUSE_SPLIT_RE.split(items_text) if c.strip()]
    resolved_clause_items: list[tuple[Any, Decimal, dict[str, Any] | None]] = []
    for clause in raw_clauses:
        c_prods = scan_command_products(db, store_id, clause)
        if not c_prods:
            continue
        for c_pm in c_prods:
            if len(c_pm.candidates) > 1:
                names = [f"{p.product_name} ({p.product_code})" for p in c_pm.candidates]
                return Clarify(
                    message=f"Multiple products match '{c_pm.matched_text}': {', '.join(names)}.",
                    options=names,
                    candidates=[p.to_dict() for p in c_pm.candidates],
                )
        c_units = scan_command_units(db, store_id, clause)
        c_amounts = find_amounts(clause.lower())
        if len(c_prods) == 1:
            if not c_amounts:
                return Clarify(
                    message=f"What quantity of {c_prods[0].candidates[0].product_name}?",
                    options=[],
                )
            qty = c_amounts[0]
            if qty <= 0 or qty > MAX_AMOUNT:
                return RangeError(translate(locale, "error_range"))
            resolved_clause_items.append(
                (c_prods[0].candidates[0], qty, c_units[0] if c_units else None)
            )
        else:
            # Multiple products inside a single unsplit clause: pair positionally
            for idx, c_pm in enumerate(c_prods):
                if idx >= len(c_amounts):
                    return Clarify(
                        message=f"What quantity of {c_pm.candidates[0].product_name}?",
                        options=[],
                    )
                qty = c_amounts[idx]
                if qty <= 0 or qty > MAX_AMOUNT:
                    return RangeError(translate(locale, "error_range"))
                unit_hit = c_units[idx] if idx < len(c_units) else None
                resolved_clause_items.append((c_pm.candidates[0], qty, unit_hit))

    if not resolved_clause_items:
        return Clarify(
            message="Please specify products and quantities for this bill.",
            options=[],
        )

    item_drafts: list[SaleItemDraft] = []
    required_by_pid: dict[int, int] = {}
    prod_objs: dict[int, Any] = {}
    estimated_total_paise = 0

    for prod, qty, unit_hit in resolved_clause_items:
        prod_obj = inventory_repo.get_product(db, store_id, prod.product_id)
        if prod_obj is None:
            continue
        prod_objs[prod.product_id] = prod_obj
        used_unit_id = unit_hit["unit_id"] if unit_hit else prod.primary_unit_id
        used_unit_code = unit_hit["unit_code"] if unit_hit else prod.primary_unit_code
        used_unit_name = unit_hit["unit_name"] if unit_hit else prod.primary_unit_name
        try:
            base_milli, used_unit, _ = catalogue_service.convert_to_primary_milli(
                db,
                store_id=store_id,
                product=prod_obj,
                quantity_milli=to_milli(qty),
                from_unit_id=used_unit_id,
            )
        except (catalogue_service.InvalidUnitConversionError, ValueError) as exc:
            return Clarify(
                message=str(exc),
                options=[prod.primary_unit_code] if prod.primary_unit_code else [],
            )

        required_by_pid[prod.product_id] = required_by_pid.get(prod.product_id, 0) + base_milli
        qty_milli = to_milli(qty)
        unit_sell_paise = (
            int(
                (
                    Decimal(prod_obj.selling_price_paise) * Decimal(base_milli) / Decimal(qty_milli)
                ).quantize(Decimal("1"))
            )
            if used_unit.id != prod_obj.primary_unit_id and qty_milli > 0
            else prod_obj.selling_price_paise
        )
        line_total_paise = calculate_line_cost_paise(qty_milli, unit_sell_paise)
        estimated_total_paise += line_total_paise

        item_drafts.append(
            SaleItemDraft(
                product_id=prod.product_id,
                product_name=prod.product_name,
                product_code=prod.product_code,
                quantity=qty,
                unit_id=used_unit_id,
                unit_code=used_unit_code,
                unit_name=used_unit_name,
                selling_price=paise_to_decimal(unit_sell_paise),
                primary_unit_code=prod.primary_unit_code,
                line_total=paise_to_decimal(line_total_paise),
            )
        )

    for pid, req_milli in required_by_pid.items():
        avail_milli = inventory_repo.sum_product_movements_milli(db, store_id, pid)
        if avail_milli < req_milli:
            pobj = prod_objs[pid]
            return Clarify(
                message=(
                    f"Insufficient stock for {pobj.name}: available "
                    f"{milli_to_float(avail_milli)}, requested {milli_to_float(req_milli)}."
                ),
                options=[],
            )

    payments, explicit_credit, pay_err = _extract_sale_payments(normalized, estimated_total_paise)
    if pay_err:
        return Clarify(message=pay_err, options=[])

    paid_paise = sum(to_paise(p.amount) for p in payments)
    if paid_paise > estimated_total_paise:
        return Clarify(
            message="Payment amounts exceed the bill total.",
            options=[],
        )

    credit_paise = estimated_total_paise - paid_paise
    if explicit_credit and not payments and customer_id is None and household_id is None:
        return Clarify(
            message=(
                "Credit is not a payment method. "
                "Do you want to put this bill on a customer's account?"
            ),
            options=[],
        )
    if (
        credit_paise > 0
        and customer_id is None
        and household_id is None
        and (payments or explicit_credit)
    ):
        return Clarify(
            message="Which customer account should the remaining balance go to?",
            options=[],
        )

    return SaleDraft(
        items=item_drafts,
        customer_id=customer_id,
        customer_name=customer_name,
        household_id=household_id,
        household_name=household_name,
        purchased_by_customer_id=purchased_by_customer_id,
        purchased_by_name=purchased_by_name,
        paid_by_customer_id=None,
        paid_by_name=None,
        payments=payments,
        discount=Decimal("0"),
        estimated_total=paise_to_decimal(estimated_total_paise),
        estimated_credit=paise_to_decimal(credit_paise),
        notes="Voice bill draft",
    )


def _format_sale_draft_message(draft: SaleDraft) -> str:
    items_desc = ", ".join(f"{i.quantity} {i.unit_code} {i.product_name}" for i in draft.items)
    who = f" for {draft.customer_name}" if draft.customer_name else ""
    return f"Review sale{who}: {items_desc} (Total Rs.{draft.estimated_total}). Confirm to save."


def interpret_with_entities(
    db: Session,
    store_id: int,
    text: str,
    *,
    today: date | None = None,
    input_language: str | None = None,
    response_language: str | None = None,
) -> Result:
    """Multilingual command orchestrator with store-scoped entity resolution."""
    from app.repositories import customer_repo
    from app.services.entity_resolution_service import (
        disambiguate_command_entities,
        scan_command_entities,
        scan_command_products,
        scan_command_units,
    )

    _ = today
    _ = input_language
    locale = resolve_locale(response_language)
    normalized = normalize_command_text(text)
    lower = normalized.lower()

    if MALFORMED_DECIMAL_RE.search(lower):
        return Clarify(
            message=translate(locale, "clarify_decimal"),
            message_key="clarify_decimal",
        )

    if any(phrase in lower for phrase in LOW_STOCK_PHRASES):
        return LowStockQuery()

    amounts = list(dict.fromkeys(find_amounts(lower)))
    mentions = scan_command_entities(db, store_id, normalized)
    prod_mentions = scan_command_products(db, store_id, normalized)
    unit_hits = scan_command_units(db, store_id, normalized)

    has_bill_trigger = _has_any(lower, BILL_WORDS)
    has_return_trigger = _has_any(
        lower,
        ("return", "returned", "returning", "wapas", "वापस", "వాపస్", "తిరిగి"),
    )
    has_payment_cue = _has_any(lower, PAYMENT_CUE_WORDS)
    has_inv_trigger = _has_any(lower, INVENTORY_TRIGGER_WORDS) or (
        ("received" in lower or "arrived" in lower) and (bool(prod_mentions) or bool(unit_hits))
    )
    has_ledger_strong = _has_any(lower, LEDGER_STRONG_WORDS)

    if has_return_trigger:
        return _interpret_return_command(
            db,
            store_id=store_id,
            normalized=normalized,
            lower=lower,
            locale=locale,
            mentions=mentions,
            prod_mentions=prod_mentions,
        )

    if has_bill_trigger or (
        bool(prod_mentions)
        and not has_inv_trigger
        and (bool(mentions) or has_payment_cue or _has_any(lower, BUY_SALE_VERBS))
    ):
        return _interpret_sale_command(
            db,
            store_id=store_id,
            normalized=normalized,
            lower=lower,
            locale=locale,
            mentions=mentions,
            prod_mentions=prod_mentions,
        )

    is_inventory_intent = (
        has_inv_trigger
        or (bool(prod_mentions) and not mentions and not has_ledger_strong)
    )
    if is_inventory_intent and not (mentions and has_ledger_strong):
        return _interpret_inventory_command(
            db,
            store_id=store_id,
            normalized=normalized,
            lower=lower,
            locale=locale,
            amounts=amounts,
            prod_mentions=prod_mentions,
            unit_hits=unit_hits,
        )

    if amounts:
        if len(amounts) > 1:
            return _amount_clarify(amounts, locale)
        amount = amounts[0]
        if amount <= 0 or amount > MAX_AMOUNT:
            return RangeError(translate(locale, "error_range"))

        if _is_quantity_not_money(lower):
            return Clarify(
                message=translate(locale, "clarify_unknown_product"),
                options=[],
                message_key="clarify_unknown_product",
            )

        if _is_ambiguous_bare_number(lower):
            return Clarify(
                message=translate(locale, "clarify_ambiguous_number", number=f"{amount:g}"),
                options=[f"{amount:g} rupees", f"{amount:g} kg", f"{amount:g} packets"],
                message_key="clarify_ambiguous_number",
                message_params={"number": f"{amount:g}"},
            )

        known_hits = [m.matched_text for m in mentions]
        kinds = _classify_kinds(lower, normalized, known_hits)
        if not kinds:
            return Clarify(
                message=translate(locale, "clarify_unknown_purpose"),
                options=EXAMPLES,
                message_key="clarify_unknown_purpose",
            )
        if len(kinds) > 1:
            joined = " or ".join(kinds)
            return Clarify(
                message=translate(locale, "clarify_ambiguous_kind", kinds=joined),
                options=[f"Say '{k}'" for k in kinds],
                message_key="clarify_ambiguous_kind",
                message_params={"kinds": joined},
            )

        kind = kinds[0]
        if kind == "expense":
            return Draft("expense", amount, None, False, _expense_note(normalized))

        outcome = disambiguate_command_entities(
            db,
            store_id=store_id,
            normalized_text=normalized,
            kind=kind,
            mentions=mentions,
        )
        if outcome.status == "ambiguous":
            names_joined = ", ".join(c.customer_name for c in outcome.candidates)
            return Clarify(
                message=translate(locale, "clarify_multi_customer", customers=names_joined),
                options=outcome.options,
                message_key="clarify_multi_customer",
                message_params={"customers": names_joined},
                candidates=[c.to_dict() for c in outcome.candidates],
            )
        if outcome.status == "permission_denied":
            return Clarify(
                message=outcome.reason,
                options=[],
                candidates=[c.to_dict() for c in outcome.candidates if c is not None],
            )
        if outcome.status == "resolved" and outcome.account_customer is not None:
            owner = outcome.account_customer
            actor = outcome.actor_customer
            return Draft(
                kind=kind,
                amount=amount,
                customer=owner.customer_name,
                customer_is_new=False,
                note=_default_note(kind, normalized),
                customer_id=owner.customer_id,
                household_id=outcome.household_id,
                household_name=outcome.household_name,
                purchased_by_customer_id=(
                    actor.customer_id if kind == "credit" and actor is not None else None
                ),
                purchased_by_name=(
                    actor.customer_name if kind == "credit" and actor is not None else None
                ),
                paid_by_customer_id=(
                    actor.customer_id if kind == "payment" and actor is not None else None
                ),
                paid_by_name=(
                    actor.customer_name if kind == "payment" and actor is not None else None
                ),
            )

        # Fallback: extract candidate name for a new customer preview (requires confirmation)
        name = _extract_new_name(normalized)
        if name is None:
            return Clarify(message=translate(locale, "clarify_who"), message_key="clarify_who")
        first_name_hits = [
            n for n in customer_repo.known_names(db, store_id)
            if n.casefold() != name.casefold() and n.casefold().split()[:1] == [name.casefold()]
        ]
        if len(first_name_hits) == 1:
            return Clarify(
                message=translate(locale, "clarify_one_customer", customer=first_name_hits[0]),
                options=first_name_hits,
                message_key="clarify_one_customer",
                message_params={"customer": first_name_hits[0]},
            )
        if first_name_hits:
            return Clarify(
                message=translate(
                    locale, "clarify_multi_customer", customers=", ".join(first_name_hits)
                ),
                options=first_name_hits,
                message_key="clarify_multi_customer",
            )
        # Double-check against inactive or ambiguous exact-name collisions
        dup_hits = customer_repo.list_by_name_ci(db, store_id, name)
        if len(dup_hits) > 1:
            opts = [f"{c.name} ({c.customer_code})" for c in dup_hits]
            return Clarify(
                message=translate(locale, "clarify_multi_customer", customers=", ".join(opts)),
                options=opts,
                message_key="clarify_multi_customer",
            )
        return Draft(kind, amount, name, True, _default_note(kind, normalized))

    if not mentions and _has_any(lower, SUMMARY_PHRASES):
        return SummaryQuery()

    if _has_any(lower, BALANCE_WORDS):
        if not mentions:
            return Clarify(
                message=translate(locale, "clarify_balance_who"),
                message_key="clarify_balance_who",
            )
        ambiguous_mention = next((m for m in mentions if len(m.candidates) > 1), None)
        if ambiguous_mention is not None:
            names_joined = ", ".join(c.customer_name for c in ambiguous_mention.candidates)
            opts = [
                f"{c.customer_name} ({c.customer_code})" for c in ambiguous_mention.candidates
            ]
            return Clarify(
                message=translate(locale, "clarify_multi_customer", customers=names_joined),
                options=opts,
                message_key="clarify_multi_customer",
                candidates=[c.to_dict() for c in ambiguous_mention.candidates],
            )
        seen_balance_names: list[str] = []
        for m in mentions:
            cname = m.candidates[0].customer_name
            if cname not in seen_balance_names:
                seen_balance_names.append(cname)
        return BalanceQuery(customers=seen_balance_names)

    if _has_any(lower, SUMMARY_PHRASES) or HOW_MUCH in lower:
        if not mentions:
            return SummaryQuery()
        return Clarify(
            message=translate(locale, "clarify_balance_single"),
            message_key="clarify_balance_single",
        )

    if _kind_keywords(lower):
        return Clarify(
            message=translate(locale, "clarify_missing_amount"),
            message_key="clarify_missing_amount",
        )

    return Clarify(
        message=translate(locale, "clarify_not_understood"),
        options=EXAMPLES,
        message_key="clarify_not_understood",
    )


def _format_return_draft_message(draft: ReturnDraft) -> str:
    parts = [
        f"{item.quantity} {item.unit_code} {item.product_name} ({item.return_condition})"
        for item in draft.items
    ]
    cust = f" for {draft.customer_name}" if draft.customer_name else ""
    return (
        f"Prepared return on {draft.sale_reference_id}{cust}: {', '.join(parts)}. "
        f"Estimated return ₹{float(draft.estimated_total_refund):.2f}. Confirm to record."
    )


def _detect_return_condition(lower: str) -> str:
    damaged_words = (
        "damaged",
        "damage",
        "broken",
        "torn",
        "kharab",
        "toota",
        "खराब",
        "टूटा",
    )
    if any(w in lower for w in damaged_words):
        return "damaged"
    expired_words = ("expired", "expire", "expiry", "stale", "purana", "एक्सपायर")
    if any(w in lower for w in expired_words):
        return "expired"
    if any(w in lower for w in ("sample", "tasted", "opened")):
        return "sample"
    return "resalable"


def _interpret_return_command(
    db: Session,
    *,
    store_id: int,
    normalized: str,
    lower: str,
    locale: str,
    mentions: list[Any],
    prod_mentions: list[Any],
) -> Result:
    from sqlalchemy import select

    from app.models.ledger import Customer
    from app.models.sales import Sale
    from app.services import partial_returns_service
    from app.services.entity_resolution_service import disambiguate_command_entities

    if not prod_mentions:
        return Clarify(
            message="Which item from the sale is being returned?",
            options=[],
        )

    for pm in prod_mentions:
        if len(pm.candidates) > 1:
            names = [f"{p.product_name} ({p.product_code})" for p in pm.candidates]
            return Clarify(
                message=f"Multiple products match '{pm.matched_text}': {', '.join(names)}.",
                options=names,
                candidates=[p.to_dict() for p in pm.candidates],
            )

    customer_id: int | None = None
    customer_name: str | None = None
    if mentions:
        outcome = disambiguate_command_entities(
            db,
            store_id=store_id,
            normalized_text=normalized,
            kind="payment",
            mentions=mentions,
        )
        if outcome.status == "ambiguous":
            names_joined = ", ".join(c.customer_name for c in outcome.candidates)
            return Clarify(
                message=translate(locale, "clarify_multi_customer", customers=names_joined),
                options=outcome.options,
                message_key="clarify_multi_customer",
                message_params={"customers": names_joined},
                candidates=[c.to_dict() for c in outcome.candidates],
            )
        if outcome.status == "resolved" and outcome.account_customer is not None:
            customer_id = outcome.account_customer.customer_id
            customer_name = outcome.account_customer.customer_name

    ref_match = re.search(r"\b(?:SALE|INV)-[A-Z0-9-]+\b", normalized, re.IGNORECASE)
    stmt = (
        select(Sale)
        .where(Sale.store_id == store_id, Sale.status == "posted")
        .order_by(Sale.id.desc())
        .limit(10)
    )
    if ref_match:
        stmt = stmt.where(Sale.reference_id == ref_match.group(0).upper())
    elif customer_id is not None:
        stmt = stmt.where(Sale.customer_id == customer_id)

    candidate_sales = list(db.scalars(stmt).all())
    if not candidate_sales:
        return Clarify(
            message="No posted sale found for return. Specify the customer or sale reference.",
            options=[],
        )

    condition = _detect_return_condition(lower)
    qty_amounts = find_amounts(lower)
    requested_qty = qty_amounts[0] if len(qty_amounts) == 1 else None

    target_prod = prod_mentions[0].candidates[0]
    matched_sales: list[tuple[Sale, dict[str, Any], dict[str, Any]]] = []
    for sale in candidate_sales:
        elig = partial_returns_service.get_return_eligibility(
            db, store_id=store_id, sale_id=sale.id
        )
        for item_info in elig["items"]:
            if (
                int(item_info["product_id"]) == int(target_prod.product_id)
                and int(item_info["remaining_quantity_milli"]) > 0
            ):
                matched_sales.append((sale, elig, item_info))
                break

    if not matched_sales:
        return Clarify(
            message=f"No returnable {target_prod.product_name} found on recent posted sales.",
            options=[],
        )

    if len(matched_sales) > 1 and not ref_match and customer_id is None:
        return Clarify(
            message=(
                f"Multiple recent sales include {target_prod.product_name}. "
                "Please specify the customer or sale reference."
            ),
            options=[s.reference_id for s, _, _ in matched_sales[:4]],
        )

    sale, _elig, item_info = matched_sales[0]
    max_qty = Decimal(str(item_info["remaining_quantity"]))
    qty = requested_qty if requested_qty is not None else min(Decimal("1"), max_qty)
    if qty <= 0 or qty > max_qty:
        return Clarify(
            message=(
                f"Return quantity {qty} exceeds remaining {max_qty} "
                f"{item_info['unit_code']} on {sale.reference_id}."
            ),
            options=[],
        )

    from app.core.money import paise_to_decimal

    sold_milli = int(item_info["sold_quantity_milli"])
    qty_milli = int((qty * Decimal("1000")).to_integral_value())
    net_after_bill = int(item_info["line_total_paise"])
    est_paise = (net_after_bill * qty_milli) // max(1, sold_milli)

    if customer_id is None and sale.customer_id is not None:
        cust = db.scalar(
            select(Customer).where(Customer.id == sale.customer_id, Customer.store_id == store_id)
        )
        if cust is not None:
            customer_id = cust.id
            customer_name = cust.name

    default_outcome = "credit_adjust"
    if sale.outstanding_credit_paise <= 0:
        default_outcome = "advance" if "advance" in lower else "refund"

    return ReturnDraft(
        sale_id=sale.id,
        sale_reference_id=sale.reference_id,
        customer_id=customer_id,
        customer_name=customer_name,
        items=[
            ReturnItemDraft(
                sale_item_id=int(item_info["sale_item_id"]),
                product_id=int(item_info["product_id"]),
                product_name=str(item_info["product_name"]),
                product_code=str(target_prod.product_code),
                unit_id=int(item_info["unit_id"]),
                unit_code=str(item_info["unit_code"]),
                unit_name=str(item_info.get("unit_name") or item_info["unit_code"]),
                quantity=qty,
                max_returnable_quantity=max_qty,
                return_condition=condition,
                estimated_refund=paise_to_decimal(est_paise),
            )
        ],
        outcome=default_outcome,
        estimated_total_refund=paise_to_decimal(est_paise),
        notes=normalized,
    )
