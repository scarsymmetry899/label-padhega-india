"""Normalisation of Open Food Facts product payloads into RealProductRecord."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from lpi.schemas.common import NutrientValue, NutritionUnit, Provenance, VerifierType
from lpi.schemas.real import RealProductRecord

IST = timezone(timedelta(hours=5, minutes=30))

SERVING_SIZE_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(g|gm|gms|grams?|ml|milliliters?)\b", re.I)
ADDITIVE_TAG_RE = re.compile(r"^(?:[a-z]{2}:)?e(\d{3,4})([a-z]{1,3})?$", re.I)
ROMAN_SUFFIXES = {"i": "(i)", "ii": "(ii)", "iii": "(iii)", "iv": "(iv)"}

ALLERGEN_LABELS: dict[str, str] = {
    "en:milk": "Milk",
    "en:gluten": "Gluten",
    "en:wheat": "Wheat",
    "en:soybeans": "Soy",
    "en:peanuts": "Peanuts",
    "en:nuts": "Tree Nuts",
    "en:sesame-seeds": "Sesame",
    "en:mustard": "Mustard",
    "en:eggs": "Eggs",
    "en:fish": "Fish",
    "en:crustaceans": "Crustaceans",
    "en:sulphur-dioxide-and-sulphites": "Sulphites",
}

NUTRIMENT_SPECS: list[tuple[str, str, NutritionUnit]] = [
    ("energy_kcal", "energy-kcal_100g", NutritionUnit.KCAL),
    ("energy_kj", "energy-kj_100g", NutritionUnit.KJ),
    ("protein", "proteins_100g", NutritionUnit.G),
    ("carbs", "carbohydrates_100g", NutritionUnit.G),
    ("total_sugars", "sugars_100g", NutritionUnit.G),
    ("added_sugars", "added-sugars_100g", NutritionUnit.G),
    ("total_fat", "fat_100g", NutritionUnit.G),
    ("sat_fat", "saturated-fat_100g", NutritionUnit.G),
    ("trans_fat", "trans-fat_100g", NutritionUnit.G),
    ("fiber", "fiber_100g", NutritionUnit.G),
    ("cholesterol", "cholesterol_100g", NutritionUnit.G),
    ("sodium", "sodium_100g", NutritionUnit.G),
    ("salt", "salt_100g", NutritionUnit.G),
]


def _to_decimal(raw: Any) -> Decimal | None:
    """Convert raw numeric value to non-negative Decimal, or None if invalid."""
    if raw is None or isinstance(raw, bool):
        return None
    try:
        dec = Decimal(str(raw).replace(",", ".").strip())
    except InvalidOperation:
        return None
    if not dec.is_finite() or dec < Decimal("0"):
        return None
    return dec


def parse_serving_size_g(serving_size_text: str | None) -> Decimal | None:
    """Extract numeric serving size in g/ml from an Open Food Facts serving_size string."""
    if not serving_size_text:
        return None
    matches = SERVING_SIZE_RE.findall(serving_size_text)
    if not matches:
        return None
    num_str, _unit = matches[-1]
    val = _to_decimal(num_str)
    if val is None or val <= Decimal("0"):
        return None
    return val


def extract_ins_codes(additives_tags: list[str] | None, ingredients_text: str | None) -> list[str]:
    """Extract canonical INS codes (e.g. 'INS 322', 'INS 500(ii)') from tags and text."""
    found: list[str] = []
    seen: set[str] = set()

    for tag in additives_tags or []:
        match = ADDITIVE_TAG_RE.match(tag.strip())
        if not match:
            continue
        num, suffix = match.group(1), (match.group(2) or "").lower()
        suffix_str = ROMAN_SUFFIXES.get(suffix, suffix)
        code = f"INS {num}{suffix_str}"
        if code not in seen:
            seen.add(code)
            found.append(code)

    if ingredients_text:
        for match in re.finditer(
            r"\b(?:INS|E)[\s\-]?(\d{3,4})(?:\s*(\([ivx]+\))|([a-z]{1,2})\b)?",
            ingredients_text,
            re.I,
        ):
            num = match.group(1)
            suffix_raw = (match.group(2) or match.group(3) or "").lower()
            suffix_str = ROMAN_SUFFIXES.get(suffix_raw, suffix_raw)
            code = f"INS {num}{suffix_str}"
            if code not in seen:
                seen.add(code)
                found.append(code)

    return found


def extract_allergens(allergens_tags: list[str] | None) -> list[str]:
    """Map OFF allergen tags to readable English labels."""
    out: list[str] = []
    seen: set[str] = set()
    for tag in allergens_tags or []:
        clean = tag.strip().lower()
        label = ALLERGEN_LABELS.get(clean)
        if label is None:
            label = clean.split(":", 1)[-1].replace("-", " ").title()
        if label and label not in seen:
            seen.add(label)
            out.append(label)
    return out


def _extract_nutriments_dict(raw_nutriments: Any) -> dict[str, Decimal]:
    """Convert OFF nutriments (dict or list of structs from Parquet) into a flat map."""
    if isinstance(raw_nutriments, dict):
        flat: dict[str, Decimal] = {}
        for k, v in raw_nutriments.items():
            dec = _to_decimal(v)
            if dec is not None:
                flat[str(k)] = dec
        return flat
    if isinstance(raw_nutriments, list):
        flat = {}
        for item in raw_nutriments:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            val_100 = _to_decimal(item.get("100g"))
            if name and val_100 is not None:
                unit = str(item.get("unit") or "").strip()
                if name in ("sodium", "cholesterol") and unit == "mg":
                    val_100 = val_100 / Decimal("1000")
                flat[f"{name}_100g"] = val_100
        return flat
    return {}


def normalise_nutriments_per_100(raw_nutriments: Any) -> dict[str, NutrientValue]:
    """Normalise per-100g/ml nutriments, deriving mg for sodium/cholesterol and salt<->sodium."""
    flat = _extract_nutriments_dict(raw_nutriments)
    out: dict[str, NutrientValue] = {}

    for canonical, off_key, unit in NUTRIMENT_SPECS:
        val = flat.get(off_key)
        if val is None:
            continue
        if canonical in ("sodium", "cholesterol") and unit == NutritionUnit.G:
            # OFF stores sodium/cholesterol in grams per 100g; convert to mg for Indian panels.
            mg_val = (val * Decimal("1000")).quantize(Decimal("0.01"))
            out[canonical] = NutrientValue(value=mg_val, unit=NutritionUnit.MG)
        else:
            out[canonical] = NutrientValue(value=val.quantize(Decimal("0.01")), unit=unit)

    if "energy_kcal" in out and "energy_kj" not in out:
        kj = (out["energy_kcal"].value * Decimal("4.184")).quantize(Decimal("0.1"))
        out["energy_kj"] = NutrientValue(value=kj, unit=NutritionUnit.KJ)
    elif "energy_kj" in out and "energy_kcal" not in out:
        kcal = (out["energy_kj"].value / Decimal("4.184")).quantize(Decimal("0.1"))
        out["energy_kcal"] = NutrientValue(value=kcal, unit=NutritionUnit.KCAL)

    if "sodium" in out and "salt" not in out:
        salt_g = (out["sodium"].value / Decimal("1000") * Decimal("2.5")).quantize(Decimal("0.01"))
        out["salt"] = NutrientValue(value=salt_g, unit=NutritionUnit.G)
    elif "salt" in out and "sodium" not in out:
        sodium_mg = (out["salt"].value / Decimal("2.5") * Decimal("1000")).quantize(Decimal("0.01"))
        out["sodium"] = NutrientValue(value=sodium_mg, unit=NutritionUnit.MG)

    return out


def derive_per_serve(
    per_100: dict[str, NutrientValue],
    serving_size_g: Decimal | None,
) -> dict[str, NutrientValue]:
    """Derive per-serving nutrient values from per-100g values when serving size is known."""
    if serving_size_g is None or serving_size_g <= Decimal("0"):
        return {}
    ratio = serving_size_g / Decimal("100")
    out: dict[str, NutrientValue] = {}
    for key, nv in per_100.items():
        scaled = (nv.value * ratio).quantize(Decimal("0.01"))
        out[key] = NutrientValue(value=scaled, unit=nv.unit)
    return out


HTML_TAG_RE = re.compile(r"<[^>]+>")


def _clean_text(text: str) -> str:
    return HTML_TAG_RE.sub("", text).strip()


def _barcode_image_folder(barcode: str) -> str:
    digits = barcode.strip()
    if len(digits) <= 8:
        return digits
    padded = digits.zfill(13)
    return f"{padded[0:3]}/{padded[3:6]}/{padded[6:9]}/{padded[9:]}"


def _extract_image_urls_from_parquet(
    barcode: str,
    images: Any,
) -> tuple[str | None, str | None, str | None, str | None]:
    """Extract (nutrition_url, ingredients_url, front_url, uploader) from OFF Parquet images."""
    if not isinstance(images, list):
        return None, None, None, None
    folder = _barcode_image_folder(barcode)
    base = f"https://images.openfoodfacts.org/images/products/{folder}"
    uploaders_by_id: dict[str, str] = {}
    selected: dict[str, tuple[str, int, str | None]] = {}

    for entry in images:
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("key") or "")
        uploader = entry.get("uploader")
        if key.isdigit() and isinstance(uploader, str) and uploader.strip():
            uploaders_by_id[key] = uploader.strip()
        rev = entry.get("rev")
        if rev is None or not key:
            continue
        imgid = str(entry.get("imgid") or "")
        for prefix in ("nutrition", "ingredients", "front"):
            if key == f"{prefix}_en" or (key.startswith(f"{prefix}_") and prefix not in selected):
                selected[prefix] = (key, int(rev), imgid)

    def _url_for(prefix: str) -> str | None:
        item = selected.get(prefix)
        if item is None:
            return None
        k, r, _ = item
        return f"{base}/{k}.{r}.400.jpg"

    nut_item = selected.get("nutrition")
    nut_uploader = uploaders_by_id.get(nut_item[2] or "") if nut_item else None
    if nut_uploader is None and uploaders_by_id:
        nut_uploader = next(iter(uploaders_by_id.values()))

    return _url_for("nutrition"), _url_for("ingredients"), _url_for("front"), nut_uploader


def _pick_text(raw: Any) -> str | None:
    """Pick a clean primary/English string from either a scalar or OFF localised list."""
    if isinstance(raw, str):
        cleaned = _clean_text(raw)
        return cleaned or None
    if isinstance(raw, list):
        by_lang: dict[str, str] = {}
        fallback: str | None = None
        for entry in raw:
            if isinstance(entry, dict) and entry.get("text"):
                lang = str(entry.get("lang", "")).lower()
                txt = _clean_text(str(entry["text"]))
                if txt:
                    by_lang.setdefault(lang, txt)
                    if fallback is None:
                        fallback = txt
        return by_lang.get("main") or by_lang.get("en") or fallback
    return None


def _split_csv_or_list(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    if isinstance(raw, str):
        return [part.strip() for part in raw.split(",") if part.strip()]
    return []


def normalise_off_product(
    raw: dict[str, Any],
    retrieved_at: datetime | None = None,
) -> RealProductRecord | None:
    """Normalise a raw OFF record; returns None if barcode, name, or nutriments missing."""
    barcode = str(raw.get("code") or "").strip()
    name = _pick_text(raw.get("product_name"))
    if not barcode or not name:
        return None

    per_100 = normalise_nutriments_per_100(raw.get("nutriments"))
    if not per_100:
        return None

    serving_text = _pick_text(raw.get("serving_size"))
    serving_g = parse_serving_size_g(serving_text)
    if serving_g is None:
        serving_g = _to_decimal(raw.get("serving_quantity"))
        if serving_g is not None and serving_g <= Decimal("0"):
            serving_g = None
    per_serve = derive_per_serve(per_100, serving_g)

    ingredients_text = _pick_text(raw.get("ingredients_text"))
    additives_tags = _split_csv_or_list(raw.get("additives_tags"))
    ins_codes = extract_ins_codes(additives_tags, ingredients_text)
    allergens = extract_allergens(_split_csv_or_list(raw.get("allergens_tags")))

    pq_nut_url, pq_ing_url, pq_front_url, uploader = _extract_image_urls_from_parquet(
        barcode, raw.get("images")
    )
    img_nut = raw.get("image_nutrition_url") or pq_nut_url
    img_ing = raw.get("image_ingredients_url") or pq_ing_url
    img_front = raw.get("image_front_url") or pq_front_url

    ts = retrieved_at or datetime.now(tz=IST)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=IST)

    payload_sha = hashlib.sha256(
        json.dumps(raw, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()
    prov = Provenance(
        source="openfoodfacts",
        source_url=f"https://world.openfoodfacts.org/product/{barcode}",
        licence="ODbL-1.0 / DbCL-1.0",
        retrieved_at=ts,
        sha256=payload_sha,
        fields_verified=[],
        confidence=0.5,
        verifier=VerifierType.SOURCE_STRUCTURED,
    )

    credit = (
        f"Image CC BY-SA, Open Food Facts contributor ({uploader})"
        if uploader
        else "Image CC BY-SA, Open Food Facts contributors"
    )

    return RealProductRecord(
        barcode=barcode,
        product_name=name,
        brands=_split_csv_or_list(raw.get("brands")),
        categories=_split_csv_or_list(raw.get("categories_tags") or raw.get("categories")),
        countries_tags=_split_csv_or_list(raw.get("countries_tags")),
        serving_size_text=serving_text,
        serving_size_g=serving_g,
        ingredients_text=ingredients_text,
        ins_codes=ins_codes,
        allergens=allergens,
        nutriments_per_100=per_100,
        nutriments_per_serve=per_serve,
        image_nutrition_url=img_nut,
        image_ingredients_url=img_ing,
        image_front_url=img_front,
        image_attribution=credit if (img_nut or img_ing or img_front) else None,
        provenance=prov,
    )
