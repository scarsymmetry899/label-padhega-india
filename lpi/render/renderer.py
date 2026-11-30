"""Playwright Chromium HTML/CSS renderer with DOM bounding-box extraction."""

from __future__ import annotations

import hashlib
from decimal import Decimal
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape
from PIL import Image
from playwright.sync_api import Browser, Page, sync_playwright

from lpi.render.i18n import get_label_strings
from lpi.schemas.bill import BillSpec
from lpi.schemas.common import BBox, Difficulty, Family, LangMode, StrictModel, round_money
from lpi.schemas.label import LabelSpec
from lpi.schemas.rx import RxSpec

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
FONTS_DIR = Path(__file__).resolve().parent / "fonts"


class RenderRoundTripError(RuntimeError):
    """Raised when a rendered label fails DOM text or bounding-box round-trip checks."""


class RenderArtifact(StrictModel):
    """Metadata emitted alongside every rendered synthetic PNG."""

    family: Family
    layout_id: str
    difficulty: Difficulty
    image_path: str
    image_sha256: str
    width: int
    height: int
    bboxes: list[BBox]
    dom_text: str
    fonts_used: list[str]
    alt_text: str


def _jinja_env() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "j2"]),
    )


def render_html_for_label(spec: LabelSpec, difficulty: Difficulty) -> str:
    """Render HTML for a LabelSpec using DESIGN.md self-hosted fonts and difficulty knobs."""
    font_px_map = {
        Difficulty.EASY: 12,
        Difficulty.MEDIUM: 11,
        Difficulty.HARD: 10,
        Difficulty.ADVERSARIAL: 9,
    }
    html_lang = (
        "hi"
        if spec.lang_mode in (LangMode.HI, LangMode.EN_HI)
        else ("te" if spec.lang_mode in (LangMode.TE, LangMode.EN_TE) else "en")
    )
    env = _jinja_env()
    tpl = env.get_template("food_label.html.j2")
    return tpl.render(
        spec=spec,
        t=get_label_strings(spec.lang_mode),
        fonts_uri=FONTS_DIR.resolve().as_uri(),
        font_px=font_px_map[difficulty],
        show_serve=(difficulty >= Difficulty.MEDIUM),
        show_rda=(difficulty >= Difficulty.HARD),
        html_lang=html_lang,
    )


def render_html_for_bill(spec: BillSpec) -> str:
    """Render HTML for a BillSpec thermal receipt."""
    subtotal = sum((item.line_total for item in spec.items), Decimal("0.00"))
    service_charge = (
        round_money(subtotal * spec.service_charge_pct / Decimal("100"))
        if spec.service_charge_pct is not None
        else Decimal("0.00")
    )
    taxable = round_money(subtotal + service_charge - spec.discount)
    env = _jinja_env()
    tpl = env.get_template("bill.html.j2")
    return tpl.render(
        spec=spec,
        fonts_uri=FONTS_DIR.resolve().as_uri(),
        subtotal=subtotal,
        service_charge=service_charge,
        taxable=taxable,
    )


def render_html_for_rx(spec: RxSpec) -> str:
    """Render HTML for a specimen RxSpec."""
    env = _jinja_env()
    tpl = env.get_template("rx.html.j2")
    return tpl.render(spec=spec, fonts_uri=FONTS_DIR.resolve().as_uri())


def expected_dom_tokens(spec: LabelSpec | BillSpec | RxSpec) -> list[str]:
    """Return key field strings that MUST appear in the rendered DOM innerText."""
    if isinstance(spec, LabelSpec):
        p100 = spec.nutrition.per_100
        return [
            spec.brand,
            spec.product_name,
            spec.fssai_lic_no,
            str(spec.mrp_inr),
            str(spec.net_qty_value),
            str(p100.energy.value),
            str(p100.total_sugars.value),
            str(p100.sodium.value),
        ]
    if isinstance(spec, BillSpec):
        return [
            spec.restaurant,
            spec.gstin,
            spec.invoice_no,
            str(spec.cgst_amount),
            str(spec.sgst_amount),
            str(spec.total),
        ]
    return [
        spec.clinic,
        spec.doctor,
        spec.reg_no,
        *[med.name for med in spec.meds],
    ]


def verify_render_roundtrip(
    spec: LabelSpec | BillSpec | RxSpec,
    artifact: RenderArtifact,
) -> None:
    """Assert required fields exist in DOM text and every bbox lies inside image bounds."""
    dom_lower = artifact.dom_text.lower()
    missing = [tok for tok in expected_dom_tokens(spec) if tok.lower() not in dom_lower]
    if missing:
        raise RenderRoundTripError(f"Missing rendered fields in DOM: {missing}")

    if not artifact.bboxes:
        raise RenderRoundTripError("No bounding boxes extracted from rendered DOM")

    for box in artifact.bboxes:
        if (
            box.x < 0.0
            or box.y < 0.0
            or (box.x + box.w) > float(artifact.width) + 1.0
            or (box.y + box.h) > float(artifact.height) + 1.0
        ):
            raise RenderRoundTripError(
                f"BBox '{box.field}' ({box.x}, {box.y}, {box.w}, {box.h}) "
                f"exceeds image ({artifact.width}x{artifact.height})"
            )


class BatchRenderer:
    """Reusable Playwright Chromium renderer for fast deterministic batch renders."""

    def __init__(self) -> None:
        self._pw: Any = None
        self._browser: Browser | None = None
        self._page: Page | None = None

    def __enter__(self) -> BatchRenderer:
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch()
        self._page = self._browser.new_page(
            viewport={"width": 1200, "height": 1400},
            device_scale_factor=1,
        )
        return self

    def __exit__(self, *_args: object) -> None:
        if self._browser is not None:
            self._browser.close()
        if self._pw is not None:
            self._pw.stop()

    def _render_html(
        self,
        html: str,
        out_png: Path,
        family: Family,
        layout_id: str,
        difficulty: Difficulty,
        fonts_used: list[str],
        alt_text: str,
    ) -> RenderArtifact:
        if self._page is None:
            raise RuntimeError("BatchRenderer must be entered via 'with BatchRenderer()'")

        out_png.parent.mkdir(parents=True, exist_ok=True)
        tmp_html = out_png.with_suffix(".tmp.html")
        tmp_html.write_text(html, encoding="utf-8")
        try:
            self._page.goto(tmp_html.resolve().as_uri(), wait_until="load")
            self._page.evaluate("() => document.fonts.ready")
            root = self._page.locator("#capture-root")
            root_box = root.bounding_box()
            if root_box is None:
                raise RenderRoundTripError("Missing #capture-root bounding box")

            root.screenshot(path=str(out_png))
            with Image.open(out_png) as im:
                img_w, img_h = im.size

            dom_text = root.inner_text()
            bboxes: list[BBox] = []
            for loc in self._page.locator("[data-field]").all():
                field_name = loc.get_attribute("data-field")
                box = loc.bounding_box()
                if not field_name or box is None or box["width"] <= 0 or box["height"] <= 0:
                    continue
                rel_x = max(0.0, min(float(img_w - 1), box["x"] - root_box["x"]))
                rel_y = max(0.0, min(float(img_h - 1), box["y"] - root_box["y"]))
                rel_w = max(1.0, min(float(img_w) - rel_x, box["width"]))
                rel_h = max(1.0, min(float(img_h) - rel_y, box["height"]))
                bboxes.append(
                    BBox(
                        field=field_name,
                        x=round(rel_x, 2),
                        y=round(rel_y, 2),
                        w=round(rel_w, 2),
                        h=round(rel_h, 2),
                    )
                )

            png_sha = hashlib.sha256(out_png.read_bytes()).hexdigest()
            return RenderArtifact(
                family=family,
                layout_id=layout_id,
                difficulty=difficulty,
                image_path=str(out_png),
                image_sha256=png_sha,
                width=img_w,
                height=img_h,
                bboxes=bboxes,
                dom_text=dom_text,
                fonts_used=fonts_used,
                alt_text=alt_text,
            )
        finally:
            tmp_html.unlink(missing_ok=True)

    def render_spec(
        self,
        spec: LabelSpec | BillSpec | RxSpec,
        out_png: Path,
        difficulty: Difficulty = Difficulty.MEDIUM,
        save_json: bool = True,
    ) -> RenderArtifact:
        """Render a LabelSpec, BillSpec, or RxSpec to PNG + render.json and verify round-trip."""
        if isinstance(spec, LabelSpec):
            html = render_html_for_label(spec, difficulty=difficulty)
            artifact = self._render_html(
                html=html,
                out_png=out_png,
                family=Family.FOOD_LABEL,
                layout_id=spec.layout_id,
                difficulty=difficulty,
                fonts_used=[spec.fonts.brand_font, spec.fonts.panel_font, spec.fonts.indic_font],
                alt_text=(
                    f"Synthetic {spec.category} label ({spec.layout_id}), "
                    f"lang {spec.lang_mode}, difficulty {int(difficulty)}"
                ),
            )
        elif isinstance(spec, BillSpec):
            html = render_html_for_bill(spec)
            artifact = self._render_html(
                html=html,
                out_png=out_png,
                family=Family.GST_BILL,
                layout_id=spec.layout_id,
                difficulty=difficulty,
                fonts_used=["JetBrains Mono"],
                alt_text=f"Synthetic Indian GST restaurant bill ({spec.layout_id})",
            )
        else:
            html = render_html_for_rx(spec)
            artifact = self._render_html(
                html=html,
                out_png=out_png,
                family=Family.PRESCRIPTION,
                layout_id=spec.layout_id,
                difficulty=difficulty,
                fonts_used=["Baloo 2", "Inter", "JetBrains Mono", "Kalam"],
                alt_text=f"Synthetic specimen prescription ({spec.layout_id})",
            )

        verify_render_roundtrip(spec, artifact)
        if save_json:
            json_path = out_png.with_suffix(".render.json")
            json_path.write_text(artifact.model_dump_json(indent=2), encoding="utf-8")
        return artifact
