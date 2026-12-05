"""Shared helpers, document serialization, and seed loaders for catalog stores."""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from lpi.health.scorer import (
    effective_sugar_per_100g,
    infer_consumer_category,
    overlay_missing_sugar,
    score_product,
)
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
        "source_kind": resolve_source_kind(record, source_kind),
        "updated_at": datetime.now(tz=IST).isoformat(),
        "record_json": record.model_dump_json(),
        "report_json": report.model_dump_json(),
    }


def resolve_source_kind(record: RealProductRecord, stored: str | None = None) -> str:
    """Choose the catalogue stamp from provenance, then the stored column.

    ``brand_site`` and ``openfoodfacts`` stay distinct so Discover can badge them.
    A combined ``openfoodfacts+brand_site:...`` source keeps both names.
    """
    prov = record.provenance.source.strip().lower()
    barcode = record.barcode.strip().upper()
    if barcode.startswith("IFCT-") or "ifct" in prov or "icmr" in prov:
        return "icmr_nin_ifct"
    has_brand = "brand_site" in prov
    has_off = "openfoodfacts" in prov
    if has_brand and has_off:
        return "openfoodfacts+brand_site"
    if has_brand:
        return "brand_site"
    if has_off:
        return "openfoodfacts"
    if "community" in prov:
        return "community_scan"
    if prov.startswith("csv"):
        return "csv_import"
    stored_clean = (stored or "").strip()
    if stored_clean and stored_clean != "openfoodfacts":
        return stored_clean
    return "openfoodfacts"


def source_badge_label(source_kind: str, provenance_source: str = "") -> str:
    """Short badge for a product card or page. Reads the record's own source."""
    kind = resolve_source_kind_text(source_kind, provenance_source)
    if kind == "icmr_nin_ifct":
        return "ICMR-NIN IFCT"
    if kind == "openfoodfacts+brand_site":
        return "Open Food Facts + brand site"
    if kind == "brand_site":
        return "Brand site"
    if kind == "openfoodfacts":
        return "Open Food Facts"
    if kind == "community_scan":
        return "Community scan"
    if kind == "csv_import":
        return "Community contribution"
    return "Catalogue"


def resolve_source_kind_text(source_kind: str, provenance_source: str) -> str:
    """Badge key from a stored kind plus the provenance source string."""
    prov = (provenance_source or "").strip().lower()
    kind = (source_kind or "").strip().lower()
    if "ifct" in prov or "icmr" in prov or kind == "icmr_nin_ifct":
        return "icmr_nin_ifct"
    has_brand = "brand_site" in prov or kind == "brand_site"
    has_off = "openfoodfacts" in prov or kind in ("openfoodfacts", "openfoodfacts+brand_site")
    if "brand_site" in kind and "openfoodfacts" in kind:
        has_brand = True
        has_off = True
    if has_brand and has_off:
        return "openfoodfacts+brand_site"
    if has_brand:
        return "brand_site"
    if has_off:
        return "openfoodfacts"
    if "community" in prov or kind == "community_scan":
        return "community_scan"
    if kind == "csv_import" or prov.startswith("csv"):
        return "csv_import"
    return kind or "catalogue"


def hydrate_catalog_item(
    record_json: str, report_json: str, stored_source: str | None
) -> CatalogItem:
    """Build a catalog item, correcting source stamps and legacy sugar fields."""
    record = RealProductRecord.model_validate_json(record_json)
    report = ProductHealthReport.model_validate_json(report_json)
    report = overlay_missing_sugar(record, report)
    fresh_category, fresh_beverage = infer_consumer_category(record)
    if report.consumer_category != fresh_category or report.is_beverage != fresh_beverage:
        # Stored scores used the old substring matcher ("cola" inside "chocolate").
        # Recompute in memory so cards are right without writing the catalogue.
        report = score_product(record)
    return CatalogItem(
        record=record,
        report=report,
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
    """Parse uploaded CSV text. Bad rows are skipped; see ``parse_csv_import`` for errors."""
    from lpi.catalog.csv_import import parse_csv_import

    return parse_csv_import(csv_text, source_label=source_label).records
