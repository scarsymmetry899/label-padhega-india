"""Side-by-side compare board for two to four products.

Highlights and the better-pick sentence are deterministic. Missing nutrients
render as a dash on their own, never as "— tsp".
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from lpi.schemas.health import ProductHealthReport
from lpi.schemas.real import RealProductRecord

CAPACITY = 4

_KID_RANK = {
    "kid_friendly": 3,
    "occasional_treat": 2,
    "avoid_for_kids": 1,
    "insufficient_data": 0,
}
_KID_LABEL = {
    "kid_friendly": "Kid-Friendly",
    "occasional_treat": "Occasional Treat",
    "avoid_for_kids": "Avoid for Kids",
    "insufficient_data": "Ungraded",
}
_VERDICT_LABEL = {
    "healthy_choice": "Healthy Choice",
    "eat_occasionally": "Eat Occasionally",
    "limit_unhealthy": "Limit / Watch Out",
    "insufficient_data": "Insufficient data",
}


def fmt_number(value: Decimal | float | int | None) -> str | None:
    """Format a nutrition number without trailing zeros."""
    if value is None:
        return None
    dec = Decimal(str(value))
    if not dec.is_finite():
        return None
    text = format(dec.quantize(Decimal("0.01")), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _nut(record: RealProductRecord, key: str) -> Decimal | None:
    item = record.nutriments_per_100.get(key)
    return item.value if item is not None else None


def column_from_record(
    record: RealProductRecord,
    report: ProductHealthReport,
    *,
    source: str,
    source_label: str,
) -> dict[str, Any]:
    """Build one compare column from a scored product."""
    brand = record.brands[0] if record.brands else ""
    return {
        "name": record.product_name,
        "brand": brand,
        "source": source,
        "source_label": source_label,
        "barcode": record.barcode,
        "grade": report.grade,
        "score": report.score,
        "kid": report.kid_verdict.value,
        "verdict": report.verdict.value,
        "sugar_tsp": _as_float(report.teaspoons_sugar_per_100),
        "sugar_added": report.sugar_basis == "added_sugars",
        "sodium_mg": _as_float(_nut(record, "sodium")),
        "sat_fat_g": _as_float(_nut(record, "sat_fat")),
        "protein_g": _as_float(_nut(record, "protein")),
        "fibre_g": _as_float(_nut(record, "fiber")),
        "energy_kcal": _as_float(_nut(record, "energy_kcal")),
        "nova": report.ingredients_insights.nova_group_est,
        "palm": bool(report.ingredients_insights.palm_oil),
        "maida": bool(report.ingredients_insights.refined_flour_maida),
        "red_additives": sum(
            1 for item in report.decoded_additives if item.risk_tier.value == "red"
        ),
        "ingredients": record.ingredients_text or "",
    }


def _as_float(value: Decimal | None) -> float | None:
    if value is None:
        return None
    return float(value)


def _marks(values: list[float | None], *, higher_better: bool) -> list[str]:
    present = [(index, value) for index, value in enumerate(values) if value is not None]
    marks = [""] * len(values)
    if len(present) < 2:
        return marks
    nums = [value for _index, value in present]
    best = max(nums) if higher_better else min(nums)
    worst = min(nums) if higher_better else max(nums)
    if best == worst:
        return marks
    for index, value in present:
        if value == best:
            marks[index] = "best"
        elif value == worst:
            marks[index] = "worst"
    return marks


def _grade_text(col: dict[str, Any]) -> str:
    grade = col.get("grade") or "U"
    score = col.get("score")
    shown = "—" if score is None else score
    return f"{grade} · {shown}"


def _cell(text: str, mark: str) -> dict[str, str]:
    return {"text": text, "mark": mark}


def _num_row(
    label: str,
    values: list[float | None],
    *,
    unit: str,
    higher_better: bool,
    suffixes: list[str] | None = None,
) -> dict[str, Any]:
    marks = _marks(values, higher_better=higher_better)
    cells = []
    for index, value in enumerate(values):
        if value is None:
            cells.append(_cell("—", ""))
            continue
        rendered = fmt_number(value) or "—"
        extra = suffixes[index] if suffixes else ""
        text = f"{rendered} {unit}".strip() if unit else rendered
        cells.append(_cell(f"{text}{extra}", marks[index]))
    return {"label": label, "cells": cells}


def build_board(columns: list[dict[str, Any]]) -> dict[str, Any]:
    """Return the table, marks, and better-pick paragraph for up to four columns."""
    columns = columns[:CAPACITY]
    rows = [
        {
            "label": "Grade",
            "cells": [_cell(_grade_text(col), "") for col in columns],
        },
        {
            "label": "Kid verdict",
            "cells": [
                _cell(_KID_LABEL.get(str(col.get("kid")), "Ungraded"), "") for col in columns
            ],
        },
        _num_row(
            "Sugar / 100 g",
            [col.get("sugar_tsp") for col in columns],
            unit="tsp",
            higher_better=False,
            suffixes=[" (added)" if col.get("sugar_added") else "" for col in columns],
        ),
        _num_row(
            "Sodium / 100 g",
            [col.get("sodium_mg") for col in columns],
            unit="mg",
            higher_better=False,
        ),
        _num_row(
            "Sat. fat / 100 g",
            [col.get("sat_fat_g") for col in columns],
            unit="g",
            higher_better=False,
        ),
        _num_row(
            "Protein / 100 g",
            [col.get("protein_g") for col in columns],
            unit="g",
            higher_better=True,
        ),
        _num_row(
            "Fibre / 100 g",
            [col.get("fibre_g") for col in columns],
            unit="g",
            higher_better=True,
        ),
        _num_row(
            "Energy / 100 g",
            [col.get("energy_kcal") for col in columns],
            unit="kcal",
            higher_better=False,
        ),
        _num_row(
            "NOVA group",
            [col.get("nova") for col in columns],
            unit="",
            higher_better=False,
        ),
    ]
    # Energy is shown but not coloured: a missing value is still a dash.
    for cell in rows[7]["cells"]:
        cell["mark"] = ""
    rows.extend(
        [
            _bool_row("Palm oil", [col.get("palm") for col in columns]),
            _bool_row("Maida", [col.get("maida") for col in columns]),
            _num_row(
                "Red additives",
                [col.get("red_additives") for col in columns],
                unit="",
                higher_better=False,
            ),
        ]
    )
    _paint(rows[0], [col.get("score") for col in columns], higher_better=True)
    _paint(
        rows[1],
        [_KID_RANK.get(str(col.get("kid")), 0) for col in columns],
        higher_better=True,
    )
    winner = _winner(columns)
    return {
        "count": len(columns),
        "capacity": CAPACITY,
        "columns": columns,
        "rows": rows,
        "better_name": winner["name"] if winner else "",
        "better_text": _better_text(winner, columns) if winner else "",
    }


def _paint(row: dict[str, Any], values: list[float | None], *, higher_better: bool) -> None:
    marks = _marks(values, higher_better=higher_better)
    for cell, mark in zip(row["cells"], marks, strict=True):
        cell["mark"] = mark


def _bool_row(label: str, values: list[bool | None]) -> dict[str, Any]:
    numeric = [None if value is None else (0.0 if value else 1.0) for value in values]
    marks = _marks(numeric, higher_better=True)
    cells = []
    for value, mark in zip(values, marks, strict=True):
        if value is None:
            cells.append(_cell("—", ""))
        else:
            cells.append(_cell("Yes" if value else "No", mark))
    return {"label": label, "cells": cells}


def _winner(columns: list[dict[str, Any]]) -> dict[str, Any] | None:
    if len(columns) < 2:
        return None

    def key(col: dict[str, Any]) -> tuple[float, float, float]:
        score = float(col.get("score") or 0)
        sugar = col.get("sugar_tsp")
        sugar_key = -(float(sugar) if sugar is not None else 9999)
        reds = -(float(col.get("red_additives") or 0))
        return (score, sugar_key, reds)

    return max(columns, key=key)


def _better_text(winner: dict[str, Any], columns: list[dict[str, Any]]) -> str:
    bits = [f"Highest grade ({winner.get('grade')} · {winner.get('score')})."]
    sugars = [
        (str(col["name"]), float(col["sugar_tsp"]), bool(col.get("sugar_added")))
        for col in columns
        if col.get("sugar_tsp") is not None
    ]
    winner_sugar = winner.get("sugar_tsp")
    if winner_sugar is not None and len(sugars) >= 2:
        lowest = min(value for _name, value, _added in sugars)
        if float(winner_sugar) == lowest:
            others = [
                f"{fmt_number(value)} tsp{' added' if added else ''} in {name}"
                for name, value, added in sugars
                if name != winner["name"]
            ]
            added = " added" if winner.get("sugar_added") else ""
            versus = f" vs {' and '.join(others)}" if others else ""
            bits.append(f"Lowest sugar ({fmt_number(winner_sugar)} tsp{added}{versus}).")
    if _is_best(winner, columns, "sat_fat_g", higher=False):
        bits.append("Lowest saturated fat.")
    if _is_best(winner, columns, "sodium_mg", higher=False):
        bits.append("Lowest sodium.")
    if winner.get("red_additives") == 0 and any(
        (col.get("red_additives") or 0) > 0 for col in columns
    ):
        bits.append("No red additives.")
    if winner.get("kid") == "kid_friendly":
        bits.append("Kid-friendly.")
    if winner.get("nova") == 1:
        bits.append("Minimally processed (NOVA 1).")
    missing = [
        str(col["name"])
        for col in columns
        if any(
            col.get(key) is None
            for key in (
                "sugar_tsp",
                "sodium_mg",
                "sat_fat_g",
                "protein_g",
                "fibre_g",
                "energy_kcal",
            )
        )
    ]
    if missing:
        joined = _join(missing)
        bits.append(f"Dashes mean {joined} has no declared value for that nutrient.")
    return " ".join(bits)


def _is_best(
    winner: dict[str, Any], columns: list[dict[str, Any]], key: str, *, higher: bool
) -> bool:
    value = winner.get(key)
    if value is None:
        return False
    others = [col.get(key) for col in columns if col is not winner and col.get(key) is not None]
    if not others:
        return False
    if higher:
        return float(value) > max(float(item) for item in others)
    return float(value) < min(float(item) for item in others)


def _join(names: list[str]) -> str:
    unique: list[str] = []
    for name in names:
        if name not in unique:
            unique.append(name)
    if len(unique) == 1:
        return unique[0]
    return ", ".join(unique[:-1]) + " and " + unique[-1]


def verdict_label(value: str) -> str:
    """Plain-language health verdict."""
    return _VERDICT_LABEL.get(value, value.replace("_", " ").title())


def kid_label(value: str) -> str:
    """Plain-language kid verdict."""
    return _KID_LABEL.get(value, "Ungraded")
