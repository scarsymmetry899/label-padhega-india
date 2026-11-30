"""Tests for numeric, unit, Devanagari/Telugu digit, and text normalisers."""

from __future__ import annotations

from decimal import Decimal

import pytest

from lpi.validate.normalise import (
    convert_value_to_unit,
    normalise_text,
    normalise_unanswerable,
    parse_numeric_and_unit,
)


@pytest.mark.parametrize(
    ("raw", "expected_num", "expected_unit"),
    [
        ("12.5 g", Decimal("12.5"), "g"),
        ("12,5g", Decimal("12.5"), "g"),
        ("12.50 grams", Decimal("12.50"), "g"),
        ("१२.५ ग्राम", Decimal("12.5"), "g"),
        ("₹1,234.00", Decimal("1234.00"), "INR"),
        ("450 mg", Decimal("450"), "mg"),
        ("1500 kJ", Decimal("1500"), "kJ"),
    ],
)
def test_parse_numeric_and_unit(raw: str, expected_num: Decimal, expected_unit: str) -> None:
    num, unit = parse_numeric_and_unit(raw)
    assert num == expected_num
    assert unit == expected_unit


def test_telugu_digits_and_conversions() -> None:
    num, unit = parse_numeric_and_unit("౨౫.౫ గ్రాములు")
    assert num == Decimal("25.5")
    assert unit == "g"

    assert convert_value_to_unit(Decimal("1.5"), "g", "mg") == Decimal("1500.0")
    assert convert_value_to_unit(Decimal("500"), "mg", "g") == Decimal("0.5")
    assert convert_value_to_unit(Decimal("100"), "kcal", "kJ") == Decimal("418.400")
    assert convert_value_to_unit(Decimal("418.4"), "kJ", "kcal") == Decimal("100")
    assert convert_value_to_unit(Decimal("10"), "g", "kcal") is None


def test_text_and_unanswerable_aliases() -> None:
    assert normalise_text("INS 322") == "ins 322"
    assert normalise_text("E322") == "ins 322"
    assert normalise_text("Soy Lecithin.") == "ins 322"
    assert normalise_text("E500ii") == "ins 500(ii)"

    assert normalise_unanswerable("not visible") == "NOT_VISIBLE"
    assert normalise_unanswerable("Can't see it") == "NOT_VISIBLE"
    assert normalise_unanswerable("नहीं दिखा") == "NOT_VISIBLE"
    assert normalise_unanswerable("Not on label.") == "NOT_ON_LABEL"
    assert normalise_unanswerable("42 g") is None
