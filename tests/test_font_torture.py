"""Smoke tests for the P0 Indic/rupee font torture renderer."""

from __future__ import annotations

from pathlib import Path

from lpi.render.font_torture import render_font_torture_html, render_font_torture_png


def test_font_torture_html_contains_required_glyphs() -> None:
    html = render_font_torture_html()
    for token in ("क्षत्रिय", "श्री", "చక్కెర", "ఉప్పు", "కొవ్వు", "₹"):
        assert token in html


def test_font_torture_png_render(tmp_path: Path) -> None:
    out_file = tmp_path / "font_torture.png"
    png_path, dom_text = render_font_torture_png(out_file)
    assert png_path.exists()
    data = png_path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(data) > 10_000
    assert "क्षत्रिय" in dom_text
    assert "చక్కెర" in dom_text
    assert "₹" in dom_text
