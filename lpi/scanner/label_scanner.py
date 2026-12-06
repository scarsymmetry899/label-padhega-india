"""Extract nutrition & ingredients from label photos (RapidOCR + optional Gemini Vision) or text."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import os
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from PIL import Image

from lpi.health.scorer import score_product
from lpi.ingest.normalise import derive_per_serve, extract_ins_codes, parse_serving_size_g
from lpi.ingest.ocr import (
    extract_text_from_image,
    is_rapidocr_available,
    parse_nutrition_from_ocr_text,
)
from lpi.schemas.common import NutrientValue, NutritionUnit, Provenance, VerifierType
from lpi.schemas.health import ScannedLabelResult
from lpi.schemas.real import RealProductRecord

IST = timezone(timedelta(hours=5, minutes=30))

ADDED_SUGAR_RE = re.compile(
    r"(?:added\s+sugars?|अतिरिक्त\s+चीनी)\s*[^\d\n]{0,20}(\d+(?:[.,]\d+)?)\s*(mg|g)?",
    re.I,
)
TRANS_FAT_RE = re.compile(
    r"(?:trans\s+fat(?:ty\s+acids?)?)\s*[^\d\n]{0,20}(\d+(?:[.,]\d+)?)\s*(mg|g)?",
    re.I,
)
FIBER_RE = re.compile(
    r"(?:dietary\s+fib(?:er|re)|fib(?:er|re))\s*[^\d\n]{0,20}(\d+(?:[.,]\d+)?)\s*(mg|g)?",
    re.I,
)
SERVING_RE = re.compile(
    r"(?:serving\s+size|serve\s+size|per\s+serve)\s*[:\-]?\s*([^\n]{2,40})",
    re.I,
)
INGREDIENTS_BLOCK_RE = re.compile(
    r"ingredients?\s*[:\-]\s*(.+?)"
    r"(?:\n\s*(?:nutrition|allergen|contains|mfd|best before|net qty|mrp)|$)",
    re.I | re.S,
)


_NAME_SKIP_RE = re.compile(
    r"^(?:nutrition|ingredients?|per\s+100|serving|energy|protein|carbohydrate|total\s+|"
    r"added\s+|saturated|sodium|salt|dietary|trans\s+fat|allergen|contains|mfg|mfd|"
    r"best\s+before|net\s+(?:qty|wt|weight)|mrp|fssai|batch|expir|storage|marketed|manufactur)",
    re.I,
)
_MEASURE_RE = re.compile(r"\d+(?:[.,]\d+)?\s*(?:kcal|kj|mg|g|ml|%)\b", re.I)


def normalise_product_name(name: str) -> str:
    """Collapse whitespace and title-case names that arrived in a single case.

    Vision models sometimes return ``MASALA POTATO CHIPS`` and sometimes
    ``Masala Potato Chips`` for the same pack. Uniform case is folded to title
    case; mixed-case names are left as typed.
    """
    cleaned = " ".join(name.split())
    letters = [ch for ch in cleaned if ch.isalpha()]
    if letters and (all(ch.isupper() for ch in letters) or all(ch.islower() for ch in letters)):
        return cleaned.title()
    return cleaned


def extract_product_name_from_label_text(text: str) -> str:
    """Pick the product name line from OCR text, before the ingredients or nutrition block."""
    if not text or not text.strip():
        return ""
    head = re.split(
        r"\b(?:ingredients?|nutrition(?:al)?(?:\s+(?:facts|information|panel))?|"
        r"per\s+100\s*(?:g|ml)?)\b",
        text,
        maxsplit=1,
        flags=re.I,
    )[0]
    lines = [" ".join(line.split()) for line in head.splitlines() if line.strip()]
    if not lines and head.strip():
        lines = [" ".join(head.split())]
    for line in lines:
        if _looks_like_product_name(line):
            return line[:80]
    return ""


def _looks_like_product_name(line: str) -> bool:
    if len(line) < 3 or len(line) > 80 or _NAME_SKIP_RE.search(line):
        return False
    if sum(1 for ch in line if ch.isalpha()) < 3:
        return False
    return _MEASURE_RE.search(line) is None


def _dec(raw: str | None) -> Decimal | None:
    if not raw or not str(raw).strip():
        return None
    try:
        val = Decimal(str(raw).replace(",", ".").strip())
    except InvalidOperation:
        return None
    return val if val.is_finite() and val >= Decimal("0") else None


_OCR_UNITS: dict[str, NutritionUnit] = {
    "energy_kcal": NutritionUnit.KCAL,
    "protein": NutritionUnit.G,
    "carbs": NutritionUnit.G,
    "total_sugars": NutritionUnit.G,
    "total_fat": NutritionUnit.G,
    "sat_fat": NutritionUnit.G,
    "sodium": NutritionUnit.MG,
    "salt": NutritionUnit.G,
}


def _parse_extra_fields(text: str) -> dict[str, NutrientValue]:
    raw_nums = parse_nutrition_from_ocr_text(text)
    out: dict[str, NutrientValue] = {
        key: NutrientValue(value=val, unit=_OCR_UNITS.get(key, NutritionUnit.G))
        for key, val in raw_nums.items()
    }
    if "sodium" not in out and "salt" in out:
        sodium_mg = (out["salt"].value / Decimal("2.5") * Decimal("1000")).quantize(Decimal("0.01"))
        out["sodium"] = NutrientValue(value=sodium_mg, unit=NutritionUnit.MG)
    extras: list[tuple[str, re.Pattern[str], NutritionUnit]] = [
        ("added_sugars", ADDED_SUGAR_RE, NutritionUnit.G),
        ("trans_fat", TRANS_FAT_RE, NutritionUnit.G),
        ("fiber", FIBER_RE, NutritionUnit.G),
    ]
    for key, pat, default_unit in extras:
        if key in out:
            continue
        m = pat.search(text)
        if m:
            v = _dec(m.group(1))
            if v is not None:
                unit_raw = (m.group(2) or "").lower()
                if unit_raw == "mg" and default_unit == NutritionUnit.G:
                    v = (v / Decimal("1000")).quantize(Decimal("0.01"))
                out[key] = NutrientValue(value=v, unit=default_unit)
    return out


def _extract_ingredients_from_text(text: str) -> str | None:
    m = INGREDIENTS_BLOCK_RE.search(text)
    if m:
        body = " ".join(m.group(1).split())
        if len(body) >= 4:
            return body
    # Fallback: if text already looks like comma-separated ingredient items
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for ln in lines:
        if ln.count(",") >= 2 and not re.search(r"nutrition|kcal|serving size", ln, re.I):
            return ln
    return None


def scanned_to_record(
    barcode: str,
    product_name: str,
    brands: list[str],
    serving_size_g: Decimal | None,
    ingredients_text: str | None,
    nutriments_per_100: dict[str, NutrientValue],
    category: str = "",
) -> RealProductRecord:
    """Build a normalised RealProductRecord from scanned/entered label fields."""
    ins = extract_ins_codes([], ingredients_text)
    per_serve = derive_per_serve(nutriments_per_100, serving_size_g)
    payload_hash = hashlib.sha256(
        f"{barcode}|{product_name}|{ingredients_text or ''}|{len(nutriments_per_100)}".encode()
    ).hexdigest()
    return RealProductRecord(
        barcode=barcode,
        product_name=product_name,
        brands=brands,
        categories=[category] if category else [],
        countries_tags=["en:india"],
        serving_size_text=f"{serving_size_g} g" if serving_size_g else None,
        serving_size_g=serving_size_g,
        ingredients_text=ingredients_text,
        ins_codes=ins,
        nutriments_per_100=nutriments_per_100,
        nutriments_per_serve=per_serve,
        provenance=Provenance(
            source="community_scan",
            source_url=f"https://world.openfoodfacts.org/product/{barcode}",
            licence="User Scan / Educational Label Check",
            retrieved_at=datetime.now(tz=IST),
            sha256=payload_hash,
            fields_verified=list(nutriments_per_100.keys()),
            confidence=0.85,
            verifier=VerifierType.OCR_MATCH,
        ),
    )


def scan_manual_or_text(
    product_name: str,
    brands_text: str = "",
    ingredients_text: str = "",
    raw_label_text: str = "",
    serving_size_g: str = "",
    energy_kcal: str = "",
    protein_g: str = "",
    total_sugars_g: str = "",
    added_sugars_g: str = "",
    sat_fat_g: str = "",
    trans_fat_g: str = "",
    fiber_g: str = "",
    sodium_mg: str = "",
    category: str = "",
    barcode: str = "",
) -> ScannedLabelResult:
    """Parse pasted label/ingredient text + optional numbers into a deterministic HealthReport."""
    combined_text = "\n".join(x for x in (raw_label_text.strip(), ingredients_text.strip()) if x)
    parsed_nutriments = _parse_extra_fields(combined_text) if combined_text else {}

    explicit_fields: list[tuple[str, str, NutritionUnit]] = [
        ("energy_kcal", energy_kcal, NutritionUnit.KCAL),
        ("protein", protein_g, NutritionUnit.G),
        ("total_sugars", total_sugars_g, NutritionUnit.G),
        ("added_sugars", added_sugars_g, NutritionUnit.G),
        ("sat_fat", sat_fat_g, NutritionUnit.G),
        ("trans_fat", trans_fat_g, NutritionUnit.G),
        ("fiber", fiber_g, NutritionUnit.G),
        ("sodium", sodium_mg, NutritionUnit.MG),
    ]
    for key, raw_v, unit in explicit_fields:
        val = _dec(raw_v)
        if val is not None:
            parsed_nutriments[key] = NutrientValue(value=val, unit=unit)

    srv = _dec(serving_size_g)
    if srv is None and combined_text:
        m_srv = SERVING_RE.search(combined_text)
        if m_srv:
            srv = parse_serving_size_g(m_srv.group(1))
    if srv is not None and srv <= Decimal("0"):
        srv = None

    final_ing = ingredients_text.strip() or _extract_ingredients_from_text(combined_text)
    final_name = normalise_product_name(product_name.strip() or "Scanned Packaged Food")
    brands = [b.strip() for b in brands_text.split(",") if b.strip()]
    bc = barcode.strip() or (
        "SCAN-" + hashlib.sha1(f"{final_name}|{final_ing or ''}".encode()).hexdigest()[:10].upper()
    )

    rec = scanned_to_record(
        barcode=bc,
        product_name=final_name,
        brands=brands,
        serving_size_g=srv,
        ingredients_text=final_ing,
        nutriments_per_100=parsed_nutriments,
        category=category,
    )
    report = score_product(rec)
    return ScannedLabelResult(
        barcode=rec.barcode,
        product_name=rec.product_name,
        brands=rec.brands,
        serving_size_g=rec.serving_size_g,
        ingredients_text=rec.ingredients_text,
        ins_codes=rec.ins_codes,
        nutriments_per_100=rec.nutriments_per_100,
        ocr_raw_text=combined_text,
        extractor_used="deterministic-text-parser",
        report=report,
    )


def active_vision_status() -> dict[str, Any]:
    """Report which vision/OCR extractors are currently active without leaking keys."""
    load_dotenv(override=False)
    has_gemini_sdk = importlib.util.find_spec("google.genai") is not None
    has_gemini = bool(os.getenv("GEMINI_API_KEY", "").strip()) and has_gemini_sdk
    has_rapid = is_rapidocr_available()
    if has_gemini:
        mode = "Gemini 3.5 Flash-Lite Vision + Deterministic Rules"
    elif has_rapid:
        mode = "Offline RapidOCR + Deterministic Rules"
    else:
        mode = "Text / Manual Parser (Add GEMINI_API_KEY in .env for photo AI)"
    return {
        "gemini_ready": has_gemini,
        "rapidocr_ready": has_rapid,
        "label": mode,
    }


def sniff_image_mime(image_bytes: bytes) -> str:
    """Return the real image media type. Callers must not assume PNG."""
    if image_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if image_bytes.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(image_bytes) >= 12 and image_bytes[:4] == b"RIFF" and image_bytes[8:12] == b"WEBP":
        return "image/webp"
    if image_bytes.startswith(b"BM"):
        return "image/bmp"
    return "application/octet-stream"


def _try_gemini_ocr(
    image_bytes: bytes, mime_type: str = "image/jpeg"
) -> tuple[str, dict[str, Any]] | None:
    """Optional Gemini Flash Vision text extractor (only if GEMINI_API_KEY is configured)."""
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
            "Extract the visible Indian food package fields as strict JSON with keys: "
            "product_name, brands, barcode, serving_size_g (number or null), ingredients_text, "
            "energy_kcal_100g, protein_100g, carbs_100g, total_sugars_100g, added_sugars_100g, "
            "sat_fat_100g, trans_fat_100g, fiber_100g, sodium_mg_100g. "
            "Do NOT compute scores or health judgments; only transcribe visible text/numbers."
        )
        for model_name in ("gemini-3.5-flash-lite", "gemini-2.5-flash"):
            try:
                resp = client.models.generate_content(
                    model=model_name,
                    contents=[
                        types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                        prompt,
                    ],
                    config=types.GenerateContentConfig(response_mime_type="application/json"),
                )
                data = json.loads(resp.text or "{}")
                if isinstance(data, dict):
                    return model_name, data
            except Exception:
                continue
        return None
    except Exception:
        return None


def _scan_image_once(
    image_bytes: bytes,
    temp_dir: Path,
    product_name_hint: str = "",
    brands_hint: str = "",
    ingredients_override: str = "",
) -> ScannedLabelResult:
    """Run Gemini Vision (when key set) and/or local RapidOCR, then deterministically score."""
    load_dotenv(override=False)
    temp_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(image_bytes).hexdigest()[:12]
    mime_type = sniff_image_mime(image_bytes)
    gemini_bytes = image_bytes
    gemini_mime = mime_type
    im = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    png_buf = io.BytesIO()
    im.save(png_buf, format="PNG")
    png_bytes = png_buf.getvalue()
    img_path = temp_dir / f"scan_{digest}.png"
    img_path.write_bytes(png_bytes)
    if gemini_mime == "application/octet-stream":
        jpeg_buf = io.BytesIO()
        im.save(jpeg_buf, format="JPEG", quality=85)
        gemini_bytes = jpeg_buf.getvalue()
        gemini_mime = "image/jpeg"

    raw_ocr = extract_text_from_image(img_path)
    gemini_res = _try_gemini_ocr(gemini_bytes, gemini_mime)
    extractor = "rapidocr-local" if raw_ocr else "deterministic-text-parser"

    if gemini_res is not None:
        gemini_model, gemini_data = gemini_res
        extractor = f"{gemini_model}-ocr + deterministic-rules"
        name = (
            product_name_hint.strip()
            or str(gemini_data.get("product_name") or "").strip()
            or extract_product_name_from_label_text(raw_ocr)
            or "Scanned Label"
        )
        brands = brands_hint.strip() or str(gemini_data.get("brands") or "").strip()
        ing = ingredients_override.strip() or str(gemini_data.get("ingredients_text") or "").strip()
        bc = str(gemini_data.get("barcode") or "").strip()
        return scan_manual_or_text(
            product_name=name,
            brands_text=brands,
            ingredients_text=ing,
            raw_label_text=raw_ocr,
            serving_size_g=str(gemini_data.get("serving_size_g") or ""),
            energy_kcal=str(gemini_data.get("energy_kcal_100g") or ""),
            protein_g=str(gemini_data.get("protein_100g") or ""),
            total_sugars_g=str(gemini_data.get("total_sugars_100g") or ""),
            added_sugars_g=str(gemini_data.get("added_sugars_100g") or ""),
            sat_fat_g=str(gemini_data.get("sat_fat_100g") or ""),
            trans_fat_g=str(gemini_data.get("trans_fat_100g") or ""),
            fiber_g=str(gemini_data.get("fiber_100g") or ""),
            sodium_mg=str(gemini_data.get("sodium_mg_100g") or ""),
            barcode=bc,
        ).model_copy(update={"extractor_used": extractor, "ocr_raw_text": raw_ocr})

    result = scan_manual_or_text(
        product_name=(
            product_name_hint.strip()
            or extract_product_name_from_label_text(raw_ocr)
            or "Scanned Product Label"
        ),
        brands_text=brands_hint,
        ingredients_text=ingredients_override,
        raw_label_text=raw_ocr,
    )
    return result.model_copy(update={"extractor_used": extractor})


def _blank_scan() -> ScannedLabelResult:
    """A photo that could not be opened still gets one honest unread result."""
    blank = scan_manual_or_text(product_name="Scanned Packaged Food")
    return blank.model_copy(update={"extractor_used": "unreadable"})


def scan_image_bytes(
    image_bytes: bytes,
    temp_dir: Path,
    product_name_hint: str = "",
    brands_hint: str = "",
    ingredients_override: str = "",
) -> ScannedLabelResult:
    """OCR a label, retry once when nutrition is missing, then score.

    A second empty read is marked unreadable so the page asks for another
    photo instead of showing an ungraded U 0.
    """
    try:
        result = _scan_image_once(
            image_bytes,
            temp_dir,
            product_name_hint=product_name_hint,
            brands_hint=brands_hint,
            ingredients_override=ingredients_override,
        )
    except OSError:
        result = _blank_scan()
    if result.report.insufficient_data:
        try:
            second = _scan_image_once(
                image_bytes,
                temp_dir,
                product_name_hint=product_name_hint,
                brands_hint=brands_hint,
                ingredients_override=ingredients_override,
            )
        except OSError:
            second = result
        else:
            result = second
    if result.report.insufficient_data and "unreadable" not in result.extractor_used:
        result = result.model_copy(
            update={"extractor_used": f"{result.extractor_used} · unreadable"}
        )
    return result


def merge_scanned_results(results: list[ScannedLabelResult]) -> ScannedLabelResult:
    """Combine a front and a back photo into one deterministic score.

    The longer ingredient list wins. Nutrition fields fill in from whichever
    photo actually declared them.
    """
    if not results:
        raise ValueError("no scans to merge")
    if len(results) == 1:
        return results[0]
    ingredients = max((item.ingredients_text or "" for item in results), key=len)
    named = [
        item.product_name
        for item in results
        if item.product_name and not item.product_name.lower().startswith("scanned")
    ]
    brands: list[str] = []
    for item in results:
        for brand in item.brands:
            if brand not in brands:
                brands.append(brand)
    nuts: dict[str, Any] = {}
    for item in results:
        for key, value in item.nutriments_per_100.items():
            nuts.setdefault(key, value)
    serving = next((item.serving_size_g for item in results if item.serving_size_g), None)
    raw = "\n".join(item.ocr_raw_text for item in results if item.ocr_raw_text)

    def _val(key: str) -> str:
        item = nuts.get(key)
        return "" if item is None else str(item.value)

    merged = scan_manual_or_text(
        product_name=named[0] if named else results[0].product_name,
        brands_text=", ".join(brands),
        ingredients_text=ingredients,
        raw_label_text=raw,
        serving_size_g="" if serving is None else str(serving),
        energy_kcal=_val("energy_kcal"),
        protein_g=_val("protein"),
        total_sugars_g=_val("total_sugars"),
        added_sugars_g=_val("added_sugars"),
        sat_fat_g=_val("sat_fat"),
        trans_fat_g=_val("trans_fat"),
        fiber_g=_val("fiber"),
        sodium_mg=_val("sodium"),
        barcode=next((item.barcode for item in results if item.barcode), ""),
    )
    extractors = " + ".join(dict.fromkeys(item.extractor_used for item in results))
    label = f"multi-photo ({extractors})"
    if merged.report.insufficient_data:
        label = f"{label} · unreadable"
    return merged.model_copy(update={"extractor_used": label})
