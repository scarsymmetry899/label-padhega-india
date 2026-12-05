"""CSV provenance, stable ids, category words, and a dry-run of the staging file."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from pathlib import Path

from lpi.catalog.bulk_import import merge_product_records, run_import
from lpi.catalog.common import source_badge_label
from lpi.catalog.csv_import import parse_csv_import, stable_barcode
from lpi.catalog.store import CatalogStore
from lpi.health.scorer import infer_consumer_category
from lpi.schemas.common import NutrientValue, NutritionUnit, Provenance, VerifierType
from lpi.schemas.real import RealProductRecord
from tests.test_web_ui import IST, _seed_tmp_store

_STAGING = Path(
    "/home/ubuntu/.cursor/projects/agent-repos-label-padhega-india/uploads/staging_merged_dbee.csv"
)


def _prov() -> Provenance:
    return Provenance(
        source="openfoodfacts",
        source_url="https://world.openfoodfacts.org/product/8901",
        licence="ODbL-1.0",
        retrieved_at=datetime(2026, 1, 1, tzinfo=IST),
        sha256="a" * 64,
        fields_verified=["total_sugars"],
        confidence=1.0,
        verifier=VerifierType.SOURCE_STRUCTURED,
    )


def test_provenance_columns_and_fallback() -> None:
    text = (
        "barcode,product_name,brands,ingredients_text,source,source_url,licence,"
        "attribution,fetched_at,verifier\n"
        "8901,Chana,Brand,Dal,openfoodfacts,https://world.openfoodfacts.org/product/8901,"
        "ODbL 1.0,Data from Open Food Facts,2026-12-05T12:00:18+05:30,source-structured\n"
        "8902,Home Mix,Kitchen,Oats,,,,,,\n"
    )
    parsed = parse_csv_import(text)
    assert not parsed.errors
    off, home = parsed.records
    assert off.provenance.source == "openfoodfacts"
    assert off.provenance.licence == "ODbL 1.0"
    assert off.provenance.verifier.value == "source-structured"
    assert off.image_attribution == "Data from Open Food Facts"
    assert home.provenance.source == "csv_import"
    assert home.provenance.licence == "User-verified / CSV import"
    assert home.provenance.verifier.value == "human"
    assert home.provenance.source_url.endswith("/8902")
    assert source_badge_label("openfoodfacts", off.provenance.source) == "Open Food Facts"


def test_stable_barcode_ignores_row_order() -> None:
    row = ",Pickle,Patanjali,,Bamboo shoot\n"
    header = "barcode,product_name,brands,pack_size,ingredients_text\n"
    first = parse_csv_import(header + row + "8909,Other,X,,Salt\n")
    second = parse_csv_import(header + "8909,Other,X,,Salt\n" + row)
    assert first.records[0].barcode == second.records[1].barcode
    assert first.records[0].barcode == stable_barcode("Patanjali", "Pickle", "")
    assert first.records[0].barcode.startswith("BRD-")


def test_bad_row_does_not_abort_and_ins_formats() -> None:
    text = (
        "barcode,product_name,brands,serving_size_g,ingredients_text,ins_codes\n"
        "8901,Good Biscuit,Brand,30,Wheat,INS 211\n"
        "8902,Bad Serve,Brand,0,Sugar,E322\n"
        '8903,Codes,Brand,20,Flour,"e330, INS-150d, E211"\n'
    )
    parsed = parse_csv_import(text)
    assert len(parsed.records) == 2
    assert len(parsed.errors) == 1
    assert "serving size" in parsed.errors[0]
    assert "INS 211" in parsed.records[0].ins_codes
    codes = set(parsed.records[1].ins_codes)
    assert "INS 330" in codes
    assert "INS 150d" in codes
    assert "INS 211" in codes


def test_chocolate_is_not_a_cola_drink() -> None:
    choc = RealProductRecord(
        barcode="8900000001111",
        product_name="Dark Chocolate",
        brands=["Cocoa"],
        ingredients_text="Cocoa, sugar",
        provenance=_prov(),
    )
    cola = choc.model_copy(update={"product_name": "Diet Cola", "barcode": "8900000002222"})
    category, beverage = infer_consumer_category(choc)
    assert category == "Chocolates & Sweets"
    assert beverage is False
    drink, is_drink = infer_consumer_category(cola)
    assert drink == "Juices & Beverages"
    assert is_drink is True
    chips = choc.model_copy(
        update={"product_name": "Masala Potato Chips", "barcode": "8900000003333"}
    )
    assert infer_consumer_category(chips)[0] == "Chips & Namkeen"


def test_merge_keeps_existing_sodium_and_dry_run_slice(tmp_path: Path) -> None:
    store = CatalogStore(db_path=tmp_path / "products.db")
    _seed_tmp_store(store.db_path)
    existing = store.get_product("8900000000001")
    assert existing is not None
    incoming = existing.record.model_copy(
        update={
            "ingredients_text": None,
            "nutriments_per_100": {
                "protein": NutrientValue(value=Decimal("12"), unit=NutritionUnit.G)
            },
        }
    )
    merged = merge_product_records(existing.record, incoming)
    assert merged.ingredients_text == existing.record.ingredients_text
    assert "sodium" in merged.nutriments_per_100
    assert merged.nutriments_per_100["protein"].value == Decimal("12")

    header = _STAGING.read_text(encoding="utf-8").splitlines()[0]
    body = _STAGING.read_text(encoding="utf-8").splitlines()[1:41]
    slice_text = header + "\n" + "\n".join(body) + "\n"
    summary = run_import(slice_text, store, dry_run=True, target="sqlite")
    assert summary.dry_run is True
    assert summary.backup_path == ""
    assert summary.new + summary.updated == 40
    assert store.count() == 2
    again = run_import(
        slice_text,
        store,
        batch=10,
        dry_run=False,
        backup_dir=tmp_path,
        target="sqlite",
    )
    assert again.new + again.updated == 40
    assert store.count() == 2 + again.new
    assert Path(again.backup_path).is_file()
    second = run_import(slice_text, store, dry_run=True, target="sqlite")
    assert second.new == 0
    assert second.updated == 40
