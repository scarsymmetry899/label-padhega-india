"""Tests for P7 task package builder, manifest checksums, size cap, and external scorer."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from lpi.package.builder import build_task_package, score_predictions_package
from lpi.questions.generator import build_synthetic_tasks, load_tasks_jsonl
from lpi.schemas.manifest import Manifest


def test_build_package_and_score_external_predictions(tmp_path: Path) -> None:
    gen_dir = tmp_path / "gen"
    tasks, _ = build_synthetic_tasks(count=12, seed=42, out_dir=gen_dir, unanswerable_rate=0.1)
    assert len(tasks) == 12

    pkg_dir = tmp_path / "pkg-v1"
    manifest = build_task_package(
        out_dir=pkg_dir,
        synthetic_tasks_path=gen_dir / "tasks.jsonl",
        specs_src_dir=gen_dir / "specs",
        verified_real_path=tmp_path / "none.jsonl",
        synthetic_limit=12,
        real_limit=0,
        seed=42,
    )
    assert manifest.total_tasks >= 8
    assert (pkg_dir / "manifest.json").exists()
    assert (pkg_dir / "validation.log").exists()
    assert (pkg_dir / "README.md").exists()

    loaded_manifest = Manifest.model_validate_json(
        (pkg_dir / "manifest.json").read_text(encoding="utf-8")
    )
    for entry in loaded_manifest.files:
        fpath = pkg_dir / entry.path
        assert fpath.exists()
        assert hashlib.sha256(fpath.read_bytes()).hexdigest() == entry.sha256

    # Build a predictions JSONL matching ground truth for first 5 packaged tasks
    pkg_tasks = load_tasks_jsonl(pkg_dir / "tasks.jsonl")
    preds_file = tmp_path / "preds.jsonl"
    with preds_file.open("w", encoding="utf-8") as fh:
        for t in pkg_tasks[:5]:
            ans = float(t.answer) if hasattr(t.answer, "quantize") else t.answer
            fh.write(
                json.dumps({"task_id": t.id, "answer": ans, "unit": t.unit, "confidence": 0.95})
                + "\n"
            )

    summary = score_predictions_package(pkg_dir, preds_file, model_id="test-submission")
    assert summary["scored_tasks"] == 5
    assert summary["correct"] == 5
    assert summary["leaderboard"][0]["overall_acc"] == 100.0
