"""Regression tests for the combined Phase A / Phase B QA report."""

from __future__ import annotations

import io
import subprocess
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from PIL import Image

from lpi.catalog.mongo_store import MongoCatalogStore
from lpi.catalog.store import CatalogStore, clear_runtime_caches, create_catalog_store
from lpi.health.alternatives import find_healthier_alternatives
from lpi.health.scorer import overlay_missing_sugar, score_product
from lpi.scanner.label_scanner import (
    extract_product_name_from_label_text,
    normalise_product_name,
    scan_image_bytes,
)
from lpi.schemas.common import NutrientValue, NutritionUnit, Provenance, VerifierType
from lpi.schemas.health import HealthVerdict, KidVerdict
from lpi.schemas.real import RealProductRecord

IST = timezone(timedelta(hours=5, minutes=30))


def _prov(source: str, barcode: str) -> Provenance:
    return Provenance(
        source=source,
        source_url=f"https://example.test/{barcode}",
        licence="test",
        retrieved_at=datetime.now(tz=IST),
        sha256="d" * 64,
        fields_verified=["added_sugars"],
        confidence=1.0,
        verifier=VerifierType.HUMAN,
    )


def _added_only() -> RealProductRecord:
    return RealProductRecord(
        barcode="8906069691949",
        product_name="Apple Drink",
        brands=["Orchard"],
        categories=["en:beverages"],
        serving_size_g=Decimal("30"),
        ingredients_text="Apple Juice, Sugar, Colour (INS 150d), Preservative (INS 211)",
        ins_codes=["INS 150d", "INS 211"],
        nutriments_per_100={
            "added_sugars": NutrientValue(value=Decimal("23.15"), unit=NutritionUnit.G),
        },
        provenance=_prov("openfoodfacts", "8906069691949"),
    )


def _ifct() -> RealProductRecord:
    return RealProductRecord(
        barcode="IFCT-A003",
        product_name="Bajra",
        brands=["ICMR-NIN IFCT 2017"],
        categories=["Atta, Grains & Staples", "Cereals and Millets"],
        serving_size_g=Decimal("100"),
        ingredients_text="Whole Indian food (Cereals and Millets)",
        nutriments_per_100={
            "protein": NutrientValue(value=Decimal("10.96"), unit=NutritionUnit.G),
            "total_sugars": NutrientValue(value=Decimal("0.81"), unit=NutritionUnit.G),
        },
        provenance=_prov("icmr-nin-ifct2017", "IFCT-A003"),
    )


def test_added_sugars_fill_teaspoons_and_who_percent() -> None:
    report = score_product(_added_only())
    assert report.sugar_basis == "added_sugars"
    assert report.teaspoons_sugar_per_100 == Decimal("5.8")
    assert report.teaspoons_sugar_per_serve == Decimal("1.7")
    assert report.daily_sugar_pct_adult == Decimal("27.8")
    assert report.daily_sugar_pct_kid == Decimal("34.8")
    assert any("added sugars" in item.note.lower() for item in report.traffic_lights)


def test_legacy_report_overlay_uses_added_sugars() -> None:
    record = _added_only()
    fresh = score_product(record)
    legacy = fresh.model_copy(
        update={
            "teaspoons_sugar_per_100": None,
            "teaspoons_sugar_per_serve": None,
            "daily_sugar_pct_adult": None,
            "daily_sugar_pct_kid": None,
            "sugar_basis": None,
        }
    )
    fixed = overlay_missing_sugar(record, legacy)
    assert fixed.teaspoons_sugar_per_100 == Decimal("5.8")
    assert fixed.sugar_basis == "added_sugars"


def test_empty_nutrition_is_ungraded(tmp_path: Path) -> None:
    record = _ifct().model_copy(update={"nutriments_per_100": {}, "nutriments_per_serve": {}})
    report = score_product(record)
    assert report.grade == "U"
    assert report.score == 0
    assert report.insufficient_data is True
    assert report.verdict == HealthVerdict.INSUFFICIENT_DATA
    assert report.kid_verdict == KidVerdict.INSUFFICIENT_DATA
    assert report.grade != "A"

    store = CatalogStore(db_path=tmp_path / "empty.db")
    store.upsert_product(record, source_kind="icmr_nin_ifct")
    loaded = store.get_product(record.barcode)
    assert loaded is not None
    assert loaded.report.grade == "U"


def test_source_stamp_follows_record_on_both_backends(tmp_path: Path) -> None:
    record = _ifct()
    sqlite_store = CatalogStore(db_path=tmp_path / "src.db")
    saved = sqlite_store.upsert_product(record, source_kind="openfoodfacts")
    assert saved.source_kind == "icmr_nin_ifct"
    loaded = sqlite_store.get_product(record.barcode)
    assert loaded is not None and loaded.source_kind == "icmr_nin_ifct"

    from tests.test_mongo_store import _FakeMongoCollection

    fake = _FakeMongoCollection()
    mongo = MongoCatalogStore(uri="mongodb://fake", collection=fake)
    mongo.upsert_product(record, source_kind="openfoodfacts")
    fake.docs[record.barcode].pop("source_kind", None)
    hydrated = mongo.get_product(record.barcode)
    assert hydrated is not None
    assert hydrated.source_kind == "icmr_nin_ifct"


def test_sugar_sort_matches_and_puts_unknowns_last(tmp_path: Path) -> None:
    low = _ifct().model_copy(
        update={
            "barcode": "LOW-1",
            "product_name": "Low Sugar Millet",
            "nutriments_per_100": {
                "total_sugars": NutrientValue(value=Decimal("1.0"), unit=NutritionUnit.G),
            },
        }
    )
    added = _added_only()
    unknown = _ifct().model_copy(
        update={
            "barcode": "UNK-1",
            "product_name": "Mystery Makhana",
            "provenance": _prov("openfoodfacts", "UNK-1"),
            "nutriments_per_100": {
                "protein": NutrientValue(value=Decimal("8"), unit=NutritionUnit.G),
            },
        }
    )
    sqlite_store = CatalogStore(db_path=tmp_path / "sort.db")
    sqlite_store.upsert_many([unknown, added, low], source_kind="openfoodfacts")
    # Legacy rows stored sugar_100g from total sugars only.
    with sqlite_store._connect() as conn:
        conn.execute(
            "UPDATE catalog_products SET sugar_100g = NULL WHERE barcode = ?", (added.barcode,)
        )

    from tests.test_mongo_store import _FakeMongoCollection

    fake = _FakeMongoCollection()
    mongo = MongoCatalogStore(uri="mongodb://fake", collection=fake)
    mongo.upsert_many([unknown, added, low], source_kind="openfoodfacts")
    fake.docs[added.barcode]["sugar_100g"] = None

    sqlite_items, _ = sqlite_store.search_products(sort_by="sugar_asc", limit=10)
    mongo_items, _ = mongo.search_products(sort_by="sugar_asc", limit=10)
    sqlite_order = [item.record.barcode for item in sqlite_items]
    mongo_order = [item.record.barcode for item in mongo_items]
    assert sqlite_order == mongo_order == ["LOW-1", added.barcode, "UNK-1"]
    desc_sqlite, _ = sqlite_store.search_products(sort_by="sugar_desc", limit=10)
    desc_mongo, _ = mongo.search_products(sort_by="sugar_desc", limit=10)
    assert [item.record.barcode for item in desc_sqlite] == [
        item.record.barcode for item in desc_mongo
    ]
    assert [item.record.barcode for item in desc_sqlite][-1] == "UNK-1"


def test_alternatives_prefer_same_category_on_both_backends(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("lpi.catalog.store.ALTERNATIVE_POOL", 1)
    monkeypatch.setattr("lpi.catalog.mongo_store.ALTERNATIVE_POOL", 1)
    target = RealProductRecord(
        barcode="CHIP-0",
        product_name="Masala Potato Chips",
        brands=["Sample"],
        serving_size_g=Decimal("30"),
        ingredients_text="Potato, Palm Oil, Sugar, Antioxidant (INS 319)",
        ins_codes=["INS 319"],
        nutriments_per_100={
            "total_sugars": NutrientValue(value=Decimal("4.5"), unit=NutritionUnit.G),
            "sat_fat": NutrientValue(value=Decimal("15"), unit=NutritionUnit.G),
            "sodium": NutrientValue(value=Decimal("800"), unit=NutritionUnit.MG),
        },
        provenance=_prov("openfoodfacts", "CHIP-0"),
    )
    chip = RealProductRecord(
        barcode="CHIP-1",
        product_name="Roasted Millet Chips",
        brands=["Clean"],
        serving_size_g=Decimal("30"),
        ingredients_text="Finger Millet, Rock Salt",
        nutriments_per_100={
            "total_sugars": NutrientValue(value=Decimal("1.0"), unit=NutritionUnit.G),
            "protein": NutrientValue(value=Decimal("12"), unit=NutritionUnit.G),
            "fiber": NutrientValue(value=Decimal("8"), unit=NutritionUnit.G),
            "sodium": NutrientValue(value=Decimal("40"), unit=NutritionUnit.MG),
        },
        provenance=_prov("openfoodfacts", "CHIP-1"),
    )
    leaf = RealProductRecord(
        barcode="LEAF-1",
        product_name="Agathi Leaves",
        brands=["ICMR-NIN IFCT 2017"],
        categories=["Fresh Produce & Whole Foods"],
        serving_size_g=Decimal("100"),
        ingredients_text="Whole Indian food (Green Leafy Vegetables)",
        nutriments_per_100={
            "total_sugars": NutrientValue(value=Decimal("0.2"), unit=NutritionUnit.G),
            "protein": NutrientValue(value=Decimal("8"), unit=NutritionUnit.G),
            "fiber": NutrientValue(value=Decimal("6"), unit=NutritionUnit.G),
            "sodium": NutrientValue(value=Decimal("20"), unit=NutritionUnit.MG),
        },
        provenance=_prov("icmr-nin-ifct2017", "LEAF-1"),
    )
    sqlite_store = CatalogStore(db_path=tmp_path / "alt.db")
    sqlite_store.upsert_many([target, chip, leaf])
    from tests.test_mongo_store import _FakeMongoCollection

    fake = _FakeMongoCollection()
    mongo = MongoCatalogStore(uri="mongodb://fake", collection=fake)
    mongo.upsert_many([target, chip, leaf])
    sqlite_alt = [
        item.barcode
        for item in sqlite_store.get_alternatives_for(sqlite_store.get_product("CHIP-0"))  # type: ignore[arg-type]
        if item.barcode
    ]
    mongo_item = mongo.get_product("CHIP-0")
    assert mongo_item is not None
    mongo_alt = [item.barcode for item in mongo.get_alternatives_for(mongo_item) if item.barcode]
    assert sqlite_alt == mongo_alt == ["CHIP-1"]
    # Ranker itself is deterministic for a fixed candidate list.
    target_item = sqlite_store.get_product("CHIP-0")
    assert target_item is not None
    again = find_healthier_alternatives(
        target_item.record,
        target_item.report,
        [
            (chip, score_product(chip)),
            (leaf, score_product(leaf)),
        ],
        limit=1,
    )
    assert again[0].barcode == "CHIP-1"


def test_product_name_normalisation_and_ocr_extraction(tmp_path: Path, monkeypatch) -> None:
    assert normalise_product_name("MASALA POTATO CHIPS") == "Masala Potato Chips"
    assert normalise_product_name("Masala Potato Chips") == "Masala Potato Chips"
    text = (
        "MASALA POTATO CHIPS\n"
        "Ingredients: Potato 58%, Palmolein Oil, Maltodextrin, Sugar, INS 319\n"
        "Energy 536 kcal\nTotal Sugars 4.5 g\n"
    )
    assert extract_product_name_from_label_text(text) == "MASALA POTATO CHIPS"
    monkeypatch.setattr(
        "lpi.scanner.label_scanner._try_gemini_ocr", lambda _image, _mime="image/jpeg": None
    )
    monkeypatch.setattr("lpi.scanner.label_scanner.extract_text_from_image", lambda _path: text)
    image = Image.new("RGB", (40, 20), "white")
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    scanned = scan_image_bytes(buf.getvalue(), temp_dir=tmp_path / "scans")
    assert scanned.product_name == "Masala Potato Chips"
    assert scanned.report.consumer_category == "Chips & Namkeen"


def test_unreachable_mongo_falls_back_to_sqlite(tmp_path: Path, monkeypatch) -> None:
    from pymongo.errors import ConfigurationError

    monkeypatch.setenv("MONGODB_URI", "mongodb+srv://user:pass@cluster.example.mongodb.net/lpi")
    monkeypatch.delenv("VERCEL", raising=False)

    def boom(*_args: object, **_kwargs: object) -> None:
        raise ConfigurationError("DNS response does not contain an answer")

    monkeypatch.setattr("lpi.catalog.mongo_store.MongoClient", boom)
    clear_runtime_caches()
    db_path = tmp_path / "fallback.db"
    CatalogStore(db_path=db_path).upsert_product(_added_only())
    try:
        store = create_catalog_store(db_path=db_path)
        assert isinstance(store, CatalogStore)
        from lpi.catalog.store import storage_backend_status

        status = storage_backend_status()
        assert status["kind"] == "sqlite_fallback"
        assert "unreachable" in status["label"].lower()
        assert "Atlas" in status["warning"]
        # A second call must not construct another client.
        again = create_catalog_store(db_path=tmp_path / "fallback.db")
        assert again is store
    finally:
        clear_runtime_caches()


def test_env_example_is_not_gitignored() -> None:
    ignored = subprocess.run(
        ["git", "check-ignore", ".env.example"],
        capture_output=True,
        text=True,
        check=False,
    )
    secret = subprocess.run(
        ["git", "check-ignore", ".env"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ignored.returncode != 0
    assert secret.returncode == 0
