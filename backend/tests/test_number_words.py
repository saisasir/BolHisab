import pytest

from app.services.number_words import replace_number_words as r
from app.services.voice_service import Draft, interpret


@pytest.mark.parametrize(
    "spoken,expected",
    [
        ("Ramesh credit five hundred", "Ramesh credit 500"),
        ("two thousand five hundred rupees", "2500 rupees"),
        ("one hundred and fifty", "150"),
        ("twenty-five rupees", "25 rupees"),
        ("one hundred thousand", "100000"),
        ("2 lakh", "200000"),
        ("Ramesh ko paanch sau likho", "Ramesh ko 500 likho"),
        ("dhai sau rupaye", "250 rupaye"),
        ("saade teen sau", "350"),
        ("sau rupaye", "100 rupaye"),
        ("ek hazaar", "1000"),
        ("पाँच सौ", "500"),
        ("दो हज़ार", "2000"),
        ("రమేష్ ఐదు వందలు", "రమేష్ 500"),
        ("రెండు వేల", "2000"),
        ("iravai aidu rupayalu", "25 rupayalu"),
        ("five, six", "5, 6"),
        ("five and six", "5 and 6"),
    ],
)
def test_words_become_digits(spoken, expected):
    assert r(spoken) == expected


@pytest.mark.parametrize(
    "text",
    ["Ramesh Das credit 500", "do it", "Ramesh das", "kar do", "record 250 expense"],
)
def test_ambiguous_or_plain_text_untouched(text):
    assert r(text) == text


def test_interpreter_uses_spoken_amount():
    d = interpret("Ramesh credit five hundred", [])
    assert isinstance(d, Draft) and d.amount == 500 and d.customer == "Ramesh"
    d = interpret("Suresh paid paanch sau", [])
    assert isinstance(d, Draft) and d.kind == "payment" and d.amount == 500


def test_amount_only_correction_text_parses_as_expense():
    d = interpret("expense six hundred", [])
    assert isinstance(d, Draft) and d.kind == "expense" and d.amount == 600
