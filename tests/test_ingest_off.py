"""Offline tests for Open Food Facts ingestion, normalisation, and verification."""

from __future__ import annotations

import io
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from lpi.ingest.cache import IngestCache
from lpi.ingest.dump_loader import filter_india_rows, load_local_parquet, save_off_india_outputs
from lpi.ingest.images import download_nutrition_images, update_attribution_doc
from lpi.ingest.normalise import (
    extract_ins_codes,
    normalise_off_product,
    parse_serving_size_g,
)
from lpi.ingest.ocr import parse_nutrition_from_ocr_text
from lpi.ingest.off_client import MissingContactEmailError, OFFClient, RateLimiter
from lpi.ingest.stats import write_real_label_stats
from lpi.ingest.verify import apply_human_review, load_jsonl_records, verify_batch
from lpi.schemas.common import NutritionUnit, VerifierType
from web import app as web_app_module

IST = timezone(timedelta(hours=5, minutes=30))

SAMPLE_OFF_PRODUCTS = [
    {
        "code": "8901058000123",
        "product_name": [{"lang": "main", "text": "Masala Oats"}],
        "brands": "Saffola",
        "categories_tags": ["en:breakfasts", "en:cereals"],
        "countries_tags": ["en:india"],
        "serving_size": "40 g",
        "ingredients_text": "Oats (72%), Salt, Antioxidant (INS 320), Emulsifier (INS 322)",
        "additives_tags": ["en:e320", "en:e322", "en:e500ii"],
        "allergens_tags": ["en:gluten", "en:soybeans"],
        "nutriments": {
            "energy-kcal_100g": 380,
            "proteins_100g": 11.5,
            "carbohydrates_100g": 65.0,
            "sugars_100g": 4.2,
            "fat_100g": 7.8,
            "saturated-fat_100g": 1.6,
            "sodium_100g": 0.64,
        },
        "image_nutrition_url": "https://images.openfoodfacts.org/images/products/890/105/800/0123/nutrition_en.4.400.jpg",
    },
    {
        "code": "8901491101234",
        "product_name": "Classic Salted Chips",
        "brands": "Lay's",
        "categories_tags": ["en:snacks", "en:chips"],
        "countries_tags": ["en:india"],
        "serving_size": "1 pack (30g)",
        "ingredients_text": "Potato, Edible Vegetable Oil, Iodised Salt",
        "additives_tags": [],
        "allergens_tags": [],
        "nutriments": [
            {"name": "energy-kcal", "100g": 532.0, "unit": "kcal"},
            {"name": "proteins", "100g": 6.8, "unit": "g"},
            {"name": "carbohydrates", "100g": 54.0, "unit": "g"},
            {"name": "sugars", "100g": 1.2, "unit": "g"},
            {"name": "fat", "100g": 32.0, "unit": "g"},
            {"name": "saturated-fat", "100g": 14.5, "unit": "g"},
            {"name": "salt", "100g": 1.5, "unit": "g"},
        ],
        "images": [
            {"key": "1", "uploader": "tester_in"},
            {"key": "nutrition_en", "rev": 5, "imgid": 1},
        ],
    },
    {
        "code": "8909999000001",
        "product_name": "No Nutrition Product",
        "countries_tags": ["en:india"],
        "nutriments": {},
    },
]


def test_normalise_units_salt_sodium_ins_and_missing() -> None:
    rec1 = normalise_off_product(
        SAMPLE_OFF_PRODUCTS[0], retrieved_at=datetime(2026, 12, 1, 10, 0, tzinfo=IST)
    )
    assert rec1 is not None
    assert rec1.nutriments_per_100["sodium"].value == Decimal("640.00")
    assert rec1.nutriments_per_100["sodium"].unit == NutritionUnit.MG
    assert rec1.nutriments_per_100["salt"].value == Decimal("1.60")
    assert rec1.nutriments_per_100["energy_kj"].value == Decimal("1589.9")
    assert rec1.serving_size_g == Decimal("40")
    assert rec1.nutriments_per_serve["total_sugars"].value == Decimal("1.68")
    assert rec1.ins_codes == ["INS 320", "INS 322", "INS 500(ii)"]
    assert rec1.allergens == ["Gluten", "Soy"]
    assert rec1.provenance.source == "openfoodfacts"
    assert len(rec1.provenance.sha256) == 64

    rec2 = normalise_off_product(SAMPLE_OFF_PRODUCTS[1])
    assert rec2 is not None
    assert rec2.nutriments_per_100["sodium"].value == Decimal("600.00")
    assert rec2.serving_size_g == Decimal("30")
    assert rec2.image_nutrition_url is not None
    assert "nutrition_en.5.400.jpg" in rec2.image_nutrition_url
    assert "tester_in" in (rec2.image_attribution or "")

    assert normalise_off_product(SAMPLE_OFF_PRODUCTS[2]) is None
    assert parse_serving_size_g("2 biscuits (25.5 g)") == Decimal("25.5")
    assert extract_ins_codes(["en:e627"], "Flavour enhancer (INS 631)") == ["INS 627", "INS 631"]


def test_rate_limiter_enforces_window() -> None:
    now = [0.0]
    slept_calls: list[float] = []

    def fake_clock() -> float:
        return now[0]

    def fake_sleep(seconds: float) -> None:
        slept_calls.append(seconds)
        now[0] += seconds

    limiter = RateLimiter(max_calls=2, period_seconds=60.0, clock=fake_clock, sleeper=fake_sleep)
    assert limiter.acquire() == 0.0
    assert limiter.acquire() == 0.0
    waited = limiter.acquire()
    assert waited == 60.0
    assert slept_calls == [60.0]


def test_off_client_requires_email_caches_and_retries_429(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LPI_CONTACT_EMAIL", raising=False)
    with pytest.raises(MissingContactEmailError):
        OFFClient(contact_email="")

    attempts = {"product": 0, "search": 0}
    seen_ua: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_ua.append(request.headers.get("user-agent", ""))
        if request.url.path.startswith("/api/v3/product/"):
            attempts["product"] += 1
            if attempts["product"] == 1:
                return httpx.Response(429, json={"error": "rate_limited"})
            return httpx.Response(
                200, json={"status": "success", "product": SAMPLE_OFF_PRODUCTS[0]}
            )
        if request.url.path == "/api/v2/search":
            attempts["search"] += 1
            return httpx.Response(200, json={"products": SAMPLE_OFF_PRODUCTS[:2]})
        return httpx.Response(404)

    cache = IngestCache(cache_dir=tmp_path / "cache")
    fast_limiter = RateLimiter(max_calls=100, period_seconds=1.0)
    client = OFFClient(
        contact_email="abhi@example.org",
        cache=cache,
        transport=httpx.MockTransport(handler),
        product_limiter=fast_limiter,
        search_limiter=fast_limiter,
    )
    try:
        prod = client.get_product("8901058000123")
        assert prod is not None
        assert attempts["product"] == 2
        # Same-day second read must come from diskcache without another HTTP call.
        prod_cached = client.get_product("8901058000123")
        assert prod_cached == prod
        assert attempts["product"] == 2

        results = client.search_india(page=1, page_size=10)
        assert len(results) == 2
        assert all(ua == "LabelPadhegaIndia/0.1 (abhi@example.org)" for ua in seen_ua)
    finally:
        client.close()
        cache.close()


def test_ocr_verification_and_human_review_flow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    img1 = tmp_path / "img1.jpg"
    img2 = tmp_path / "img2.jpg"
    img1.write_bytes(b"fake-jpg-1")
    img2.write_bytes(b"fake-jpg-2")

    rec1 = normalise_off_product(SAMPLE_OFF_PRODUCTS[0])
    rec2 = normalise_off_product(SAMPLE_OFF_PRODUCTS[1])
    assert rec1 is not None and rec2 is not None
    rec1 = rec1.model_copy(update={"local_nutrition_image": str(img1)})
    rec2 = rec2.model_copy(update={"local_nutrition_image": str(img2)})

    def fake_ocr(path: Path) -> str:
        if path == img1:
            return "Energy 380 kcal\nProtein 11.5 g\nTotal Sugars 4.2 g\nSodium 640 mg"
        return "Energy 999 kcal\nTotal Sugars 40.0 g"

    verified_path = tmp_path / "verified.jsonl"
    needs_path = tmp_path / "needs_review.jsonl"
    verified, needs = verify_batch(
        [rec1, rec2],
        verified_path=verified_path,
        needs_review_path=needs_path,
        ocr_reader=fake_ocr,
    )
    assert len(verified) == 1
    assert verified[0].barcode == rec1.barcode
    assert verified[0].provenance.verifier == VerifierType.OCR_MATCH
    assert verified[0].provenance.confidence >= 0.9

    assert len(needs) == 1
    assert needs[0].barcode == rec2.barcode

    # Test /review FastAPI UI approving rec2.
    monkeypatch.setattr(web_app_module, "VERIFIED_PATH", verified_path)
    monkeypatch.setattr(web_app_module, "NEEDS_REVIEW_PATH", needs_path)
    monkeypatch.setattr(web_app_module, "RAW_IMAGES_DIR", tmp_path)
    ui_client = TestClient(web_app_module.create_app())
    resp = ui_client.get("/review")
    assert resp.status_code == 200
    assert rec2.product_name in resp.text

    post = ui_client.post(
        f"/review/{rec2.barcode}", data={"decision": "approve"}, follow_redirects=False
    )
    assert post.status_code == 303
    assert len(load_jsonl_records(verified_path)) == 2
    assert len(load_jsonl_records(needs_path)) == 0
    human_rec = [r for r in load_jsonl_records(verified_path) if r.barcode == rec2.barcode][0]
    assert human_rec.provenance.verifier == VerifierType.HUMAN
    assert human_rec.provenance.confidence == 1.0

    # Stats report & Parquet sample round-trip
    stats_file = write_real_label_stats(
        [rec1, rec2], load_jsonl_records(verified_path), tmp_path / "stats.md"
    )
    assert "Total normalised Indian products:** 2" in stats_file.read_text(encoding="utf-8")

    filtered = filter_india_rows([SAMPLE_OFF_PRODUCTS[1], SAMPLE_OFF_PRODUCTS[1]])
    assert len(filtered) == 2
    raw_pq, sample_pq, sample_jsonl = save_off_india_outputs(
        filtered,
        raw_parquet=tmp_path / "raw.parquet",
        sample_parquet=tmp_path / "sample.parquet",
        sample_jsonl=tmp_path / "sample.jsonl",
        sample_size=2,
    )
    assert len(load_local_parquet(raw_pq)) == 2
    assert len(load_local_parquet(sample_pq)) == 2
    assert len(sample_jsonl.read_text(encoding="utf-8").splitlines()) == 2
    assert (
        json.loads(sample_jsonl.read_text(encoding="utf-8").splitlines()[0])["code"]
        == "8901491101234"
    )


def test_ocr_text_parser_handles_commas_and_units() -> None:
    parsed = parse_nutrition_from_ocr_text(
        "Energy: 450 kcal\nProtein: 7,5 g\nCarbohydrate: 62.0 g\n"
        "Total Sugars: 18.4 g\nSodium: 0.45 g"
    )
    assert parsed["energy_kcal"] == Decimal("450")
    assert parsed["protein"] == Decimal("7.5")
    assert parsed["total_sugars"] == Decimal("18.4")
    assert parsed["sodium"] == Decimal("450.00")

    indian_table = parse_nutrition_from_ocr_text(
        "Energy(kcal) 142\nProtein(g) 1.2\nCarbohydrate(g) 8.2\nTotal Fat(g) 12\nSodium(mg) 169"
    )
    assert indian_table["energy_kcal"] == Decimal("142")
    assert indian_table["protein"] == Decimal("1.2")
    assert indian_table["carbs"] == Decimal("8.2")
    assert indian_table["total_fat"] == Decimal("12")
    assert indian_table["sodium"] == Decimal("169")


def test_apply_human_review_reject_removes_item(tmp_path: Path) -> None:
    rec = normalise_off_product(SAMPLE_OFF_PRODUCTS[0])
    assert rec is not None
    v_path = tmp_path / "v.jsonl"
    n_path = tmp_path / "n.jsonl"
    verify_batch([rec], verified_path=v_path, needs_review_path=n_path, ocr_reader=lambda _p: "")
    removed = apply_human_review(
        rec.barcode, approved=False, verified_path=v_path, needs_review_path=n_path
    )
    assert removed is not None
    assert load_jsonl_records(v_path) == []
    assert load_jsonl_records(n_path) == []


def test_download_images_and_attribution_offline(tmp_path: Path) -> None:
    rec = normalise_off_product(SAMPLE_OFF_PRODUCTS[0])
    assert rec is not None

    buf = io.BytesIO()
    Image.new("RGB", (800, 800), color="white").save(buf, format="JPEG")
    jpg_bytes = buf.getvalue()

    def img_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=jpg_bytes)

    updated = download_nutrition_images(
        [rec],
        out_dir=tmp_path / "imgs",
        max_images=5,
        max_side_px=400,
        transport=httpx.MockTransport(img_handler),
    )
    assert len(updated) == 1
    assert updated[0].local_nutrition_image is not None
    saved = Path(updated[0].local_nutrition_image)
    assert saved.exists()
    with Image.open(saved) as im:
        assert max(im.size) <= 400

    attr_path = update_attribution_doc(updated, out_path=tmp_path / "ATTRIBUTION.md")
    text = attr_path.read_text(encoding="utf-8")
    assert rec.barcode in text
    assert "CC BY-SA" in text
