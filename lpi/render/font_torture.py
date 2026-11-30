"""Font torture HTML -> Playwright PNG renderer for verifying Indic shaping."""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from playwright.sync_api import sync_playwright

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
FONTS_DIR = Path(__file__).resolve().parent / "fonts"


def render_font_torture_html() -> str:
    """Render the self-hosted font torture HTML string."""
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "j2"]),
    )
    template = env.get_template("font_torture.html.j2")
    return template.render(fonts_uri=FONTS_DIR.resolve().as_uri())


def render_font_torture_png(out_path: Path) -> tuple[Path, str]:
    """Render the font torture page with Playwright Chromium and return path + DOM text."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    html_content = render_font_torture_html()
    html_path = out_path.with_suffix(".html")
    html_path.write_text(html_content, encoding="utf-8")

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1140, "height": 720}, device_scale_factor=2)
        page.goto(html_path.resolve().as_uri(), wait_until="load")
        page.evaluate("() => document.fonts.ready")
        dom_text = page.locator("body").inner_text()
        page.screenshot(path=str(out_path), full_page=True)
        browser.close()

    html_path.unlink(missing_ok=True)
    return out_path, dom_text
