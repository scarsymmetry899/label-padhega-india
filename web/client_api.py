"""JSON endpoints for type-ahead, lookup, camera scan, and compare.

Lookup results are unverified and are never written to the catalogue.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates

from lpi.catalog.store import CatalogBackend
from lpi.health.compare_board import build_board, column_from_record
from lpi.health.education import search_cards
from lpi.health.red_flags import highlight_ingredients
from lpi.ingest.product_lookup import gemini_name_sketch, lookup_products
from lpi.scanner.label_scanner import (
    merge_scanned_results,
    scan_image_bytes,
    scan_manual_or_text,
    scanned_to_record,
)

StoreGetter = Callable[[], CatalogBackend]


def register_client_api(
    app: FastAPI,
    *,
    templates: Jinja2Templates,
    get_store: StoreGetter,
    scans_dir: Path,
) -> None:
    """Attach the consumer JSON routes."""

    def _json(payload: dict[str, Any], seconds: int) -> JSONResponse:
        response = JSONResponse(payload)
        response.headers["Cache-Control"] = f"public, max-age={seconds}"
        return response

    @app.get("/api/suggest")
    def suggest(q: str = "", limit: int = 8) -> JSONResponse:
        rows = get_store().suggest_products(q, limit=limit)
        return _json({"results": rows}, 30)

    @app.get("/api/lookup")
    def lookup(q: str = "") -> JSONResponse:
        # Read at request time so a Vercel env var is visible without a stale import.
        load_dotenv(override=False)
        email = os.getenv("LPI_CONTACT_EMAIL", "").strip()
        if not email or "@" not in email:
            return _json(
                {
                    "query": q,
                    "results": [],
                    "gemini_used": False,
                    "error": (
                        "Online search is unavailable right now. "
                        "Try the catalogue, or type the ingredients from the pack."
                    ),
                },
                0,
            )
        headers = {"User-Agent": f"LabelPadhegaIndia/0.2 ({email})"}
        gemini = gemini_name_sketch if os.getenv("GEMINI_API_KEY", "").strip() else None
        with httpx.Client(headers=headers, timeout=12.0, follow_redirects=True) as client:
            payload = lookup_products(q, client=client, gemini=gemini)
        response = JSONResponse(payload)
        response.headers["Cache-Control"] = "private, max-age=120"
        return response

    @app.get("/api/education")
    def education(q: str = "", tier: str = "", family: str = "") -> JSONResponse:
        cards = search_cards(q, tier=tier, family=family)[:40]
        return _json(
            {
                "results": [
                    {
                        "slug": card.slug,
                        "code": card.code,
                        "name": card.name,
                        "family": card.family,
                        "risk": card.risk,
                        "what": card.what,
                        "why": card.why,
                        "health": card.health,
                        "regulatory": card.regulatory,
                        "child": card.child,
                        "sources": list(card.sources),
                    }
                    for card in cards
                ]
            },
            300,
        )

    @app.post("/api/scan")
    async def scan_api(
        photos: list[UploadFile] = File(default=[]),
        image: UploadFile | None = File(default=None),
        product_name: str = Form(default=""),
        brands_text: str = Form(default=""),
        ingredients_text: str = Form(default=""),
    ) -> JSONResponse:
        uploads = list(photos)
        if image is not None and image.filename:
            uploads.append(image)
        results = []
        for upload in uploads[:2]:
            data = await upload.read()
            if not data:
                continue
            results.append(
                scan_image_bytes(
                    data,
                    temp_dir=scans_dir,
                    product_name_hint=product_name,
                    brands_hint=brands_text,
                    ingredients_override=ingredients_text,
                )
            )
        if not results:
            manual = scan_manual_or_text(
                product_name=product_name or "Scanned Packaged Food",
                brands_text=brands_text,
                ingredients_text=ingredients_text,
            )
            results = [manual]
        merged = merge_scanned_results(results)
        html = _verdict_html(templates, merged, saved_barcode=None)
        response = JSONResponse({"scan": _public_scan(merged), "html": html, "saved": False})
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/api/catalogue")
    async def catalogue_save(request: Request) -> JSONResponse:
        payload = await request.json()
        if not isinstance(payload, dict) or payload.get("confirm") is not True:
            return JSONResponse(
                {"saved": False, "message": "Confirm before adding to the shared catalogue."},
                status_code=400,
            )
        scanned = scan_manual_or_text(
            product_name=str(payload.get("product_name") or ""),
            brands_text=str(payload.get("brands_text") or ""),
            ingredients_text=str(payload.get("ingredients_text") or ""),
            serving_size_g=str(payload.get("serving_size_g") or ""),
            energy_kcal=str(payload.get("energy_kcal") or ""),
            total_sugars_g=str(payload.get("total_sugars_g") or ""),
            added_sugars_g=str(payload.get("added_sugars_g") or ""),
            sodium_mg=str(payload.get("sodium_mg") or ""),
            sat_fat_g=str(payload.get("sat_fat_g") or ""),
            protein_g=str(payload.get("protein_g") or ""),
            fiber_g=str(payload.get("fiber_g") or ""),
            barcode=str(payload.get("barcode") or ""),
        )
        record = scanned_to_record(
            barcode=scanned.barcode,
            product_name=scanned.product_name,
            brands=scanned.brands,
            serving_size_g=scanned.serving_size_g,
            ingredients_text=scanned.ingredients_text,
            nutriments_per_100=scanned.nutriments_per_100,
        )
        saved = get_store().upsert_product(record, source_kind="community_scan")
        return JSONResponse(
            {
                "saved": True,
                "barcode": saved.record.barcode,
                "message": "Saved to the shared catalogue.",
            }
        )

    @app.post("/api/compare-board")
    async def compare_board(request: Request) -> HTMLResponse:
        payload = await request.json()
        if not isinstance(payload, dict):
            payload = {}
        barcodes = [str(item) for item in payload.get("barcodes") or [] if str(item).strip()]
        extras = payload.get("columns") or []
        columns: list[dict[str, Any]] = []
        store = get_store()
        for barcode in barcodes:
            item = store.get_product(barcode)
            if item is None:
                continue
            columns.append(
                column_from_record(
                    item.record,
                    item.report,
                    source="catalogue",
                    source_label=_catalogue_label(item.record.brands),
                )
            )
        if isinstance(extras, list):
            for extra in extras:
                if isinstance(extra, dict) and extra.get("name"):
                    columns.append(extra)
        board = build_board(columns[:4])
        html = templates.env.get_template("partials/compare_board.html.j2").render(
            board=board,
            ingredients_html=_column_ingredients(columns[:4]),
        )
        response = HTMLResponse(html)
        response.headers["Cache-Control"] = "no-store"
        return response


def _catalogue_label(brands: list[str]) -> str:
    brand = brands[0] if brands else "Catalogue"
    return f"{brand} · from the catalogue"


def _column_ingredients(columns: list[dict[str, Any]]) -> list[Any]:
    return [highlight_ingredients(str(col.get("ingredients") or "")) for col in columns]


def _verdict_html(templates: Jinja2Templates, result: Any, saved_barcode: str | None) -> str:
    return templates.env.get_template("partials/verdict.html.j2").render(
        result=result,
        saved_barcode=saved_barcode,
        ingredients_html=highlight_ingredients(result.ingredients_text),
        scan_public=_public_scan(result),
    )


def _public_scan(result: Any) -> dict[str, Any]:
    report = result.report
    column = column_from_record(
        scanned_to_record(
            barcode=result.barcode,
            product_name=result.product_name,
            brands=result.brands,
            serving_size_g=result.serving_size_g,
            ingredients_text=result.ingredients_text,
            nutriments_per_100=result.nutriments_per_100,
        ),
        report,
        source="scan",
        source_label=(f"{result.brands[0]} · from My scans" if result.brands else "From My scans"),
    )
    watchouts = list(report.red_flags) + [f"Kid alert: {note}" for note in report.kid_warnings]
    return {
        "barcode": result.barcode,
        "product_name": result.product_name,
        "brands": result.brands,
        "grade": report.grade,
        "score": report.score,
        "verdict": report.verdict.value,
        "kid_verdict": report.kid_verdict.value,
        "category": report.consumer_category,
        "nova": report.ingredients_insights.nova_group_est,
        "sugar_tsp": column["sugar_tsp"],
        "sugar_added": column["sugar_added"],
        "watchouts": watchouts,
        "ingredients": result.ingredients_text or "",
        "summary": report.plain_english_summary,
        "column": column,
        "extractor": result.extractor_used,
    }
