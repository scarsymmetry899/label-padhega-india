"""FastAPI demo UI and real-label human verification endpoint."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from lpi.ingest.verify import apply_human_review, load_jsonl_records

WEB_DIR = Path(__file__).resolve().parent
TEMPLATES = Jinja2Templates(directory=str(WEB_DIR / "templates"))

VERIFIED_PATH = Path("data/real/verified.jsonl")
NEEDS_REVIEW_PATH = Path("data/real/needs_review.jsonl")
RAW_IMAGES_DIR = Path("data/raw/images")


def create_app() -> FastAPI:
    """Build the FastAPI application with static fonts and /review routes."""
    app = FastAPI(title="Label Padhega India")
    static_dir = WEB_DIR / "static"
    static_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
    RAW_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    app.mount("/raw-images", StaticFiles(directory=str(RAW_IMAGES_DIR)), name="raw-images")

    @app.get("/", response_class=HTMLResponse)
    def home() -> RedirectResponse:
        return RedirectResponse(url="/review", status_code=302)

    @app.get("/review", response_class=HTMLResponse)
    def review_page(request: Request) -> HTMLResponse:
        pending = load_jsonl_records(NEEDS_REVIEW_PATH)
        verified = load_jsonl_records(VERIFIED_PATH)
        current = pending[0] if pending else None
        image_url: str | None = None
        if current is not None:
            if current.local_nutrition_image:
                img_name = Path(current.local_nutrition_image).name
                if (RAW_IMAGES_DIR / img_name).exists():
                    image_url = f"/raw-images/{img_name}"
            if image_url is None:
                image_url = current.image_nutrition_url
        return TEMPLATES.TemplateResponse(
            request=request,
            name="review.html.j2",
            context={
                "current": current,
                "image_url": image_url,
                "pending_count": len(pending),
                "verified_count": len(verified),
            },
        )

    @app.post("/review/{barcode}")
    def submit_review(
        barcode: str,
        decision: str = Form(...),
    ) -> RedirectResponse:
        if decision not in ("approve", "reject"):
            raise HTTPException(status_code=400, detail="decision must be approve or reject")
        result = apply_human_review(
            barcode=barcode,
            approved=(decision == "approve"),
            verified_path=VERIFIED_PATH,
            needs_review_path=NEEDS_REVIEW_PATH,
        )
        if result is None:
            raise HTTPException(status_code=404, detail=f"Barcode {barcode} not in needs_review")
        return RedirectResponse(url="/review", status_code=303)

    return app


app = create_app()
