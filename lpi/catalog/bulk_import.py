"""Idempotent catalogue import. Upserts by barcode and keeps filled fields."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from lpi.catalog.common import IST
from lpi.catalog.csv_import import CsvImportParse, parse_csv_import
from lpi.catalog.mongo_store import MongoCatalogStore
from lpi.catalog.store import CatalogStore
from lpi.schemas.real import RealProductRecord

Catalog = CatalogStore | MongoCatalogStore


@dataclass
class ImportSummary:
    """Counts from one import or dry run."""

    rows: int = 0
    new: int = 0
    updated: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)
    backup_path: str = ""
    dry_run: bool = False
    target: str = "sqlite"

    def render(self) -> str:
        lines = [
            f"target: {self.target}",
            f"dry-run: {'yes' if self.dry_run else 'no'}",
            f"rows: {self.rows}",
            f"new: {self.new}",
            f"updated: {self.updated}",
            f"skipped: {self.skipped}",
            f"errors: {len(self.errors)}",
        ]
        if self.backup_path:
            lines.append(f"backup: {self.backup_path}")
        elif self.dry_run:
            lines.append("backup: not written (dry-run)")
        for message in self.errors[:20]:
            lines.append(f"  {message}")
        if len(self.errors) > 20:
            lines.append(f"  … {len(self.errors) - 20} more")
        return "\n".join(lines)


def merge_product_records(
    existing: RealProductRecord, incoming: RealProductRecord
) -> RealProductRecord:
    """Fill gaps in the incoming row from the product already in the catalogue."""
    data = incoming.model_dump()
    old = existing.model_dump()
    if not data.get("brands"):
        data["brands"] = old.get("brands") or []
    if not data.get("categories"):
        data["categories"] = old.get("categories") or []
    if not data.get("ingredients_text"):
        data["ingredients_text"] = old.get("ingredients_text")
    if data.get("serving_size_g") is None:
        data["serving_size_g"] = old.get("serving_size_g")
        data["serving_size_text"] = old.get("serving_size_text")
    if not data.get("ins_codes"):
        data["ins_codes"] = old.get("ins_codes") or []
    if not data.get("allergens"):
        data["allergens"] = old.get("allergens") or []
    if not data.get("image_attribution"):
        data["image_attribution"] = old.get("image_attribution")
    image_keys = (
        "image_front_url",
        "image_nutrition_url",
        "image_ingredients_url",
        "local_nutrition_image",
    )
    for key in image_keys:
        if not data.get(key):
            data[key] = old.get(key)
    nutriments = dict(old.get("nutriments_per_100") or {})
    nutriments.update(data.get("nutriments_per_100") or {})
    data["nutriments_per_100"] = nutriments
    return RealProductRecord.model_validate(data)


def list_barcodes(store: Catalog) -> set[str]:
    """Every barcode already stored. One query, no full hydrate."""
    if isinstance(store, CatalogStore):
        with store._connect() as conn:
            rows = conn.execute("SELECT barcode FROM catalog_products").fetchall()
        return {str(row["barcode"]) for row in rows}
    docs = store._col.find({}, {"barcode": 1})
    return {str(doc.get("barcode") or "") for doc in docs if doc.get("barcode")}


def export_jsonl(store: Catalog, path: Path) -> int:
    """Write the current catalogue to JSONL before an import replaces rows."""
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8") as handle:
        if isinstance(store, CatalogStore):
            with store._connect() as conn:
                rows = conn.execute(
                    "SELECT barcode, source_kind, record_json, report_json FROM catalog_products"
                ).fetchall()
            for row in rows:
                handle.write(
                    json.dumps(
                        {
                            "barcode": row["barcode"],
                            "source_kind": row["source_kind"],
                            "record_json": row["record_json"],
                            "report_json": row["report_json"],
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
                count += 1
            return count
        for doc in store._col.find(
            {}, {"barcode": 1, "source_kind": 1, "record_json": 1, "report_json": 1}
        ):
            handle.write(
                json.dumps(
                    {
                        "barcode": doc.get("barcode"),
                        "source_kind": doc.get("source_kind"),
                        "record_json": doc.get("record_json"),
                        "report_json": doc.get("report_json"),
                    },
                    ensure_ascii=False,
                    default=str,
                )
                + "\n"
            )
            count += 1
    return count


def run_import(
    csv_text: str,
    store: Catalog,
    *,
    batch: int = 500,
    dry_run: bool = False,
    backup_dir: Path | None = None,
    target: str = "sqlite",
) -> ImportSummary:
    """Parse, merge, rescore and upsert. A dry run writes nothing."""
    parsed: CsvImportParse = parse_csv_import(csv_text)
    summary = ImportSummary(
        rows=len(parsed.records) + parsed.skipped + len(parsed.errors),
        skipped=parsed.skipped + len(parsed.errors),
        errors=list(parsed.errors),
        dry_run=dry_run,
        target=target,
    )
    existing = list_barcodes(store)
    if not dry_run and backup_dir is not None:
        stamp = datetime.now(tz=IST).strftime("%Y%m%dT%H%M%S")
        path = backup_dir / f"catalog-{stamp}.jsonl"
        export_jsonl(store, path)
        summary.backup_path = str(path)

    pending: list[RealProductRecord] = []
    for record in parsed.records:
        if record.barcode in existing:
            current = store.get_product(record.barcode)
            if current is not None:
                record = merge_product_records(current.record, record)
            summary.updated += 1
        else:
            summary.new += 1
        pending.append(record)
        if len(pending) >= batch:
            _flush(store, pending, dry_run=dry_run)
            pending = []
    _flush(store, pending, dry_run=dry_run)
    return summary


def _flush(store: Catalog, records: list[RealProductRecord], *, dry_run: bool) -> None:
    if dry_run or not records:
        return
    store.upsert_many(records)


def summary_as_dict(summary: ImportSummary) -> dict[str, Any]:
    """JSON-friendly summary for tests."""
    return {
        "rows": summary.rows,
        "new": summary.new,
        "updated": summary.updated,
        "skipped": summary.skipped,
        "errors": summary.errors,
        "dry_run": summary.dry_run,
        "backup_path": summary.backup_path,
    }
