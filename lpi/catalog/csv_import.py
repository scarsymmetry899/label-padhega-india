"""CSV catalogue import that keeps provenance and survives a bad row."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation

from pydantic import ValidationError

from lpi.catalog.common import IST
from lpi.health.ins_parse import codes_in_text
from lpi.ingest.normalise import extract_ins_codes
from lpi.schemas.common import NutrientValue, NutritionUnit, Provenance, VerifierType
from lpi.schemas.real import RealProductRecord

_NUTRIENT_COLUMNS: tuple[tuple[str, str, NutritionUnit], ...] = (
    ("energy_kcal", "energy_kcal", NutritionUnit.KCAL),
    ("protein_g", "protein", NutritionUnit.G),
    ("carbs_g", "carbs", NutritionUnit.G),
    ("total_sugars_g", "total_sugars", NutritionUnit.G),
    ("added_sugars_g", "added_sugars", NutritionUnit.G),
    ("sat_fat_g", "sat_fat", NutritionUnit.G),
    ("trans_fat_g", "trans_fat", NutritionUnit.G),
    ("fiber_g", "fiber", NutritionUnit.G),
    ("sodium_mg", "sodium", NutritionUnit.MG),
)


@dataclass
class CsvImportParse:
    """Rows that validated, plus one message per row that did not."""

    records: list[RealProductRecord] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    skipped: int = 0


def stable_barcode(brand: str, name: str, pack: str) -> str:
    """Stable id for a row that has no barcode. Ignores the row's position in the file."""
    key = "|".join(" ".join(part.lower().split()) for part in (brand, name, pack))
    digest = hashlib.sha1(key.encode()).hexdigest()[:10].upper()
    return f"BRD-{digest}"


def parse_csv_import(csv_text: str, source_label: str = "csv_import") -> CsvImportParse:
    """Parse a catalogue CSV. One invalid row is reported and skipped."""
    reader = csv.DictReader(io.StringIO(csv_text))
    parsed = CsvImportParse()
    for idx, row in enumerate(reader, start=2):
        name = str(row.get("product_name") or "").strip()
        if not name:
            parsed.skipped += 1
            continue
        try:
            parsed.records.append(_row_to_record(row, source_label=source_label))
        except (ValidationError, InvalidOperation, ValueError, TypeError) as exc:
            detail = str(exc).splitlines()[0][:240]
            parsed.errors.append(f"row {idx} ({name}): {detail}")
    return parsed


def _row_to_record(row: dict[str, str | None], *, source_label: str) -> RealProductRecord:
    name = str(row.get("product_name") or "").strip()
    brands = [part.strip() for part in str(row.get("brands") or "").split(",") if part.strip()]
    pack = str(row.get("pack_size") or row.get("pack") or "").strip()
    barcode = str(row.get("barcode") or "").strip() or stable_barcode(
        brands[0] if brands else "", name, pack
    )
    ingredients = str(row.get("ingredients_text") or "").strip() or None
    serving = _serving(str(row.get("serving_size_g") or "").strip())
    nutriments = _nutriments(row)
    ins_codes = _ins_codes(row, ingredients)
    category = str(row.get("category") or "").strip()
    allergens = [
        part.strip() for part in str(row.get("allergens") or "").split(",") if part.strip()
    ]
    attribution = str(row.get("attribution") or "").strip() or None
    return RealProductRecord(
        barcode=barcode,
        product_name=name,
        brands=brands,
        categories=[category] if category else [],
        countries_tags=["en:india"],
        serving_size_text=f"{serving} g" if serving is not None else None,
        serving_size_g=serving,
        ingredients_text=ingredients,
        ins_codes=ins_codes,
        allergens=allergens,
        nutriments_per_100=nutriments,
        image_attribution=attribution,
        provenance=_provenance(
            row,
            barcode=barcode,
            source_label=source_label,
            fields=list(nutriments),
        ),
    )


def _serving(raw: str) -> Decimal | None:
    if not raw:
        return None
    value = Decimal(raw)
    if value <= 0:
        raise ValueError(f"serving size must be > 0, got {raw}")
    return value


def _nutriments(row: dict[str, str | None]) -> dict[str, NutrientValue]:
    out: dict[str, NutrientValue] = {}
    for column, key, unit in _NUTRIENT_COLUMNS:
        raw = str(row.get(column) or "").strip()
        if not raw:
            continue
        value = Decimal(raw)
        if value < 0:
            continue
        out[key] = NutrientValue(value=value, unit=unit)
    return out


def _ins_codes(row: dict[str, str | None], ingredients: str | None) -> list[str]:
    pieces = []
    for column in ("ins_codes", "ins_codes_display"):
        raw = str(row.get(column) or "").strip()
        if raw:
            pieces.append(raw.replace("|", ","))
    blob = ", ".join(pieces)
    tags = [part.strip() for part in blob.split(",") if part.strip()]
    return extract_ins_codes(tags, " ".join(part for part in (blob, ingredients or "") if part))


def _provenance(
    row: dict[str, str | None],
    *,
    barcode: str,
    source_label: str,
    fields: list[str],
) -> Provenance:
    source = str(row.get("source") or "").strip() or source_label
    lowered = source.lower()
    source_url = str(row.get("source_url") or "").strip()
    if not source_url:
        if lowered.startswith("brand_site:"):
            host = lowered.split(":", 1)[1].split("+")[0]
            source_url = f"https://{host}/"
        else:
            source_url = f"https://world.openfoodfacts.org/product/{barcode}"
    licence = str(row.get("licence") or "").strip()
    if not licence:
        if "openfoodfacts" in lowered:
            licence = "ODbL 1.0 (database) / DbCL 1.0 (contents)"
        elif lowered.startswith("brand_site"):
            licence = "Facts from the brand's public website"
        else:
            licence = "User-verified / CSV import"
    verifier = _verifier(str(row.get("verifier") or "").strip(), lowered)
    confidence = 0.9 if verifier is VerifierType.HUMAN else 0.75
    if "openfoodfacts" in lowered and verifier is VerifierType.SOURCE_STRUCTURED:
        confidence = 0.85
    return Provenance(
        source=source,
        source_url=source_url,
        licence=licence,
        retrieved_at=_fetched_at(str(row.get("fetched_at") or "").strip()),
        sha256=_row_sha(row),
        fields_verified=fields,
        confidence=confidence,
        verifier=verifier,
    )


def _row_sha(row: dict[str, str | None]) -> str:
    clean = {
        str(key): "" if value is None else value for key, value in row.items() if key is not None
    }
    payload = json.dumps(clean, sort_keys=True).encode()
    return hashlib.sha256(payload).hexdigest()


def _verifier(raw: str, source: str) -> VerifierType:
    token = raw.lower().replace("_", "-")
    if token in {"human", "user"}:
        return VerifierType.HUMAN
    if token in {"ocr-match", "ocr"}:
        return VerifierType.OCR_MATCH
    if token in {"source-structured", "structured", "source"}:
        return VerifierType.SOURCE_STRUCTURED
    if raw:
        raise ValueError(f"unknown verifier {raw}")
    if "openfoodfacts" in source or source.startswith("brand_site"):
        return VerifierType.SOURCE_STRUCTURED
    return VerifierType.HUMAN


def _fetched_at(raw: str) -> datetime:
    if not raw:
        return datetime.now(tz=IST)
    text = raw.replace("Z", "+00:00")
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=IST)
    return parsed


def ins_codes_from_cell(cell: str) -> list[str]:
    """Public helper so tests can check INS/E forms in the codes column."""
    return codes_in_text(cell) or extract_ins_codes(
        [part.strip() for part in cell.split(",") if part.strip()], cell
    )
