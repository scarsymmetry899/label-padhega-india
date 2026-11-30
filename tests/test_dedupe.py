"""Tests for exact/near deduplication and diversity metrics."""

from __future__ import annotations

import hashlib
from decimal import Decimal
from pathlib import Path

from PIL import Image

from lpi.diversity.metrics import deduplicate_tasks, shannon_entropy, write_diversity_report
from lpi.schemas.common import AnswerType, Difficulty, Family, QuestionCategory, SourceKind
from lpi.schemas.task import Task, TaskSource


def _make_img(path: Path, color: tuple[int, int, int]) -> str:
    img = Image.new("RGB", (120, 90), color=color)
    # Draw distinct pattern so pHash separates different images
    for x in range(10, 100, 12):
        for y in range(10, 80, 12):
            if (x + y + color[0]) % 3 == 0:
                img.putpixel((x, y), (20, 33, 61))
    img.save(path)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _task(
    tid: str,
    img: Path,
    sha: str,
    question: str,
    cat: QuestionCategory = QuestionCategory.LOOKUP,
    diff: Difficulty = Difficulty.EASY,
    spec_id: str = "s1",
) -> Task:
    return Task(
        id=tid,
        family=Family.FOOD_LABEL,
        image_path=str(img),
        image_sha256=sha,
        question=question,
        category=cat,
        template_id="lookup_sugar_100g",
        difficulty=diff,
        answer=Decimal("12.5"),
        answer_type=AnswerType.NUMBER,
        unit="g",
        derivation="12.5 g",
        source=TaskSource(kind=SourceKind.SYNTHETIC, spec_id=spec_id),
        seed=42,
    )


def test_deduplicate_catches_exact_and_near_duplicates(tmp_path: Path) -> None:
    img1 = tmp_path / "img1.png"
    img2 = tmp_path / "img2.png"
    sha1 = _make_img(img1, (255, 248, 231))
    # Tiny 1-pixel tweak -> same pHash (Hamming 0), different sha256
    im = Image.open(img1)
    im.putpixel((0, 0), (254, 248, 231))
    im.save(img2)
    sha2 = hashlib.sha256(img2.read_bytes()).hexdigest()

    t1 = _task("t1", img1, sha1, "How much total sugar is declared per 100 g?")
    t_exact = _task("t2", img1, sha1, "How much total sugar is declared per 100 g?")
    t_near = _task("t3", img2, sha2, "How much total sugar is declared per 100g?", spec_id="s2")
    t_diff_q = _task(
        "t4", img1, sha1, "What is the printed MRP in rupees?", cat=QuestionCategory.ARITHMETIC
    )

    summary = deduplicate_tasks([t1, t_exact, t_near, t_diff_q])
    assert summary.exact_dropped == 1
    assert summary.near_dropped == 1
    assert [t.id for t in summary.kept] == ["t1", "t4"]

    out = write_diversity_report(
        summary.kept, dedupe=summary, specs_dir=None, out_path=tmp_path / "div.md"
    )
    text = out.read_text(encoding="utf-8")
    assert "Shannon Entropy" in text
    assert "exact_dropped=1, near_dropped=1" in text
    assert shannon_entropy({"a": 2, "b": 2}) == 1.0  # type: ignore[arg-type]
