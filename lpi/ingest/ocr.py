"""Optional OCR assist and nutrition-panel parser (never direct ground truth)."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

_OCR_ENGINE: Any = None

FIELD_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "energy_kcal",
        re.compile(
            r"(?:en[eo]rgy|calories|ऊर्जा|శక్తి)\s*(?:\(?\s*(kcal|kj|cal)\s*\)?)?"
            r"[^\d\n]{0,20}(\d+(?:[.,]\d+)?)\s*(kcal|kj|cal)?",
            re.I,
        ),
        "kcal",
    ),
    (
        "protein",
        re.compile(
            r"(?:prot[eo]ins?|प्रोटीन|ప్రోటీన్)\s*(?:\(?\s*(mg|g)\s*\)?)?"
            r"[^\d\n]{0,20}(\d+(?:[.,]\d+)?)\s*(mg|g)?",
            re.I,
        ),
        "g",
    ),
    (
        "carbs",
        re.compile(
            r"(?:carbohydrates?|carbs?|कार्बोहाइड्रेट)\s*(?:\(?\s*(mg|g)\s*\)?)?"
            r"[^\d\n]{0,20}(\d+(?:[.,]\d+)?)\s*(mg|g)?",
            re.I,
        ),
        "g",
    ),
    (
        "total_sugars",
        re.compile(
            r"(?:total\s+sugars?|sugars?|चीनी|చక్కెర)\s*(?:\(?\s*(mg|g)\s*\)?)?"
            r"[^\d\n]{0,20}(\d+(?:[.,]\d+)?)\s*(mg|g)?",
            re.I,
        ),
        "g",
    ),
    (
        "total_fat",
        re.compile(
            r"(?:total\s+fat|fats?|कुल\s*वसा|వసా|కొవ్వు)\s*(?:\(?\s*(mg|g)\s*\)?)?"
            r"[^\d\n]{0,20}(\d+(?:[.,]\d+)?)\s*(mg|g)?",
            re.I,
        ),
        "g",
    ),
    (
        "sat_fat",
        re.compile(
            r"(?:saturated\s+fat(?:ty\s+acids?)?|sat\.?\s*fat)\s*(?:\(?\s*(mg|g)\s*\)?)?"
            r"[^\d\n]{0,20}(\d+(?:[.,]\d+)?)\s*(mg|g)?",
            re.I,
        ),
        "g",
    ),
    (
        "sodium",
        re.compile(
            r"(?:sodium|सोडियम|సోడియం)\s*(?:\(?\s*(mg|g)\s*\)?)?"
            r"[^\d\n]{0,20}(\d+(?:[.,]\d+)?)\s*(mg|g)?",
            re.I,
        ),
        "mg",
    ),
    (
        "salt",
        re.compile(
            r"(?:salt|नमक|ఉప్పు)\s*(?:\(?\s*(mg|g)\s*\)?)?"
            r"[^\d\n]{0,20}(\d+(?:[.,]\d+)?)\s*(mg|g)?",
            re.I,
        ),
        "g",
    ),
]


def is_rapidocr_available() -> bool:
    """Return True if rapidocr_onnxruntime is installed in the current environment."""
    try:
        import rapidocr_onnxruntime  # noqa: F401
    except ImportError:
        return False
    return True


def _get_engine() -> Any:
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR

        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def _group_boxes_into_rows(raw_result: list[object], y_tol: float = 12.0) -> list[str]:
    """Cluster OCR bounding boxes into horizontal rows sorted left-to-right."""
    items: list[tuple[float, float, str]] = []
    for entry in raw_result:
        if not isinstance(entry, (list, tuple)) or len(entry) < 2:
            continue
        box, text = entry[0], str(entry[1]).strip()
        if not text or not isinstance(box, (list, tuple)) or len(box) < 4:
            continue
        xs = [float(pt[0]) for pt in box]
        ys = [float(pt[1]) for pt in box]
        items.append((sum(ys) / len(ys), min(xs), text))

    items.sort(key=lambda t: (t[0], t[1]))
    rows: list[list[tuple[float, float, str]]] = []
    for item in items:
        if not rows or abs(item[0] - rows[-1][0][0]) > y_tol:
            rows.append([item])
        else:
            rows[-1].append(item)

    return [" ".join(tok[2] for tok in sorted(row, key=lambda t: t[1])) for row in rows]


def extract_text_from_image(image_path: Path) -> str:
    """Run RapidOCR on a nutrition panel image and return row-aligned line text."""
    try:
        engine = _get_engine()
    except ImportError:
        return ""
    result, _elapsed = engine(str(image_path))
    if not result:
        return ""
    return "\n".join(_group_boxes_into_rows(result))


def parse_nutrition_from_ocr_text(text: str) -> dict[str, Decimal]:
    """Parse key nutrition numbers (normalised to kcal/g/mg) from raw OCR text."""
    parsed: dict[str, Decimal] = {}
    for field, pattern, default_unit in FIELD_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        unit_before = (match.group(1) or "").lower()
        raw_num = match.group(2).replace(",", ".")
        unit_after = (match.group(3) or "").lower()
        unit = unit_after or unit_before or default_unit
        try:
            val = Decimal(raw_num)
        except InvalidOperation:
            continue
        if field == "sodium" and unit == "g" and default_unit == "mg":
            val = val * Decimal("1000")
        elif field == "energy_kcal" and unit == "kj":
            val = (val / Decimal("4.184")).quantize(Decimal("0.1"))
        parsed[field] = val
    return parsed
