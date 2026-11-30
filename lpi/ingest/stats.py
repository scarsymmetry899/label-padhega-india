"""Calibrate synthetic generator distributions from real Indian label stats."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import numpy as np

from lpi.schemas.real import RealProductRecord


def _quantiles(values: list[float]) -> tuple[int, float, float, float, float]:
    arr = np.array(values, dtype=float)
    return (
        len(values),
        float(np.min(arr)),
        float(np.percentile(arr, 10)),
        float(np.percentile(arr, 50)),
        float(np.percentile(arr, 90)),
    )


def write_real_label_stats(
    all_records: list[RealProductRecord],
    verified_records: list[RealProductRecord],
    out_path: Path = Path("reports/real_label_stats.md"),
) -> Path:
    """Emit reports/real_label_stats.md with counts, categories, and nutrient distributions."""
    cat_counts: Counter[str] = Counter()
    ins_counts: Counter[str] = Counter()
    for rec in all_records:
        for cat in rec.categories[:2]:
            clean = cat.split(":", 1)[-1]
            cat_counts[clean] += 1
        for code in rec.ins_codes:
            ins_counts[code] += 1

    nutrient_keys = [
        ("energy_kcal", "kcal/100g"),
        ("protein", "g/100g"),
        ("carbs", "g/100g"),
        ("total_sugars", "g/100g"),
        ("total_fat", "g/100g"),
        ("sat_fat", "g/100g"),
        ("sodium", "mg/100g"),
    ]

    lines = [
        "# Real Indian Label Statistics (Open Food Facts)",
        "",
        f"- **Total normalised Indian products:** {len(all_records)}",
        f"- **Verified products (`confidence >= 0.9`):** {len(verified_records)}",
        f"- **Products with serving size:** "
        f"{sum(1 for r in all_records if r.serving_size_g is not None)}",
        f"- **Products with INS codes:** {sum(1 for r in all_records if r.ins_codes)}",
        "",
        "## Nutrient Value Distributions (per 100 g/ml)",
        "",
        "| Nutrient | Unit | N | Min | P10 | Median (P50) | P90 |",
        "|---|---|---|---|---|---|---|",
    ]
    for key, unit in nutrient_keys:
        vals = [
            float(rec.nutriments_per_100[key].value)
            for rec in all_records
            if key in rec.nutriments_per_100
        ]
        if not vals:
            continue
        n, vmin, p10, p50, p90 = _quantiles(vals)
        lines.append(f"| `{key}` | {unit} | {n} | {vmin:.2f} | {p10:.2f} | {p50:.2f} | {p90:.2f} |")

    serving_vals = [float(r.serving_size_g) for r in all_records if r.serving_size_g is not None]
    if serving_vals:
        n, vmin, p10, p50, p90 = _quantiles(serving_vals)
        lines.append(
            f"| `serving_size_g` | g/ml | {n} | {vmin:.1f} | {p10:.1f} | {p50:.1f} | {p90:.1f} |"
        )

    lines.extend(
        [
            "",
            "## Top Categories",
            "",
            "| Category | Count |",
            "|---|---|",
        ]
    )
    for cat, cnt in cat_counts.most_common(12):
        lines.append(f"| `{cat}` | {cnt} |")

    lines.extend(
        [
            "",
            "## Top INS Additive Codes",
            "",
            "| INS Code | Count |",
            "|---|---|",
        ]
    )
    for code, cnt in ins_counts.most_common(10):
        lines.append(f"| `{code}` | {cnt} |")

    lines.append("")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path
