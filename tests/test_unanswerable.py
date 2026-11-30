"""Tests for deliberate unanswerable tasks and oracle self-consistency checks."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from lpi.generate.labels import sample_label_spec
from lpi.perturb.pipeline import PerturbationSpec, apply_perturbation_pipeline
from lpi.questions.generator import build_synthetic_tasks
from lpi.render.renderer import BatchRenderer
from lpi.schemas.common import AnswerType, BBox, Difficulty, QuestionCategory
from lpi.schemas.task import Task
from lpi.validate.oracle import OracleConsistencyError, verify_task_consistency


def test_occluded_field_produces_not_visible_and_guard_rejects_mismatch(tmp_path: Path) -> None:
    spec = sample_label_spec(np.random.default_rng(7), category="chips", layout_id="vertical_table")
    clean_png = tmp_path / "clean.png"
    occ_png = tmp_path / "occ.png"

    with BatchRenderer() as renderer:
        art = renderer.render_spec(spec, clean_png, difficulty=Difficulty.MEDIUM)

    p_res = apply_perturbation_pipeline(
        src_png=clean_png,
        bboxes=art.bboxes,
        steps=[PerturbationSpec(name="occlusion", severity=2, target_field="per_100_total_sugars")],
        out_png=occ_png,
        rng=np.random.default_rng(7),
    )
    assert "per_100_total_sugars" in p_res.occluded_fields
    sug_box = [b for b in p_res.bboxes if b.field == "per_100_total_sugars"][0]
    assert sug_box.visible is False

    # Valid NOT_VISIBLE task passes verify_task_consistency
    valid_task = Task(
        id="t-occ-1",
        family=art.family,
        image_path=str(occ_png),
        image_sha256=p_res.image_sha256,
        question="How much total sugar per 100 g?",
        category=QuestionCategory.UNANSWERABLE,
        template_id="lookup_sugar_100g",
        difficulty=Difficulty.ADVERSARIAL,
        answer="NOT_VISIBLE",
        answer_type=AnswerType.UNANSWERABLE,
        derivation="occluded",
        evidence_bboxes=[sug_box],
        source={"kind": "synthetic", "spec_id": "spec_0"},  # type: ignore[arg-type]
        seed=7,
    )
    verify_task_consistency(valid_task, spec, p_res.bboxes)

    # Answerable task on an occluded field MUST fail verify_task_consistency
    bad_task = valid_task.model_copy(
        update={
            "answer": spec.nutrition.per_100.total_sugars.value,
            "answer_type": AnswerType.NUMBER,
            "category": QuestionCategory.LOOKUP,
            "evidence_bboxes": [
                BBox(field="per_100_total_sugars", x=10, y=10, w=20, h=20, visible=True)
            ],
        }
    )
    with pytest.raises(OracleConsistencyError):
        verify_task_consistency(bad_task, spec, p_res.bboxes)


def test_build_synthetic_tasks_smoke_and_unanswerable_rate(tmp_path: Path) -> None:
    tasks, log_path = build_synthetic_tasks(
        count=30,
        seed=42,
        out_dir=tmp_path / "gen",
        unanswerable_rate=0.15,
    )
    assert len(tasks) == 30
    assert log_path.exists()
    unans = [t for t in tasks if t.answer_type == AnswerType.UNANSWERABLE]
    assert len(unans) >= 1
    assert all(t.answer in ("NOT_VISIBLE", "NOT_ON_LABEL") for t in unans)
