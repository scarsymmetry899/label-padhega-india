"""Red-flag parsing for the ways Indian labels print INS codes and synonyms."""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

from lpi.health.ins_parse import codes_in_text
from lpi.health.red_flags import find_flags, highlight_ingredients
from lpi.ingest.normalise import extract_ins_codes


def test_explicit_and_bare_ins_formats() -> None:
    text = "Preservative (INS 211), colour E211, INS-211(i), and 211."
    codes = codes_in_text(text)
    assert "INS 211" in codes
    assert "INS 211(i)" in codes
    assert extract_ins_codes(["en:e627"], "Flavour enhancer (INS 631)") == ["INS 627", "INS 631"]


def test_bare_numbers_skip_measurements() -> None:
    assert codes_in_text("Energy per 100 g. Sugars 23.15 g. Sodium 120 mg.") == []
    assert codes_in_text("Water, sugar, preservative 211, colour 102.") == ["INS 211", "INS 102"]


def test_synonyms_and_highlight_colours() -> None:
    text = "Sugar, Maltodextrin, liquid glucose, hydrogenated vegetable fat, INS 102"
    flags = find_flags(text)
    slugs = {flag.slug for flag in flags}
    assert "maltodextrin" in slugs
    assert "liquid-glucose" in slugs
    assert "hydrogenated-fat" in slugs
    assert "ins-102" in slugs
    html = str(highlight_ingredients(text))
    assert "flag-red" in html
    assert "flag-amber" in html
    assert "href=" in html
    assert "flag-link" not in highlight_ingredients("per 100 g").__html__()


def test_gemini_ocr_uses_the_real_mime(tmp_path: Path, monkeypatch) -> None:
    from lpi.scanner import label_scanner

    seen: dict[str, str] = {}

    def fake(data: bytes, mime: str) -> None:
        seen["mime"] = mime
        return None

    monkeypatch.setattr(label_scanner, "_try_gemini_ocr", fake)
    monkeypatch.setattr(label_scanner, "extract_text_from_image", lambda path: "")
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(buf, format="JPEG")
    label_scanner.scan_image_bytes(buf.getvalue(), tmp_path)
    assert seen["mime"] == "image/jpeg"
