"""Type-ahead and unverified Open Food Facts lookup. Network is mocked."""

from __future__ import annotations

from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from lpi.catalog.store import CatalogStore, clear_runtime_caches
from lpi.ingest.product_lookup import clear_lookup_cache, lookup_products
from tests.test_web_ui import _seed_tmp_store
from web import app as web_app_module


def _client(handler) -> httpx.Client:
    return httpx.Client(
        transport=httpx.MockTransport(handler),
        headers={"User-Agent": "LabelPadhegaIndia/0.2 (dev@example.com)"},
    )


def test_lookup_uses_v3_for_barcode_and_does_not_save(tmp_path: Path, monkeypatch) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        assert "LabelPadhegaIndia/0.2" in request.headers["user-agent"]
        return httpx.Response(
            200,
            json={
                "status": "success",
                "product": {
                    "code": "8901719100956",
                    "product_name": "Parle G",
                    "brands": "Parle",
                    "ingredients_text": "",
                    "nutriments": {
                        "sugars_100g": 25,
                        "saturated-fat_100g": 6,
                        "energy-kcal_100g": 454,
                    },
                },
            },
        )

    clear_lookup_cache()
    payload = lookup_products("8901719100956", client=_client(handler))
    assert seen and "/api/v3/product/8901719100956" in seen[0]
    assert payload["results"][0]["unverified"] is True
    assert payload["results"][0]["ingredients_missing"] is True
    assert payload["results"][0]["scored"] is False
    assert "not scored" in payload["results"][0]["summary"]

    db_path = tmp_path / "lookup.db"
    _seed_tmp_store(db_path)
    monkeypatch.setattr(web_app_module, "DEFAULT_DB_PATH", db_path)
    monkeypatch.setenv("MONGODB_URI", "")
    monkeypatch.setenv("LPI_CONTACT_EMAIL", "dev@example.com")
    monkeypatch.setattr(
        "web.client_api.lookup_products",
        lambda *args, **kwargs: payload,
    )
    clear_runtime_caches()
    client = TestClient(web_app_module.create_app())
    before = CatalogStore(db_path).count()
    response = client.get("/api/lookup?q=8901719100956")
    assert response.status_code == 200
    assert response.json()["results"][0]["unverified"] is True
    assert CatalogStore(db_path).count() == before


def test_name_search_and_gemini_fallback() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "search.openfoodfacts.org" in str(request.url)
        assert "api/v2/search" not in str(request.url)
        return httpx.Response(
            200,
            json={
                "hits": [
                    {
                        "code": "0723246283326",
                        "product_name": "Parle-G",
                        "brands": "Parle",
                        "ingredients_text": "Wheat flour, sugar, palm oil, invert sugar syrup",
                        "nutriments": {
                            "sugars_100g": 25,
                            "saturated-fat_100g": 6.25,
                            "energy-kcal_100g": 464,
                        },
                    }
                ]
            },
        )

    clear_lookup_cache()
    found = lookup_products("parle g", client=_client(handler))
    hit = found["results"][0]
    assert hit["unverified"] is True
    assert hit["scored"] is True
    assert hit["grade"]
    assert hit["column"]["palm"] is True
    assert found["gemini_used"] is False

    def empty(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"hits": []})

    def sketch(query: str) -> dict[str, object]:
        assert query == "mystery biscuit"
        return {
            "found": True,
            "product_name": "Mystery Biscuit",
            "brands": "Lab",
            "barcode": "9900000000011",
            "ingredients_text": "Wheat flour, sugar, INS 211",
            "total_sugars_100g": 20,
            "energy_kcal_100g": 400,
        }

    clear_lookup_cache()
    gemini = lookup_products("mystery biscuit", client=_client(empty), gemini=sketch)
    assert gemini["gemini_used"] is True
    assert gemini["results"][0]["source"] == "gemini"
    assert gemini["results"][0]["unverified"] is True
    assert gemini["results"][0]["scored"] is True


def test_suggest_is_small_and_debounced_shape(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "suggest.db"
    _seed_tmp_store(db_path)
    monkeypatch.setattr(web_app_module, "DEFAULT_DB_PATH", db_path)
    monkeypatch.setenv("MONGODB_URI", "")
    clear_runtime_caches()
    client = TestClient(web_app_module.create_app())
    response = client.get("/api/suggest?q=mak")
    assert response.status_code == 200
    assert "max-age=30" in response.headers["cache-control"]
    rows = response.json()["results"]
    assert rows and rows[0]["product_name"].startswith("Healthy")
    assert "ingredients_text" not in rows[0]
    assert "record_json" not in rows[0]
