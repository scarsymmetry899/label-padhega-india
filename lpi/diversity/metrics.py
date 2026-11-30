"""Deduplication (exact + perceptual hash/text similarity) and diversity metrics."""

from __future__ import annotations

import json
import math
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import imagehash
import numpy as np
from PIL import Image
from rapidfuzz import fuzz

from lpi.schemas.common import AnswerType, Difficulty, QuestionCategory
from lpi.schemas.task import Task


@dataclass(frozen=True)
class DedupeSummary:
    """Result of running exact and near-duplicate filtering on a task list."""

    kept: list[Task]
    exact_dropped: int
    near_dropped: int
    total_input: int


def _normalise_question(text: str) -> str:
    return " ".join(text.casefold().strip().split())


def _compute_phash(image_path: str) -> imagehash.ImageHash | None:
    p = Path(image_path)
    if not p.exists():
        return None
    with Image.open(p) as im:
        return imagehash.phash(im.convert("RGB"))


def deduplicate_tasks(
    tasks: list[Task],
    max_phash_hamming: int = 6,
    min_question_fuzz: float = 92.0,
) -> DedupeSummary:
    """Drop exact spec/image+question dupes and near-dupes (pHash <= 6 & fuzz >= 92)."""
    seen_exact: set[tuple[str, str]] = set()
    kept: list[Task] = []
    kept_phashes: list[tuple[imagehash.ImageHash | None, str, str]] = []
    exact_dropped = 0
    near_dropped = 0

    phash_cache: dict[str, imagehash.ImageHash | None] = {}

    for task in tasks:
        q_norm = _normalise_question(task.question)
        spec_or_img = task.source.spec_id or task.image_sha256
        exact_key = (f"{spec_or_img}:{task.image_sha256}", q_norm)
        if exact_key in seen_exact:
            exact_dropped += 1
            continue
        seen_exact.add(exact_key)

        if task.image_path not in phash_cache:
            phash_cache[task.image_path] = _compute_phash(task.image_path)
        ph = phash_cache[task.image_path]

        is_near_dupe = False
        if ph is not None:
            for prev_ph, prev_q, prev_family in kept_phashes:
                if prev_ph is None or prev_family != task.family.value:
                    continue
                if (ph - prev_ph) <= max_phash_hamming:
                    score = fuzz.token_sort_ratio(q_norm, prev_q)
                    if score >= min_question_fuzz:
                        is_near_dupe = True
                        break
        if is_near_dupe:
            near_dropped += 1
            continue

        kept.append(task)
        kept_phashes.append((ph, q_norm, task.family.value))

    return DedupeSummary(
        kept=kept,
        exact_dropped=exact_dropped,
        near_dropped=near_dropped,
        total_input=len(tasks),
    )


def shannon_entropy(counts: Counter[str]) -> float:
    """Compute base-2 Shannon entropy in bits."""
    total = sum(counts.values())
    if total <= 0:
        return 0.0
    ent = 0.0
    for c in counts.values():
        if c > 0:
            p = c / total
            ent -= p * math.log2(p)
    return round(ent, 3)


def compute_phash_histogram(tasks: list[Task], max_sample: int = 120) -> dict[str, int]:
    """Bucket pairwise pHash Hamming distances over a deterministic sample of tasks."""
    buckets = {"0-4": 0, "5-10": 0, "11-20": 0, "21+": 0}
    hashes: list[imagehash.ImageHash] = []
    seen_paths: set[str] = set()
    for t in tasks:
        if t.image_path in seen_paths:
            continue
        seen_paths.add(t.image_path)
        ph = _compute_phash(t.image_path)
        if ph is not None:
            hashes.append(ph)
        if len(hashes) >= max_sample:
            break

    for i in range(len(hashes)):
        for j in range(i + 1, len(hashes)):
            dist = int(hashes[i] - hashes[j])
            if dist <= 4:
                buckets["0-4"] += 1
            elif dist <= 10:
                buckets["5-10"] += 1
            elif dist <= 20:
                buckets["11-20"] += 1
            else:
                buckets["21+"] += 1
    return buckets


def _layout_for_task(task: Task, specs_dir: Path | None) -> str:
    if specs_dir is None or not task.source.spec_id:
        return "real_panel" if task.source.kind == "real" else "unknown"
    spec_file = specs_dir / f"{task.source.spec_id}.json"
    if not spec_file.exists():
        return "unknown"
    data = json.loads(spec_file.read_text(encoding="utf-8"))
    return str(data.get("layout_id", "unknown"))


def write_diversity_report(
    tasks: list[Task],
    dedupe: DedupeSummary | None = None,
    specs_dir: Path | None = Path("data/generated/specs"),
    out_path: Path = Path("reports/diversity.md"),
) -> Path:
    """Compute entropy, coverage matrix, numeric range, and pHash distance stats."""
    family_c = Counter(t.family.value for t in tasks)
    layout_c = Counter(_layout_for_task(t, specs_dir) for t in tasks)
    cat_c = Counter(t.category.value for t in tasks)
    tpl_c = Counter(t.template_id for t in tasks)
    lang_c = Counter(t.question_lang.value for t in tasks)
    diff_c = Counter(str(int(t.difficulty)) for t in tasks)
    pert_c = Counter(p.name for t in tasks for p in t.perturbations)
    if not pert_c:
        pert_c["clean"] = len(tasks)
    clean_count = sum(1 for t in tasks if not t.perturbations)
    if clean_count > 0:
        pert_c["clean"] = clean_count

    unans_vis = sum(1 for t in tasks if t.answer == "NOT_VISIBLE")
    unans_abs = sum(1 for t in tasks if t.answer == "NOT_ON_LABEL")
    unans_pct = (unans_vis + unans_abs) / max(1, len(tasks)) * 100.0

    num_vals = [
        float(t.answer)
        for t in tasks
        if t.answer_type == AnswerType.NUMBER and isinstance(t.answer, (Decimal, int, float))
    ]
    phash_hist = compute_phash_histogram(tasks)

    lines = [
        "# Dataset Deduplication & Diversity Report",
        "",
        f"- **Tasks in dataset:** {len(tasks)}",
        f"- **Unanswerable rate:** {unans_pct:.2f}% "
        f"(`NOT_VISIBLE`: {unans_vis}, `NOT_ON_LABEL`: {unans_abs})",
    ]
    if dedupe is not None:
        lines.append(
            f"- **Deduplication:** input={dedupe.total_input}, "
            f"exact_dropped={dedupe.exact_dropped}, near_dropped={dedupe.near_dropped}, "
            f"kept={len(dedupe.kept)}"
        )

    lines.extend(
        [
            "",
            "## Shannon Entropy by Axis",
            "",
            "| Axis | Unique Values | Entropy (bits) |",
            "|---|---|---|",
            f"| Family | {len(family_c)} | {shannon_entropy(family_c):.3f} |",
            f"| Layout | {len(layout_c)} | {shannon_entropy(layout_c):.3f} |",
            f"| Category | {len(cat_c)} | {shannon_entropy(cat_c):.3f} |",
            f"| Template | {len(tpl_c)} | {shannon_entropy(tpl_c):.3f} |",
            f"| Language | {len(lang_c)} | {shannon_entropy(lang_c):.3f} |",
            f"| Difficulty | {len(diff_c)} | {shannon_entropy(diff_c):.3f} |",
            f"| Perturbation | {len(pert_c)} | {shannon_entropy(pert_c):.3f} |",
            "",
            "## Coverage Matrix (Category x Difficulty)",
            "",
            "| Category | Easy (1) | Medium (2) | Hard (3) | Adversarial (4) | Total |",
            "|---|---|---|---|---|---|",
        ]
    )

    matrix: dict[tuple[str, int], int] = Counter(
        (t.category.value, int(t.difficulty)) for t in tasks
    )
    empty_cells = 0
    for cat in QuestionCategory:
        row_counts = [matrix.get((cat.value, int(d)), 0) for d in Difficulty]
        empty_cells += sum(1 for c in row_counts if c == 0)
        lines.append(
            f"| `{cat.value}` | {row_counts[0]} | {row_counts[1]} | "
            f"{row_counts[2]} | {row_counts[3]} | {sum(row_counts)} |"
        )
    lines.append("")
    lines.append(f"- **Empty `category x difficulty` cells:** {empty_cells}")

    if num_vals:
        arr = np.array(num_vals, dtype=float)
        lines.extend(
            [
                "",
                "## Numeric Answer Distribution",
                "",
                f"- N={len(num_vals)}, Min={arr.min():.2f}, "
                f"P10={np.percentile(arr, 10):.2f}, Median={np.percentile(arr, 50):.2f}, "
                f"P90={np.percentile(arr, 90):.2f}, Max={arr.max():.2f}",
            ]
        )

    lines.extend(
        [
            "",
            "## Pairwise Image pHash Hamming Distance Histogram",
            "",
            "| Hamming Distance Bucket | Pairs |",
            "|---|---|",
        ]
    )
    for bucket, cnt in phash_hist.items():
        lines.append(f"| `{bucket}` | {cnt} |")

    lines.extend(["", "## Counts by Perturbation", "", "| Perturbation | Count |", "|---|---|"])
    for k, v in sorted(pert_c.items(), key=lambda kv: (-kv[1], kv[0])):
        lines.append(f"| `{k}` | {v} |")

    lines.append("")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path
