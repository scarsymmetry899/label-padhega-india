"""Offline parity tests for MongoCatalogStore and SQLite/Mongo store routing."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from lpi.catalog.mongo_store import MongoCatalogStore
from lpi.catalog.store import (
    CatalogStore,
    clear_runtime_caches,
    create_catalog_store,
    storage_backend_status,
)
from lpi.schemas.common import NutrientValue, NutritionUnit, Provenance, VerifierType
from lpi.schemas.real import RealProductRecord

IST = timezone(timedelta(hours=5, minutes=30))


def _eval_expr(doc: dict[str, Any], expr: Any) -> Any:
    if isinstance(expr, str) and expr.startswith("$"):
        return doc.get(expr[1:])
    if isinstance(expr, dict):
        if "$cond" in expr:
            cond, yes, no = expr["$cond"]
            return _eval_expr(doc, yes) if _eval_expr(doc, cond) else _eval_expr(doc, no)
        if "$eq" in expr:
            left, right = expr["$eq"]
            return _eval_expr(doc, left) == _eval_expr(doc, right)
    return expr


def _aggregate_docs(
    docs: list[dict[str, Any]], pipeline: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    rows = [dict(doc) for doc in docs]
    for stage in pipeline:
        if "$match" in stage:
            rows = [doc for doc in rows if _FakeMongoCollection._matches(doc, stage["$match"])]
        elif "$addFields" in stage:
            for doc in rows:
                for field, expr in stage["$addFields"].items():
                    doc[field] = _eval_expr(doc, expr)
        elif "$sort" in stage:
            spec = list(stage["$sort"].items())

            def sort_key(
                doc: dict[str, Any], fields: list[tuple[str, int]] = spec
            ) -> tuple[Any, ...]:
                parts: list[tuple[int, float, str]] = []
                for field, direction in fields:
                    val = doc.get(field)
                    missing = 1 if val is None else 0
                    if isinstance(val, (int, float)) and direction < 0:
                        parts.append((missing, -float(val), ""))
                    elif isinstance(val, (int, float)):
                        parts.append((missing, float(val), ""))
                    else:
                        parts.append((missing, 0.0, "" if val is None else str(val)))
                return tuple(parts)

            rows.sort(key=sort_key)
        elif "$skip" in stage:
            rows = rows[int(stage["$skip"]) :]
        elif "$limit" in stage:
            rows = rows[: int(stage["$limit"])]
    return rows


class _FakeCursor:
    def __init__(self, docs: list[dict[str, Any]]) -> None:
        self._docs = docs

    def sort(self, spec: list[tuple[str, int]]) -> _FakeCursor:
        for field, direction in reversed(spec):
            rev = direction < 0
            self._docs.sort(
                key=lambda d: (d.get(field) is None, d.get(field) or ""),
                reverse=rev,
            )
        return self

    def skip(self, n: int) -> _FakeCursor:
        self._docs = self._docs[n:]
        return self

    def limit(self, n: int) -> _FakeCursor:
        self._docs = self._docs[:n]
        return self

    def __iter__(self):
        return iter(self._docs)


class _FakeMongoCollection:
    """Minimal in-memory stand-in for a pymongo Collection for offline CI tests."""

    def __init__(self) -> None:
        self.docs: dict[str, dict[str, Any]] = {}
        self.indexes: list[Any] = []

    def create_index(self, keys: Any, **_kwargs: Any) -> None:
        self.indexes.append(keys)

    @staticmethod
    def _matches(doc: dict[str, Any], filt: dict[str, Any]) -> bool:
        if not filt:
            return True
        if "$and" in filt:
            return all(_FakeMongoCollection._matches(doc, sub) for sub in filt["$and"])
        if "$or" in filt:
            return any(_FakeMongoCollection._matches(doc, sub) for sub in filt["$or"])
        for k, v in filt.items():
            val = doc.get(k)
            if isinstance(v, dict):
                if "$regex" in v:
                    flags = re.I if "i" in str(v.get("$options", "")) else 0
                    if not re.search(v["$regex"], str(val or ""), flags):
                        return False
                if "$ne" in v and val == v["$ne"]:
                    return False
                if "$in" in v and val not in v["$in"]:
                    return False
                if "$lte" in v and (val is None or val > v["$lte"]):
                    return False
                if "$gt" in v and (val is None or val <= v["$gt"]):
                    return False
            elif val != v:
                return False
        return True

    def count_documents(self, filt: dict[str, Any]) -> int:
        return sum(1 for d in self.docs.values() if self._matches(d, filt))

    def find_one(self, filt: dict[str, Any]) -> dict[str, Any] | None:
        for d in self.docs.values():
            if self._matches(d, filt):
                return d
        return None

    def find(
        self, filt: dict[str, Any] | None = None, proj: dict[str, Any] | None = None
    ) -> _FakeCursor:
        matched = [dict(d) for d in self.docs.values() if self._matches(d, filt or {})]
        if proj:
            fields = [key for key, flag in proj.items() if flag]
            if "barcode" not in fields:
                fields.append("barcode")
            matched = [{key: doc.get(key) for key in fields} for doc in matched]
        return _FakeCursor(matched)

    def update_one(
        self, filt: dict[str, Any], update: dict[str, Any], upsert: bool = False
    ) -> None:
        doc = dict(update.get("$set", {}))
        bc = filt.get("barcode") or doc["barcode"]
        if upsert or bc in self.docs:
            self.docs[bc] = doc

    def bulk_write(self, ops: list[Any], ordered: bool = False) -> None:
        _ = ordered
        for op in ops:
            self.update_one(op._filter, op._doc, upsert=op._upsert)

    def aggregate(self, pipeline: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not any("$group" in stage for stage in pipeline):
            return _aggregate_docs(list(self.docs.values()), pipeline)
        stage = pipeline[0]["$group"]
        grp_key = stage["_id"]
        if grp_key is None:
            docs = list(self.docs.values())
            if not docs:
                return []
            return [
                {
                    "_id": None,
                    "palm_cnt": sum(1 for d in docs if d.get("palm_oil")),
                    "maida_cnt": sum(1 for d in docs if d.get("maida")),
                    "red_add_cnt": sum(1 for d in docs if d.get("red_additive_count", 0) > 0),
                    "kid_safe_cnt": sum(1 for d in docs if d.get("kid_verdict") == "kid_friendly"),
                    "avg_score": sum(d["score"] for d in docs) / len(docs),
                }
            ]
        field = grp_key.lstrip("$")
        counts: dict[Any, int] = {}
        for d in self.docs.values():
            val = d.get(field)
            counts[val] = counts.get(val, 0) + 1
        out = [{"_id": k, "c": v} for k, v in counts.items()]
        if len(pipeline) > 1 and "$sort" in pipeline[1]:
            out.sort(key=lambda r: (-r["c"], str(r["_id"])))
        return out


def _rec(barcode: str, name: str, sugar: str, ing: str, ins: list[str]) -> RealProductRecord:
    return RealProductRecord(
        barcode=barcode,
        product_name=name,
        brands=["TestBrand"],
        categories=["en:snacks"],
        serving_size_g=Decimal("30"),
        ingredients_text=ing,
        ins_codes=ins,
        nutriments_per_100={
            "total_sugars": NutrientValue(value=Decimal(sugar), unit=NutritionUnit.G),
            "sat_fat": NutrientValue(value=Decimal("2.0"), unit=NutritionUnit.G),
            "sodium": NutrientValue(value=Decimal("150"), unit=NutritionUnit.MG),
        },
        provenance=Provenance(
            source="openfoodfacts",
            source_url=f"https://world.openfoodfacts.org/product/{barcode}",
            licence="ODbL-1.0",
            retrieved_at=datetime.now(tz=IST),
            sha256="c" * 64,
            fields_verified=["total_sugars"],
            confidence=1.0,
            verifier=VerifierType.HUMAN,
        ),
    )


def test_mongo_catalog_store_parity_and_sqlite_seed(tmp_path: Path, monkeypatch) -> None:
    bad = _rec(
        "8901",
        "Sugar Palm Chips",
        "26.0",
        "Refined Wheat Flour (Maida), Palm Oil, Sugar, INS 102",
        ["INS 102"],
    )
    good = _rec(
        "8902",
        "Organic Makhana",
        "1.0",
        "Organic Lotus Seeds (Makhana), Rock Salt",
        [],
    )

    sqlite_db = tmp_path / "seed.db"
    sq = CatalogStore(db_path=sqlite_db)
    assert sq.upsert_many([bad, good]) == 2

    fake_col = _FakeMongoCollection()
    mg = MongoCatalogStore(uri="mongodb://fake", collection=fake_col)
    assert mg.ensure_seeded(sqlite_seed_path=sqlite_db) == 2
    assert mg.count() == 2

    kid_items, kid_total = mg.search_products(
        kid_safe_only=True, no_palm_oil=True, low_sugar=True, no_red_additives=True
    )
    assert kid_total == 1
    assert kid_items[0].record.barcode == "8902"

    bad_item = mg.get_product("8901")
    assert bad_item is not None
    swaps = mg.get_alternatives_for(bad_item, limit=2)
    assert any(s.barcode == "8902" for s in swaps)

    stats = mg.catalog_stats()
    assert stats["total"] == 2
    assert stats["palm_oil_count"] == 1
    assert stats["red_additive_products"] == 1
    assert mg.additive_product_counts().get("INS 102") == 1
    assert len(mg.list_categories()) >= 1

    imported = mg.import_csv_text(
        "barcode,product_name,brands,ingredients_text,total_sugars_g\n"
        "8903,Roasted Chana,DesiFit,Roasted Chickpeas,1.5\n"
    )
    assert imported == 1
    assert mg.count() == 3

    # Test factory routing & status helper
    clear_runtime_caches()
    monkeypatch.setenv("MONGODB_URI", "")
    assert storage_backend_status()["kind"] in ("sqlite_local", "sqlite_tmp")
    local_store = create_catalog_store(db_path=sqlite_db)
    assert isinstance(local_store, CatalogStore)

    monkeypatch.setenv("MONGODB_URI", "mongodb+srv://user:pass@cluster.mongodb.net/lpi")
    status = storage_backend_status()
    assert status["kind"] == "mongodb"


def test_ifct_csv_parser() -> None:
    from lpi.ingest.ifct_loader import parse_ifct_csv

    sample_csv = (
        '"Food Code; code","Food Name; name","Local Name; lang","Food Group; grup",'
        '"Energy; enerc","Protein; protcnt","Carbohydrate; choavldf","Free Sugars; fsugar",'
        '"Total Fat; fatce","Saturated Fatty acids; fasat","Trans Fatty acids; fatrn",'
        '"Dietary Fiber; fibtg","Sodium (Na); na"\n'
        '"A003","Bajra","E. Pearl millet; H. Bajra.","Cereals and Millets",'
        "1456,10.96,61.78,0.81,5.43,1.2,0,11.49,0.00411\n"
    )
    recs = parse_ifct_csv(sample_csv)
    assert len(recs) == 1
    assert recs[0].barcode == "IFCT-A003"
    assert recs[0].nutriments_per_100["fiber"].value == Decimal("11.49")
    assert recs[0].nutriments_per_100["sodium"].value == Decimal("4.11")
