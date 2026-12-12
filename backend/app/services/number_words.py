"""Deterministic spoken-number normalisation (English, Hindi/Hinglish, Telugu/Tenglish).

Speech recognisers often return amounts as words ("five hundred", "paanch sau",
"ఐదు వందలు"). ``replace_number_words`` rewrites each run of number words as digits
so the existing interpreter never has to guess. No I/O, no LLM.
"""

from __future__ import annotations

import re
from decimal import Decimal

_EDGE = ".,;:!?\"()[]{}"

# value, category: u=1-9, t=10-19, d=tens (20-90), m=multiplier. Category "h" = half-unit
# words (dhai 2.5, derh 1.5) which behave like a unit before a multiplier.
_ENGLISH = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
    "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
_ENGLISH_MULT = {"hundred": 100, "thousand": 1000, "lakh": 100000, "lac": 100000, "lakhs": 100000}

_HINDI = {
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6,
    "chhah": 6, "che": 6, "saat": 7, "aath": 8, "nau": 9, "das": 10, "gyarah": 11,
    "gyaarah": 11, "barah": 12, "baarah": 12, "terah": 13, "chaudah": 14, "pandrah": 15,
    "solah": 16, "satrah": 17, "atharah": 18, "unnis": 19, "bees": 20, "pachchis": 25,
    "pacchis": 25, "tees": 30, "chalis": 40, "pachas": 50, "pachaas": 50, "saath": 60,
    "sattar": 70, "pachhattar": 75, "assi": 80, "nabbe": 90,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "पांच": 5, "छह": 6, "छः": 6, "सात": 7,
    "आठ": 8, "नौ": 9, "दस": 10, "ग्यारह": 11, "बारह": 12, "तेरह": 13, "चौदह": 14,
    "पंद्रह": 15, "पन्द्रह": 15, "सोलह": 16, "सत्रह": 17, "अठारह": 18, "उन्नीस": 19,
    "बीस": 20, "पच्चीस": 25, "तीस": 30, "चालीस": 40, "पचास": 50, "साठ": 60, "सत्तर": 70,
    "पचहत्तर": 75, "अस्सी": 80, "नब्बे": 90,
}
_HINDI_MULT = {
    "sau": 100, "hazaar": 1000, "hazar": 1000, "lakh": 100000,
    "सौ": 100, "हज़ार": 1000, "हजार": 1000, "लाख": 100000,
}
_HALF = {"dhai": Decimal("2.5"), "derh": Decimal("1.5"), "dedh": Decimal("1.5"),
         "ढाई": Decimal("2.5"), "डेढ़": Decimal("1.5"), "डेढ": Decimal("1.5")}
_SAADE = {"saade", "साढ़े", "साढे"}

_TELUGU = {
    "okati": 1, "rendu": 2, "remdu": 2, "moodu": 3, "naalugu": 4, "nalugu": 4, "aidu": 5,
    "aaru": 6, "edu": 7, "enimidi": 8, "tommidi": 9, "padi": 10, "iravai": 20,
    "muppai": 30, "nalabhai": 40, "yabhai": 50, "aravai": 60, "debbhai": 70,
    "enabhai": 80, "tombhai": 90,
    "ఒకటి": 1, "రెండు": 2, "మూడు": 3, "నాలుగు": 4, "ఐదు": 5, "అయిదు": 5, "ఆరు": 6,
    "ఏడు": 7, "ఎనిమిది": 8, "తొమ్మిది": 9, "పది": 10, "పదకొండు": 11, "పన్నెండు": 12,
    "పదమూడు": 13, "పద్నాలుగు": 14, "పదిహేను": 15, "పదహారు": 16, "పదిహేడు": 17,
    "పద్దెనిమిది": 18, "పంతొమ్మిది": 19, "ఇరవై": 20, "ముప్పై": 30, "నలభై": 40,
    "యాభై": 50, "అరవై": 60, "డెబ్బై": 70, "ఎనభై": 80, "తొంభై": 90,
}
_TELUGU_MULT = {
    "vanda": 100, "vandalu": 100, "veyyi": 1000, "veylu": 1000, "vela": 1000,
    "laksha": 100000,
    "వంద": 100, "వందలు": 100, "వందల": 100, "వెయ్యి": 1000, "వేలు": 1000, "వేల": 1000,
    "లక్ష": 100000, "లక్షలు": 100000,
}

_DIGITS = re.compile(r"\d+(?:\.\d+)?")
_UNITS = _ENGLISH | _HINDI | _TELUGU
_MULTS = _ENGLISH_MULT | _HINDI_MULT | _TELUGU_MULT
_ENGLISH_WORDS = set(_ENGLISH) | set(_ENGLISH_MULT)

# A lone non-English number word only counts when a currency/unit word follows it,
# so names such as "Das" or the Hindi "do" (to do) are left alone.
_FOLLOWERS = {
    "rs", "rupee", "rupees", "rupaye", "rupay", "rupayalu", "kg", "kilo", "kilos", "gram",
    "grams", "g", "litre", "liter", "litres", "liters", "ltr", "packet", "packets", "pcs",
    "piece", "pieces", "dozen",
    "रुपये", "रुपए", "रुपया", "किलो", "ग्राम", "लीटर", "पैकेट",
    "రూపాయలు", "రూపాయల", "రూపాయ", "కిలో", "గ్రాములు",
}


def _category(token: str) -> tuple[str, Decimal] | None:
    if token in _UNITS:
        value = _UNITS[token]
        cat = "u" if value < 10 else "t" if value < 20 else "d"
        return cat, Decimal(value)
    if token in _MULTS:
        return "m", Decimal(_MULTS[token])
    if token in _HALF:
        return "u", _HALF[token]
    return None


def _split(token: str) -> list[str]:
    parts = token.split("-")
    return parts if len(parts) > 1 and all(p in _UNITS for p in parts) else [token]


def _fmt(value: Decimal) -> str:
    return str(int(value)) if value == value.to_integral_value() else str(value.normalize())


def replace_number_words(text: str) -> str:
    """Return ``text`` with runs of spoken number words replaced by digits."""
    spans = [(m.start(), m.end(), m.group()) for m in re.finditer(r"\S+", text)]
    cores = [t.strip(_EDGE).lower() for _, _, t in spans]
    out: list[tuple[int, int, str]] = []
    i = 0
    while i < len(spans):
        run = _read_run(cores, i)
        if run is None:
            i += 1
            continue
        j, value, tokens = run
        if _accept(cores, i, j, tokens):
            trailing = spans[j - 1][2][len(spans[j - 1][2].rstrip(_EDGE)):]
            out.append((spans[i][0], spans[j - 1][1], _fmt(value) + trailing))
            i = j
        else:
            i += 1
    result = text
    for start, end, repl in reversed(out):
        result = result[:start] + repl + result[end:]
    return result


def _read_run(cores: list[str], i: int) -> tuple[int, Decimal, list[str]] | None:
    total = Decimal(0)
    current = Decimal(0)
    last = ""
    last_mult = Decimal(0)
    saade = False
    j = i
    end = i
    words: list[str] = []
    while j < len(cores):
        token = cores[j]
        parts = _split(token)
        if token == "and" and last in ("m", "u") and j + 1 < len(cores) and _category(
            _split(cores[j + 1])[0]
        ):
            j += 1
            continue
        if token in _SAADE and not last:
            saade = True
            j += 1
            words.append(token)
            continue
        ok = True
        for part in parts:
            cat = _category(part)
            followed_by_mult = j + 1 < len(cores) and cores[j + 1] in _MULTS
            if cat is None and followed_by_mult and _DIGITS.fullmatch(part):
                cat = ("u", Decimal(part))
            if cat is None:
                ok = False
                break
            kind, value = cat
            allowed = {"": "utdm", "u": "m", "t": "m", "d": "um", "m": "utdm"}[last]
            if kind not in allowed or (kind == "m" and last == "m" and value <= last_mult):
                ok = False
                break
            if kind == "m":
                if value >= 1000:
                    total += (current or Decimal(1)) * value
                    current = Decimal(0)
                else:
                    current = (current or Decimal(1)) * value
                last_mult = value
            else:
                current += value + (Decimal("0.5") if saade else 0)
                saade = False
            last = kind
            words.append(part)
        if not ok:
            break
        j += 1
        end = j
    if not last:
        return None
    return end, total + current, words


def _accept(cores: list[str], i: int, j: int, words: list[str]) -> bool:
    if len(words) > 1 or _DIGITS.fullmatch(words[0]):
        return True
    if words[0] in _ENGLISH_WORDS:
        return True
    return j < len(cores) and cores[j] in _FOLLOWERS
