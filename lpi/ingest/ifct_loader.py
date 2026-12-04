"""Loader for ICMR-NIN Indian Food Composition Tables 2017 (@ifct2017/compositions)."""

from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

import httpx

from lpi.schemas.common import NutrientValue, NutritionUnit, Provenance, VerifierType
from lpi.schemas.real import RealProductRecord

IFCT_CSV_URL = "https://unpkg.com/@ifct2017/compositions/index.csv"
IST = timezone(timedelta(hours=5, minutes=30))

HINDI_NAME_RE = re.compile(r"\bH\.\s*([^;.\n]+)")

GROUP_TO_CATEGORY: dict[str, str] = {
    "Cereals and Millets": "Atta, Grains & Staples",
    "Grain Legumes": "Atta, Grains & Staples",
    "Condiments and Spices": "Atta, Grains & Staples",
    "Nuts and Oil Seeds": "Nuts, Seeds & Makhana",
    "Milk and Milk Products": "Dairy & Curd",
    "Sugars": "Chocolates & Sweets",
    "Edible Oils and Fats": "Packaged Foods",
    "Fruits": "Fresh Produce & Whole Foods",
    "Green Leafy Vegetables": "Fresh Produce & Whole Foods",
    "Other Vegetables": "Fresh Produce & Whole Foods",
    "Roots and Tubers": "Fresh Produce & Whole Foods",
    "Mushrooms": "Fresh Produce & Whole Foods",
}


def _dec(raw: str | None) -> Decimal | None:
    if not raw or not raw.strip():
        return None
    try:
        val = Decimal(raw.strip())
    except InvalidOperation:
        return None
    return val if val.is_finite() and val >= Decimal("0") else None


def parse_ifct_csv(csv_text: str) -> list[RealProductRecord]:
    """Parse @ifct2017/compositions CSV rows into normalised RealProductRecord objects."""
    reader = csv.DictReader(io.StringIO(csv_text))
    records: list[RealProductRecord] = []
    now = datetime.now(tz=IST)

    for row in reader:
        code = str(row.get("Food Code; code") or "").strip()
        name = str(row.get("Food Name; name") or "").strip()
        if not code or not name:
            continue

        grup = str(row.get("Food Group; grup") or "").strip()
        local_lang = str(row.get("Local Name; lang") or "").strip()
        hindi_match = HINDI_NAME_RE.search(local_lang)
        hindi_label = hindi_match.group(1).strip() if hindi_match else ""

        per_100: dict[str, NutrientValue] = {}
        enerc_kj = _dec(row.get("Energy; enerc"))
        if enerc_kj is not None:
            per_100["energy_kj"] = NutrientValue(
                value=enerc_kj.quantize(Decimal("0.1")), unit=NutritionUnit.KJ
            )
            per_100["energy_kcal"] = NutrientValue(
                value=(enerc_kj / Decimal("4.184")).quantize(Decimal("0.1")),
                unit=NutritionUnit.KCAL,
            )

        gram_fields = [
            ("protein", "Protein; protcnt", NutritionUnit.G),
            ("carbs", "Carbohydrate; choavldf", NutritionUnit.G),
            ("total_sugars", "Free Sugars; fsugar", NutritionUnit.G),
            ("total_fat", "Total Fat; fatce", NutritionUnit.G),
            ("sat_fat", "Saturated Fatty acids; fasat", NutritionUnit.G),
            ("trans_fat", "Trans Fatty acids; fatrn", NutritionUnit.G),
            ("fiber", "Dietary Fiber; fibtg", NutritionUnit.G),
        ]
        for key, col, unit in gram_fields:
            val = _dec(row.get(col))
            if val is not None:
                per_100[key] = NutrientValue(value=val.quantize(Decimal("0.01")), unit=unit)

        na_g = _dec(row.get("Sodium (Na); na"))
        if na_g is not None:
            per_100["sodium"] = NutrientValue(
                value=(na_g * Decimal("1000")).quantize(Decimal("0.01")),
                unit=NutritionUnit.MG,
            )

        if not per_100:
            continue

        cat_hint = GROUP_TO_CATEGORY.get(grup, grup or "Indian Whole Foods")
        brand_tags = [x for x in ("ICMR-NIN IFCT 2017", hindi_label) if x]
        ing_parts = [f"Whole Indian food ({grup or 'ICMR-NIN reference'})"]
        if hindi_label:
            ing_parts.append(f"Hindi: {hindi_label}")

        barcode = f"IFCT-{code}"
        sha = hashlib.sha256(f"{barcode}|{name}|{enerc_kj}".encode()).hexdigest()
        records.append(
            RealProductRecord(
                barcode=barcode,
                product_name=name,
                brands=brand_tags,
                categories=[cat_hint, grup] if grup else [cat_hint],
                countries_tags=["en:india"],
                serving_size_text="100 g",
                serving_size_g=Decimal("100"),
                ingredients_text=", ".join(ing_parts),
                ins_codes=[],
                nutriments_per_100=per_100,
                provenance=Provenance(
                    source="icmr-nin-ifct2017",
                    source_url="https://github.com/nodef/ifct2017",
                    licence="MIT / ICMR-NIN IFCT 2017",
                    retrieved_at=now,
                    sha256=sha,
                    fields_verified=list(per_100.keys()),
                    confidence=1.0,
                    verifier=VerifierType.SOURCE_STRUCTURED,
                ),
            )
        )
    return records


def fetch_ifct_records(url: str = IFCT_CSV_URL) -> list[RealProductRecord]:
    """Download and normalise the @ifct2017/compositions CSV dataset."""
    resp = httpx.get(url, timeout=30.0, follow_redirects=True)
    resp.raise_for_status()
    return parse_ifct_csv(resp.text)
