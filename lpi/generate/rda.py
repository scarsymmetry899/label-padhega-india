"""Configurable ICMR-NIN / FSSAI 2020 adult 2,000 kcal %RDA reference values."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from lpi.schemas.label import NutritionValues, RDAPercentages

# Reference: FSSAI Food Safety and Standards (Labelling and Display) Regulations, 2020
# Schedule II (based on 2,000 kcal adult requirement per ICMR-NIN).
FSSAI_2020_RDA: dict[str, Decimal] = {
    "energy_kcal": Decimal("2000"),
    "total_fat_g": Decimal("67"),
    "sat_fat_g": Decimal("22"),
    "trans_fat_g": Decimal("2"),
    "added_sugars_g": Decimal("50"),
    "total_sugars_g": Decimal("50"),
    "sodium_mg": Decimal("2000"),
}

INS_CSV_PATH = Path(__file__).resolve().parent / "ins_codes.csv"


@dataclass(frozen=True)
class InsEntry:
    """Curated INS food additive record."""

    code: str
    name: str
    ins_class: str


def load_ins_catalog(path: Path = INS_CSV_PATH) -> list[InsEntry]:
    """Load curated INS codes from CSV (skipping citation comment lines)."""
    entries: list[InsEntry] = []
    with path.open("r", encoding="utf-8") as fh:
        lines = (line for line in fh if line.strip() and not line.lstrip().startswith("#"))
        reader = csv.DictReader(lines)
        for row in reader:
            entries.append(
                InsEntry(
                    code=row["code"].strip(),
                    name=row["name"].strip(),
                    ins_class=row["ins_class"].strip(),
                )
            )
    return entries


def _pct(amount: Decimal, ref: Decimal) -> Decimal:
    return (amount / ref * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def compute_rda_percentages(per_serve: NutritionValues) -> RDAPercentages:
    """Compute per-serve %RDA against the FSSAI 2020 2,000 kcal adult reference."""
    energy_kcal = (
        per_serve.energy.value
        if per_serve.energy.unit == "kcal"
        else (per_serve.energy.value / Decimal("4.184"))
    )
    return RDAPercentages(
        energy=_pct(energy_kcal, FSSAI_2020_RDA["energy_kcal"]),
        total_sugars=_pct(per_serve.total_sugars.value, FSSAI_2020_RDA["total_sugars_g"]),
        added_sugars=_pct(per_serve.added_sugars.value, FSSAI_2020_RDA["added_sugars_g"]),
        total_fat=_pct(per_serve.total_fat.value, FSSAI_2020_RDA["total_fat_g"]),
        sat_fat=_pct(per_serve.sat_fat.value, FSSAI_2020_RDA["sat_fat_g"]),
        trans_fat=_pct(per_serve.trans_fat.value, FSSAI_2020_RDA["trans_fat_g"]),
        sodium=_pct(per_serve.sodium.value, FSSAI_2020_RDA["sodium_mg"]),
    )
