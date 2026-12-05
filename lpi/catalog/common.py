"""Shared helpers, document serialization, and seed loaders for catalog stores."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from lpi.health.scorer import effective_sugar_per_100g, overlay_missing_sugar, score_product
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


class TtlMemo:
    """Tiny in-process cache so repeated catalog pages do not re-aggregate."""

    def __init__(self) -> None:
        self._slots: dict[str, tuple[float, Any]] = {}

    def get(self, key: str, ttl: float, builder: Callable[[], Any]) -> Any:
        now = time.monotonic()
        hit = self._slots.get(key)
        if hit is not None and now - hit[0] < ttl:
            return hit[1]
        value = builder()
        self._slots[key] = (now, value)
        return value

    def clear(self) -> None:
        self._slots.clear()


@dataclass(frozen=True)
class CatalogItem:
    """Pair of normalised product record and its deterministic health report."""

    record: RealProductRecord
    report: ProductHealthReport
    source_kind: str


def build_catalog_doc(record: RealProductRecord, source_kind: str) -> dict[str, Any]:
    """Score a RealProductRecord deterministically and build a unified catalog document."""
    report = score_product(record)
    sugar = effective_sugar_per_100g(record)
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
        "sugar_100g": float(sugar) if sugar is not None else None,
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


def resolve_source_kind(record: RealProductRecord, stored: str | None = None) -> str:
    """Choose the Discover stamp from the record, not a missing or defaulted column.

    Atlas documents synced in bulk were stored as ``openfoodfacts`` even when the
    embedded provenance is ICMR-NIN IFCT. SQLite kept the original column. Reading
    the record makes both backends show the same stamp without rewriting data.
    """
    prov = record.provenance.source.strip().lower()
    barcode = record.barcode.strip().upper()
    if barcode.startswith("IFCT-") or "ifct" in prov or "icmr" in prov:
        return "icmr_nin_ifct"
    if "community" in prov:
        return "community_scan"
    if prov.startswith("csv"):
        return "csv_import"
    stored_clean = (stored or "").strip()
    if stored_clean and stored_clean != "openfoodfacts":
        return stored_clean
    return "openfoodfacts"


def hydrate_catalog_item(
    record_json: str, report_json: str, stored_source: str | None
) -> CatalogItem:
    """Build a catalog item, correcting source stamps and legacy sugar fields."""
    record = RealProductRecord.model_validate_json(record_json)
    report = ProductHealthReport.model_validate_json(report_json)
    return CatalogItem(
        record=record,
        report=overlay_missing_sugar(record, report),
        source_kind=resolve_source_kind(record, stored_source),
    )


def added_sugar_grams_from_record_json(raw: str | None) -> float | None:
    """Read added sugars per 100 g from a stored record JSON blob."""
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    node = (data.get("nutriments_per_100") or {}).get("added_sugars") or {}
    value = node.get("value")
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def load_seed_records(
    jsonl_paths: tuple[Path, ...] = DEFAULT_REAL_SOURCES,
    sqlite_seed_path: Path | None = None,
) -> list[RealProductRecord]:
    """Load unique Indian product records from SQLite seed DB or JSONL backups."""
    seen: set[str] = set()
    loaded: list[RealProductRecord] = []

    if sqlite_seed_path is not None and sqlite_seed_path.exists():
        try:
            conn = sqlite3.connect(sqlite_seed_path)
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT barcode, record_json FROM catalog_products").fetchall()
            conn.close()
            for r in rows:
                bc = str(r["barcode"])
                if bc not in seen:
                    seen.add(bc)
                    loaded.append(RealProductRecord.model_validate_json(r["record_json"]))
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
            loaded.append(rec)
    return loaded


def load_seed_pairs(
    jsonl_paths: tuple[Path, ...] = DEFAULT_REAL_SOURCES,
    sqlite_seed_path: Path | None = None,
) -> list[tuple[RealProductRecord, str]]:
    """Load records paired with the source kind that should be stored for each one."""
    if sqlite_seed_path is not None and sqlite_seed_path.exists():
        try:
            conn = sqlite3.connect(sqlite_seed_path)
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT record_json, source_kind FROM catalog_products").fetchall()
            conn.close()
            pairs: list[tuple[RealProductRecord, str]] = []
            seen: set[str] = set()
            for row in rows:
                rec = RealProductRecord.model_validate_json(row["record_json"])
                if rec.barcode in seen:
                    continue
                seen.add(rec.barcode)
                stored = str(row["source_kind"] or "")
                pairs.append((rec, resolve_source_kind(rec, stored or None)))
            if pairs:
                return pairs
        except sqlite3.Error:
            pass
    return [
        (rec, resolve_source_kind(rec, None))
        for rec in load_seed_records(jsonl_paths=jsonl_paths, sqlite_seed_path=None)
    ]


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
