"""Tests for deterministic P3 image perturbations and bbox geometry transforms."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from lpi.perturb.pipeline import (
    PerturbationSpec,
    apply_perturbation_pipeline,
    build_p3_gallery,
    sample_perturbations_for_difficulty,
)
from lpi.perturb.transforms import PERTURBATION_NAMES
from lpi.schemas.common import BBox, Difficulty


def _make_sample_canvas(path: Path, width: int = 400, height: int = 300) -> list[BBox]:
    img = Image.new("RGB", (width, height), color=(255, 255, 255))
    # Draw dark text-like rectangle inside target bbox so contrast_std > threshold
    arr = np.array(img)
    arr[60:80, 50:170] = (20, 33, 61)
    arr[64:76, 60:160] = (255, 255, 255)
    arr[66:74, 70:120] = (20, 33, 61)
    arr[150:180, 200:320] = (20, 33, 61)
    arr[156:174, 210:310] = (255, 248, 231)
    Image.fromarray(arr).save(path)
    return [
        BBox(field="per_100_total_sugars", x=50.0, y=60.0, w=120.0, h=20.0),
        BBox(field="mrp_inr", x=200.0, y=150.0, w=120.0, h=30.0),
    ]


def test_all_10_perturbations_deterministic_and_bounds_safe(tmp_path: Path) -> None:
    src = tmp_path / "clean.png"
    boxes = _make_sample_canvas(src)
    assert len(PERTURBATION_NAMES) >= 8

    for idx, name in enumerate(PERTURBATION_NAMES):
        out1 = tmp_path / f"{name}_1.png"
        out2 = tmp_path / f"{name}_2.png"
        steps = [PerturbationSpec(name=name, severity=(idx % 3) + 1)]
        r1 = apply_perturbation_pipeline(src, boxes, steps, out1, np.random.default_rng(123 + idx))
        r2 = apply_perturbation_pipeline(src, boxes, steps, out2, np.random.default_rng(123 + idx))
        assert r1.image_sha256 == r2.image_sha256
        assert r1.bboxes == r2.bboxes
        for b in r1.bboxes:
            assert 0.0 <= b.x < r1.width
            assert 0.0 <= b.y < r1.height
            assert b.x + b.w <= r1.width + 0.5
            assert b.y + b.h <= r1.height + 0.5


def test_rotation_tracks_bbox_corners(tmp_path: Path) -> None:
    src = tmp_path / "rot_src.png"
    boxes = _make_sample_canvas(src, width=400, height=300)
    res = apply_perturbation_pipeline(
        src,
        boxes,
        [PerturbationSpec(name="rotation", severity=2)],
        tmp_path / "rot_out.png",
        np.random.default_rng(42),
    )
    assert res.width >= 400 or res.height >= 300
    assert res.records[0].params["angle_deg"] != 0.0
    # Box moved cleanly inside expanded frame
    assert res.bboxes[0].w > boxes[0].w or res.bboxes[0].h > boxes[0].h


def test_targeted_occlusion_marks_field_invisible(tmp_path: Path) -> None:
    src = tmp_path / "occ_src.png"
    boxes = _make_sample_canvas(src)
    res = apply_perturbation_pipeline(
        src,
        boxes,
        [PerturbationSpec(name="occlusion", severity=2, target_field="per_100_total_sugars")],
        tmp_path / "occ_out.png",
        np.random.default_rng(9),
    )
    assert "per_100_total_sugars" in res.occluded_fields
    sug_box = [b for b in res.bboxes if b.field == "per_100_total_sugars"][0]
    assert sug_box.visible is False
    mrp_box = [b for b in res.bboxes if b.field == "mrp_inr"][0]
    assert mrp_box.visible is True


def test_difficulty_sampler_and_p3_gallery(tmp_path: Path) -> None:
    assert sample_perturbations_for_difficulty(np.random.default_rng(1), Difficulty.EASY) == []
    med = sample_perturbations_for_difficulty(np.random.default_rng(1), Difficulty.MEDIUM)
    assert 1 <= len(med) <= 2 and all(s.severity == 1 for s in med)
    hard = sample_perturbations_for_difficulty(np.random.default_rng(1), Difficulty.HARD)
    assert 2 <= len(hard) <= 3 and all(s.severity == 2 for s in hard)

    src = tmp_path / "gal_src.png"
    boxes = _make_sample_canvas(src)
    index = build_p3_gallery(src, boxes, out_dir=tmp_path / "gal", seed=42)
    assert index.exists()
    assert "glare" in index.read_text(encoding="utf-8")
