"""SQLite Indian product catalog store and unified MongoDB/SQLite store factory."""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Protocol

import structlog
from dotenv import load_dotenv

from lpi.catalog.common import (
    DEFAULT_DB_PATH,
    DEFAULT_REAL_SOURCES,
    CatalogItem,
    build_catalog_doc,
    hydrate_catalog_item,
    load_seed_items,
    parse_csv_records,
    picker_option,
)
from lpi.catalog.mongo_store import MongoCatalogStore
from lpi.health.alternatives import find_healthier_alternatives
from lpi.ingest.normalise import extract_ins_codes
from lpi.schemas.health import AlternativeSuggestion, ProductHealthReport
from lpi.schemas.real import RealProductRecord

log = structlog.get_logger(__name__)

# Process-local store and the last Mongo fallback, so an unreachable Atlas URI
# does not raise on every page and the DB pill can report the SQLite fallback.
_STORE_CACHE: tuple[tuple[str, str, str], CatalogStore | MongoCatalogStore] | None = None
_FALLBACK_URI: str | None = None
_FALLBACK_STATUS: dict[str, Any] | None = None


class CatalogBackend(Protocol):
    """Unified interface shared by SQLite CatalogStore and MongoCatalogStore."""

    def count(self) -> int: ...
    def ensure_seeded(self, jsonl_paths: tuple[Path, ...] = DEFAULT_REAL_SOURCES) -> int: ...
    def upsert_product(
        self, record: RealProductRecord, source_kind: str = "openfoodfacts"
    ) -> CatalogItem: ...
    def upsert_many(
        self, records: list[RealProductRecord], source_kind: str = "openfoodfacts"
    ) -> int: ...
    def get_product(self, barcode: str) -> CatalogItem | None: ...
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
    ) -> tuple[list[CatalogItem], int]: ...
    def get_alternatives_for(
        self, item: CatalogItem, limit: int = 4
    ) -> list[AlternativeSuggestion]: ...
    def list_categories(self) -> list[tuple[str, int]]: ...
    def additive_product_counts(self) -> dict[str, int]: ...
    def catalog_stats(self) -> dict[str, Any]: ...
    def import_csv_text(self, csv_text: str, source_label: str = "csv_import") -> int: ...
    def list_picker_options(self) -> list[dict[str, Any]]: ...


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
        loaded = load_seed_items(jsonl_paths=jsonl_paths)
        if not loaded:
            return 0
        grouped: dict[str, list[RealProductRecord]] = {}
        for rec, kind in loaded:
            grouped.setdefault(kind, []).append(rec)
        inserted = 0
        for kind, recs in grouped.items():
            inserted += self.upsert_many(recs, source_kind=kind)
        return inserted

    @staticmethod
    def _doc_to_tuple(doc: dict[str, Any]) -> tuple[Any, ...]:
        return (
            doc["barcode"],
            doc["product_name"],
            doc["brands_text"],
            doc["consumer_category"],
            doc["score"],
            doc["grade"],
            doc["verdict"],
            doc["kid_verdict"],
            doc["sugar_100g"],
            doc["sodium_100g"],
            1 if doc["palm_oil"] else 0,
            1 if doc["maida"] else 0,
            doc["red_additive_count"],
            doc["ins_codes_text"],
            doc["ingredients_text"],
            1 if doc["is_organic"] else 0,
            doc["source_kind"],
            doc["updated_at"],
            doc["record_json"],
            doc["report_json"],
        )

    def upsert_product(
        self,
        record: RealProductRecord,
        source_kind: str = "openfoodfacts",
    ) -> CatalogItem:
        """Score and persist a single product record into the SQLite catalog."""
        doc = build_catalog_doc(record, source_kind)
        vals = self._doc_to_tuple(doc)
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
            report=ProductHealthReport.model_validate_json(doc["report_json"]),
            source_kind=source_kind,
        )

    def upsert_many(
        self,
        records: list[RealProductRecord],
        source_kind: str = "openfoodfacts",
    ) -> int:
        """Batch score and upsert product records cleanly in one SQLite transaction."""
        rows = [self._doc_to_tuple(build_catalog_doc(rec, source_kind)) for rec in records]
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
        return hydrate_catalog_item(
            record=RealProductRecord.model_validate_json(row["record_json"]),
            report=ProductHealthReport.model_validate_json(row["report_json"]),
            stored_source=str(row["source_kind"]),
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
            "score_desc": "score DESC, product_name ASC, barcode ASC",
            "score_asc": "score ASC, product_name ASC, barcode ASC",
            "sugar_asc": (
                "COALESCE(sugar_100g, 9999) ASC, score DESC, product_name ASC, barcode ASC"
            ),
            "sugar_desc": (
                "COALESCE(sugar_100g, -1) DESC, score ASC, product_name ASC, barcode ASC"
            ),
            "name_asc": "product_name ASC, barcode ASC",
        }
        order_sql = order_map.get(sort_by, "score DESC, product_name ASC, barcode ASC")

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
                ORDER BY CASE WHEN consumer_category = ? THEN 0 ELSE 1 END,
                         score DESC, product_name ASC, barcode ASC
                LIMIT 120
                """,
                (
                    item.record.barcode,
                    max(item.report.score + 4, 60),
                    item.report.consumer_category,
                ),
            ).fetchall()
        candidates = []
        for row in rows:
            hydrated = self._hydrate(row)
            candidates.append((hydrated.record, hydrated.report))
        return find_healthier_alternatives(item.record, item.report, candidates, limit=limit)

    def list_picker_options(self) -> list[dict[str, Any]]:
        """Return every product for the compare picker, without parsing report JSON."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT barcode, product_name, brands_text, score, grade "
                "FROM catalog_products ORDER BY product_name ASC, barcode ASC"
            ).fetchall()
        return [picker_option(dict(row)) for row in rows]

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
        records = parse_csv_records(csv_text, source_label=source_label)
        return self.upsert_many(records, source_kind=source_label)


def reset_catalog_store_cache() -> None:
    """Drop the process-local store cache. Used by tests that change backends."""
    global _STORE_CACHE, _FALLBACK_URI, _FALLBACK_STATUS
    _STORE_CACHE = None
    _FALLBACK_URI = None
    _FALLBACK_STATUS = None


def storage_backend_status() -> dict[str, Any]:
    """Return active storage backend details without exposing secret credentials."""
    load_dotenv(override=False)
    mongo_uri = os.getenv("MONGODB_URI", "").strip()
    if (
        _FALLBACK_STATUS is not None
        and _FALLBACK_URI
        and mongo_uri == _FALLBACK_URI
        and mongo_uri.startswith(("mongodb://", "mongodb+srv://"))
    ):
        return dict(_FALLBACK_STATUS)
    if mongo_uri.startswith(("mongodb://", "mongodb+srv://")):
        db_name = os.getenv("MONGODB_DB_NAME", "label_padhega_india").strip()
        return {
            "kind": "mongodb",
            "label": f"MongoDB Atlas ({db_name})",
            "persistent": True,
            "warning": False,
        }
    if os.getenv("VERCEL"):
        return {
            "kind": "sqlite_tmp",
            "label": "SQLite Serverless (/tmp fallback — add MONGODB_URI for cloud persistence)",
            "persistent": False,
            "warning": False,
        }
    return {
        "kind": "sqlite_local",
        "label": "SQLite Local (data/catalog/products.db)",
        "persistent": True,
        "warning": False,
    }


def _open_sqlite_store(db_path: Path) -> CatalogStore:
    """Open the local catalog, copying the seed DB into /tmp on Vercel."""
    effective_path = db_path
    if os.getenv("VERCEL"):
        tmp_db = Path(tempfile.gettempdir()) / "lpi_products.db"
        if not tmp_db.exists() and db_path.exists():
            shutil.copy2(db_path, tmp_db)
        effective_path = tmp_db
    sqlite_store = CatalogStore(db_path=effective_path)
    sqlite_store.ensure_seeded()
    return sqlite_store


def _mongo_fallback_status() -> dict[str, Any]:
    if os.getenv("VERCEL"):
        return {
            "kind": "sqlite_tmp",
            "label": "SQLite Serverless (MongoDB unreachable — /tmp fallback)",
            "persistent": False,
            "warning": True,
        }
    return {
        "kind": "sqlite_fallback",
        "label": "SQLite Local (MongoDB unreachable — data/catalog/products.db)",
        "persistent": True,
        "warning": True,
    }


def create_catalog_store(
    db_path: Path = DEFAULT_DB_PATH,
    mongo_uri: str | None = None,
) -> CatalogStore | MongoCatalogStore:
    """Open Mongo when it answers, otherwise the SQLite catalog.

    A configured but unreachable Atlas URI used to raise ``ConfigurationError``
    on every page. The first failed probe falls back to SQLite for this process
    and ``storage_backend_status`` reports that warning on the DB pill.
    """
    global _STORE_CACHE, _FALLBACK_URI, _FALLBACK_STATUS
    load_dotenv(override=False)
    uri = (mongo_uri if mongo_uri is not None else os.getenv("MONGODB_URI", "")).strip()
    cache_key = (uri, str(db_path), os.getenv("VERCEL", ""))
    if _STORE_CACHE is not None and _STORE_CACHE[0] == cache_key:
        return _STORE_CACHE[1]

    if uri.startswith(("mongodb://", "mongodb+srv://")):
        db_name = (
            os.getenv("MONGODB_DB_NAME", "label_padhega_india").strip() or "label_padhega_india"
        )
        col_name = os.getenv("MONGODB_COLLECTION", "catalog_products").strip() or "catalog_products"
        try:
            mongo_store = MongoCatalogStore(uri=uri, db_name=db_name, collection_name=col_name)
            mongo_store.ping()
            mongo_store.ensure_seeded(sqlite_seed_path=db_path)
        except Exception as exc:
            log.warning("mongodb_unreachable_sqlite_fallback", error_type=type(exc).__name__)
            sqlite_store = _open_sqlite_store(db_path)
            _FALLBACK_URI = uri
            _FALLBACK_STATUS = _mongo_fallback_status()
            _STORE_CACHE = (cache_key, sqlite_store)
            return sqlite_store
        _FALLBACK_URI = None
        _FALLBACK_STATUS = None
        _STORE_CACHE = (cache_key, mongo_store)
        return mongo_store

    _FALLBACK_URI = None
    _FALLBACK_STATUS = None
    sqlite_store = _open_sqlite_store(db_path)
    _STORE_CACHE = (cache_key, sqlite_store)
    return sqlite_store
