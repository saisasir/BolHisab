import pytest

from app.services.voice_service import BalanceQuery, Clarify, Draft, SummaryQuery, interpret

KNOWN = ["Ramesh", "Suresh", "రమేష్"]


@pytest.mark.parametrize(
    "text,kind,amount,customer",
    [
        ("Ramesh ko paanch sau udhaar likho", "credit", 500, "Ramesh"),
        ("Ramesh ne teen sau diye", "payment", 300, "Ramesh"),
        ("Ramesh se do sau mile", "payment", 200, "Ramesh"),
        ("Ramesh 500 wapas kiya", "payment", 500, "Ramesh"),
        ("Suresh ne 200 vapas diye", "payment", 200, "Suresh"),
        ("Ramesh udhari 1.5 hazaar", "credit", 1500, "Ramesh"),
        ("Ramesh 1 lakh udhaar", "credit", 100000, "Ramesh"),
        ("ramesh ku 500 appu rayandi", "credit", 500, "Ramesh"),
        ("Ramesh ku ఐదు వందలు అప్పు రాయండి", "credit", 500, "Ramesh"),
        ("రమేష్ కి 500 అప్పు రాయండి", "credit", 500, "రమేష్"),
        ("రమేష్ 300 చెల్లించాడు", "payment", 300, "రమేష్"),
        ("sabzi ka 250 kharcha likho", "expense", 250, None),
        ("vegetables par do sau kharcha", "expense", 200, None),
    ],
)
def test_drafts(text, kind, amount, customer):
    d = interpret(text, KNOWN)
    assert isinstance(d, Draft), d
    assert (d.kind, d.amount, d.customer) == (kind, amount, customer)


@pytest.mark.parametrize("text", ["Ramesh baki entha", "Ramesh ka hisab kitna hai", "రమేష్ బాకీ ఎంత"])
def test_balance_queries(text):
    assert isinstance(interpret(text, KNOWN), BalanceQuery)


@pytest.mark.parametrize("text", ["aaj ka hisaab batao", "aaj ki bikri kitni hui", "today's sales"])
def test_summary_queries(text):
    assert isinstance(interpret(text, KNOWN), SummaryQuery)


UNCLEAR = ["hello", "Ramesh", "Ramesh ne kuch nahi diya", "Ramesh bought on credit seven fifty"]


@pytest.mark.parametrize("text", UNCLEAR)
def test_unclear_commands_ask_instead_of_guessing(text):
    assert isinstance(interpret(text, KNOWN), Clarify)
