"""Hackathon QA: prototype chrome, OFF lookup, paging, and a failed label read."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from lpi.catalog.store import CatalogStore
from lpi.health.education import card_count
from lpi.scanner.label_scanner import scan_image_bytes, scan_manual_or_text
from lpi.schemas.common import NutrientValue, NutritionUnit, Provenance, VerifierType
from lpi.schemas.real import RealProductRecord
from tests.test_web_ui import _seed_tmp_store
from web import app as web_app_module


def _client(tmp_path: Path, monkeypatch) -> TestClient:
    db_path = tmp_path / "products.db"
    _seed_tmp_store(db_path)
    monkeypatch.setattr(web_app_module, "DEFAULT_DB_PATH", db_path)
    monkeypatch.setattr(web_app_module, "SCANS_DIR", tmp_path / "scans")
    monkeypatch.setenv("MONGODB_URI", "")
    return TestClient(web_app_module.create_app())


def test_live_pages_drop_the_prototype_banner(tmp_path: Path, monkeypatch) -> None:
    client = _client(tmp_path, monkeypatch)
    home = client.get("/")
    assert home.status_code == 200
    assert "not the live site" not in home.text
    assert ">Prototype<" not in home.text
    discover = client.get("/discover")
    assert "not the live site" not in discover.text


def test_lookup_reads_contact_email_per_request(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("LPI_CONTACT_EMAIL", raising=False)
    client = _client(tmp_path, monkeypatch)
    missing = client.get("/api/lookup?q=oats")
    assert missing.status_code == 200
    assert "LPI_CONTACT_EMAIL" not in missing.text
    assert "catalogue" in missing.json()["error"]
    assert missing.json()["results"] == []

    seen: dict[str, str] = {}

    class _Client:
        def __init__(self, headers: dict[str, str] | None = None, **_kwargs: object) -> None:
            seen["user_agent"] = (headers or {}).get("User-Agent", "")

        def __enter__(self) -> _Client:
            return self

        def __exit__(self, *_exc: object) -> bool:
            return False

    monkeypatch.setenv("LPI_CONTACT_EMAIL", "qa@example.com")
    monkeypatch.setattr("web.client_api.httpx.Client", _Client)
    monkeypatch.setattr(
        "web.client_api.lookup_products",
        lambda query, client=None, gemini=None: {
            "query": query,
            "results": [{"product_name": "Oats", "unverified": True}],
            "gemini_used": False,
            "error": "",
        },
    )
    found = client.get("/api/lookup?q=oats")
    assert found.status_code == 200
    assert "qa@example.com" in seen["user_agent"]
    assert found.json()["results"][0]["unverified"] is True


def test_discover_and_ingredients_page(tmp_path: Path, monkeypatch) -> None:
    store = CatalogStore(db_path=tmp_path / "paged.db")
    prov = Provenance(
        source="community_scan",
        source_url="https://example.test/label",
        licence="CC0",
        retrieved_at=datetime.now(tz=timezone(timedelta(hours=5, minutes=30))),
        sha256="c" * 64,
        fields_verified=["total_sugars"],
        confidence=1.0,
        verifier=VerifierType.HUMAN,
    )
    store.upsert_many(
        [
            RealProductRecord(
                barcode=f"89010000{index:04d}",
                product_name=f"Paged Snack {index}",
                brands=["Test"],
                categories=["en:snacks"],
                ingredients_text="Rice",
                nutriments_per_100={
                    "total_sugars": NutrientValue(value=Decimal("1.0"), unit=NutritionUnit.G),
                },
                provenance=prov,
            )
            for index in range(50)
        ]
    )
    monkeypatch.setattr(web_app_module, "_get_store", lambda: store)
    monkeypatch.setenv("MONGODB_URI", "")
    client = TestClient(web_app_module.create_app())
    discover = client.get("/discover")
    assert "Showing <strong>1–48</strong> of <strong>50</strong>" in discover.text
    assert "Load more" in discover.text
    nxt = client.get("/discover?page=2")
    assert "Showing <strong>49–50</strong> of <strong>50</strong>" in nxt.text
    assert "Previous" in nxt.text
    assert "Load more" not in nxt.text

    total = card_count()
    assert total > 96
    first = client.get("/additives")
    assert "1–48" in first.text and f"of {total}" in first.text
    assert "Load more" in first.text
    second = client.get("/additives?page=2")
    assert "49–96" in second.text and f"of {total}" in second.text
    assert "Previous" in second.text
    assert "Load more" in second.text


def test_unreadable_label_retries_once_then_asks_to_try_again(tmp_path: Path, monkeypatch) -> None:
    calls = {"n": 0}

    def once(*_args: object, **_kwargs: object):
        calls["n"] += 1
        if calls["n"] == 1:
            return scan_manual_or_text(product_name="Partial pack")
        return scan_manual_or_text(
            product_name="Apple Drink",
            ingredients_text="Water, Sugar, Apple Juice",
            total_sugars_g="23.15",
        )

    monkeypatch.setattr("lpi.scanner.label_scanner._scan_image_once", once)
    graded = scan_image_bytes(b"photo", temp_dir=tmp_path / "scans")
    assert calls["n"] == 2
    assert graded.report.grade != "U"
    assert "unreadable" not in graded.extractor_used

    calls["n"] = 0

    def empty(*_args: object, **_kwargs: object):
        calls["n"] += 1
        return scan_manual_or_text(product_name="Partial pack")

    monkeypatch.setattr("lpi.scanner.label_scanner._scan_image_once", empty)
    missed = scan_image_bytes(b"photo", temp_dir=tmp_path / "again")
    assert calls["n"] == 2
    assert "unreadable" in missed.extractor_used
    assert missed.report.grade == "U"
