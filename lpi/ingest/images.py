"""Download curated OFF nutrition panel images and record CC BY-SA attribution."""

from __future__ import annotations

import io
from pathlib import Path

import httpx
from PIL import Image

from lpi.schemas.real import RealProductRecord


def download_nutrition_images(
    records: list[RealProductRecord],
    out_dir: Path = Path("data/raw/images"),
    max_images: int = 150,
    max_side_px: int = 600,
    transport: httpx.BaseTransport | None = None,
) -> list[RealProductRecord]:
    """Fetch up to max_images nutrition panel images locally at modest resolution."""
    out_dir.mkdir(parents=True, exist_ok=True)
    updated: list[RealProductRecord] = []
    downloaded = 0

    with httpx.Client(
        follow_redirects=True,
        timeout=20.0,
        headers={"User-Agent": "LabelPadhegaIndia/0.1 (image-fetch)"},
        transport=transport,
    ) as client:
        for rec in records:
            dest = out_dir / f"{rec.barcode}_nutrition.jpg"
            if dest.exists():
                updated.append(rec.model_copy(update={"local_nutrition_image": str(dest)}))
                downloaded += 1
                continue
            if downloaded >= max_images or not rec.image_nutrition_url:
                updated.append(rec)
                continue
            try:
                resp = client.get(rec.image_nutrition_url)
                resp.raise_for_status()
                img = Image.open(io.BytesIO(resp.content)).convert("RGB")
                img.thumbnail((max_side_px, max_side_px))
                img.save(dest, format="JPEG", quality=88)
                downloaded += 1
                updated.append(rec.model_copy(update={"local_nutrition_image": str(dest)}))
            except (httpx.HTTPError, OSError):
                updated.append(rec)

    return updated


def update_attribution_doc(
    records: list[RealProductRecord],
    out_path: Path = Path("data/licences/ATTRIBUTION.md"),
) -> Path:
    """Write data/licences/ATTRIBUTION.md with ODbL/CC BY-SA and per-image credits."""
    lines = [
        "# Data & Font Attribution",
        "",
        "## Open Food Facts",
        "Contains data from [Open Food Facts](https://world.openfoodfacts.org/) "
        "(Database: **ODbL 1.0**, Contents: **DbCL 1.0**); product images "
        "**CC BY-SA 3.0+**, © Open Food Facts contributors.",
        "",
        "Derived databases published by this project remain under ODbL (share-alike).",
        "",
        "## Fonts",
        "Self-hosted fonts fetched by `scripts/fetch_fonts.py` are licensed under the "
        "**SIL Open Font License (OFL) 1.1**.",
        "",
        "## Curated Real-Label Image Credits",
        "",
        "| Barcode | Product | Product URL | Image URL | Licence & Credit |",
        "|---|---|---|---|---|",
    ]
    for rec in records:
        if not rec.image_nutrition_url:
            continue
        credit = rec.image_attribution or "Image CC BY-SA, Open Food Facts contributors"
        safe_name = rec.product_name.replace("|", "/")
        lines.append(
            f"| `{rec.barcode}` | {safe_name} | {rec.provenance.source_url} | "
            f"{rec.image_nutrition_url} | {credit} |"
        )
    lines.append("")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path
