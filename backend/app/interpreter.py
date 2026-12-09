"""Pure command interpreter. It does no I/O and never raises for user input.

The caller passes the customer names read from the database. The interpreter
returns only values taken from the command text or from that list.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

MAX_AMOUNT = Decimal("10000000")
MAX_NAME_LEN = 60
MAX_NAME_WORDS = 3
MAX_NOTE_LEN = 200

CREDIT_WORDS = ("credit", "udhaar", "udhar", "owes", "sold", "bought", "took", "liya")
PAYMENT_WORDS = ("paid", "payment", "received", "collected", "gave", "jama", "diya")
EXPENSE_WORDS = ("expense", "spent", "purchase", "stock", "bought", "kharcha")
BALANCE_WORDS = ("balance", "owe", "owes", "outstanding")
SUMMARY_PHRASES = ("summary", "today's report", "sales report")
HOW_MUCH = "how much"

KIND_WORDS = set(CREDIT_WORDS) | set(PAYMENT_WORDS) | set(EXPENSE_WORDS) | set(BALANCE_WORDS)
CURRENCY_WORDS = {"rs", "rupee", "rupees", "₹"}
COMMAND_WORDS = {"add", "record", "give", "take", "pay", "customer", "entry", "new"}
# Words that are never a customer name and are dropped when searching for one.
FILLER_WORDS = (
    {"to", "from", "for", "the", "on", "a", "an", "of", "and", "with", "by", "at", "in",
     "me", "my", "please", "he", "she", "his", "her", "has", "have", "is", "was", "did",
     "does", "how", "much", "what", "whats", "check", "show", "tell", "about", "total",
     "today", "today's", "this", "who", "it", "that"}
    | CURRENCY_WORDS | COMMAND_WORDS
)
# Words dropped from an expense note. Prepositions are kept except at the start.
NOTE_DROP_WORDS = KIND_WORDS | CURRENCY_WORDS | {"record", "add", "new", "entry"}
LEADING_PREPOSITIONS = {"for", "on", "of", "to", "from", "the", "a", "an"}
EXAMPLES = ["Ramesh credit 500", "Ramesh paid 300", "Record 250 expense"]

# Digits with optional Indian or international grouping, then up to two decimals.
AMOUNT_RE = re.compile(
    r"(?<![\w.,])(?:(?:₹|rs\.?|rupees)\s*)?"
    r"(?P<num>\d{1,3}(?:,\d{2,3})+|\d+)"
    r"(?:\.(?P<dec>\d{1,2})(?!\d))?"
    r"(?:\s*(?:rupees|rs)\b)?"
    r"(?![\w.,]?\d)"
)
MALFORMED_DECIMAL_RE = re.compile(r"\d\.\d{3,}")
TOKEN_EDGE_CHARS = ".,;:!?\"()[]{}"


@dataclass(frozen=True)
class Draft:
    kind: str
    amount: Decimal
    customer: str | None
    customer_is_new: bool
    note: str


@dataclass(frozen=True)
class Clarify:
    message: str
    options: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class BalanceQuery:
    customers: list[str]


@dataclass(frozen=True)
class SummaryQuery:
    pass


@dataclass(frozen=True)
class RangeError:
    message: str


Result = Draft | Clarify | BalanceQuery | SummaryQuery | RangeError


def valid_customer_name(name: str) -> bool:
    """Requirement 9.2: 1 to 60 characters of letters, digits, combining marks, space, . ' -."""
    stripped = name.strip()
    if not 1 <= len(stripped) <= MAX_NAME_LEN:
        return False
    if not any(ch.isalpha() for ch in stripped):
        return False
    return all(
        ch.isalpha() or ch.isdigit() or unicodedata.category(ch).startswith("M") or ch in " .'-"
        for ch in stripped
    )


def find_amounts(lower: str) -> list[Decimal]:
    """Every amount candidate in order, as Decimal. The comma is removed as a grouping mark."""
    values: list[Decimal] = []
    for match in AMOUNT_RE.finditer(lower):
        digits = match.group("num").replace(",", "")
        decimals = match.group("dec")
        values.append(Decimal(f"{digits}.{decimals}" if decimals else digits))
    return values


def _boundary(phrase: str) -> str:
    """Whole-word pattern. A letter or digit directly before or after blocks the match."""
    return r"(?<![^\W_])" + re.escape(phrase) + r"(?![^\W_])"


def _has_any(lower: str, words: Sequence[str]) -> bool:
    return any(re.search(_boundary(word), lower) for word in words)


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
    """Known names used as whole words, in the order they first appear in the text."""
    found: list[tuple[int, str]] = []
    seen: set[str] = set()
    for name in known_names:
        stored = name.strip()
        key = stored.lower()
        if not key or key in seen:
            continue
        seen.add(key)
        match = re.search(_boundary(key), lower)
        if match:
            found.append((match.start(), stored))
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
    """Find a name for a credit or payment when no known customer matches.

    Words after "to" or "from" that follow the amount win. Otherwise the words
    before the first keyword or amount are used. Returns None when no valid name is found.
    """
    tokens = _tokens(text)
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
    if anchor is not None:
        for tok, low in zip(tokens[anchor + 1:], lowered[anchor + 1:], strict=True):
            if low in keywords or _is_numeric(tok) or low in FILLER_WORDS:
                if words:
                    break
                continue
            words.append(tok)
            if len(words) > MAX_NAME_WORDS:
                break
    else:
        stops = [i for i in (amount_index, keyword_index) if i is not None]
        end = min(stops) if stops else len(tokens)
        for tok, low in zip(tokens[:end], lowered[:end], strict=True):
            if low in keywords or _is_numeric(tok) or low in FILLER_WORDS:
                continue
            words.append(tok)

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


def _default_note(kind: str) -> str:
    return "Items sold on credit" if kind == "credit" else "Payment received"


def _classify_kinds(lower: str, text: str, matches: list[str]) -> list[str]:
    """Apply Requirement 3.1 to 3.3 with the design's customer-presence rule.

    With a known customer, expense is dropped. With no known customer, credit and
    payment survive only when a new-customer name can be found. Otherwise only
    expense survives.
    """
    raw = _kind_keywords(lower)
    if matches:
        return [k for k in raw if k != "expense"]
    if ("credit" in raw or "payment" in raw) and _extract_new_name(text) is not None:
        return [k for k in raw if k != "expense"]
    return [k for k in raw if k == "expense"]


def _amount_clarify(amounts: list[Decimal]) -> Clarify:
    listed = ", ".join(f"{a:,.2f}" for a in amounts)
    return Clarify(
        message=f"I heard more than one amount: {listed}. Which amount should I use?",
        options=[f"{a:,.2f}" for a in amounts],
    )


def interpret(text: str, known_names: Sequence[str], today: date | None = None) -> Result:
    """Turn one command into a Draft, a query result, or a clarification.

    ``today`` is the IST date (design D10). The current routing does not depend on it.
    """
    lower = text.lower().replace("\u2019", "'")

    if MALFORMED_DECIMAL_RE.search(lower):
        return Clarify("Please say an amount with up to two decimal places, for example 250.50.")

    amounts = list(dict.fromkeys(find_amounts(lower)))
    matches = _match_known(lower, known_names)

    if amounts:
        if len(amounts) > 1:
            return _amount_clarify(amounts)
        amount = amounts[0]
        if amount <= 0 or amount > MAX_AMOUNT:
            return RangeError("The amount must be more than 0 and at most 10,000,000.")

        kinds = _classify_kinds(lower, text, matches)
        if not kinds:
            return Clarify(
                "I heard an amount but not what it is for. Try one of these.",
                options=EXAMPLES,
            )
        if len(kinds) > 1:
            return Clarify(
                f"Should this be {' or '.join(kinds)}? Please say which one.",
                options=[f"Say '{k}'" for k in kinds],
            )

        kind = kinds[0]
        if kind == "expense":
            return Draft("expense", amount, None, False, _expense_note(text))

        if len(matches) > 1:
            return Clarify(
                f"I found more than one customer: {', '.join(matches)}. Which one do you mean?",
                options=matches,
            )
        if matches:
            return Draft(kind, amount, matches[0], False, _default_note(kind))

        name = _extract_new_name(text)
        if name is None:
            return Clarify("Who is this for?")
        return Draft(kind, amount, name, True, _default_note(kind))

    # No amount in the command.
    if _has_any(lower, BALANCE_WORDS):
        if not matches:
            return Clarify("Whose balance do you want to check? For example: Ramesh balance.")
        return BalanceQuery(customers=matches)

    if _has_any(lower, SUMMARY_PHRASES) or HOW_MUCH in lower:
        if not matches:
            return SummaryQuery()
        return Clarify("For one customer's balance, say: Ramesh balance.")

    if _kind_keywords(lower):
        return Clarify("Please say the amount, for example: Ramesh credit 500.")

    return Clarify(
        "I did not understand that. Try one of these.",
        options=EXAMPLES,
    )
