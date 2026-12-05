"""FastAPI Consumer Web UI route and E2E workflow tests."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from lpi.catalog.store import CatalogStore, clear_runtime_caches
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
    assert "Saved to the shared catalogue" in scan_resp.text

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


def test_web_routes_cover_qa_ui_bugs(tmp_path: Path, monkeypatch) -> None:
    from tests.test_qa_fixes import _added_only, _ifct, _prov

    db_path = tmp_path / "web.db"
    store = CatalogStore(db_path=db_path)
    unhealthy = RealProductRecord(
        barcode="8900000000002",
        product_name="Sugar Bomb Cream Biscuits",
        brands=["SweetPack"],
        categories=["en:biscuits"],
        serving_size_g=Decimal("30"),
        ingredients_text="Refined Wheat Flour (Maida), Sugar, Palmolein Oil, Colour (INS 102)",
        ins_codes=["INS 102"],
        nutriments_per_100={
            "total_sugars": NutrientValue(value=Decimal("30"), unit=NutritionUnit.G),
            "sat_fat": NutrientValue(value=Decimal("10"), unit=NutritionUnit.G),
            "sodium": NutrientValue(value=Decimal("390"), unit=NutritionUnit.MG),
        },
        provenance=_prov("openfoodfacts", "8900000000002"),
    )
    healthy = _ifct().model_copy(
        update={"barcode": "IFCT-A100", "product_name": "Test Bajra Grain"}
    )
    added = _added_only()
    extra = [
        healthy.model_copy(update={"barcode": f"IFCT-X{i:03d}", "product_name": f"Millet {i}"})
        for i in range(4)
    ]
    store.upsert_many([unhealthy, healthy, added, *extra])
    with store._connect() as conn:
        raw = conn.execute(
            "SELECT report_json FROM catalog_products WHERE barcode = ?", (added.barcode,)
        ).fetchone()
        report = json.loads(raw["report_json"])
        for key in (
            "teaspoons_sugar_per_100",
            "teaspoons_sugar_per_serve",
            "daily_sugar_pct_adult",
            "daily_sugar_pct_kid",
            "sugar_basis",
        ):
            report[key] = None
        conn.execute(
            "UPDATE catalog_products SET report_json = ?, sugar_100g = NULL WHERE barcode = ?",
            (json.dumps(report), added.barcode),
        )
    monkeypatch.setattr(web_app_module, "DEFAULT_DB_PATH", db_path)
    monkeypatch.setenv("MONGODB_URI", "")
    monkeypatch.delenv("VERCEL", raising=False)
    clear_runtime_caches()
    client = TestClient(web_app_module.create_app())

    home = client.get("/?q=Test+Bajra")
    assert home.status_code == 200
    assert "ICMR-NIN IFCT" in home.text
    assert "OFF VERIFIED" not in home.text

    detail = client.get(f"/product/{unhealthy.barcode}")
    item = store.get_product(unhealthy.barcode)
    assert item is not None
    watch_n = len(item.report.red_flags) + len(item.report.kid_warnings)
    assert watch_n > len(item.report.red_flags)
    assert f"What to Watch Out For ({watch_n})" in detail.text

    apple = client.get(f"/product/{added.barcode}")
    assert "5.8" in apple.text
    assert "using added sugars" in apple.text
    compared = client.get(f"/compare?left={healthy.barcode}&right={added.barcode}")
    assert compared.status_code == 200
    assert "5.8" in compared.text
    assert "— tsp" not in compared.text
    assert "Sodium" in compared.text
    assert healthy.barcode in compared.text
    assert added.barcode in compared.text
    assert "IFCT-X000" not in compared.text
    assert "<select" not in compared.text
    suggest = client.get("/api/suggest?q=IFCT-X000")
    assert suggest.status_code == 200
    assert any(row["barcode"] == "IFCT-X000" for row in suggest.json()["results"])

    scan = client.post(
        "/scan",
        data={
            "product_name": "Pasted Ragi Oats Mix",
            "brands_text": "HomeClean",
            "ingredients_text": "Whole Finger Millet (Ragi), Rolled Oats, Rock Salt",
            "serving_size_g": "40",
            "total_sugars_g": "2.0",
            "sodium_mg": "90",
            "protein_g": "11.0",
        },
    )
    assert "Healthy Choice" in scan.text
    assert "Kid-Friendly" in scan.text

    assert client.head("/").status_code == 200
    robots = client.get("/robots.txt")
    assert robots.status_code == 200
    assert "Sitemap:" in robots.text
    sitemap = client.get("/sitemap.xml")
    assert sitemap.status_code == 200
    assert "/scan" in sitemap.text
    assert unhealthy.barcode in sitemap.text
    css = client.get("/static/styles.css")
    assert "max-age=86400" in css.headers.get("cache-control", "")
    page = client.get("/scan")
    fonts = Path("web/static/fonts")
    for name in ("Inter.ttf", "JetBrainsMono.ttf", "Kalam-Regular.ttf"):
        linked = f"/static/fonts/{name}" in page.text
        assert linked is (fonts / name).is_file()
