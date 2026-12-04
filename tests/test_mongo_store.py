"""Offline parity tests for MongoCatalogStore and SQLite/Mongo store routing."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from lpi.catalog.mongo_store import MongoCatalogStore
from lpi.catalog.store import CatalogStore, create_catalog_store, storage_backend_status
from lpi.schemas.common import NutrientValue, NutritionUnit, Provenance, VerifierType
from lpi.schemas.real import RealProductRecord

IST = timezone(timedelta(hours=5, minutes=30))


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
        self, filt: dict[str, Any] | None = None, _proj: dict[str, Any] | None = None
    ) -> _FakeCursor:
        matched = [dict(d) for d in self.docs.values() if self._matches(d, filt or {})]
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

    def _eval(self, expr: Any, doc: dict[str, Any]) -> Any:
        if isinstance(expr, dict) and "$ifNull" in expr:
            field_ref, fallback = expr["$ifNull"]
            key = field_ref[1:] if isinstance(field_ref, str) and field_ref.startswith("$") else ""
            val = doc.get(key)
            return fallback if val is None else val
        if isinstance(expr, dict) and "$cond" in expr:
            cond, yes, no = expr["$cond"]
            if isinstance(cond, dict) and "$eq" in cond:
                left, right = cond["$eq"]
                left_val = (
                    doc.get(left[1:]) if isinstance(left, str) and left.startswith("$") else left
                )
                return yes if left_val == right else no
        return expr

    def _aggregate_pipeline(self, pipeline: list[dict[str, Any]]) -> list[dict[str, Any]]:
        docs = [dict(d) for d in self.docs.values()]
        for stage in pipeline:
            if "$match" in stage:
                docs = [d for d in docs if self._matches(d, stage["$match"])]
            elif "$addFields" in stage:
                for doc in docs:
                    for field, expr in stage["$addFields"].items():
                        doc[field] = self._eval(expr, doc)
            elif "$sort" in stage:
                for field, direction in reversed(list(stage["$sort"].items())):
                    docs.sort(
                        key=lambda d, f=field: (d.get(f) is None, d.get(f)),
                        reverse=direction < 0,
                    )
            elif "$skip" in stage:
                docs = docs[int(stage["$skip"]) :]
            elif "$limit" in stage:
                docs = docs[: int(stage["$limit"])]
        return docs

    def aggregate(self, pipeline: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if pipeline and "$group" not in pipeline[0]:
            return self._aggregate_pipeline(pipeline)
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
    monkeypatch.setenv("MONGODB_URI", "")
    assert storage_backend_status()["kind"] in ("sqlite_local", "sqlite_tmp")
    local_store = create_catalog_store(db_path=sqlite_db)
    assert isinstance(local_store, CatalogStore)

    monkeypatch.setenv("MONGODB_URI", "mongodb+srv://user:pass@cluster.mongodb.net/lpi")
    status = storage_backend_status()
    assert status["kind"] == "mongodb"


def _bare(barcode: str, name: str, **nutrients: str) -> RealProductRecord:
    nutriments = {
        key: NutrientValue(
            value=Decimal(value),
            unit=NutritionUnit.MG if key == "sodium" else NutritionUnit.G,
        )
        for key, value in nutrients.items()
    }
    source = "icmr-nin-ifct2017" if barcode.startswith("IFCT-") else "openfoodfacts"
    return RealProductRecord(
        barcode=barcode,
        product_name=name,
        brands=["ICMR-NIN IFCT 2017"] if barcode.startswith("IFCT-") else ["TestBrand"],
        categories=["Cereals and Millets"] if barcode.startswith("IFCT-") else ["en:snacks"],
        serving_size_g=Decimal("30"),
        ingredients_text="Whole Indian food (Cereals)" if barcode.startswith("IFCT-") else name,
        nutriments_per_100=nutriments,
        provenance=Provenance(
            source=source,
            source_url="https://github.com/nodef/ifct2017"
            if barcode.startswith("IFCT-")
            else f"https://world.openfoodfacts.org/product/{barcode}",
            licence="MIT / ICMR-NIN IFCT 2017" if barcode.startswith("IFCT-") else "ODbL-1.0",
            retrieved_at=datetime.now(tz=IST),
            sha256="d" * 64,
            fields_verified=list(nutriments),
            confidence=1.0,
            verifier=VerifierType.SOURCE_STRUCTURED
            if barcode.startswith("IFCT-")
            else VerifierType.HUMAN,
        ),
    )


def test_source_stamp_and_sugar_sort_match_across_backends(tmp_path: Path) -> None:
    from lpi.catalog.common import build_catalog_doc

    sweet = _bare("8901", "Sweet Snack", total_sugars="20", protein="4")
    mild = _bare("8902", "Mild Snack", total_sugars="1", protein="4")
    unknown = _bare("8903", "Mystery Snack", protein="6", sodium="80")
    ifct = _bare("IFCT-A003", "Bajra", total_sugars="0.8", protein="11")

    sqlite_db = tmp_path / "parity.db"
    sq = CatalogStore(db_path=sqlite_db)
    assert sq.upsert_product(ifct, source_kind="icmr_nin_ifct").source_kind == "icmr_nin_ifct"
    sq.upsert_many([sweet, mild, unknown], source_kind="openfoodfacts")

    fake_col = _FakeMongoCollection()
    mg = MongoCatalogStore(uri="mongodb://fake", collection=fake_col)
    wrong = build_catalog_doc(ifct, "openfoodfacts")
    fake_col.docs[ifct.barcode] = wrong
    for rec in (sweet, mild, unknown):
        mg.upsert_product(rec, source_kind="openfoodfacts")

    assert mg.get_product("IFCT-A003") is not None
    assert mg.get_product("IFCT-A003").source_kind == "icmr_nin_ifct"
    assert sq.get_product("IFCT-A003").source_kind == mg.get_product("IFCT-A003").source_kind

    for sort_by in ("sugar_asc", "sugar_desc", "score_desc", "score_asc", "name_asc"):
        sq_items, sq_total = sq.search_products(sort_by=sort_by, limit=10)
        mg_items, mg_total = mg.search_products(sort_by=sort_by, limit=10)
        assert sq_total == mg_total == 4
        assert [it.record.barcode for it in sq_items] == [it.record.barcode for it in mg_items]

    sq_sugar, _ = sq.search_products(sort_by="sugar_asc", limit=10)
    assert [it.record.barcode for it in sq_sugar] == ["IFCT-A003", "8902", "8901", "8903"]
    sq_desc, _ = sq.search_products(sort_by="sugar_desc", limit=10)
    assert sq_desc[-1].record.barcode == "8903"
    assert sq_desc[0].record.barcode == "8901"

    sq_alts = [s.barcode for s in sq.get_alternatives_for(sq.get_product("8901"), limit=4)]
    mg_alts = [s.barcode for s in mg.get_alternatives_for(mg.get_product("8901"), limit=4)]
    assert sq_alts == mg_alts
    assert len(sq.list_picker_options()) == len(mg.list_picker_options()) == 4


def test_mongo_uri_unreachable_falls_back_to_sqlite(tmp_path: Path, monkeypatch) -> None:
    from pymongo.errors import ConfigurationError

    from lpi.catalog.store import reset_catalog_store_cache

    reset_catalog_store_cache()
    monkeypatch.delenv("VERCEL", raising=False)
    sqlite_db = tmp_path / "fallback.db"
    CatalogStore(db_path=sqlite_db).upsert_product(
        _bare("8909", "Fallback Makhana", total_sugars="1", protein="8"),
        source_kind="openfoodfacts",
    )

    class _Boom:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            raise ConfigurationError("DNS response does not contain an answer")

    monkeypatch.setenv("MONGODB_URI", "mongodb+srv://user:pass@cluster.mongodb.net/lpi")
    monkeypatch.setattr("lpi.catalog.store.MongoCatalogStore", _Boom)
    try:
        store = create_catalog_store(db_path=sqlite_db)
        assert isinstance(store, CatalogStore)
        assert store.get_product("8909") is not None
        status = storage_backend_status()
        assert status["warning"] is True
        assert status["kind"] == "sqlite_fallback"
        assert "unreachable" in status["label"].lower()
    finally:
        reset_catalog_store_cache()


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
