"""Offline tests for P6 model adapters, scoring, cost guard, and leaderboard."""

from __future__ import annotations

import asyncio
import hashlib
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from PIL import Image

from lpi.evalh.adapters import ModelAdapter, ModelSpec, parse_model_json
from lpi.evalh.runner import BudgetExceededError, run_evaluation
from lpi.evalh.scorer import score_result, write_leaderboard_and_failures
from lpi.schemas.common import AnswerType, Difficulty, Family, QuestionCategory, SourceKind
from lpi.schemas.eval import ScoreStatus
from lpi.schemas.task import PerturbationRecord, Task, TaskSource


def _sample_tasks(tmp_path: Path) -> list[Task]:
    img = tmp_path / "img.png"
    Image.new("RGB", (60, 40), color=(255, 255, 255)).save(img)
    sha = hashlib.sha256(img.read_bytes()).hexdigest()
    return [
        Task(
            id="t-num",
            family=Family.FOOD_LABEL,
            image_path=str(img),
            image_sha256=sha,
            question="How much total sugar per 100 g?",
            category=QuestionCategory.LOOKUP,
            template_id="lookup_sugar_100g",
            difficulty=Difficulty.EASY,
            perturbations=[],
            answer=Decimal("1.5"),
            answer_type=AnswerType.NUMBER,
            unit="g",
            tolerance=Decimal("0.05"),
            derivation="1.5 g",
            source=TaskSource(kind=SourceKind.SYNTHETIC, spec_id="s1"),
            seed=42,
        ),
        Task(
            id="t-unans",
            family=Family.FOOD_LABEL,
            image_path=str(img),
            image_sha256=sha,
            question="How much total sugar per 100 g?",
            category=QuestionCategory.UNANSWERABLE,
            template_id="lookup_sugar_100g",
            difficulty=Difficulty.ADVERSARIAL,
            perturbations=[PerturbationRecord(name="glare", severity=2, params={})],
            answer="NOT_VISIBLE",
            answer_type=AnswerType.UNANSWERABLE,
            derivation="occluded",
            source=TaskSource(kind=SourceKind.SYNTHETIC, spec_id="s1"),
            seed=42,
        ),
        Task(
            id="t-list",
            family=Family.FOOD_LABEL,
            image_path=str(img),
            image_sha256=sha,
            question="List INS codes.",
            category=QuestionCategory.ADDITIVE,
            template_id="additive_list_ins",
            difficulty=Difficulty.MEDIUM,
            perturbations=[PerturbationRecord(name="glare", severity=1, params={})],
            answer=["INS 322", "INS 627"],
            answer_type=AnswerType.LIST,
            derivation="INS list",
            source=TaskSource(kind=SourceKind.SYNTHETIC, spec_id="s1"),
            seed=42,
        ),
    ]


def test_parse_model_json_variants() -> None:
    ans, unit, conf, err = parse_model_json(
        '```json\n{"answer": 1500, "unit": "mg", "confidence": 0.9}\n```'
    )
    assert ans == Decimal("1500")
    assert unit == "mg"
    assert conf == 0.9
    assert err is None

    ans2, _u2, _c2, err2 = parse_model_json("Sorry, I cannot process this.")
    assert ans2 is None
    assert err2 is not None and "malformed_json" in err2


@pytest.mark.parametrize("provider", ["gemini", "openai", "anthropic", "openrouter"])
def test_mocked_adapters_and_scoring(tmp_path: Path, provider: str) -> None:
    tasks = _sample_tasks(tmp_path)

    def handler(request: httpx.Request) -> httpx.Response:
        # Return valid JSON for t-num (1500 mg == 1.5 g!), t-unans, and t-list
        if "t-num" in str(request.content) or "How much" in str(request.content):
            payload = '{"answer": 1500, "unit": "mg", "confidence": 0.95}'
        elif "List INS" in str(request.content):
            payload = '{"answer": ["E322", "INS 627"], "unit": null, "confidence": 0.8}'
        else:
            payload = '{"answer": "not_json"'

        if provider == "gemini":
            return httpx.Response(
                200,
                json={
                    "candidates": [{"content": {"parts": [{"text": payload}]}}],
                    "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 15},
                },
            )
        if provider == "anthropic":
            return httpx.Response(
                200,
                json={
                    "content": [{"text": payload}],
                    "usage": {"input_tokens": 100, "output_tokens": 15},
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": payload}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 15},
            },
        )

    spec = ModelSpec(
        id=f"mock-{provider}",
        display_name=provider,
        provider=provider,
        model_name="test-model",
        env_key="DUMMY",
        input_cost_per_1m=Decimal("0.15"),
        output_cost_per_1m=Decimal("0.60"),
    )
    adapter = ModelAdapter(spec, api_key="test-key", transport=httpx.MockTransport(handler))
    results, scores, skipped = asyncio.run(
        run_evaluation(
            tasks=tasks,
            limit=10,
            cache_dir=tmp_path / f"cache_{provider}",
            results_dir=tmp_path / f"rep_{provider}",
            adapters_override=[adapter],
        )
    )
    assert skipped == []
    assert len(results) == 3
    assert scores[0].status == ScoreStatus.CORRECT  # 1500 mg converted to 1.5 g!
    assert scores[1].status == ScoreStatus.HALLUCINATED  # answered 1500 mg on NOT_VISIBLE!
    assert scores[2].status == ScoreStatus.CORRECT  # E322 == INS 322 via alias normaliser!


def test_malformed_json_dry_run_budget_and_reports(tmp_path: Path) -> None:
    tasks = _sample_tasks(tmp_path)

    # Dry-run writes cost.md without running models
    r_dry, s_dry, _ = asyncio.run(
        run_evaluation(tasks=tasks, dry_run=True, limit=3, results_dir=tmp_path / "dry")
    )
    assert r_dry == [] and s_dry == []
    assert (tmp_path / "dry" / "cost.md").exists()

    # Budget cap exceeded raises BudgetExceededError
    expensive = ModelSpec(
        id="expensive",
        display_name="Expensive",
        provider="openai",
        model_name="x",
        env_key="DUMMY",
        input_cost_per_1m=Decimal("5000.0"),
        output_cost_per_1m=Decimal("5000.0"),
    )
    ad = ModelAdapter(expensive, api_key="k")
    with pytest.raises(BudgetExceededError):
        asyncio.run(
            run_evaluation(
                tasks=tasks,
                limit=3,
                budget_cap_override=Decimal("0.01"),
                results_dir=tmp_path / "exp",
                adapters_override=[ad],
            )
        )

    # Malformed JSON -> ERROR status + leaderboard/failures generation
    def bad_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "not valid json"}}], "usage": {}},
        )

    cheap = ModelSpec(
        id="bad-json-model",
        display_name="Bad",
        provider="openai",
        model_name="m",
        env_key="DUMMY",
        input_cost_per_1m=Decimal("0.1"),
        output_cost_per_1m=Decimal("0.1"),
    )
    bad_ad = ModelAdapter(cheap, api_key="k", transport=httpx.MockTransport(bad_handler))
    results, scores, _ = asyncio.run(
        run_evaluation(
            tasks=tasks,
            limit=3,
            cache_dir=tmp_path / "cache_bad",
            results_dir=tmp_path / "rep_bad",
            adapters_override=[bad_ad],
        )
    )
    assert all(sc.status == ScoreStatus.ERROR for sc in scores)
    md_p, html_p, json_p, fail_p = write_leaderboard_and_failures(
        tasks, results, scores, reports_dir=tmp_path / "rep_bad"
    )
    assert md_p.exists() and html_p.exists() and json_p.exists() and fail_p.exists()
    assert (
        "Ratta maara"
        in score_result(
            tasks[1], results[0].model_copy(update={"error": None, "parsed_answer": "5 g"})
        ).notes
    )
