"""Round-trip DOM and bounding-box tests for all 10 P2 render layouts."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from lpi.generate.bills import sample_bill_spec
from lpi.generate.labels import LABEL_LAYOUTS, sample_label_spec
from lpi.generate.rx import sample_rx_spec
from lpi.render.renderer import BatchRenderer, verify_render_roundtrip
from lpi.schemas.common import Difficulty, LangMode


def test_all_10_layouts_render_and_pass_roundtrip(tmp_path: Path) -> None:
    rng = np.random.default_rng(42)
    with BatchRenderer() as renderer:
        for idx, layout in enumerate(LABEL_LAYOUTS):
            lang = (LangMode.EN, LangMode.EN_HI, LangMode.EN_TE, LangMode.HI)[idx % 4]
            diff = (Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD, Difficulty.ADVERSARIAL)[
                idx % 4
            ]
            spec = sample_label_spec(
                rng,
                category="juices" if layout == "tetra_panel" else "biscuits",
                layout_id=layout,
                lang_mode=lang,
                difficulty=diff,
            )
            art = renderer.render_spec(spec, tmp_path / f"label_{layout}.png", difficulty=diff)
            verify_render_roundtrip(spec, art)
            assert art.width > 100 and art.height > 100
            assert any(b.field == "per_100_total_sugars" for b in art.bboxes)
            assert Path(tmp_path / f"label_{layout}.render.json").exists()

        for bill_layout in ("thermal_58mm", "thermal_80mm"):
            bspec = sample_bill_spec(rng, layout_id=bill_layout, difficulty=Difficulty.HARD)  # type: ignore[arg-type]
            art = renderer.render_spec(bspec, tmp_path / f"bill_{bill_layout}.png")
            verify_render_roundtrip(bspec, art)
            assert any(b.field == "total" for b in art.bboxes)

        for rx_layout in ("letterhead", "pad"):
            rspec = sample_rx_spec(rng, layout_id=rx_layout, difficulty=Difficulty.MEDIUM)  # type: ignore[arg-type]
            art = renderer.render_spec(rspec, tmp_path / f"rx_{rx_layout}.png")
            verify_render_roundtrip(rspec, art)
            assert any(b.field == "reg_no" for b in art.bboxes)


def test_render_determinism_same_seed_same_sha256(tmp_path: Path) -> None:
    s1 = sample_label_spec(np.random.default_rng(999), category="chips", layout_id="vertical_table")
    s2 = sample_label_spec(np.random.default_rng(999), category="chips", layout_id="vertical_table")
    with BatchRenderer() as renderer:
        a1 = renderer.render_spec(s1, tmp_path / "run1.png", difficulty=Difficulty.MEDIUM)
        a2 = renderer.render_spec(s2, tmp_path / "run2.png", difficulty=Difficulty.MEDIUM)
    assert a1.image_sha256 == a2.image_sha256
    assert a1.bboxes == a2.bboxes


@pytest.mark.parametrize("lang", [LangMode.EN_HI, LangMode.EN_TE])
def test_indic_conjuncts_present_in_bilingual_dom(tmp_path: Path, lang: LangMode) -> None:
    spec = sample_label_spec(
        np.random.default_rng(12),
        category="masala",
        layout_id="two_column",
        lang_mode=lang,
        difficulty=Difficulty.MEDIUM,
    )
    with BatchRenderer() as renderer:
        art = renderer.render_spec(spec, tmp_path / f"indic_{lang}.png")
    if lang == LangMode.EN_HI:
        assert "चीनी" in art.dom_text
    else:
        assert "చక్కెర" in art.dom_text
