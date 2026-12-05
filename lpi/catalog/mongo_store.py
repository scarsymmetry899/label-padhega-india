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
    TtlMemo,
    added_sugar_grams_from_record_json,
    build_catalog_doc,
    hydrate_catalog_item,
    load_seed_pairs,
    parse_csv_records,
    resolve_source_kind,
)
from lpi.health.alternatives import ALTERNATIVE_POOL, find_healthier_alternatives
from lpi.health.scorer import sugar_sort_sentinel
from lpi.ingest.normalise import extract_ins_codes
from lpi.schemas.health import AlternativeSuggestion, ProductHealthReport
from lpi.schemas.real import RealProductRecord


def _mongo_suggest(doc: dict[str, Any]) -> dict[str, Any]:
    brands = str(doc.get("brands_text") or "")
    sugar = doc.get("sugar_100g")
    sugar_tsp = None if sugar is None else round(float(sugar) / 4.0, 1)
    return {
        "barcode": str(doc.get("barcode") or ""),
        "product_name": str(doc.get("product_name") or ""),
        "brands": brands.split(",")[0].strip(),
        "score": int(doc.get("score") or 0),
        "grade": str(doc.get("grade") or ""),
        "kid_verdict": str(doc.get("kid_verdict") or ""),
        "category": str(doc.get("consumer_category") or ""),
        "sugar_tsp": sugar_tsp,
    }


def _picker_row(doc: dict[str, Any]) -> dict[str, Any]:
    brands = str(doc.get("brands_text") or "")
    return {
        "barcode": str(doc.get("barcode") or ""),
        "product_name": str(doc.get("product_name") or ""),
        "brands": brands.split(",")[0].strip(),
        "score": int(doc.get("score") or 0),
        "grade": str(doc.get("grade") or ""),
    }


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


def drop_cached_client(uri: str) -> None:
    """Close and forget a client that failed to reach Atlas."""
    client = _CLIENT_CACHE.pop(uri, None)
    if client is not None:
        client.close()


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
        self._memo = TtlMemo()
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
            self._col.create_index([("product_name", ASCENDING)])
            self._col.create_index([("palm_oil", ASCENDING)])
            self._col.create_index([("sugar_100g", ASCENDING)])
            self._col.create_index([("red_additive_count", ASCENDING)])
            _INDEXED_COLLECTIONS.add(key)
        except Exception:
            # Index creation is best-effort if restricted permissions are used.
            pass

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
        pairs = load_seed_pairs(jsonl_paths=jsonl_paths, sqlite_seed_path=sqlite_seed_path)
        if not pairs:
            return 0
        buckets: dict[str, list[RealProductRecord]] = {}
        for rec, kind in pairs:
            buckets.setdefault(kind, []).append(rec)
        total = 0
        for kind, recs in buckets.items():
            total += self.upsert_many(recs, source_kind=kind)
        return total

    def upsert_product(
        self,
        record: RealProductRecord,
        source_kind: str = "openfoodfacts",
    ) -> CatalogItem:
        """Score and persist a single product record into MongoDB."""
        doc = build_catalog_doc(record, source_kind)
        self._memo.clear()
        self._col.update_one({"barcode": record.barcode}, {"$set": doc}, upsert=True)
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
        """Batch score and upsert product records cleanly using bulk_write."""
        if not records:
            return 0
        self._memo.clear()
        ops = []
        for rec in records:
            doc = build_catalog_doc(rec, source_kind)
            ops.append(UpdateOne({"barcode": rec.barcode}, {"$set": doc}, upsert=True))
        self._col.bulk_write(ops, ordered=False)
        return len(ops)

    @staticmethod
    def _hydrate(doc: dict[str, Any]) -> CatalogItem:
        stored = doc.get("source_kind")
        return hydrate_catalog_item(
            str(doc["record_json"]),
            str(doc["report_json"]),
            str(stored) if stored else None,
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
        total = int(self._col.count_documents(filt))
        if sort_by in {"sugar_asc", "sugar_desc"}:
            docs = self._sugar_sorted_page(
                filt, descending=sort_by == "sugar_desc", offset=offset, limit=limit
            )
        else:
            sort_spec = sort_map.get(sort_by, sort_map["score_desc"])
            docs = list(self._col.find(filt).sort(sort_spec).skip(offset).limit(limit))
        return [self._hydrate(d) for d in docs], total

    def _sugar_sorted_page(
        self, filt: dict[str, Any], *, descending: bool, offset: int, limit: int
    ) -> list[dict[str, Any]]:
        """Sort like SQLite COALESCE(sugar, added sugar, sentinel), unknowns last."""
        projected = list(
            self._col.find(filt, {"barcode": 1, "sugar_100g": 1, "score": 1, "product_name": 1})
        )
        missing = [d["barcode"] for d in projected if d.get("sugar_100g") is None]
        added: dict[str, float | None] = {}
        if missing:
            for doc in self._col.find(
                {"barcode": {"$in": missing}}, {"barcode": 1, "record_json": 1}
            ):
                added[str(doc["barcode"])] = added_sugar_grams_from_record_json(
                    str(doc.get("record_json") or "")
                )

        def sort_key(doc: dict[str, Any]) -> tuple[float, float, str, str]:
            raw = doc.get("sugar_100g")
            if raw is None:
                raw = added.get(str(doc["barcode"]))
            sugar = sugar_sort_sentinel(None if raw is None else float(raw), descending=descending)
            score = float(doc.get("score") or 0)
            name = str(doc.get("product_name") or "")
            barcode = str(doc.get("barcode") or "")
            if descending:
                return (-sugar, score, name, barcode)
            return (sugar, -score, name, barcode)

        projected.sort(key=sort_key)
        page = projected[offset : offset + limit]
        ids = [str(d["barcode"]) for d in page]
        if not ids:
            return []
        full = {str(d["barcode"]): d for d in self._col.find({"barcode": {"$in": ids}})}
        return [full[barcode] for barcode in ids if barcode in full]

    def get_alternatives_for(
        self, item: CatalogItem, limit: int = 4
    ) -> list[AlternativeSuggestion]:
        """Return healthier packaged alternatives + kitchen swaps from MongoDB."""
        min_score = max(item.report.score + 4, 60)
        category = item.report.consumer_category
        docs = list(
            self._col.aggregate(
                [
                    {
                        "$match": {
                            "barcode": {"$ne": item.record.barcode},
                            "score": {"$gt": min_score},
                        }
                    },
                    {
                        "$addFields": {
                            "_same": {"$cond": [{"$eq": ["$consumer_category", category]}, 0, 1]}
                        }
                    },
                    {
                        "$sort": {
                            "_same": ASCENDING,
                            "score": DESCENDING,
                            "product_name": ASCENDING,
                            "barcode": ASCENDING,
                        }
                    },
                    {"$limit": ALTERNATIVE_POOL},
                ]
            )
        )
        candidates = [(self._hydrate(d).record, self._hydrate(d).report) for d in docs]
        return find_healthier_alternatives(item.record, item.report, candidates, limit=limit)

    def _overview(self) -> dict[str, Any]:
        """One projection feeds stats, categories, and additive counts."""

        def build() -> dict[str, Any]:
            docs = list(
                self._col.find(
                    {},
                    {
                        "grade": 1,
                        "verdict": 1,
                        "source_kind": 1,
                        "palm_oil": 1,
                        "maida": 1,
                        "red_additive_count": 1,
                        "kid_verdict": 1,
                        "score": 1,
                        "consumer_category": 1,
                        "ins_codes_text": 1,
                    },
                )
            )
            grades: dict[str, int] = {}
            verdicts: dict[str, int] = {}
            sources: dict[str, int] = {}
            categories: dict[str, int] = {}
            additives: Counter[str] = Counter()
            palm = maida = red_add = kid_safe = 0
            score_sum = 0
            for doc in docs:
                grade = str(doc.get("grade") or "")
                if grade:
                    grades[grade] = grades.get(grade, 0) + 1
                verdict = str(doc.get("verdict") or "")
                if verdict:
                    verdicts[verdict] = verdicts.get(verdict, 0) + 1
                source = str(doc.get("source_kind") or "")
                if source:
                    sources[source] = sources.get(source, 0) + 1
                category = str(doc.get("consumer_category") or "")
                if category:
                    categories[category] = categories.get(category, 0) + 1
                if doc.get("palm_oil"):
                    palm += 1
                if doc.get("maida"):
                    maida += 1
                if int(doc.get("red_additive_count") or 0) > 0:
                    red_add += 1
                if doc.get("kid_verdict") == "kid_friendly":
                    kid_safe += 1
                score_sum += int(doc.get("score") or 0)
                text = str(doc.get("ins_codes_text") or "").strip()
                if text:
                    for code in extract_ins_codes([], text):
                        additives[code] += 1
            total = len(docs)
            stats = {
                "total": total,
                "grades": dict(sorted(grades.items())),
                "verdicts": verdicts,
                "sources": sources,
                "palm_oil_count": palm,
                "maida_count": maida,
                "red_additive_products": red_add,
                "kid_safe_count": kid_safe,
                "avg_score": round(score_sum / total, 1) if total else 0.0,
            }
            category_rows = sorted(categories.items(), key=lambda item: (-item[1], item[0]))
            return {"stats": stats, "categories": category_rows, "additives": dict(additives)}

        return self._memo.get("overview", 45.0, build)

    def list_categories(self) -> list[tuple[str, int]]:
        rows: list[tuple[str, int]] = self._overview()["categories"]
        return rows

    def additive_product_counts(self) -> dict[str, int]:
        counts: dict[str, int] = self._overview()["additives"]
        return counts

    def catalog_stats(self) -> dict[str, Any]:
        stats: dict[str, Any] = self._overview()["stats"]
        return stats

    def suggest_products(self, query: str, limit: int = 8) -> list[dict[str, Any]]:
        """Fast type-ahead rows. Read-only. Matches name, brand, or barcode."""
        cleaned = " ".join(query.lower().split()).replace("%", "").replace("_", "")
        if len(cleaned) < 1:
            return []
        capped = max(1, min(int(limit), 12))

        def build() -> list[dict[str, Any]]:
            pat = re.escape(cleaned)
            filt = {
                "$or": [
                    {"product_name": {"$regex": pat, "$options": "i"}},
                    {"brands_text": {"$regex": pat, "$options": "i"}},
                    {"barcode": {"$regex": pat, "$options": "i"}},
                ]
            }
            proj = {
                "barcode": 1,
                "product_name": 1,
                "brands_text": 1,
                "score": 1,
                "grade": 1,
                "kid_verdict": 1,
                "consumer_category": 1,
                "sugar_100g": 1,
            }
            docs = list(self._col.find(filt, proj).limit(capped * 4))
            docs.sort(
                key=lambda doc: (
                    0 if cleaned in str(doc.get("product_name") or "").lower() else 1,
                    -int(doc.get("score") or 0),
                    str(doc.get("product_name") or ""),
                )
            )
            return [_mongo_suggest(doc) for doc in docs[:capped]]

        found: list[dict[str, Any]] = self._memo.get(f"suggest:{cleaned}:{capped}", 30.0, build)
        return found

    def list_picker_options(self) -> list[dict[str, Any]]:
        """Lightweight rows for the compare picker (every product, no full hydrate)."""

        def build() -> list[dict[str, Any]]:
            docs = list(
                self._col.find(
                    {},
                    {
                        "barcode": 1,
                        "product_name": 1,
                        "brands_text": 1,
                        "score": 1,
                        "grade": 1,
                    },
                )
            )
            docs.sort(key=lambda d: (str(d.get("product_name") or ""), str(d.get("barcode") or "")))
            return [_picker_row(d) for d in docs]

        rows: list[dict[str, Any]] = self._memo.get("picker", 45.0, build)
        return rows

    def import_csv_text(self, csv_text: str, source_label: str = "csv_import") -> int:
        records = parse_csv_records(csv_text, source_label=source_label)
        return self.upsert_many(records, source_kind=source_label)
