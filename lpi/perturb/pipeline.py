"""Perturbation pipeline orchestrator, legibility heuristics, and P3 gallery."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from lpi.perturb.transforms import (
    PERTURBATION_NAMES,
    PerturbStepOutput,
    apply_blur,
    apply_colour_cast,
    apply_crumple,
    apply_glare,
    apply_jpeg,
    apply_low_res,
    apply_occlusion,
    apply_perspective,
    apply_rotation,
    apply_shadow,
)
from lpi.schemas.common import BBox, Difficulty
from lpi.schemas.task import PerturbationRecord


@dataclass(frozen=True)
class PerturbationSpec:
    """Single requested perturbation step."""

    name: str
    severity: int
    target_field: str | None = None


@dataclass(frozen=True)
class PerturbedImageResult:
    """Output of applying a sequence of perturbations to a rendered image."""

    image_path: str
    image_sha256: str
    width: int
    height: int
    bboxes: list[BBox]
    records: list[PerturbationRecord]
    occluded_fields: list[str]
    blur_laplacian_var: float


def compute_visible_bboxes(
    bboxes: list[BBox],
    occluded_mask: np.ndarray,
    img_bgr: np.ndarray,
    blur_var: float,
    min_visible_ratio: float = 0.55,
    min_contrast_std: float = 8.0,
) -> tuple[list[BBox], list[str]]:
    """Mark fields invisible if occluded by >45% or washed out by glare/blur."""
    h, w = img_bgr.shape[:2]
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    updated: list[BBox] = []
    occluded_fields: list[str] = []

    for box in bboxes:
        x0 = max(0, min(w - 1, int(np.floor(box.x))))
        y0 = max(0, min(h - 1, int(np.floor(box.y))))
        x1 = max(x0 + 1, min(w, int(np.ceil(box.x + box.w))))
        y1 = max(y0 + 1, min(h, int(np.ceil(box.y + box.h))))

        region_mask = occluded_mask[y0:y1, x0:x1]
        occ_frac = float(region_mask.mean()) if region_mask.size > 0 else 1.0
        patch_std = float(gray[y0:y1, x0:x1].std()) if (y1 > y0 and x1 > x0) else 0.0

        is_legible = (1.0 - occ_frac) >= min_visible_ratio and patch_std >= min_contrast_std
        if blur_var < 12.0 and (y1 - y0) < 16:
            is_legible = False

        if not is_legible:
            occluded_fields.append(box.field)
        updated.append(box.model_copy(update={"visible": is_legible}))

    return updated, occluded_fields


def apply_perturbation_pipeline(
    src_png: Path,
    bboxes: list[BBox],
    steps: list[PerturbationSpec],
    out_png: Path,
    rng: np.random.Generator,
) -> PerturbedImageResult:
    """Apply deterministic perturbations to src_png and write out_png with updated bboxes."""
    rgb = np.array(Image.open(src_png).convert("RGB"))
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    h, w = bgr.shape[:2]
    state = PerturbStepOutput(
        image=bgr,
        bboxes=list(bboxes),
        occluded_mask=np.zeros((h, w), dtype=bool),
        params={},
    )

    records: list[PerturbationRecord] = []
    dispatch = {
        "rotation": apply_rotation,
        "perspective": apply_perspective,
        "blur": apply_blur,
        "glare": apply_glare,
        "crumple": apply_crumple,
        "low_res": apply_low_res,
        "jpeg": apply_jpeg,
        "shadow": apply_shadow,
        "colour_cast": apply_colour_cast,
    }

    for step in steps:
        if step.name == "occlusion":
            state = apply_occlusion(state, step.severity, rng, target_field=step.target_field)
        elif step.name in dispatch:
            state = dispatch[step.name](state, step.severity, rng)
        else:
            raise ValueError(f"Unknown perturbation: {step.name}")
        records.append(
            PerturbationRecord(name=step.name, severity=step.severity, params=state.params)
        )

    out_png.parent.mkdir(parents=True, exist_ok=True)
    out_rgb = cv2.cvtColor(state.image, cv2.COLOR_BGR2RGB)
    Image.fromarray(out_rgb).save(out_png, format="PNG")

    gray = cv2.cvtColor(state.image, cv2.COLOR_BGR2GRAY)
    blur_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    final_boxes, occluded = compute_visible_bboxes(
        state.bboxes, state.occluded_mask, state.image, blur_var=blur_var
    )

    out_h, out_w = state.image.shape[:2]
    sha = hashlib.sha256(out_png.read_bytes()).hexdigest()
    return PerturbedImageResult(
        image_path=str(out_png),
        image_sha256=sha,
        width=out_w,
        height=out_h,
        bboxes=final_boxes,
        records=records,
        occluded_fields=occluded,
        blur_laplacian_var=round(blur_var, 2),
    )


def sample_perturbations_for_difficulty(
    rng: np.random.Generator,
    difficulty: Difficulty,
    force_occlude_field: str | None = None,
) -> list[PerturbationSpec]:
    """Sample a seeded list of perturbations calibrated to task difficulty."""
    if force_occlude_field is not None:
        return [
            PerturbationSpec(
                name="occlusion",
                severity=2,
                target_field=force_occlude_field,
            )
        ]

    if difficulty == Difficulty.EASY:
        return []

    non_occ = [n for n in PERTURBATION_NAMES if n != "occlusion"]
    if difficulty == Difficulty.MEDIUM:
        count = int(rng.integers(1, 3))
        picks = rng.choice(non_occ, size=count, replace=False)
        return [PerturbationSpec(name=str(p), severity=1) for p in picks]

    count = int(rng.integers(2, 4))
    picks = rng.choice(non_occ, size=count, replace=False)
    sev = 2 if difficulty == Difficulty.HARD else int(rng.integers(2, 4))
    return [PerturbationSpec(name=str(p), severity=sev) for p in picks]


def build_p3_gallery(
    src_png: Path,
    bboxes: list[BBox],
    out_dir: Path = Path("reports/p3_gallery"),
    seed: int = 42,
) -> Path:
    """Generate a before/after gallery covering all 10 perturbations at severity 1..3."""
    out_dir.mkdir(parents=True, exist_ok=True)
    clean_copy = out_dir / "clean.png"
    clean_copy.write_bytes(src_png.read_bytes())

    cards: list[str] = []
    for idx, name in enumerate(PERTURBATION_NAMES):
        sev = (idx % 3) + 1
        target = "per_100_total_sugars" if name == "occlusion" else None
        out_img = out_dir / f"{idx + 1:02d}_{name}_sev{sev}.png"
        res = apply_perturbation_pipeline(
            src_png=src_png,
            bboxes=bboxes,
            steps=[PerturbationSpec(name=name, severity=sev, target_field=target)],
            out_png=out_img,
            rng=np.random.default_rng(seed + idx),
        )
        occ_txt = ", ".join(res.occluded_fields) if res.occluded_fields else "none"
        cards.append(
            f"""
            <div class="card">
              <div class="meta">
                <strong>{name}</strong> · sev {sev} · {res.width}x{res.height} ·
                occluded: {occ_txt}
              </div>
              <div class="pair">
                <img src="clean.png" alt="clean" />
                <img src="{out_img.name}" alt="{name}" />
              </div>
            </div>
            """
        )

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>P3 Perturbation Gallery · Label Padhega India</title>
  <style>
    body {{ font-family: sans-serif; background: #FFF8E7; color: #14213D; margin: 24px; }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(520px, 1fr));
      gap: 16px;
    }}
    .card {{ background: #fff; border: 1px solid #C9CED6; border-radius: 10px; padding: 12px; }}
    .meta {{ font-family: monospace; font-size: 12px; margin-bottom: 8px; color: #2F5DA8; }}
    .pair {{ display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }}
    img {{ width: 100%; height: auto; border: 1px solid #e2e8f0; }}
  </style>
</head>
<body>
  <h1>Label Padhega India — P3 Before / After Perturbation Gallery (10 perturbations)</h1>
  <div class="grid">{"".join(cards)}</div>
</body>
</html>
"""
    index = out_dir / "index.html"
    index.write_text(html, encoding="utf-8")
    return index
