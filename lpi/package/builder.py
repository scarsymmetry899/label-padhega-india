"""Reproducible task package builder, manifest checksum writer, and external scorer."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from PIL import Image

from lpi.diversity.metrics import deduplicate_tasks
from lpi.evalh.adapters import parse_model_json
from lpi.evalh.scorer import aggregate_model_scores, score_result
from lpi.questions.generator import (
    build_real_anchor_tasks,
    load_tasks_jsonl,
    revalidate_task_package,
)
from lpi.schemas.common import Family, SourceKind
from lpi.schemas.eval import ModelResult, ScoreRecord
from lpi.schemas.manifest import Manifest, PackageFileEntry
from lpi.schemas.task import Task

IST = timezone(timedelta(hours=5, minutes=30))
MAX_SAMPLE_PACKAGE_BYTES = 25 * 1024 * 1024


def _git_sha() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], stderr=subprocess.DEVNULL
        )
        return out.decode("utf-8").strip() or "unknown"
    except Exception:
        return "unknown"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _copy_image_compact(src: Path, dst_jpg: Path, quality: int = 86) -> str:
    """Save image as compact JPEG (if PNG) so committed sample package stays <= 25 MB."""
    dst_jpg.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src) as im:
        im.convert("RGB").save(dst_jpg, format="JPEG", quality=quality, optimize=True)
    return _sha256_file(dst_jpg)


def build_task_package(
    out_dir: Path = Path("packages/lpi-sample-v1"),
    synthetic_tasks_path: Path = Path("data/generated/tasks.jsonl"),
    specs_src_dir: Path = Path("data/generated/specs"),
    verified_real_path: Path = Path("data/real/verified.jsonl"),
    synthetic_limit: int = 300,
    real_limit: int = 51,
    seed: int = 42,
    jpeg_quality: int = 86,
) -> Manifest:
    """Package deduplicated synthetic + verified real tasks with manifest checksums."""
    if out_dir.exists():
        shutil.rmtree(out_dir)
    images_dir = out_dir / "images"
    specs_dir = out_dir / "specs"
    images_dir.mkdir(parents=True, exist_ok=True)
    specs_dir.mkdir(parents=True, exist_ok=True)

    raw_syn = load_tasks_jsonl(synthetic_tasks_path)
    deduped = deduplicate_tasks(raw_syn).kept
    selected_syn = deduped[:synthetic_limit]

    real_tasks = build_real_anchor_tasks(verified_path=verified_real_path, seed=seed)[:real_limit]
    combined = selected_syn + real_tasks

    packaged_tasks: list[Task] = []
    copied_specs: set[str] = set()
    copied_images: dict[str, tuple[str, str]] = {}

    for task in combined:
        src_img = Path(task.image_path)
        if not src_img.exists():
            continue
        rel_img = f"images/{task.id}.jpg"
        dst_img = out_dir / rel_img
        img_sha = _copy_image_compact(src_img, dst_img, quality=jpeg_quality)
        copied_images[task.image_path] = (rel_img, img_sha)

        sec_rel: str | None = None
        sec_sha: str | None = None
        if task.secondary_image_path and Path(task.secondary_image_path).exists():
            sec_src = Path(task.secondary_image_path)
            sec_rel = f"images/{task.id}_b.jpg"
            sec_sha = _copy_image_compact(sec_src, out_dir / sec_rel, quality=jpeg_quality)

        if task.source.spec_id and task.source.spec_id not in copied_specs:
            src_spec = specs_src_dir / f"{task.source.spec_id}.json"
            if src_spec.exists():
                shutil.copy2(src_spec, specs_dir / src_spec.name)
                copied_specs.add(task.source.spec_id)

        packaged_tasks.append(
            task.model_copy(
                update={
                    "image_path": rel_img,
                    "image_sha256": img_sha,
                    "secondary_image_path": sec_rel,
                    "secondary_image_sha256": sec_sha,
                }
            )
        )

    tasks_out = out_dir / "tasks.jsonl"
    with tasks_out.open("w", encoding="utf-8") as fh:
        for t in packaged_tasks:
            fh.write(t.model_dump_json() + "\n")

    checked, failures = revalidate_task_package(tasks_out, specs_dir)
    val_log = out_dir / "validation.log"
    val_entry = {
        "timestamp": datetime.now(tz=IST).isoformat(timespec="seconds"),
        "checked_synthetic": checked,
        "oracle_failures": failures,
        "total_packaged": len(packaged_tasks),
    }
    val_log.write_text(json.dumps(val_entry) + "\n", encoding="utf-8")
    if failures > 0:
        raise RuntimeError(f"Package validation failed with {failures} oracle errors")

    syn_n = sum(1 for t in packaged_tasks if t.source.kind == SourceKind.SYNTHETIC)
    real_n = sum(1 for t in packaged_tasks if t.source.kind == SourceKind.REAL)
    readme_text = f"""# {out_dir.name} — Label Padhega India Task Package

- **Total tasks:** {len(packaged_tasks)} ({syn_n} synthetic, {real_n} real Open Food Facts anchors)
- **Seed:** `{seed}`
- **Oracle validation:** `{checked}` synthetic tasks re-verified with `0` errors (`validation.log`)

## Quick Load & Score

```bash
uv run lpi score --package {out_dir.as_posix()} --predictions preds.jsonl
```

`preds.jsonl` expects one JSON object per line:
```json
{{"task_id": "lpi-food-42-0000", "answer": 18.4, "unit": "g", "confidence": 0.92}}
```

## Licences & Attribution
- Synthetic images & code: MIT License.
- Real-label data & images: Contains data from Open Food Facts (ODbL 1.0 / DbCL 1.0);
  images CC BY-SA 3.0+, © Open Food Facts contributors.
"""
    (out_dir / "README.md").write_text(readme_text, encoding="utf-8")

    file_entries: list[PackageFileEntry] = []
    total_bytes = 0
    for fpath in sorted(p for p in out_dir.rglob("*") if p.is_file() and p.name != "manifest.json"):
        rel = fpath.relative_to(out_dir).as_posix()
        size = fpath.stat().st_size
        total_bytes += size
        file_entries.append(PackageFileEntry(path=rel, sha256=_sha256_file(fpath), size_bytes=size))

    if total_bytes > MAX_SAMPLE_PACKAGE_BYTES:
        raise RuntimeError(
            f"Package size {total_bytes} bytes exceeds 25 MB limit ({MAX_SAMPLE_PACKAGE_BYTES})"
        )

    fam_counts = Counter(t.family for t in packaged_tasks)
    manifest = Manifest(
        package_name=out_dir.name,
        version="0.1.0",
        schema_version="0.1.0",
        seed=seed,
        git_sha=_git_sha(),
        created_at=datetime.now(tz=IST),
        total_tasks=len(packaged_tasks),
        synthetic_tasks=sum(1 for t in packaged_tasks if t.source.kind == SourceKind.SYNTHETIC),
        real_tasks=sum(1 for t in packaged_tasks if t.source.kind == SourceKind.REAL),
        family_counts={Family(k): v for k, v in fam_counts.items()},
        licence_notes=(
            "Synthetic assets: MIT. Real anchors: Contains data from Open Food Facts (ODbL); "
            "images CC BY-SA, © Open Food Facts contributors."
        ),
        files=file_entries,
    )
    (out_dir / "manifest.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    return manifest


def score_predictions_package(
    package_dir: Path,
    predictions_path: Path,
    model_id: str = "external-model",
) -> dict[str, Any]:
    """Score an external predictions JSONL against a packaged LPI dataset."""
    tasks = load_tasks_jsonl(package_dir / "tasks.jsonl")
    task_map = {t.id: t for t in tasks}

    results: list[ModelResult] = []
    scores: list[ScoreRecord] = []
    now = datetime.now(tz=IST)

    with predictions_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            text = line.strip()
            if not text:
                continue
            obj = json.loads(text)
            tid = str(obj["task_id"])
            task = task_map.get(tid)
            if task is None:
                continue
            mid = str(obj.get("model_id") or model_id)
            if "raw_response" in obj and "answer" not in obj:
                parsed_ans, parsed_unit, conf, err = parse_model_json(str(obj["raw_response"]))
                raw_resp = str(obj["raw_response"])
            else:
                raw_resp = json.dumps(obj)
                parsed_ans, parsed_unit, conf, err = parse_model_json(raw_resp)

            res = ModelResult(
                task_id=tid,
                model_id=mid,
                raw_response=raw_resp,
                parsed_answer=parsed_ans,
                parsed_unit=parsed_unit,
                confidence=conf,
                latency_ms=float(obj.get("latency_ms", 0.0)),
                cost_usd=Decimal(str(obj.get("cost_usd", "0"))),
                error=err,
                recorded_at=now,
            )
            results.append(res)
            scores.append(score_result(task, res))

    aggs = aggregate_model_scores(tasks, results, scores)
    return {
        "scored_tasks": len(scores),
        "correct": sum(1 for s in scores if s.is_correct),
        "leaderboard": [
            {
                "model_id": a.model_id,
                "overall_acc": a.overall_acc,
                "by_family": a.by_family,
                "abstention_f1": a.abstention_f1,
                "remark": a.remark,
            }
            for a in aggs
        ],
    }
