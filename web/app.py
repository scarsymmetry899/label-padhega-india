"""FastAPI Consumer Web UI for Label Padhega India."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.types import ASGIApp, Receive, Scope, Send

from lpi.catalog.store import (
    DEFAULT_DB_PATH,
    CatalogBackend,
    CatalogItem,
    create_catalog_store,
    storage_backend_status,
)
from lpi.health.additives import ADDITIVE_REGISTRY, search_additives
from lpi.scanner.label_scanner import (
    active_vision_status,
    scan_image_bytes,
    scan_manual_or_text,
    scanned_to_record,
)
from lpi.schemas.health import ScannedLabelResult, TrafficLight

load_dotenv(override=False)

BASE_DIR = Path(__file__).resolve().parent
ROOT_DIR = BASE_DIR.parent
RAW_IMG_DIR = ROOT_DIR / "data" / "raw" / "images"
SCANS_DIR = (
    Path(tempfile.gettempdir()) / "lpi_scans"
    if os.getenv("VERCEL")
    else ROOT_DIR / "data" / "raw" / "scans"
)

TEMPLATES = Jinja2Templates(directory=str(BASE_DIR / "templates"))

_STATIC_CACHE = "public, max-age=86400"
_FONT_FACES: tuple[tuple[str, str, str], ...] = (
    ("Baloo 2", "Baloo2.ttf", "400 800"),
    ("Inter", "Inter.ttf", "400 700"),
    ("Noto Sans Devanagari", "NotoSansDevanagari.ttf", "400 700"),
    ("Noto Sans Telugu", "NotoSansTelugu.ttf", "400 700"),
    ("JetBrains Mono", "JetBrainsMono.ttf", "400 700"),
    ("Kalam", "Kalam-Regular.ttf", "400 700"),
)


def local_font_faces() -> str:
    """Emit @font-face rules only for font files that exist on disk.

    The binaries are gitignored and fetched by ``scripts/fetch_fonts.py`` in CI.
    A fresh clone must not request missing ``/static/fonts/*.ttf`` files.
    """
    font_dir = BASE_DIR / "static" / "fonts"
    rules: list[str] = []
    for family, filename, weight in _FONT_FACES:
        if (font_dir / filename).is_file():
            rules.append(
                "@font-face {"
                f' font-family: "{family}";'
                f' src: url("/static/fonts/{filename}") format("truetype");'
                f" font-weight: {weight}; font-display: swap; }}"
            )
    return "\n".join(rules)


TEMPLATES.env.globals["local_font_faces"] = local_font_faces
TEMPLATES.env.globals["storage_backend_status"] = storage_backend_status


class CachedStaticFiles(StaticFiles):
    """Day-long cache for CSS, fonts, and other static files.

    Warm ``/`` responses of several seconds come from Atlas round-trips
    (search, category counts, and catalog stats), not from these assets.
    HTML stays uncached so catalog pages are not served stale.
    """

    def file_response(
        self, full_path: Any, stat_result: Any, scope: Scope, status_code: int = 200
    ) -> Response:
        response = super().file_response(full_path, stat_result, scope, status_code=status_code)
        if response.status_code == 200:
            response.headers.setdefault("Cache-Control", _STATIC_CACHE)
        return response


class HeadMiddleware:
    """Answer HEAD with the GET status and headers and an empty body.

    FastAPI's APIRoute registers GET without the automatic HEAD method Starlette
    routes add, so ``HEAD /`` was 405.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http" or scope.get("method") != "HEAD":
            await self.app(scope, receive, send)
            return
        head_scope = dict(scope)
        head_scope["method"] = "GET"
        sent_body = False

        async def send_head(message: dict[str, Any]) -> None:
            nonlocal sent_body
            if message["type"] == "http.response.body":
                if not sent_body:
                    sent_body = True
                    await send({"type": "http.response.body", "body": b"", "more_body": False})
                return
            await send(message)

        await self.app(head_scope, receive, send_head)


@dataclass
class _CardVM:
    item: CatalogItem
    thumb_url: str


def _resolve_thumb_url(item: CatalogItem) -> str:
    rec = item.record
    if rec.local_nutrition_image:
        p = Path(rec.local_nutrition_image)
        if p.exists():
            return f"/raw-images/{p.name}"
    candidate_local = RAW_IMG_DIR / f"{rec.barcode}_nutrition.jpg"
    if candidate_local.exists():
        return f"/raw-images/{candidate_local.name}"
    return (
        f"/thumb-placeholder?grade={item.report.grade}"
        f"&cat={item.report.consumer_category}"
        f"&score={item.report.score}"
    )


def _get_store() -> CatalogBackend:
    return create_catalog_store(db_path=DEFAULT_DB_PATH)


def create_app() -> FastAPI:
    """Create and configure the Consumer FastAPI application."""
    app = FastAPI(title="Label Padhega India · Food Scanner & Product DB")
    app.mount("/static", CachedStaticFiles(directory=str(BASE_DIR / "static")), name="static")
    if RAW_IMG_DIR.exists():
        app.mount("/raw-images", StaticFiles(directory=str(RAW_IMG_DIR)), name="raw-images")

    @app.get("/favicon.ico")
    def favicon() -> Response:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 36 36">'
            '<rect x="2" y="2" width="32" height="32" rx="6" '
            'fill="#F2B705" stroke="#14213D" stroke-width="2.5"/>'
            '<circle cx="11" cy="11" r="3.5" fill="#1E8E3E"/>'
            '<polygon points="25,7.5 28.5,14.5 21.5,14.5" fill="#D7263D"/>'
            '<text x="18" y="28" text-anchor="middle" font-family="monospace" '
            'font-size="11" font-weight="800" fill="#14213D">LPI</text>'
            "</svg>"
        )
        return Response(
            content=svg,
            media_type="image/svg+xml",
            headers={"Cache-Control": _STATIC_CACHE},
        )

    @app.get("/robots.txt")
    def robots_txt(request: Request) -> Response:
        sitemap = f"{str(request.base_url).rstrip('/')}/sitemap.xml"
        body = (
            "User-agent: *\n"
            "Allow: /\n"
            "Disallow: /contribute/manual\n"
            "Disallow: /contribute/csv\n"
            "\n"
            f"Sitemap: {sitemap}\n"
        )
        return Response(
            content=body,
            media_type="text/plain",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    @app.get("/sitemap.xml")
    def sitemap_xml(request: Request) -> Response:
        base = str(request.base_url).rstrip("/")
        paths = ["/", "/scan", "/compare", "/additives", "/contribute"]
        store = _get_store()
        paths.extend(f"/product/{opt['barcode']}" for opt in store.list_picker_options())
        urls = "\n".join(f"  <url><loc>{escape(base + path)}</loc></url>" for path in paths)
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            f"{urls}\n"
            "</urlset>\n"
        )
        return Response(
            content=xml,
            media_type="application/xml",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    @app.get("/thumb-placeholder")
    def thumb_placeholder(
        grade: str = Query("C"),
        cat: str = Query("Indian Grocery"),
        score: int = Query(50),
    ) -> Response:
        clean_grade = grade[:1].upper() if grade else "C"
        bg_map = {
            "A": "#E6F4EA",
            "B": "#ECFDF5",
            "C": "#FFF7ED",
            "D": "#FEF2F2",
            "E": "#FDE8EA",
        }
        fg_map = {
            "A": "#1E8E3E",
            "B": "#15803D",
            "C": "#9A3412",
            "D": "#D7263D",
            "E": "#7A3E1D",
        }
        bg = bg_map.get(clean_grade, "#FFF8E7")
        fg = fg_map.get(clean_grade, "#14213D")
        cat_safe = cat[:28].replace("&", "&amp;").replace("<", "")
        mark = (
            f'<circle cx="44" cy="36" r="10" fill="{fg}"/>'
            if clean_grade in ("A", "B")
            else f'<polygon points="44,24 55,46 33,46" fill="{fg}"/>'
        )
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="320" height="200" '
            f'viewBox="0 0 320 200">'
            f'<rect width="320" height="200" fill="{bg}"/>'
            f'<rect x="14" y="14" width="292" height="172" rx="12" '
            f'fill="#FFFFFF" stroke="#C9CED6" stroke-width="2"/>'
            f'<rect x="26" y="22" width="36" height="28" rx="4" '
            f'fill="none" stroke="{fg}" stroke-width="2.5"/>'
            f"{mark}"
            f'<text x="74" y="42" font-family="sans-serif" font-size="14" '
            f'font-weight="700" fill="#14213D">{cat_safe}</text>'
            f'<text x="160" y="114" text-anchor="middle" font-family="monospace" '
            f'font-size="44" font-weight="800" fill="{fg}">GRADE {clean_grade}</text>'
            f'<text x="160" y="148" text-anchor="middle" font-family="monospace" '
            f'font-size="16" font-weight="700" fill="#5B6573">'
            f"Health Score: {score}/100</text>"
            f"</svg>"
        )
        return Response(
            content=svg,
            media_type="image/svg+xml",
            headers={"Cache-Control": _STATIC_CACHE},
        )

    @app.get("/", response_class=HTMLResponse)
    def discover(
        request: Request,
        q: str = "",
        category: str = "",
        verdict: str = "",
        kid_safe: str = "",
        no_palm_oil: str = "",
        low_sugar: str = "",
        no_red_additives: str = "",
        grade: str = "",
        sort: str = "score_desc",
    ) -> HTMLResponse:
        store = _get_store()
        found, total_count = store.search_products(
            query=q,
            category=category,
            verdict=verdict,
            kid_safe_only=(kid_safe == "1"),
            no_palm_oil=(no_palm_oil == "1"),
            low_sugar=(low_sugar == "1"),
            no_red_additives=(no_red_additives == "1"),
            grade=grade,
            sort_by=sort,
            limit=60,
        )
        vms = [_CardVM(item=it, thumb_url=_resolve_thumb_url(it)) for it in found]
        return TEMPLATES.TemplateResponse(
            request,
            "discover.html.j2",
            {
                "active_tab": "discover",
                "items": vms,
                "total_count": total_count,
                "categories": store.list_categories(),
                "stats": store.catalog_stats(),
                "filters": {
                    "q": q,
                    "category": category,
                    "verdict": verdict,
                    "kid_safe": kid_safe,
                    "no_palm_oil": no_palm_oil,
                    "low_sugar": low_sugar,
                    "no_red_additives": no_red_additives,
                    "grade": grade,
                    "sort": sort,
                },
            },
        )

    @app.get("/product/{barcode}", response_class=HTMLResponse)
    def product_detail(request: Request, barcode: str) -> HTMLResponse:
        store = _get_store()
        item = store.get_product(barcode)
        if item is None:
            raise HTTPException(status_code=404, detail="Product not found in Indian catalog")
        alternatives = store.get_alternatives_for(item, limit=4)
        return TEMPLATES.TemplateResponse(
            request,
            "product_detail.html.j2",
            {
                "active_tab": "discover",
                "p": item.record,
                "r": item.report,
                "thumb_url": _resolve_thumb_url(item),
                "alternatives": alternatives,
            },
        )

    @app.get("/scan", response_class=HTMLResponse)
    def scan_page(request: Request) -> HTMLResponse:
        return TEMPLATES.TemplateResponse(
            request,
            "scan.html.j2",
            {
                "active_tab": "scan",
                "vision_status": active_vision_status(),
                "result": None,
                "alternatives": [],
                "saved_barcode": None,
                "form": {
                    "product_name": "",
                    "brands_text": "",
                    "ingredients_text": "",
                    "serving_size_g": "",
                    "energy_kcal": "",
                    "total_sugars_g": "",
                    "sodium_mg": "",
                    "sat_fat_g": "",
                    "protein_g": "",
                    "fiber_g": "",
                },
            },
        )

    @app.post("/scan", response_class=HTMLResponse)
    async def scan_submit(
        request: Request,
        image: UploadFile | None = File(default=None),
        product_name: str = Form(default=""),
        brands_text: str = Form(default=""),
        ingredients_text: str = Form(default=""),
        serving_size_g: str = Form(default=""),
        energy_kcal: str = Form(default=""),
        total_sugars_g: str = Form(default=""),
        sodium_mg: str = Form(default=""),
        sat_fat_g: str = Form(default=""),
        protein_g: str = Form(default=""),
        fiber_g: str = Form(default=""),
        save_to_db: str = Form(default=""),
    ) -> HTMLResponse:
        store = _get_store()
        img_bytes = await image.read() if image is not None else b""
        result: ScannedLabelResult
        if img_bytes:
            result = scan_image_bytes(
                img_bytes,
                temp_dir=SCANS_DIR,
                product_name_hint=product_name,
                brands_hint=brands_text,
                ingredients_override=ingredients_text,
            )
        else:
            result = scan_manual_or_text(
                product_name=product_name,
                brands_text=brands_text,
                ingredients_text=ingredients_text,
                serving_size_g=serving_size_g,
                energy_kcal=energy_kcal,
                protein_g=protein_g,
                total_sugars_g=total_sugars_g,
                sat_fat_g=sat_fat_g,
                fiber_g=fiber_g,
                sodium_mg=sodium_mg,
            )

        rec = scanned_to_record(
            barcode=result.barcode,
            product_name=result.product_name,
            brands=result.brands,
            serving_size_g=result.serving_size_g,
            ingredients_text=result.ingredients_text,
            nutriments_per_100=result.nutriments_per_100,
        )
        saved_barcode: str | None = None
        if save_to_db == "1":
            store.upsert_product(rec, source_kind="community_scan")
            saved_barcode = rec.barcode

        temp_item = CatalogItem(record=rec, report=result.report, source_kind="community_scan")
        alternatives = store.get_alternatives_for(temp_item, limit=3)

        return TEMPLATES.TemplateResponse(
            request,
            "scan.html.j2",
            {
                "active_tab": "scan",
                "vision_status": active_vision_status(),
                "result": result,
                "alternatives": alternatives,
                "saved_barcode": saved_barcode,
                "form": {
                    "product_name": product_name,
                    "brands_text": brands_text,
                    "ingredients_text": ingredients_text,
                    "serving_size_g": serving_size_g,
                    "energy_kcal": energy_kcal,
                    "total_sugars_g": total_sugars_g,
                    "sodium_mg": sodium_mg,
                    "sat_fat_g": sat_fat_g,
                    "protein_g": protein_g,
                    "fiber_g": fiber_g,
                },
            },
        )

    @app.get("/compare", response_class=HTMLResponse)
    def compare_page(
        request: Request,
        left: str = "",
        right: str = "",
    ) -> HTMLResponse:
        store = _get_store()
        options = store.list_picker_options()
        left_item = (
            store.get_product(left)
            if left
            else (store.get_product(options[0]["barcode"]) if options else None)
        )
        if right:
            right_item = store.get_product(right)
        elif len(options) > 1:
            right_item = store.get_product(options[1]["barcode"])
        else:
            right_item = left_item
        return TEMPLATES.TemplateResponse(
            request,
            "compare.html.j2",
            {
                "active_tab": "compare",
                "options": options,
                "left_item": left_item,
                "right_item": right_item,
            },
        )

    @app.get("/additives", response_class=HTMLResponse)
    def additives_wiki(
        request: Request,
        q: str = "",
        tier: str = "",
    ) -> HTMLResponse:
        store = _get_store()
        parsed_tier: TrafficLight | None = None
        if tier in ("green", "amber", "red"):
            parsed_tier = TrafficLight(tier)
        items = search_additives(query=q, tier=parsed_tier)
        return TEMPLATES.TemplateResponse(
            request,
            "additives.html.j2",
            {
                "active_tab": "additives",
                "additives": items,
                "all_count": len(ADDITIVE_REGISTRY),
                "query": q,
                "tier": tier,
                "product_counts": store.additive_product_counts(),
                "stats": store.catalog_stats(),
            },
        )

    @app.get("/contribute", response_class=HTMLResponse)
    def contribute_page(request: Request, message: str = "") -> HTMLResponse:
        store = _get_store()
        return TEMPLATES.TemplateResponse(
            request,
            "contribute.html.j2",
            {
                "active_tab": "contribute",
                "stats": store.catalog_stats(),
                "storage_status": storage_backend_status(),
                "message": message,
            },
        )

    @app.post("/contribute/manual", response_class=HTMLResponse)
    def contribute_manual(
        request: Request,
        barcode: str = Form(default=""),
        product_name: str = Form(...),
        brands_text: str = Form(default=""),
        serving_size_g: str = Form(default=""),
        ingredients_text: str = Form(default=""),
        total_sugars_g: str = Form(default=""),
        sodium_mg: str = Form(default=""),
        sat_fat_g: str = Form(default=""),
        protein_g: str = Form(default=""),
        fiber_g: str = Form(default=""),
    ) -> HTMLResponse:
        store = _get_store()
        scanned = scan_manual_or_text(
            product_name=product_name,
            brands_text=brands_text,
            ingredients_text=ingredients_text,
            serving_size_g=serving_size_g,
            total_sugars_g=total_sugars_g,
            sodium_mg=sodium_mg,
            sat_fat_g=sat_fat_g,
            protein_g=protein_g,
            fiber_g=fiber_g,
            barcode=barcode,
        )
        rec = scanned_to_record(
            barcode=scanned.barcode,
            product_name=scanned.product_name,
            brands=scanned.brands,
            serving_size_g=scanned.serving_size_g,
            ingredients_text=scanned.ingredients_text,
            nutriments_per_100=scanned.nutriments_per_100,
        )
        saved = store.upsert_product(rec, source_kind="community_scan")
        return TEMPLATES.TemplateResponse(
            request,
            "contribute.html.j2",
            {
                "active_tab": "contribute",
                "stats": store.catalog_stats(),
                "storage_status": storage_backend_status(),
                "message": (
                    f"Added '{saved.record.product_name}' "
                    f"(Grade {saved.report.grade} · {saved.report.score}/100, "
                    f"barcode {saved.record.barcode})."
                ),
            },
        )

    @app.post("/contribute/csv", response_class=HTMLResponse)
    async def contribute_csv(
        request: Request,
        csv_file: UploadFile = File(...),
    ) -> HTMLResponse:
        store = _get_store()
        raw_bytes = await csv_file.read()
        csv_text = raw_bytes.decode("utf-8", errors="replace")
        added = store.import_csv_text(csv_text, source_label="csv_import")
        return TEMPLATES.TemplateResponse(
            request,
            "contribute.html.j2",
            {
                "active_tab": "contribute",
                "stats": store.catalog_stats(),
                "storage_status": storage_backend_status(),
                "message": f"Imported {added} products cleanly from CSV.",
            },
        )

    app.add_middleware(HeadMiddleware)
    return app


app: Any = create_app()
