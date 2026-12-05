"""Look up a missing product on Open Food Facts, with an optional Gemini sketch.

Name search uses ``search.openfoodfacts.org`` (the v2 search API was unreliable).
A barcode uses the v3 product endpoint. Results are labelled unverified and this
module never writes to the catalogue.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import httpx

from lpi.health.compare_board import column_from_record, fmt_number, kid_label
from lpi.health.scorer import score_product
from lpi.ingest.normalise import normalise_off_product

SEARCH_URL = "https://search.openfoodfacts.org/search"
V3_URL = "https://world.openfoodfacts.org/api/v3/product/{barcode}.json"
_FIELDS = (
    "code,product_name,brands,ingredients_text,nutriments,categories_tags,"
    "serving_size,additives_tags,countries_tags"
)
_CACHE: dict[tuple[int, str, bool], tuple[float, dict[str, Any]]] = {}
_TTL = 600.0

GeminiSketch = Callable[[str], dict[str, Any] | None]


def lookup_products(
    query: str,
    *,
    client: httpx.Client,
    gemini: GeminiSketch | None = None,
) -> dict[str, Any]:
    """Search OFF, then optionally Gemini, and score hits deterministically."""
    cleaned = " ".join(query.split())
    if len(cleaned) < 2:
        return {"query": cleaned, "results": [], "gemini_used": False, "error": ""}
    cache_key = (id(client), cleaned.lower(), gemini is not None)
    cached = _CACHE.get(cache_key)
    now = time.monotonic()
    if cached is not None and now - cached[0] < _TTL:
        return cached[1]

    error = ""
    raw_hits: list[dict[str, Any]] = []
    try:
        if cleaned.isdigit() and 8 <= len(cleaned) <= 14:
            product = _product_v3(client, cleaned)
            if product is not None:
                raw_hits = [product]
        else:
            raw_hits = _search_names(client, cleaned)
    except httpx.HTTPError:
        error = "Open Food Facts did not answer. Try again in a moment."

    results = [hit for hit in (_to_hit(raw, source="openfoodfacts") for raw in raw_hits) if hit]
    gemini_used = False
    if not results and gemini is not None and not error:
        sketch = gemini(cleaned)
        gemini_used = True
        if sketch and sketch.get("found") is not False:
            sketched = _sketch_to_raw(cleaned, sketch)
            hit = _to_hit(sketched, source="gemini")
            if hit is not None and hit["scored"]:
                results = [hit]
    payload = {
        "query": cleaned,
        "results": results[:4],
        "gemini_used": gemini_used,
        "error": error,
    }
    if not error:
        _CACHE[cache_key] = (now, payload)
    return payload


def _search_names(client: httpx.Client, query: str) -> list[dict[str, Any]]:
    data = _get_json(client, SEARCH_URL, {"q": query, "page_size": 4, "fields": _FIELDS})
    hits = data.get("hits") or data.get("products") or []
    found: list[dict[str, Any]] = []
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        if not hit.get("nutriments") and hit.get("code"):
            hydrated = _product_v3(client, str(hit["code"]))
            if hydrated is not None:
                hit = hydrated
        found.append(hit)
        if len(found) == 4:
            break
    return found


def _product_v3(client: httpx.Client, barcode: str) -> dict[str, Any] | None:
    data = _get_json(client, V3_URL.format(barcode=barcode), None)
    if data.get("status") == "failure":
        return None
    product = data.get("product")
    if not isinstance(product, dict):
        return None
    product.setdefault("code", barcode)
    return product


def _get_json(client: httpx.Client, url: str, params: dict[str, Any] | None) -> dict[str, Any]:
    response = client.get(url, params=params)
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object from {url}")
    return data


def _text(raw: Any) -> str:
    if isinstance(raw, str):
        return " ".join(raw.split())
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict) and item.get("text"):
                return " ".join(str(item["text"]).split())
            if isinstance(item, str) and item.strip():
                return " ".join(item.split())
    return ""


def _brands(raw: Any) -> list[str]:
    parts: list[str] = []
    if isinstance(raw, str):
        parts = [piece.strip() for piece in raw.split(",") if piece.strip()]
    elif isinstance(raw, list):
        parts = [str(piece).strip() for piece in raw if str(piece).strip()]
    cleaned: list[str] = []
    for part in parts:
        if ":" in part and part.split(":", 1)[0] in {"en", "xx", "fr", "hi"}:
            part = part.split(":", 1)[1].strip()
        if part and part not in cleaned:
            cleaned.append(part)
    return cleaned


def _nutrient(nutriments: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        value = nutriments.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return None


def _nutrition_line(nutriments: dict[str, Any]) -> str:
    bits: list[str] = []
    sugars = _nutrient(nutriments, "sugars_100g", "sugars")
    sat = _nutrient(nutriments, "saturated-fat_100g", "saturated-fat")
    energy = _nutrient(nutriments, "energy-kcal_100g", "energy-kcal")
    if sugars is not None:
        bits.append(f"{fmt_number(sugars)} g sugars")
    if sat is not None:
        bits.append(f"{fmt_number(sat)} g sat. fat")
    if energy is not None:
        bits.append(f"{fmt_number(energy)} kcal")
    if not bits:
        return ""
    return ", ".join(bits) + " / 100 g"


def _to_hit(raw: dict[str, Any], *, source: str) -> dict[str, Any] | None:
    name = _text(raw.get("product_name")) or _text(raw.get("product_name_en"))
    barcode = str(raw.get("code") or "").strip()
    if not name or len(barcode) < 4:
        return None
    ingredients = _text(raw.get("ingredients_text")) or _text(raw.get("ingredients_text_en"))
    nutriments = raw.get("nutriments") if isinstance(raw.get("nutriments"), dict) else {}
    record = normalise_off_product(raw)
    report = score_product(record) if record is not None and ingredients else None
    scored = report is not None
    sugar_line = ""
    column = None
    grade = None
    score = None
    kid = ""
    summary = ""
    palm = None
    if report is not None and record is not None:
        label = "UNVERIFIED · GEMINI" if source == "gemini" else "UNVERIFIED · OPEN FOOD FACTS"
        column = column_from_record(
            record,
            report,
            source="unverified",
            source_label=label,
        )
        grade = report.grade
        score = report.score
        kid = kid_label(report.kid_verdict.value)
        summary = report.plain_english_summary
        palm = report.ingredients_insights.palm_oil
        if report.teaspoons_sugar_per_100 is not None:
            sugar_line = f"{fmt_number(report.teaspoons_sugar_per_100)} tsp / 100 g"
            if report.sugar_basis == "added_sugars":
                sugar_line += " (added)"
    elif nutriments and not ingredients:
        summary = (
            f"OFF lists {_nutrition_line(nutriments) or 'some nutrition'}, "
            "but no ingredient list — not scored."
        )
    else:
        summary = "Open Food Facts has a name for this pack, but not enough to score it."
    return {
        "barcode": barcode,
        "product_name": name,
        "brands": ", ".join(_brands(raw.get("brands"))),
        "unverified": True,
        "source": source,
        "source_label": (
            "UNVERIFIED · GEMINI" if source == "gemini" else "UNVERIFIED · OPEN FOOD FACTS"
        ),
        "scored": scored,
        "ingredients_missing": not bool(ingredients),
        "grade": grade,
        "score": score,
        "kid_label": kid,
        "palm": palm,
        "sugar_line": sugar_line,
        "nutrition_line": _nutrition_line(nutriments),
        "summary": summary,
        "column": column,
    }


def _sketch_to_raw(query: str, sketch: dict[str, Any]) -> dict[str, Any]:
    """Turn a Gemini JSON sketch into an OFF-shaped record. Numbers stay unverified."""

    def num(key: str) -> Decimal | None:
        raw = sketch.get(key)
        if raw is None or raw == "":
            return None
        try:
            value = Decimal(str(raw).replace(",", "."))
        except (ArithmeticError, ValueError):
            return None
        if not value.is_finite() or value < 0:
            return None
        return value

    nutriments: dict[str, float] = {}
    mapping = {
        "energy_kcal_100g": "energy-kcal_100g",
        "protein_100g": "proteins_100g",
        "carbs_100g": "carbohydrates_100g",
        "total_sugars_100g": "sugars_100g",
        "added_sugars_100g": "added-sugars_100g",
        "sat_fat_100g": "saturated-fat_100g",
        "sodium_mg_100g": "sodium_100g",
    }
    for source_key, dest_key in mapping.items():
        value = num(source_key)
        if value is None:
            continue
        if source_key == "sodium_mg_100g":
            nutriments[dest_key] = float(value / Decimal("1000"))
        else:
            nutriments[dest_key] = float(value)
    barcode = str(sketch.get("barcode") or "").strip()
    if len(barcode) < 4:
        barcode = "GEMINI" + str(abs(hash(query)))[:8]
    return {
        "code": barcode,
        "product_name": str(sketch.get("product_name") or query),
        "brands": str(sketch.get("brands") or ""),
        "ingredients_text": str(sketch.get("ingredients_text") or ""),
        "serving_size": str(sketch.get("serving_size_g") or ""),
        "nutriments": nutriments,
        "categories_tags": [],
        "additives_tags": [],
    }


def gemini_name_sketch(query: str) -> dict[str, Any] | None:
    """Ask Gemini for a label sketch. Returns None when no key is configured.

    The model may only transcribe facts. Scoring stays in the deterministic scorer.
    The API key is never logged.
    """
    from dotenv import load_dotenv

    load_dotenv(override=False)
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    try:
        import json

        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        prompt = (
            "Transcribe a real packaged food that matches this query, as strict JSON with keys "
            "found (boolean), product_name, brands, barcode, ingredients_text, serving_size_g, "
            "energy_kcal_100g, protein_100g, total_sugars_100g, added_sugars_100g, sat_fat_100g, "
            "sodium_mg_100g. If you are not confident the numbers are printed on a real label, "
            "set found to false and leave numbers null. Do not invent a health score, teaspoon "
            f"count, or risk rating. Query: {query}"
        )
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )
        data = json.loads(response.text or "{}")
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def clear_lookup_cache() -> None:
    """Drop cached lookups. Tests call this between cases."""
    _CACHE.clear()
