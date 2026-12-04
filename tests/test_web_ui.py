"""FastAPI Consumer Web UI route and E2E workflow tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from lpi.catalog.store import CatalogStore
from lpi.schemas.common import NutrientValue, NutritionUnit, Provenance, VerifierType
from lpi.schemas.real import RealProductRecord
from web import app as web_app_module

IST = timezone(timedelta(hours=5, minutes=30))


def _seed_tmp_store(db_path: Path) -> None:
    store = CatalogStore(db_path=db_path)
    prov = Provenance(
        source="openfoodfacts",
        source_url="https://world.openfoodfacts.org/product/8900000000001",
        licence="ODbL-1.0",
        retrieved_at=datetime.now(tz=IST),
        sha256="b" * 64,
        fields_verified=["total_sugars"],
        confidence=1.0,
        verifier=VerifierType.HUMAN,
    )
    items = [
        RealProductRecord(
            barcode="8900000000001",
            product_name="Healthy Roasted Makhana",
            brands=["DesiHarvest"],
            categories=["en:snacks"],
            serving_size_g=Decimal("25"),
            ingredients_text="Popped Lotus Seeds (Makhana) (94%), Ghee, Rock Salt",
            nutriments_per_100={
                "total_sugars": NutrientValue(value=Decimal("0.5"), unit=NutritionUnit.G),
                "sat_fat": NutrientValue(value=Decimal("1.1"), unit=NutritionUnit.G),
                "sodium": NutrientValue(value=Decimal("120"), unit=NutritionUnit.MG),
                "protein": NutrientValue(value=Decimal("10.0"), unit=NutritionUnit.G),
            },
            provenance=prov,
        ),
        RealProductRecord(
            barcode="8900000000002",
            product_name="Sugar Bomb Cream Biscuits",
            brands=["SweetPack"],
            categories=["en:biscuits"],
            serving_size_g=Decimal("30"),
            ingredients_text="Refined Wheat Flour (Maida), Sugar, Palmolein Oil, Colour (INS 102)",
            ins_codes=["INS 102"],
            nutriments_per_100={
                "total_sugars": NutrientValue(value=Decimal("30.0"), unit=NutritionUnit.G),
                "sat_fat": NutrientValue(value=Decimal("10.5"), unit=NutritionUnit.G),
                "sodium": NutrientValue(value=Decimal("390"), unit=NutritionUnit.MG),
            },
            provenance=prov,
        ),
    ]
    store.upsert_many(items)


def test_consumer_ui_routes_filters_scan_compare_and_contribute(
    tmp_path: Path, monkeypatch
) -> None:
    tmp_db = tmp_path / "products.db"
    _seed_tmp_store(tmp_db)
    monkeypatch.setattr(web_app_module, "DEFAULT_DB_PATH", tmp_db)
    monkeypatch.setattr(web_app_module, "SCANS_DIR", tmp_path / "scans")
    monkeypatch.setenv("MONGODB_URI", "")

    client = TestClient(web_app_module.create_app())

    # 1. Discover DB + filters + SVG thumbs
    for route in (
        "/",
        "/?q=Makhana",
        "/?kid_safe=1&no_palm_oil=1&low_sugar=1&no_red_additives=1",
        "/?verdict=limit_unhealthy",
        "/product/8900000000002",
        "/compare?left=8900000000001&right=8900000000002",
        "/additives?q=Tartrazine",
        "/contribute",
        "/scan",
        "/favicon.ico",
        "/thumb-placeholder?grade=A&cat=Snacks&score=92",
    ):
        resp = client.get(route)
        assert resp.status_code == 200, f"Failed GET {route}"

    # 2. Scan label text + persist into SQLite catalog
    scan_resp = client.post(
        "/scan",
        data={
            "product_name": "Pasted Ragi Oats Mix",
            "brands_text": "HomeClean",
            "ingredients_text": "Whole Finger Millet (Ragi), Rolled Oats, Rock Salt",
            "serving_size_g": "40",
            "total_sugars_g": "2.0",
            "sodium_mg": "90",
            "protein_g": "11.0",
            "save_to_db": "1",
        },
    )
    assert scan_resp.status_code == 200
    assert "Pasted Ragi Oats Mix" in scan_resp.text
    assert "Saved to Database" in scan_resp.text

    # 3. Contribute manual product
    manual_resp = client.post(
        "/contribute/manual",
        data={
            "barcode": "8900000000099",
            "product_name": "Cold Pressed Peanut Butter",
            "brands_text": "PureNut",
            "serving_size_g": "32",
            "ingredients_text": "Roasted Peanuts (100%)",
            "total_sugars_g": "3.0",
            "protein_g": "28.0",
        },
    )
    assert manual_resp.status_code == 200
    assert "Cold Pressed Peanut Butter" in manual_resp.text

    detail = client.get("/product/8900000000099")
    assert detail.status_code == 200
    assert "PureNut" in detail.text

    bomb = client.get("/product/8900000000002")
    assert bomb.status_code == 200
    assert "What to Watch Out For (" in bomb.text
    assert "Healthy Choice" not in bomb.text or "Limit" in bomb.text

    scan_page = client.get("/scan")
    inter_font = Path(__file__).resolve().parents[1] / "web" / "static" / "fonts" / "Inter.ttf"
    if inter_font.is_file():
        assert "/static/fonts/Inter.ttf" in scan_page.text
        assert client.get("/static/fonts/Inter.ttf").status_code == 200
    else:
        assert "/static/fonts/Inter.ttf" not in scan_page.text
    assert "Kid-Friendly" in scan_resp.text or "Healthy Choice" in scan_resp.text
    assert "Verdict:" in scan_resp.text

    compare = client.get("/compare")
    assert compare.status_code == 200
    assert compare.text.count('value="8900000000001"') == 2
    assert compare.text.count('value="8900000000002"') == 2
    assert compare.text.count("<option") == 8

    robots = client.get("/robots.txt")
    assert robots.status_code == 200
    assert "User-agent: *" in robots.text
    assert "Sitemap:" in robots.text
    sitemap = client.get("/sitemap.xml")
    assert sitemap.status_code == 200
    assert "<urlset" in sitemap.text
    assert "/product/8900000000001" in sitemap.text
    assert client.head("/").status_code == 200
    css = client.get("/static/styles.css")
    assert css.status_code == 200
    assert "max-age=86400" in css.headers.get("cache-control", "")


def test_vercel_serverless_entrypoint(tmp_path: Path, monkeypatch) -> None:
    import api.index as vercel_entry

    tmp_db = tmp_path / "src_products.db"
    _seed_tmp_store(tmp_db)
    monkeypatch.setattr(web_app_module, "DEFAULT_DB_PATH", tmp_db)
    monkeypatch.setenv("MONGODB_URI", "")
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("TEMP", str(tmp_path))
    monkeypatch.setenv("TMP", str(tmp_path))

    client = TestClient(vercel_entry.app)
    assert client.get("/").status_code == 200
    assert client.get("/scan").status_code == 200
    assert client.get("/additives").status_code == 200


def test_added_sugar_product_shows_sugar_check_and_watch_count(tmp_path: Path, monkeypatch) -> None:
    from lpi.catalog.store import reset_catalog_store_cache

    reset_catalog_store_cache()
    monkeypatch.delenv("VERCEL", raising=False)
    db = tmp_path / "added.db"
    store = CatalogStore(db_path=db)
    prov = Provenance(
        source="openfoodfacts",
        source_url="https://world.openfoodfacts.org/product/8906069691949",
        licence="ODbL-1.0",
        retrieved_at=datetime.now(tz=IST),
        sha256="e" * 64,
        fields_verified=["added_sugars"],
        confidence=1.0,
        verifier=VerifierType.HUMAN,
    )
    store.upsert_product(
        RealProductRecord(
            barcode="8906069691949",
            product_name="Apple Drink",
            brands=["Sample"],
            categories=["en:beverages"],
            serving_size_g=Decimal("30"),
            ingredients_text="Apple Juice, Sugar, Preservative (INS 211), Colour (INS 150d)",
            ins_codes=["INS 211", "INS 150d"],
            nutriments_per_100={
                "added_sugars": NutrientValue(value=Decimal("23.15"), unit=NutritionUnit.G),
            },
            provenance=prov,
        ),
        source_kind="openfoodfacts",
    )
    monkeypatch.setattr(web_app_module, "DEFAULT_DB_PATH", db)
    monkeypatch.setenv("MONGODB_URI", "")
    client = TestClient(web_app_module.create_app())
    page = client.get("/product/8906069691949")
    assert page.status_code == 200
    assert "Sugar check" in page.text
    assert "teaspoons" in page.text
    assert "What to Watch Out For (1)" not in page.text or "Kid Alert" in page.text
    assert page.text.count("What to Watch Out For") == 1
    compare = client.get("/compare?left=8906069691949&right=8906069691949")
    assert "— tsp" not in compare.text
    assert "tsp" in compare.text
