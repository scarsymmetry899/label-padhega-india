"""MongoDB-backed Indian product catalog store compatible with Vercel serverless."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any

from pymongo import ASCENDING, DESCENDING, MongoClient, UpdateOne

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
from lpi.health.alternatives import find_healthier_alternatives
from lpi.ingest.normalise import extract_ins_codes
from lpi.schemas.health import AlternativeSuggestion, ProductHealthReport
from lpi.schemas.real import RealProductRecord

# Reuse MongoClient connections across requests in long-lived & serverless processes.
_CLIENT_CACHE: dict[str, MongoClient[Any]] = {}
_INDEXED_COLLECTIONS: set[tuple[str, str, str]] = set()


def _get_cached_client(uri: str) -> MongoClient[Any]:
    client = _CLIENT_CACHE.get(uri)
    if client is None:
        client = MongoClient(
            uri,
            serverSelectionTimeoutMS=5000,
            connectTimeoutMS=5000,
            socketTimeoutMS=10000,
        )
        _CLIENT_CACHE[uri] = client
    return client


class MongoCatalogStore:
    """MongoDB catalog store mirroring SQLite CatalogStore semantics."""

    def __init__(
        self,
        uri: str,
        db_name: str = "label_padhega_india",
        collection_name: str = "catalog_products",
        collection: Any | None = None,
    ) -> None:
        self.uri = uri
        self.db_name = db_name
        self.collection_name = collection_name
        if collection is not None:
            self._col = collection
        else:
            client = _get_cached_client(uri)
            self._col = client[db_name][collection_name]
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        key = (self.uri, self.db_name, self.collection_name)
        if key in _INDEXED_COLLECTIONS:
            return
        try:
            self._col.create_index([("barcode", ASCENDING)], unique=True)
            self._col.create_index([("score", DESCENDING)])
            self._col.create_index([("consumer_category", ASCENDING)])
            self._col.create_index([("grade", ASCENDING)])
            self._col.create_index([("kid_verdict", ASCENDING)])
            _INDEXED_COLLECTIONS.add(key)
        except Exception:
            # Index creation is best-effort if restricted permissions are used.
            pass

    def ping(self) -> None:
        """Raise if the cluster cannot be reached. Does not log the URI."""
        self._col.database.client.admin.command("ping")

    def count(self) -> int:
        return int(self._col.count_documents({}))

    def ensure_seeded(
        self,
        jsonl_paths: tuple[Path, ...] = DEFAULT_REAL_SOURCES,
        sqlite_seed_path: Path | None = DEFAULT_DB_PATH,
    ) -> int:
        """Seed MongoDB collection from bundled SQLite/JSONL Indian records if empty."""
        current = self.count()
        if current > 0:
            return current
        loaded = load_seed_items(jsonl_paths=jsonl_paths, sqlite_seed_path=sqlite_seed_path)
        if not loaded:
            return 0
        grouped: dict[str, list[RealProductRecord]] = {}
        for rec, kind in loaded:
            grouped.setdefault(kind, []).append(rec)
        inserted = 0
        for kind, recs in grouped.items():
            inserted += self.upsert_many(recs, source_kind=kind)
        return inserted

    def upsert_product(
        self,
        record: RealProductRecord,
        source_kind: str = "openfoodfacts",
    ) -> CatalogItem:
        """Score and persist a single product record into MongoDB."""
        doc = build_catalog_doc(record, source_kind)
        self._col.update_one({"barcode": record.barcode}, {"$set": doc}, upsert=True)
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
        """Batch score and upsert product records cleanly using bulk_write."""
        if not records:
            return 0
        ops = []
        for rec in records:
            doc = build_catalog_doc(rec, source_kind)
            ops.append(UpdateOne({"barcode": rec.barcode}, {"$set": doc}, upsert=True))
        self._col.bulk_write(ops, ordered=False)
        return len(ops)

    @staticmethod
    def _hydrate(doc: dict[str, Any]) -> CatalogItem:
        return hydrate_catalog_item(
            record=RealProductRecord.model_validate_json(doc["record_json"]),
            report=ProductHealthReport.model_validate_json(doc["report_json"]),
            stored_source=str(doc.get("source_kind") or ""),
        )

    def get_product(self, barcode: str) -> CatalogItem | None:
        doc = self._col.find_one({"barcode": barcode.strip()})
        return self._hydrate(doc) if doc is not None else None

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
        """Search and filter the Indian food catalog in MongoDB."""
        and_clauses: list[dict[str, Any]] = []

        if query.strip():
            for token in query.strip().lower().split():
                pat = re.escape(token)
                and_clauses.append(
                    {
                        "$or": [
                            {"product_name": {"$regex": pat, "$options": "i"}},
                            {"brands_text": {"$regex": pat, "$options": "i"}},
                            {"ingredients_text": {"$regex": pat, "$options": "i"}},
                            {"ins_codes_text": {"$regex": pat, "$options": "i"}},
                            {"barcode": {"$regex": pat, "$options": "i"}},
                        ]
                    }
                )
        if category:
            and_clauses.append({"consumer_category": category})
        if verdict:
            and_clauses.append({"verdict": verdict})
        if kid_safe_only:
            and_clauses.append({"kid_verdict": "kid_friendly"})
        if no_palm_oil:
            and_clauses.append({"palm_oil": False})
        if low_sugar:
            and_clauses.append({"sugar_100g": {"$ne": None, "$lte": 5.0}})
        if no_red_additives:
            and_clauses.append({"red_additive_count": 0})
        if grade:
            and_clauses.append({"grade": grade.upper()})

        filt: dict[str, Any] = {"$and": and_clauses} if and_clauses else {}
        sort_map: dict[str, list[tuple[str, int]]] = {
            "score_desc": [
                ("score", DESCENDING),
                ("product_name", ASCENDING),
                ("barcode", ASCENDING),
            ],
            "score_asc": [
                ("score", ASCENDING),
                ("product_name", ASCENDING),
                ("barcode", ASCENDING),
            ],
            "name_asc": [("product_name", ASCENDING), ("barcode", ASCENDING)],
        }
        sort_spec = sort_map.get(
            sort_by,
            [("score", DESCENDING), ("product_name", ASCENDING), ("barcode", ASCENDING)],
        )

        total = int(self._col.count_documents(filt))
        if sort_by in ("sugar_asc", "sugar_desc"):
            # SQLite uses COALESCE so unknown sugar sorts last. Mongo's native
            # ascending sort puts nulls first, which disagreed with the local DB.
            missing = 9999 if sort_by == "sugar_asc" else -1
            sugar_dir = ASCENDING if sort_by == "sugar_asc" else DESCENDING
            score_dir = DESCENDING if sort_by == "sugar_asc" else ASCENDING
            pipeline: list[dict[str, Any]] = [
                {"$match": filt},
                {"$addFields": {"_sugar_sort": {"$ifNull": ["$sugar_100g", missing]}}},
                {
                    "$sort": {
                        "_sugar_sort": sugar_dir,
                        "score": score_dir,
                        "product_name": ASCENDING,
                        "barcode": ASCENDING,
                    }
                },
                {"$skip": offset},
                {"$limit": limit},
            ]
            docs = list(self._col.aggregate(pipeline))
        else:
            docs = list(self._col.find(filt).sort(sort_spec).skip(offset).limit(limit))
        return [self._hydrate(d) for d in docs], total

    def get_alternatives_for(
        self, item: CatalogItem, limit: int = 4
    ) -> list[AlternativeSuggestion]:
        """Return healthier packaged alternatives + kitchen swaps from MongoDB."""
        min_score = max(item.report.score + 4, 60)
        rank = [
            ("score", DESCENDING),
            ("product_name", ASCENDING),
            ("barcode", ASCENDING),
        ]
        same = list(
            self._col.find(
                {
                    "barcode": {"$ne": item.record.barcode},
                    "score": {"$gt": min_score},
                    "consumer_category": item.report.consumer_category,
                }
            )
            .sort(rank)
            .limit(120)
        )
        rest: list[dict[str, Any]] = []
        if len(same) < 120:
            rest = list(
                self._col.find(
                    {
                        "barcode": {"$ne": item.record.barcode},
                        "score": {"$gt": min_score},
                        "consumer_category": {"$ne": item.report.consumer_category},
                    }
                )
                .sort(rank)
                .limit(120 - len(same))
            )
        candidates: list[tuple[RealProductRecord, ProductHealthReport]] = []
        for doc in [*same, *rest]:
            hydrated = self._hydrate(doc)
            candidates.append((hydrated.record, hydrated.report))
        return find_healthier_alternatives(item.record, item.report, candidates, limit=limit)

    def list_picker_options(self) -> list[dict[str, Any]]:
        """Return every product for the compare picker, without hydrating full reports."""
        docs = self._col.find({}).sort([("product_name", ASCENDING), ("barcode", ASCENDING)])
        return [picker_option(doc) for doc in docs]

    def list_categories(self) -> list[tuple[str, int]]:
        pipeline = [
            {"$group": {"_id": "$consumer_category", "c": {"$sum": 1}}},
            {"$sort": {"c": DESCENDING, "_id": ASCENDING}},
        ]
        rows = list(self._col.aggregate(pipeline))
        return [(str(r["_id"]), int(r["c"])) for r in rows if r.get("_id")]

    def additive_product_counts(self) -> dict[str, int]:
        counts: Counter[str] = Counter()
        for doc in self._col.find({}, {"ins_codes_text": 1}):
            txt = str(doc.get("ins_codes_text") or "").strip()
            if not txt:
                continue
            for code in extract_ins_codes([], txt):
                counts[code] += 1
        return dict(counts)

    def catalog_stats(self) -> dict[str, Any]:
        total = self.count()
        grades: dict[str, int] = {}
        for row in self._col.aggregate([{"$group": {"_id": "$grade", "c": {"$sum": 1}}}]):
            if row.get("_id"):
                grades[str(row["_id"])] = int(row["c"])
        verdicts: dict[str, int] = {}
        for row in self._col.aggregate([{"$group": {"_id": "$verdict", "c": {"$sum": 1}}}]):
            if row.get("_id"):
                verdicts[str(row["_id"])] = int(row["c"])
        sources: dict[str, int] = {}
        for row in self._col.aggregate([{"$group": {"_id": "$source_kind", "c": {"$sum": 1}}}]):
            if row.get("_id"):
                sources[str(row["_id"])] = int(row["c"])

        agg = list(
            self._col.aggregate(
                [
                    {
                        "$group": {
                            "_id": None,
                            "palm_cnt": {"$sum": {"$cond": ["$palm_oil", 1, 0]}},
                            "maida_cnt": {"$sum": {"$cond": ["$maida", 1, 0]}},
                            "red_add_cnt": {
                                "$sum": {"$cond": [{"$gt": ["$red_additive_count", 0]}, 1, 0]}
                            },
                            "kid_safe_cnt": {
                                "$sum": {"$cond": [{"$eq": ["$kid_verdict", "kid_friendly"]}, 1, 0]}
                            },
                            "avg_score": {"$avg": "$score"},
                        }
                    }
                ]
            )
        )
        summary = agg[0] if agg else {}
        return {
            "total": total,
            "grades": dict(sorted(grades.items())),
            "verdicts": verdicts,
            "sources": sources,
            "palm_oil_count": int(summary.get("palm_cnt") or 0),
            "maida_count": int(summary.get("maida_cnt") or 0),
            "red_additive_products": int(summary.get("red_add_cnt") or 0),
            "kid_safe_count": int(summary.get("kid_safe_cnt") or 0),
            "avg_score": round(float(summary.get("avg_score") or 0.0), 1),
        }

    def import_csv_text(self, csv_text: str, source_label: str = "csv_import") -> int:
        records = parse_csv_records(csv_text, source_label=source_label)
        return self.upsert_many(records, source_kind=source_label)
