"""Property tests for the command interpreter.

Property 1 (amount round trip) and Property 8 (no fabricated customer names) are required.
"""

import re
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from app.interpreter import BalanceQuery, Draft, interpret

KNOWN = ["Ramesh", "Suresh", "Priya", "Anita", "Kiran"]


def indian_format(amount: Decimal) -> str:
    """Format with Indian digit grouping and two decimals, for example 1,50,000.50."""
    whole, _, fraction = f"{amount:.2f}".partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join([*groups, tail])
    return f"{whole}.{fraction}"


def whole_word_in(name: str, text: str) -> bool:
    normalised = text.lower().replace("\u2019", "'")
    pattern = r"(?<![^\W_])" + re.escape(name.lower()) + r"(?![^\W_])"
    return re.search(pattern, normalised) is not None


# Feature: round3-stabilisation-core-feature, Property 1: Amount round trip
@settings(max_examples=100)
@given(cents=st.integers(min_value=1, max_value=1_000_000_000))
def test_property_1_amount_round_trip(cents: int) -> None:
    amount = Decimal(cents) / Decimal(100)
    text = f"Ramesh credit {indian_format(amount)}"
    result = interpret(text, KNOWN)
    assert isinstance(result, Draft), f"{text!r} gave {result!r}"
    assert result.amount == amount


# Feature: round3-stabilisation-core-feature, Property 8: No fabricated customer names
WORDS = [
    "Mohan", "Mohan Lal", "Kiran", "Ram", "bhai", "credit", "paid", "owes", "expense",
    "spent", "to", "from", "for", "the", "Suresh", "ramesh", "PRIYA", "hello", "balance",
    "how", "much", "summary", "500", "1,500", "x", "stock", "bought", "sold",
]


@settings(max_examples=100)
@given(words=st.lists(st.sampled_from(WORDS), min_size=1, max_size=8))
def test_property_8_no_fabricated_customer_names(words: list[str]) -> None:
    text = " ".join(words)
    result = interpret(text, KNOWN)

    names: list[str] = []
    if isinstance(result, Draft):
        if result.kind == "expense":
            assert result.customer is None, text
        if result.customer is not None:
            names.append(result.customer)
    elif isinstance(result, BalanceQuery):
        names.extend(result.customers)

    for name in names:
        assert whole_word_in(name, text), f"{name!r} is not in {text!r}"


def test_property_8_regression_non_contiguous_filler_span() -> None:
    """Filler tokens between words must never be dropped to join separate names."""
    samples = [
        "Mohan to Mohan 500 bought",
        "Mohan for Kiran 500 credit",
        "Mohan, Mohan 500 bought",
        "Mohan - Kiran 500 credit",
        "added 500 to Mohan for Kiran",
    ]
    for text in samples:
        result = interpret(text, KNOWN)
        if isinstance(result, Draft) and result.customer is not None:
            assert whole_word_in(result.customer, text), f"{result.customer!r} is not in {text!r}"

    res = interpret("Mohan to Mohan 500 bought", KNOWN)
    assert isinstance(res, Draft)
    assert res.customer == "Mohan"
    assert res.amount == Decimal("500")
