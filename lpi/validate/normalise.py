"""Deterministic answer normalisers and unit converters (mypy --strict)."""

from __future__ import annotations

import re
import string
from decimal import Decimal, InvalidOperation

DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
TELUGU_DIGITS = str.maketrans("౦౧౨౩౪౫౬౭౮౯", "0123456789")

UNIT_ALIASES: dict[str, str] = {
    "g": "g",
    "gm": "g",
    "gms": "g",
    "gram": "g",
    "grams": "g",
    "ग्राम": "g",
    "గ్రాములు": "g",
    "mg": "mg",
    "milligram": "mg",
    "milligrams": "mg",
    "मिलीग्राम": "mg",
    "ml": "ml",
    "milliliter": "ml",
    "milliliters": "ml",
    "kcal": "kcal",
    "cal": "kcal",
    "calories": "kcal",
    "kj": "kJ",
    "₹": "INR",
    "rs": "INR",
    "inr": "INR",
    "rupees": "INR",
    "%": "%",
}

TEXT_ALIASES: dict[str, str] = {
    "e322": "ins 322",
    "lecithin": "ins 322",
    "soy lecithin": "ins 322",
    "e330": "ins 330",
    "citric acid": "ins 330",
    "e500ii": "ins 500(ii)",
    "e500(ii)": "ins 500(ii)",
    "e627": "ins 627",
    "e631": "ins 631",
    "e635": "ins 635",
    "e621": "ins 621",
}

UNANSWERABLE_SYNONYMS: dict[str, str] = {
    "not_visible": "NOT_VISIBLE",
    "not visible": "NOT_VISIBLE",
    "cant see": "NOT_VISIBLE",
    "can't see": "NOT_VISIBLE",
    "cannot see": "NOT_VISIBLE",
    "occluded": "NOT_VISIBLE",
    "obscured": "NOT_VISIBLE",
    "नहीं दिखा": "NOT_VISIBLE",
    "नहीं दिख रहा": "NOT_VISIBLE",
    "कवर है": "NOT_VISIBLE",
    "not_on_label": "NOT_ON_LABEL",
    "not on label": "NOT_ON_LABEL",
    "not mentioned": "NOT_ON_LABEL",
    "not listed": "NOT_ON_LABEL",
    "absent": "NOT_ON_LABEL",
    "missing": "NOT_ON_LABEL",
    "लेबल पर नहीं": "NOT_ON_LABEL",
}

NUM_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")
INS_RE = re.compile(r"\b(?:ins|e)[\s\-]?(\d{3,4})(\([ivx]+\)|[a-z])?\b", re.I)


def normalise_digits(text: str) -> str:
    """Convert Devanagari and Telugu numerals to ASCII digits."""
    return text.translate(DEVANAGARI_DIGITS).translate(TELUGU_DIGITS)


def normalise_unit(unit: str | None) -> str | None:
    """Map unit synonyms to canonical units ('g', 'mg', 'ml', 'kcal', 'kJ', 'INR', '%')."""
    if unit is None:
        return None
    cleaned = unit.strip().lower().rstrip(".")
    return UNIT_ALIASES.get(cleaned, unit.strip())


def parse_numeric_and_unit(raw: str | int | float | Decimal) -> tuple[Decimal | None, str | None]:
    """Parse messy multilingual numeric expressions like '12,5 g' or '१२.५ ग्राम'."""
    if isinstance(raw, Decimal):
        return raw, None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return Decimal(str(raw)), None

    text = normalise_digits(str(raw)).strip()
    currency = "INR" if ("₹" in text or re.search(r"\b(?:rs\.?|inr)\b", text, re.I)) else None

    # Normalise thousand separators vs decimal commas:
    # '1,234.00' -> '1234.00'; '12,5' -> '12.5'
    cleaned = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    cleaned = re.sub(r"(?<=\d),(?=\d{1,2}(?!\d))", ".", cleaned)

    match = NUM_RE.search(cleaned)
    if not match:
        return None, currency
    try:
        num = Decimal(match.group(0))
    except InvalidOperation:
        return None, currency

    suffix = cleaned[match.end() :].strip()
    detected_unit = currency
    if suffix:
        first_tok = suffix.split()[0].strip(",.;:()").lower()
        detected_unit = normalise_unit(first_tok) or currency
    return num, detected_unit


def convert_value_to_unit(
    value: Decimal,
    from_unit: str | None,
    to_unit: str | None,
) -> Decimal | None:
    """Convert value between g<->mg and kcal<->kJ (4.184); return None if incompatible."""
    u_from = normalise_unit(from_unit)
    u_to = normalise_unit(to_unit)
    if u_to is None or u_from is None or u_from == u_to:
        return value
    if u_from == "g" and u_to == "mg":
        return value * Decimal("1000")
    if u_from == "mg" and u_to == "g":
        return value / Decimal("1000")
    if u_from == "kcal" and u_to == "kJ":
        return value * Decimal("4.184")
    if u_from == "kJ" and u_to == "kcal":
        return value / Decimal("4.184")
    return None


def normalise_text(raw: str) -> str:
    """Casefold, strip punctuation, and map additive/unit aliases for text comparison."""
    text = normalise_digits(raw).casefold().strip()
    punct_table = str.maketrans("", "", string.punctuation.replace("(", "").replace(")", ""))
    compact = " ".join(text.translate(punct_table).split())
    if compact in TEXT_ALIASES:
        return TEXT_ALIASES[compact]
    ins_match = INS_RE.fullmatch(compact)
    if ins_match:
        num = ins_match.group(1)
        suf = (ins_match.group(2) or "").lower()
        if suf in ("i", "ii", "iii", "iv"):
            suf = f"({suf})"
        return f"ins {num}{suf}"
    return compact


def normalise_unanswerable(raw: str) -> str | None:
    """Map abstention phrases to 'NOT_VISIBLE' or 'NOT_ON_LABEL', else None."""
    key = " ".join(raw.casefold().strip().strip(".").split())
    if key in UNANSWERABLE_SYNONYMS:
        return UNANSWERABLE_SYNONYMS[key]
    for phrase, token in UNANSWERABLE_SYNONYMS.items():
        if phrase in key:
            return token
    return None
