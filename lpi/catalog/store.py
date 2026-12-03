"""SQLite Indian product catalog store with deterministic health scoring."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from lpi.health.alternatives import find_healthier_alternatives
from lpi.health.scorer import score_product
from lpi.ingest.normalise import extract_ins_codes
from lpi.schemas.common import NutrientValue, NutritionUnit, Provenance, VerifierType
from lpi.schemas.health import AlternativeSuggestion, ProductHealthReport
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


class CatalogStore:
    """Thread-safe SQLite store indexing Indian packaged foods and health scores."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS catalog_products (
                    barcode TEXT PRIMARY KEY,
                    product_name TEXT NOT NULL,
                    brands_text TEXT NOT NULL,
                    consumer_category TEXT NOT NULL,
                    score INTEGER NOT NULL,
                    grade TEXT NOT NULL,
                    verdict TEXT NOT NULL,
                    kid_verdict TEXT NOT NULL,
                    sugar_100g REAL,
                    sodium_100g REAL,
                    palm_oil INTEGER NOT NULL,
                    maida INTEGER NOT NULL,
                    red_additive_count INTEGER NOT NULL,
                    ins_codes_text TEXT NOT NULL,
                    ingredients_text TEXT NOT NULL,
                    is_organic INTEGER NOT NULL,
                    source_kind TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    record_json TEXT NOT NULL,
                    report_json TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cat_score ON catalog_products(score DESC)")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_cat_category ON catalog_products(consumer_category)"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cat_grade ON catalog_products(grade)")

    def count(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM catalog_products").fetchone()
            return int(row["c"]) if row else 0

    def ensure_seeded(
        self,
        jsonl_paths: tuple[Path, ...] = DEFAULT_REAL_SOURCES,
    ) -> int:
        """Seed the SQLite catalog from existing real Indian JSONL files if empty."""
        if self.count() > 0:
            return self.count()
        loaded: list[RealProductRecord] = []
        seen: set[str] = set()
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
        if loaded:
            self.upsert_many(loaded, source_kind="openfoodfacts")
        return len(loaded)

    def _row_values(
        self,
        record: RealProductRecord,
        source_kind: str,
    ) -> tuple[Any, ...]:
        report = score_product(record)
        sugar = record.nutriments_per_100.get("total_sugars")
        sodium = record.nutriments_per_100.get("sodium")
        red_cnt = sum(1 for a in report.decoded_additives if a.risk_tier.value == "red")
        return (
            record.barcode,
            record.product_name,
            ", ".join(record.brands),
            report.consumer_category,
            report.score,
            report.grade,
            report.verdict.value,
            report.kid_verdict.value,
            float(sugar.value) if sugar is not None else None,
            float(sodium.value) if sodium is not None else None,
            1 if report.ingredients_insights.palm_oil else 0,
            1 if report.ingredients_insights.refined_flour_maida else 0,
            red_cnt,
            " ".join(record.ins_codes),
            record.ingredients_text or "",
            1 if report.is_organic_or_clean else 0,
            source_kind,
            datetime.now(tz=IST).isoformat(),
            record.model_dump_json(),
            report.model_dump_json(),
        )

    def upsert_product(
        self,
        record: RealProductRecord,
        source_kind: str = "openfoodfacts",
    ) -> CatalogItem:
        """Score and persist a single product record into the SQLite catalog."""
        vals = self._row_values(record, source_kind)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO catalog_products (
                    barcode, product_name, brands_text, consumer_category,
                    score, grade, verdict, kid_verdict,
                    sugar_100g, sodium_100g, palm_oil, maida, red_additive_count,
                    ins_codes_text, ingredients_text, is_organic, source_kind,
                    updated_at, record_json, report_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(barcode) DO UPDATE SET
                    product_name=excluded.product_name,
                    brands_text=excluded.brands_text,
                    consumer_category=excluded.consumer_category,
                    score=excluded.score,
                    grade=excluded.grade,
                    verdict=excluded.verdict,
                    kid_verdict=excluded.kid_verdict,
                    sugar_100g=excluded.sugar_100g,
                    sodium_100g=excluded.sodium_100g,
                    palm_oil=excluded.palm_oil,
                    maida=excluded.maida,
                    red_additive_count=excluded.red_additive_count,
                    ins_codes_text=excluded.ins_codes_text,
                    ingredients_text=excluded.ingredients_text,
                    is_organic=excluded.is_organic,
                    source_kind=excluded.source_kind,
                    updated_at=excluded.updated_at,
                    record_json=excluded.record_json,
                    report_json=excluded.report_json
                """,
                vals,
            )
        return CatalogItem(
            record=record,
            report=ProductHealthReport.model_validate_json(vals[19]),
            source_kind=source_kind,
        )

    def upsert_many(
        self,
        records: list[RealProductRecord],
        source_kind: str = "openfoodfacts",
    ) -> int:
        """Batch score and upsert product records cleanly in one SQLite transaction."""
        rows = [self._row_values(rec, source_kind) for rec in records]
        if not rows:
            return 0
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO catalog_products (
                    barcode, product_name, brands_text, consumer_category,
                    score, grade, verdict, kid_verdict,
                    sugar_100g, sodium_100g, palm_oil, maida, red_additive_count,
                    ins_codes_text, ingredients_text, is_organic, source_kind,
                    updated_at, record_json, report_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(barcode) DO UPDATE SET
                    product_name=excluded.product_name,
                    brands_text=excluded.brands_text,
                    consumer_category=excluded.consumer_category,
                    score=excluded.score,
                    grade=excluded.grade,
                    verdict=excluded.verdict,
                    kid_verdict=excluded.kid_verdict,
                    sugar_100g=excluded.sugar_100g,
                    sodium_100g=excluded.sodium_100g,
                    palm_oil=excluded.palm_oil,
                    maida=excluded.maida,
                    red_additive_count=excluded.red_additive_count,
                    ins_codes_text=excluded.ins_codes_text,
                    ingredients_text=excluded.ingredients_text,
                    is_organic=excluded.is_organic,
                    source_kind=excluded.source_kind,
                    updated_at=excluded.updated_at,
                    record_json=excluded.record_json,
                    report_json=excluded.report_json
                """,
                rows,
            )
        return len(rows)

    def _hydrate(self, row: sqlite3.Row) -> CatalogItem:
        return CatalogItem(
            record=RealProductRecord.model_validate_json(row["record_json"]),
            report=ProductHealthReport.model_validate_json(row["report_json"]),
            source_kind=str(row["source_kind"]),
        )

    def get_product(self, barcode: str) -> CatalogItem | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM catalog_products WHERE barcode = ?", (barcode.strip(),)
            ).fetchone()
            return self._hydrate(row) if row is not None else None

    def search_products(
        self,
        query: str = "",
        category: str = "",
        verdict: str = "",
        kid_safe_only: bool = False,
        no_palm_oil: bool = False,
        low_sugar: bool = False,
        no_red_additives: bool = False,
        grade: str = "",
        sort_by: str = "score_desc",
        limit: int = 60,
        offset: int = 0,
    ) -> tuple[list[CatalogItem], int]:
        """Search and filter the Indian food catalog with total match count."""
        clauses: list[str] = ["1=1"]
        params: list[Any] = []

        if query.strip():
            for token in query.strip().lower().split():
                like = f"%{token}%"
                clauses.append(
                    "(LOWER(product_name) LIKE ? OR LOWER(brands_text) LIKE ? "
                    "OR LOWER(ingredients_text) LIKE ? OR LOWER(ins_codes_text) LIKE ? "
                    "OR LOWER(barcode) LIKE ?)"
                )
                params.extend([like, like, like, like, like])
        if category:
            clauses.append("consumer_category = ?")
            params.append(category)
        if verdict:
            clauses.append("verdict = ?")
            params.append(verdict)
        if kid_safe_only:
            clauses.append("kid_verdict = 'kid_friendly'")
        if no_palm_oil:
            clauses.append("palm_oil = 0")
        if low_sugar:
            clauses.append("sugar_100g IS NOT NULL AND sugar_100g <= 5.0")
        if no_red_additives:
            clauses.append("red_additive_count = 0")
        if grade:
            clauses.append("grade = ?")
            params.append(grade.upper())

        where_sql = " AND ".join(clauses)
        order_map = {
            "score_desc": "score DESC, product_name ASC",
            "score_asc": "score ASC, product_name ASC",
            "sugar_asc": "COALESCE(sugar_100g, 9999) ASC, score DESC",
            "sugar_desc": "COALESCE(sugar_100g, -1) DESC, score ASC",
            "name_asc": "product_name ASC",
        }
        order_sql = order_map.get(sort_by, "score DESC, product_name ASC")

        with self._connect() as conn:
            total_row = conn.execute(
                f"SELECT COUNT(*) AS c FROM catalog_products WHERE {where_sql}",
                params,
            ).fetchone()
            total = int(total_row["c"]) if total_row else 0
            rows = conn.execute(
                f"SELECT * FROM catalog_products WHERE {where_sql} "
                f"ORDER BY {order_sql} LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
        return [self._hydrate(r) for r in rows], total

    def get_alternatives_for(
        self, item: CatalogItem, limit: int = 4
    ) -> list[AlternativeSuggestion]:
        """Return healthier packaged alternatives + kitchen swaps for a product."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM catalog_products
                WHERE barcode != ? AND score > ?
                ORDER BY CASE WHEN consumer_category = ? THEN 0 ELSE 1 END, score DESC
                LIMIT 120
                """,
                (
                    item.record.barcode,
                    max(item.report.score + 4, 60),
                    item.report.consumer_category,
                ),
            ).fetchall()
        candidates = [(self._hydrate(r).record, self._hydrate(r).report) for r in rows]
        return find_healthier_alternatives(item.record, item.report, candidates, limit=limit)

    def list_categories(self) -> list[tuple[str, int]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT consumer_category, COUNT(*) AS c FROM catalog_products "
                "GROUP BY consumer_category ORDER BY c DESC, consumer_category ASC"
            ).fetchall()
        return [(str(r["consumer_category"]), int(r["c"])) for r in rows]

    def additive_product_counts(self) -> dict[str, int]:
        """Return how many products in the catalog contain each normalised INS code."""
        counts: Counter[str] = Counter()
        with self._connect() as conn:
            rows = conn.execute("SELECT ins_codes_text FROM catalog_products").fetchall()
        for r in rows:
            txt = str(r["ins_codes_text"] or "").strip()
            if not txt:
                continue
            for code in extract_ins_codes([], txt):
                counts[code] += 1
        return dict(counts)

    def catalog_stats(self) -> dict[str, Any]:
        """Summary statistics for the catalog & transparency dashboard."""
        with self._connect() as conn:
            total = self.count()
            grade_rows = conn.execute(
                "SELECT grade, COUNT(*) AS c FROM catalog_products GROUP BY grade ORDER BY grade"
            ).fetchall()
            verdict_rows = conn.execute(
                "SELECT verdict, COUNT(*) AS c FROM catalog_products GROUP BY verdict"
            ).fetchall()
            flags_row = conn.execute(
                """
                SELECT
                    SUM(palm_oil) AS palm_cnt,
                    SUM(maida) AS maida_cnt,
                    SUM(CASE WHEN red_additive_count > 0 THEN 1 ELSE 0 END) AS red_add_cnt,
                    SUM(CASE WHEN kid_verdict = 'kid_friendly' THEN 1 ELSE 0 END) AS kid_safe_cnt,
                    AVG(score) AS avg_score
                FROM catalog_products
                """
            ).fetchone()
            source_rows = conn.execute(
                "SELECT source_kind, COUNT(*) AS c FROM catalog_products GROUP BY source_kind"
            ).fetchall()
        return {
            "total": total,
            "grades": {str(r["grade"]): int(r["c"]) for r in grade_rows},
            "verdicts": {str(r["verdict"]): int(r["c"]) for r in verdict_rows},
            "sources": {str(r["source_kind"]): int(r["c"]) for r in source_rows},
            "palm_oil_count": int(flags_row["palm_cnt"] or 0) if flags_row else 0,
            "maida_count": int(flags_row["maida_cnt"] or 0) if flags_row else 0,
            "red_additive_products": int(flags_row["red_add_cnt"] or 0) if flags_row else 0,
            "kid_safe_count": int(flags_row["kid_safe_cnt"] or 0) if flags_row else 0,
            "avg_score": round(float(flags_row["avg_score"] or 0.0), 1) if flags_row else 0.0,
        }

    def import_csv_text(self, csv_text: str, source_label: str = "csv_import") -> int:
        """Import user/verified CSV product rows cleanly into SQLite."""
        reader = csv.DictReader(io.StringIO(csv_text))
        records: list[RealProductRecord] = []
        now = datetime.now(tz=IST)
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
            for col, key, unit in field_map:
                raw_v = str(row.get(col) or "").strip()
                if raw_v:
                    try:
                        val = Decimal(raw_v)
                        if val >= Decimal("0"):
                            per_100[key] = NutrientValue(value=val, unit=unit)
                    except Exception:
                        continue

            ins_raw = str(row.get("ins_codes") or "").strip()
            ins_codes = extract_ins_codes([c.strip() for c in ins_raw.split(",") if c.strip()], ing)
            rec = RealProductRecord(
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
            records.append(rec)
        return self.upsert_many(records, source_kind=source_label)
