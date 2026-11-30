"""Generate a 30-render P2 sample gallery across families, layouts, and languages."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from lpi.generate.bills import sample_bill_spec
from lpi.generate.labels import CATEGORY_PROFILES, LABEL_LAYOUTS, sample_label_spec
from lpi.generate.rx import sample_rx_spec
from lpi.render.renderer import BatchRenderer, RenderArtifact
from lpi.schemas.common import Difficulty, LangMode


def build_p2_gallery(
    out_dir: Path = Path("reports/p2_gallery"),
    seed: int = 42,
) -> tuple[Path, list[RenderArtifact]]:
    """Render 30 diverse synthetic samples (18 labels + 6 bills + 6 Rx) and an HTML gallery."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    categories = sorted(CATEGORY_PROFILES.keys())
    langs = (LangMode.EN, LangMode.EN_HI, LangMode.EN_TE, LangMode.HI)
    difficulties = (Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD, Difficulty.ADVERSARIAL)

    specs: list[tuple[str, object, Difficulty]] = []
    # 18 food labels covering all 6 layouts x 9 categories x 4 difficulties x 4 languages
    for idx in range(18):
        layout = LABEL_LAYOUTS[idx % len(LABEL_LAYOUTS)]
        cat = categories[idx % len(categories)]
        lang = langs[idx % len(langs)]
        diff = difficulties[idx % len(difficulties)]
        spec = sample_label_spec(
            rng, category=cat, layout_id=layout, lang_mode=lang, difficulty=diff
        )
        specs.append((f"label_{idx + 1:02d}_{layout}_{lang}", spec, diff))

    # 6 GST bills across 58mm & 80mm thermal layouts
    for idx in range(6):
        layout = "thermal_58mm" if idx % 2 == 0 else "thermal_80mm"
        diff = difficulties[idx % len(difficulties)]
        specs.append((f"bill_{idx + 1:02d}_{layout}", sample_bill_spec(rng, layout, diff), diff))

    # 6 specimen prescriptions across letterhead & pad layouts
    for idx in range(6):
        layout = "letterhead" if idx % 2 == 0 else "pad"
        diff = difficulties[idx % len(difficulties)]
        specs.append((f"rx_{idx + 1:02d}_{layout}", sample_rx_spec(rng, layout, diff), diff))

    artifacts: list[RenderArtifact] = []
    with BatchRenderer() as renderer:
        for stem, spec, diff in specs:
            png_path = out_dir / f"{stem}.png"
            artifact = renderer.render_spec(spec, png_path, difficulty=diff)  # type: ignore[arg-type]
            artifacts.append(artifact)

    cards_html = []
    for art in artifacts:
        img_name = Path(art.image_path).name
        cards_html.append(
            f"""
            <div class="card">
              <div class="meta">
                <strong>{art.family}</strong> · {art.layout_id} · Diff {int(art.difficulty)} ·
                {art.width}x{art.height} · {len(art.bboxes)} bboxes
              </div>
              <img src="{img_name}" alt="{art.alt_text}" />
            </div>
            """
        )

    index_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>P2 Render Gallery (30 Samples) · Label Padhega India</title>
  <style>
    body {{ font-family: sans-serif; background: #FFF8E7; color: #14213D; margin: 24px; }}
    h1 {{ margin-top: 0; }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(380px, 1fr));
      gap: 18px;
    }}
    .card {{ background: #fff; border: 1px solid #C9CED6; border-radius: 10px; padding: 12px; }}
    .meta {{ font-family: monospace; font-size: 12px; margin-bottom: 8px; color: #2F5DA8; }}
    img {{ max-width: 100%; height: auto; border: 1px solid #e2e8f0; }}
  </style>
</head>
<body>
  <h1>Label Padhega India — P2 30-Sample Render Gallery (seed={seed})</h1>
  <div class="grid">
    {"".join(cards_html)}
  </div>
</body>
</html>
"""
    index_path = out_dir / "index.html"
    index_path.write_text(index_html, encoding="utf-8")
    return index_path, artifacts
