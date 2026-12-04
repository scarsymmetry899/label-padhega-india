"""Tests for deterministic health scoring, INS additives, SQLite catalog, and label scanner."""

from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from PIL import Image, ImageDraw

from lpi.catalog.store import CatalogStore
from lpi.health import (
    decode_additive,
    find_healthier_alternatives,
    parse_ingredients_insights,
    score_product,
    search_additives,
)
from lpi.scanner import scan_image_bytes, scan_manual_or_text
from lpi.schemas.common import NutrientValue, NutritionUnit, Provenance, VerifierType
from lpi.schemas.health import HealthVerdict, KidVerdict, TrafficLight
from lpi.schemas.real import RealProductRecord

IST = timezone(timedelta(hours=5, minutes=30))


def _prov(code: str) -> Provenance:
    return Provenance(
        source="openfoodfacts",
        source_url=f"https://world.openfoodfacts.org/product/{code}",
        licence="ODbL-1.0",
        retrieved_at=datetime.now(tz=IST),
        sha256="a" * 64,
        fields_verified=["total_sugars", "sodium"],
        confidence=1.0,
        verifier=VerifierType.HUMAN,
    )


def _sample_unhealthy() -> RealProductRecord:
    return RealProductRecord(
        barcode="8900001111111",
        product_name="Choco Cream Biscuits",
        brands=["TestSnacks"],
        categories=["en:biscuits"],
        countries_tags=["en:india"],
        serving_size_text="30 g",
        serving_size_g=Decimal("30"),
        ingredients_text=(
            "Refined Wheat Flour (Maida) (52%), Sugar, Palmolein Oil, Liquid Glucose, "
            "Colour (INS 102), Antioxidant (INS 319), Artificial Flavouring Substances"
        ),
        ins_codes=["INS 102", "INS 319"],
        nutriments_per_100={
            "energy_kcal": NutrientValue(value=Decimal("490"), unit=NutritionUnit.KCAL),
            "protein": NutrientValue(value=Decimal("5.5"), unit=NutritionUnit.G),
            "total_sugars": NutrientValue(value=Decimal("32.0"), unit=NutritionUnit.G),
            "sat_fat": NutrientValue(value=Decimal("11.2"), unit=NutritionUnit.G),
            "sodium": NutrientValue(value=Decimal("410"), unit=NutritionUnit.MG),
        },
        provenance=_prov("8900001111111"),
    )


def _sample_healthy() -> RealProductRecord:
    return RealProductRecord(
        barcode="8900002222222",
        product_name="Organic Ragi & Makhana Bites",
        brands=["CleanBharat"],
        categories=["en:biscuits", "en:snacks"],
        countries_tags=["en:india"],
        serving_size_text="30 g",
        serving_size_g=Decimal("30"),
        ingredients_text=(
            "Organic Finger Millet (Ragi) (65%), Popped Makhana (25%), "
            "Cold-Pressed Groundnut Oil, Rock Salt, Turmeric (INS 100)"
        ),
        ins_codes=["INS 100"],
        nutriments_per_100={
            "energy_kcal": NutrientValue(value=Decimal("360"), unit=NutritionUnit.KCAL),
            "protein": NutrientValue(value=Decimal("11.5"), unit=NutritionUnit.G),
            "fiber": NutrientValue(value=Decimal("8.2"), unit=NutritionUnit.G),
            "total_sugars": NutrientValue(value=Decimal("1.5"), unit=NutritionUnit.G),
            "sat_fat": NutrientValue(value=Decimal("1.0"), unit=NutritionUnit.G),
            "sodium": NutrientValue(value=Decimal("110"), unit=NutritionUnit.MG),
        },
        provenance=_prov("8900002222222"),
    )


def test_additive_encyclopedia_and_search() -> None:
    tartrazine = decode_additive("e102")
    assert tartrazine.code == "INS 102"
    assert tartrazine.risk_tier == TrafficLight.RED
    assert tartrazine.kid_safe is False

    curcumin = decode_additive("INS 100")
    assert curcumin.risk_tier == TrafficLight.GREEN
    assert curcumin.kid_safe is True

    tbhq_hits = search_additives("TBHQ", tier=TrafficLight.RED)
    assert any(a.code == "INS 319" for a in tbhq_hits)


def test_health_scoring_and_alternatives() -> None:
    bad = _sample_unhealthy()
    good = _sample_healthy()

    bad_rep = score_product(bad)
    good_rep = score_product(good)

    assert bad_rep.grade in ("D", "E")
    assert bad_rep.verdict == HealthVerdict.LIMIT_UNHEALTHY
    assert bad_rep.kid_verdict == KidVerdict.AVOID_FOR_KIDS
    assert bad_rep.ingredients_insights.palm_oil is True
    assert bad_rep.ingredients_insights.refined_flour_maida is True
    assert bad_rep.teaspoons_sugar_per_100 == Decimal("8.0")
    assert bad_rep.teaspoons_sugar_per_serve == Decimal("2.4")

    assert good_rep.grade == "A"
    assert good_rep.verdict == HealthVerdict.HEALTHY_CHOICE
    assert good_rep.kid_verdict == KidVerdict.KID_FRIENDLY
    assert good_rep.score > bad_rep.score

    insights = parse_ingredients_insights(bad.ingredients_text, product_name=bad.product_name)
    assert insights.nova_group_est == 4
    assert "Liquid Glucose / Glucose Syrup" in insights.hidden_sugars

    swaps = find_healthier_alternatives(bad, bad_rep, [(good, good_rep)], limit=3)
    assert any(s.barcode == good.barcode for s in swaps)
    assert any(s.is_homemade_swap for s in swaps)


def test_catalog_store_filters_and_csv_import(tmp_path: Path) -> None:
    store = CatalogStore(db_path=tmp_path / "products.db")
    bad = _sample_unhealthy()
    good = _sample_healthy()
    assert store.upsert_many([bad, good]) == 2
    assert store.count() == 2

    kid_items, kid_total = store.search_products(
        kid_safe_only=True, no_palm_oil=True, low_sugar=True
    )
    assert kid_total == 1
    assert kid_items[0].record.barcode == good.barcode

    csv_payload = (
        "barcode,product_name,brands,category,serving_size_g,"
        "ingredients_text,total_sugars_g,sat_fat_g,sodium_mg\n"
        "8909999000123,Almond Oat Bar,DesiFit,Breakfast & Cereals,40,"
        '"Rolled Oats, Almonds, Honey",9.5,1.4,60\n'
    )
    imported = store.import_csv_text(csv_payload)
    assert imported == 1
    assert store.get_product("8909999000123") is not None


def test_scanner_text_and_image_pipeline(tmp_path: Path) -> None:
    res = scan_manual_or_text(
        product_name="Test Cola Drink",
        brands_text="FizzCo",
        ingredients_text=(
            "Carbonated Water, Sugar, Colour (INS 150d), "
            "Acidity Regulator (INS 338), Preservative (INS 211)"
        ),
        serving_size_g="250",
        total_sugars_g="11.0",
        category="Juices & Beverages",
    )
    assert res.report.is_beverage is True
    assert res.report.kid_verdict == KidVerdict.AVOID_FOR_KIDS
    assert "INS 150d" in res.ins_codes

    # Render a tiny synthetic image with clear label text and run image OCR scanner
    im = Image.new("RGB", (600, 240), "white")
    draw = ImageDraw.Draw(im)
    draw.text((20, 20), "Nutrition Facts per 100g", fill="black")
    draw.text((20, 60), "Energy 420 kcal", fill="black")
    draw.text((20, 100), "Total Sugars 24.0 g", fill="black")
    draw.text((20, 140), "Ingredients: Sugar, Palm Oil, Maida", fill="black")
    buf = io.BytesIO()
    im.save(buf, format="PNG")

    img_res = scan_image_bytes(
        buf.getvalue(), temp_dir=tmp_path / "scans", product_name_hint="OCR Snack"
    )
    assert img_res.product_name == "OCR Snack"
    assert img_res.report.score <= 100


def test_added_sugars_used_when_total_sugars_missing() -> None:
    drink = _sample_unhealthy().model_copy(
        update={
            "barcode": "8906069691949",
            "product_name": "Apple Drink",
            "categories": ["en:beverages"],
            "serving_size_g": Decimal("30"),
            "nutriments_per_100": {
                "added_sugars": NutrientValue(value=Decimal("23.15"), unit=NutritionUnit.G),
            },
        }
    )
    report = score_product(drink)
    assert report.teaspoons_sugar_per_100 == Decimal("5.8")
    assert report.teaspoons_sugar_per_serve == Decimal("1.7")
    assert report.daily_sugar_pct_adult == Decimal("27.8")
    assert report.daily_sugar_pct_kid == Decimal("34.8")
    assert report.grade != "A"
    assert any(item.key == "added_sugars" for item in report.traffic_lights)

    both = drink.model_copy(
        update={
            "nutriments_per_100": {
                "total_sugars": NutrientValue(value=Decimal("4.5"), unit=NutritionUnit.G),
                "added_sugars": NutrientValue(value=Decimal("3.0"), unit=NutritionUnit.G),
            }
        }
    )
    both_report = score_product(both)
    assert both_report.teaspoons_sugar_per_100 == Decimal("1.1")


def test_missing_nutrition_is_ungraded() -> None:
    bare = _sample_healthy().model_copy(
        update={
            "nutriments_per_100": {},
            "nutriments_per_serve": {},
            "ingredients_text": "Whole Indian food (Cereals and Millets)",
            "ins_codes": [],
        }
    )
    report = score_product(bare)
    assert report.grade == "U"
    assert report.score == 0
    assert report.verdict == HealthVerdict.INSUFFICIENT_DATA
    assert report.kid_verdict == KidVerdict.INSUFFICIENT_DATA
    assert "Insufficient nutrition data" in report.plain_english_summary


def test_product_name_case_and_ocr_title() -> None:
    from lpi.scanner.label_scanner import extract_product_name_from_ocr, normalise_product_name

    assert normalise_product_name("MASALA POTATO CHIPS") == "Masala Potato Chips"
    assert normalise_product_name("Masala Potato Chips") == "Masala Potato Chips"
    assert normalise_product_name("masala potato chips") == "Masala Potato Chips"
    ocr = "MASALA POTATO CHIPS\nIngredients: Potato 58%, Palmolein Oil, Sugar\nEnergy 536 kcal\n"
    assert extract_product_name_from_ocr(ocr) == "MASALA POTATO CHIPS"
    scanned = scan_manual_or_text(
        product_name="MASALA POTATO CHIPS",
        ingredients_text="Potato 58%, Palmolein Oil, Sugar",
        total_sugars_g="4.5",
    )
    assert scanned.product_name == "Masala Potato Chips"
    assert scanned.report.consumer_category == "Chips & Namkeen"
