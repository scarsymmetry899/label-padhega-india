"""SQLite Indian product catalog store and unified MongoDB/SQLite store factory."""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any, Protocol

import structlog
from dotenv import load_dotenv
from pymongo.errors import PyMongoError

from lpi.catalog.common import (
    DEFAULT_DB_PATH,
    DEFAULT_REAL_SOURCES,
    CatalogItem,
    TtlMemo,
    build_catalog_doc,
    hydrate_catalog_item,
    load_seed_records,
    parse_csv_records,
    resolve_source_kind,
)
from lpi.catalog.mongo_store import MongoCatalogStore, drop_cached_client
from lpi.health.alternatives import ALTERNATIVE_POOL, find_healthier_alternatives
from lpi.ingest.normalise import extract_ins_codes
from lpi.schemas.health import AlternativeSuggestion, ProductHealthReport
from lpi.schemas.real import RealProductRecord

log = structlog.get_logger()
_STORE_CACHE: dict[tuple[Any, ...], Any] = {}
_RUNTIME: dict[str, Any] = {"uri": "", "warning": "", "until": 0.0, "store_key": None}
_EFFECTIVE_SUGAR_SQL = (
    "COALESCE(sugar_100g, "
    "CAST(json_extract(record_json, '$.nutriments_per_100.added_sugars.value') AS REAL))"
)


def clear_runtime_caches() -> None:
    """Drop process-local store and fallback state. Used by tests."""
    _STORE_CACHE.clear()
    _RUNTIME.update(uri="", warning="", until=0.0, store_key=None)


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
    def suggest_products(self, query: str, limit: int = 8) -> list[dict[str, Any]]: ...


class CatalogStore:
    """Thread-safe SQLite store indexing Indian packaged foods and health scores."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._memo = TtlMemo()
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
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_cat_name ON catalog_products(product_name)"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cat_kid ON catalog_products(kid_verdict)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cat_palm ON catalog_products(palm_oil)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_cat_sugar ON catalog_products(sugar_100g)")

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
        loaded = load_seed_records(jsonl_paths=jsonl_paths)
        if loaded:
            return self.upsert_many(loaded, source_kind="openfoodfacts")
        return 0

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
        self._memo.clear()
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
            source_kind=resolve_source_kind(record, source_kind),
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
        self._memo.clear()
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
            str(row["record_json"]),
            str(row["report_json"]),
            str(row["source_kind"]) if row["source_kind"] else None,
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
                f"COALESCE({_EFFECTIVE_SUGAR_SQL}, 9999) ASC, score DESC, "
                "product_name ASC, barcode ASC"
            ),
            "sugar_desc": (
                f"COALESCE({_EFFECTIVE_SUGAR_SQL}, -1) DESC, score ASC, "
                "product_name ASC, barcode ASC"
            ),
            "name_asc": "product_name ASC, barcode ASC",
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
                ORDER BY CASE WHEN consumer_category = ? THEN 0 ELSE 1 END,
                         score DESC, product_name ASC, barcode ASC
                LIMIT ?
                """,
                (
                    item.record.barcode,
                    max(item.report.score + 4, 60),
                    item.report.consumer_category,
                    ALTERNATIVE_POOL,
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
        return self._memo.get("stats", 45.0, self._catalog_stats)

    def _catalog_stats(self) -> dict[str, Any]:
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

    def suggest_products(self, query: str, limit: int = 8) -> list[dict[str, Any]]:
        """Fast type-ahead rows. Matches name, brand, or barcode. No full records."""
        cleaned = " ".join(query.lower().split()).replace("%", "").replace("_", "")
        if len(cleaned) < 1:
            return []
        capped = max(1, min(int(limit), 12))

        def build() -> list[dict[str, Any]]:
            like = f"%{cleaned}%"
            prefix = f"{cleaned}%"
            with self._connect() as conn:
                rows = conn.execute(
                    """
                    SELECT barcode, product_name, brands_text, score, grade,
                           kid_verdict, consumer_category, sugar_100g
                    FROM catalog_products
                    WHERE LOWER(product_name) LIKE ? OR LOWER(brands_text) LIKE ?
                       OR LOWER(barcode) LIKE ?
                    ORDER BY CASE WHEN LOWER(product_name) LIKE ? THEN 0 ELSE 1 END,
                             score DESC, product_name ASC
                    LIMIT ?
                    """,
                    (like, like, like, prefix, capped),
                ).fetchall()
            return [_suggest_public(row) for row in rows]

        found: list[dict[str, Any]] = self._memo.get(f"suggest:{cleaned}:{capped}", 30.0, build)
        return found

    def list_picker_options(self) -> list[dict[str, Any]]:
        """Lightweight rows for the compare picker (every product, no full hydrate)."""

        def build() -> list[dict[str, Any]]:
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT barcode, product_name, brands_text, score, grade "
                    "FROM catalog_products ORDER BY product_name ASC, barcode ASC"
                ).fetchall()
            return [
                {
                    "barcode": str(r["barcode"]),
                    "product_name": str(r["product_name"]),
                    "brands": str(r["brands_text"] or "").split(",")[0].strip(),
                    "score": int(r["score"]),
                    "grade": str(r["grade"]),
                }
                for r in rows
            ]

        options: list[dict[str, Any]] = self._memo.get("picker", 45.0, build)
        return options


def _suggest_public(row: Any) -> dict[str, Any]:
    brands = str(row["brands_text"] or "")
    sugar = row["sugar_100g"]
    sugar_tsp = None if sugar is None else round(float(sugar) / 4.0, 1)
    return {
        "barcode": str(row["barcode"]),
        "product_name": str(row["product_name"]),
        "brands": brands.split(",")[0].strip(),
        "score": int(row["score"]),
        "grade": str(row["grade"]),
        "kid_verdict": str(row["kid_verdict"] or ""),
        "category": str(row["consumer_category"] or ""),
        "sugar_tsp": sugar_tsp,
    }


def _mongo_fallback_active(uri: str) -> bool:
    return bool(
        _RUNTIME["warning"]
        and _RUNTIME["uri"] == uri
        and time.monotonic() < float(_RUNTIME["until"])
    )


def storage_backend_status() -> dict[str, Any]:
    """Return active storage backend details without exposing secret credentials."""
    load_dotenv(override=False)
    mongo_uri = os.getenv("MONGODB_URI", "").strip()
    if mongo_uri.startswith(("mongodb://", "mongodb+srv://")) and _mongo_fallback_active(mongo_uri):
        return {
            "kind": "sqlite_fallback",
            "label": "SQLite fallback (MongoDB Atlas unreachable)",
            "persistent": True,
            "warning": str(_RUNTIME["warning"]),
        }
    if mongo_uri.startswith(("mongodb://", "mongodb+srv://")):
        db_name = os.getenv("MONGODB_DB_NAME", "label_padhega_india").strip()
        return {
            "kind": "mongodb",
            "label": f"MongoDB Atlas ({db_name})",
            "persistent": True,
            "warning": "",
        }
    if os.getenv("VERCEL"):
        return {
            "kind": "sqlite_tmp",
            "label": "SQLite Serverless (/tmp fallback — add MONGODB_URI for cloud persistence)",
            "persistent": False,
            "warning": "",
        }
    return {
        "kind": "sqlite_local",
        "label": "SQLite Local (data/catalog/products.db)",
        "persistent": True,
        "warning": "",
    }


def _open_sqlite(db_path: Path) -> CatalogStore:
    effective_path = db_path
    if os.getenv("VERCEL"):
        tmp_db = Path(tempfile.gettempdir()) / "lpi_products.db"
        if not tmp_db.exists() and db_path.exists():
            shutil.copy2(db_path, tmp_db)
        effective_path = tmp_db
    key = ("sqlite", str(effective_path), os.getenv("VERCEL", ""))
    cached = _STORE_CACHE.get(key)
    if isinstance(cached, CatalogStore):
        return cached
    sqlite_store = CatalogStore(db_path=effective_path)
    sqlite_store.ensure_seeded()
    _STORE_CACHE[key] = sqlite_store
    return sqlite_store


def create_catalog_store(
    db_path: Path = DEFAULT_DB_PATH,
    mongo_uri: str | None = None,
) -> CatalogStore | MongoCatalogStore:
    """Instantiate Mongo when it answers, otherwise the SQLite catalog.

    A configured but unreachable Atlas cluster used to raise on every page.
    The process then serves SQLite and says so in the database pill for a minute
    before trying Atlas again.
    """
    load_dotenv(override=False)
    uri = (mongo_uri if mongo_uri is not None else os.getenv("MONGODB_URI", "")).strip()
    if uri.startswith(("mongodb://", "mongodb+srv://")):
        if _mongo_fallback_active(uri):
            cached = _STORE_CACHE.get(_RUNTIME["store_key"])
            if isinstance(cached, CatalogStore):
                return cached
        db_name = (
            os.getenv("MONGODB_DB_NAME", "label_padhega_india").strip() or "label_padhega_india"
        )
        col_name = os.getenv("MONGODB_COLLECTION", "catalog_products").strip() or "catalog_products"
        cache_key = ("mongo", uri, db_name, col_name)
        cached_mongo = _STORE_CACHE.get(cache_key)
        if isinstance(cached_mongo, MongoCatalogStore):
            return cached_mongo
        try:
            mongo_store = MongoCatalogStore(uri=uri, db_name=db_name, collection_name=col_name)
            mongo_store.ensure_seeded(sqlite_seed_path=db_path)
        except (PyMongoError, OSError) as exc:
            drop_cached_client(uri)
            log.warning("mongodb_unreachable_sqlite_fallback", error_type=type(exc).__name__)
            sqlite_store = _open_sqlite(db_path)
            fallback_key = ("sqlite-fallback", uri, str(sqlite_store.db_path))
            _STORE_CACHE[fallback_key] = sqlite_store
            _RUNTIME["uri"] = uri
            _RUNTIME["warning"] = (
                "MongoDB Atlas is unreachable. Serving the SQLite catalog instead."
            )
            _RUNTIME["until"] = time.monotonic() + 60
            _RUNTIME["store_key"] = fallback_key
            return sqlite_store
        _STORE_CACHE[cache_key] = mongo_store
        _RUNTIME["uri"] = uri
        _RUNTIME["warning"] = ""
        _RUNTIME["until"] = 0.0
        _RUNTIME["store_key"] = cache_key
        return mongo_store
    return _open_sqlite(db_path)
