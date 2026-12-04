"""Shared helpers, document serialization, and seed loaders for catalog stores."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from lpi.health.scorer import score_product
from lpi.ingest.normalise import extract_ins_codes
from lpi.schemas.common import NutrientValue, NutritionUnit, Provenance, VerifierType
from lpi.schemas.health import ProductHealthReport
from lpi.schemas.real import RealProductRecord

IST = timezone(timedelta(hours=5, minutes=30))
DEFAULT_DB_PATH = Path("data/catalog/products.db")
DEFAULT_REAL_SOURCES = (
    Path("data/real/verified.jsonl"),
    Path("data/real/needs_review.jsonl"),
)


@dataclass(frozen=True)
class CatalogItem:
    """Pair of normalised product record and its deterministic health report."""

    record: RealProductRecord
    report: ProductHealthReport
    source_kind: str


_CORE_NUTRIENTS = (
    "energy_kcal",
    "total_sugars",
    "added_sugars",
    "sat_fat",
    "trans_fat",
    "sodium",
    "protein",
    "fiber",
)


def effective_sugar(nutriments: dict[str, NutrientValue]) -> NutrientValue | None:
    """Return total sugars, or added sugars when the label omitted the total."""
    total = nutriments.get("total_sugars")
    if total is not None:
        return total
    return nutriments.get("added_sugars")


def resolve_source_kind(record: RealProductRecord, stored: str | None) -> str:
    """Choose a source stamp that matches across SQLite and Mongo reads.

    Atlas rows seeded in one batch were stored with ``source_kind=openfoodfacts``
    even for ICMR-NIN IFCT foods. The record provenance and ``IFCT-`` barcode are
    the stable source of truth, so both backends show the same stamp.
    """
    stored_norm = (stored or "").strip().lower()
    prov = record.provenance.source.strip().lower()
    barcode = record.barcode.strip().upper()
    if barcode.startswith("IFCT-") or "ifct" in prov or "icmr" in prov:
        return "icmr_nin_ifct"
    if stored_norm in {"community_scan", "csv_import", "icmr_nin_ifct"}:
        return stored_norm
    if "openfoodfacts" in prov or prov in {"off", "open food facts"}:
        return "openfoodfacts"
    if "csv" in prov:
        return "csv_import"
    if "scan" in prov or "community" in prov:
        return "community_scan"
    if stored_norm:
        return stored_norm
    return "openfoodfacts"


def stored_report_is_stale(record: RealProductRecord, report: ProductHealthReport) -> bool:
    """True when a persisted report predates added-sugar or ungraded scoring."""
    nutr = record.nutriments_per_100
    has_total = "total_sugars" in nutr
    added = nutr.get("added_sugars")
    has_added = added is not None and added.value > 0
    if not has_total and has_added and report.teaspoons_sugar_per_100 is None:
        return True
    has_core = any(key in nutr for key in _CORE_NUTRIENTS)
    return not has_core and report.grade != "U"


def hydrate_catalog_item(
    record: RealProductRecord,
    report: ProductHealthReport,
    stored_source: str | None,
) -> CatalogItem:
    """Rebuild a catalog item so source stamps and sugar checks match the rules."""
    if stored_report_is_stale(record, report):
        report = score_product(record)
    return CatalogItem(
        record=record,
        report=report,
        source_kind=resolve_source_kind(record, stored_source),
    )


def picker_option(doc: dict[str, Any]) -> dict[str, Any]:
    """Compact compare-picker row shared by SQLite and Mongo reads."""
    brands = str(doc.get("brands_text") or "")
    first_brand = brands.split(",")[0].strip()
    return {
        "barcode": str(doc.get("barcode") or ""),
        "product_name": str(doc.get("product_name") or ""),
        "brands": first_brand,
        "score": int(doc.get("score") or 0),
        "grade": str(doc.get("grade") or ""),
    }


def build_catalog_doc(record: RealProductRecord, source_kind: str) -> dict[str, Any]:
    """Score a RealProductRecord deterministically and build a unified catalog document."""
    report = score_product(record)
    sugar = effective_sugar(record.nutriments_per_100)
    sodium = record.nutriments_per_100.get("sodium")
    red_cnt = sum(1 for a in report.decoded_additives if a.risk_tier.value == "red")
    return {
        "barcode": record.barcode,
        "product_name": record.product_name,
        "brands_text": ", ".join(record.brands),
        "consumer_category": report.consumer_category,
        "score": report.score,
        "grade": report.grade,
        "verdict": report.verdict.value,
        "kid_verdict": report.kid_verdict.value,
        "sugar_100g": float(sugar.value) if sugar is not None else None,
        "sodium_100g": float(sodium.value) if sodium is not None else None,
        "palm_oil": bool(report.ingredients_insights.palm_oil),
        "maida": bool(report.ingredients_insights.refined_flour_maida),
        "red_additive_count": red_cnt,
        "ins_codes_text": " ".join(record.ins_codes),
        "ingredients_text": record.ingredients_text or "",
        "is_organic": bool(report.is_organic_or_clean),
        "source_kind": source_kind,
        "updated_at": datetime.now(tz=IST).isoformat(),
        "record_json": record.model_dump_json(),
        "report_json": report.model_dump_json(),
    }


def load_seed_items(
    jsonl_paths: tuple[Path, ...] = DEFAULT_REAL_SOURCES,
    sqlite_seed_path: Path | None = None,
) -> list[tuple[RealProductRecord, str]]:
    """Load unique records paired with the source stamp both backends should keep."""
    seen: set[str] = set()
    loaded: list[tuple[RealProductRecord, str]] = []

    if sqlite_seed_path is not None and sqlite_seed_path.exists():
        try:
            conn = sqlite3.connect(sqlite_seed_path)
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT barcode, record_json, source_kind FROM catalog_products"
            ).fetchall()
            conn.close()
            for r in rows:
                bc = str(r["barcode"])
                if bc in seen:
                    continue
                seen.add(bc)
                rec = RealProductRecord.model_validate_json(r["record_json"])
                loaded.append((rec, resolve_source_kind(rec, str(r["source_kind"] or ""))))
            if loaded:
                return loaded
        except sqlite3.Error:
            pass

    for path in jsonl_paths:
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            txt = line.strip()
            if not txt:
                continue
            rec = RealProductRecord.model_validate_json(txt)
            if rec.barcode in seen:
                continue
            seen.add(rec.barcode)
            loaded.append((rec, resolve_source_kind(rec, "openfoodfacts")))
    return loaded


def load_seed_records(
    jsonl_paths: tuple[Path, ...] = DEFAULT_REAL_SOURCES,
    sqlite_seed_path: Path | None = None,
) -> list[RealProductRecord]:
    """Load unique Indian product records from SQLite seed DB or JSONL backups."""
    return [rec for rec, _kind in load_seed_items(jsonl_paths, sqlite_seed_path)]


def parse_csv_records(csv_text: str, source_label: str = "csv_import") -> list[RealProductRecord]:
    """Parse uploaded CSV text into validated RealProductRecord objects."""
    reader = csv.DictReader(io.StringIO(csv_text))
    records: list[RealProductRecord] = []
    now = datetime.now(tz=IST)
    field_map = [
        ("energy_kcal", "energy_kcal", NutritionUnit.KCAL),
        ("protein_g", "protein", NutritionUnit.G),
        ("carbs_g", "carbs", NutritionUnit.G),
        ("total_sugars_g", "total_sugars", NutritionUnit.G),
        ("added_sugars_g", "added_sugars", NutritionUnit.G),
        ("sat_fat_g", "sat_fat", NutritionUnit.G),
        ("trans_fat_g", "trans_fat", NutritionUnit.G),
        ("fiber_g", "fiber", NutritionUnit.G),
        ("sodium_mg", "sodium", NutritionUnit.MG),
    ]
    for idx, row in enumerate(reader):
        name = str(row.get("product_name") or "").strip()
        if not name:
            continue
        barcode = str(row.get("barcode") or "").strip() or (
            "CSV-" + hashlib.sha1(f"{name}-{idx}".encode()).hexdigest()[:10].upper()
        )
        brands_raw = str(row.get("brands") or "").strip()
        brands = [b.strip() for b in brands_raw.split(",") if b.strip()]
        ing = str(row.get("ingredients_text") or "").strip() or None
        serving_g_str = str(row.get("serving_size_g") or "").strip()
        serving_g = Decimal(serving_g_str) if serving_g_str else None

        per_100: dict[str, NutrientValue] = {}
        for col, key, unit in field_map:
            raw_v = str(row.get(col) or "").strip()
            if not raw_v:
                continue
            try:
                val = Decimal(raw_v)
                if val >= Decimal("0"):
                    per_100[key] = NutrientValue(value=val, unit=unit)
            except Exception:
                continue

        ins_raw = str(row.get("ins_codes") or "").strip()
        ins_codes = extract_ins_codes([c.strip() for c in ins_raw.split(",") if c.strip()], ing)
        records.append(
            RealProductRecord(
                barcode=barcode,
                product_name=name,
                brands=brands,
                categories=[str(row.get("category") or "").strip()] if row.get("category") else [],
                countries_tags=["en:india"],
                serving_size_text=f"{serving_g} g" if serving_g else None,
                serving_size_g=serving_g,
                ingredients_text=ing,
                ins_codes=ins_codes,
                nutriments_per_100=per_100,
                provenance=Provenance(
                    source=source_label,
                    source_url=f"https://world.openfoodfacts.org/product/{barcode}",
                    licence="User-verified / CSV import",
                    retrieved_at=now,
                    sha256=hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest(),
                    fields_verified=list(per_100.keys()),
                    confidence=0.9,
                    verifier=VerifierType.HUMAN,
                ),
            )
        )
    return records
