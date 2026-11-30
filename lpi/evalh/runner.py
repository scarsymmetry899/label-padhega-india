"""Async evaluation runner with disk caching, budget cap, dry-run, and retry."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from diskcache import Cache

from lpi.evalh.adapters import ModelAdapter, ModelSpec, load_model_configs, prompt_hash
from lpi.evalh.scorer import score_result, write_leaderboard_and_failures
from lpi.schemas.eval import ModelResult, ScoreRecord
from lpi.schemas.task import Task

IST = timezone(timedelta(hours=5, minutes=30))


class BudgetExceededError(RuntimeError):
    """Raised when estimated or cumulative API spend would exceed budget_cap_usd."""


def estimate_dry_run_cost(
    models: list[ModelSpec],
    num_tasks: int,
    avg_input_tokens: int = 850,
    avg_output_tokens: int = 45,
) -> dict[str, Decimal]:
    """Estimate USD cost per model for `num_tasks` before making any API call."""
    out: dict[str, Decimal] = {}
    for m in models:
        in_cost = Decimal(num_tasks * avg_input_tokens) * m.input_cost_per_1m / Decimal("1000000")
        out_cost = (
            Decimal(num_tasks * avg_output_tokens) * m.output_cost_per_1m / Decimal("1000000")
        )
        out[m.id] = (in_cost + out_cost).quantize(Decimal("0.0001"))
    return out


def write_cost_report(
    costs: dict[str, Decimal],
    budget_cap: Decimal,
    num_tasks: int,
    is_dry_run: bool,
    out_path: Path = Path("reports/cost.md"),
) -> Path:
    """Log estimated or actual spend per model to reports/cost.md."""
    now_ist = datetime.now(tz=IST).isoformat(timespec="seconds")
    total = sum(costs.values(), Decimal("0"))
    lines = [
        "# Evaluation Cost Log",
        "",
        f"- **Timestamp (IST):** `{now_ist}`",
        f"- **Mode:** {'DRY RUN (estimated)' if is_dry_run else 'EXECUTED'}",
        f"- **Tasks:** {num_tasks}",
        f"- **Budget cap:** ${budget_cap:.2f}",
        f"- **Total USD:** ${total:.4f}",
        "",
        "| Model | Cost (USD) |",
        "|---|---|",
    ]
    for model_id, usd in costs.items():
        lines.append(f"| `{model_id}` | ${usd:.4f} |")
    lines.append("")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


async def run_evaluation(
    tasks: list[Task],
    model_ids: list[str] | None = None,
    limit: int = 100,
    dry_run: bool = False,
    concurrency: int = 4,
    budget_cap_override: Decimal | None = None,
    cache_dir: Path = Path("data/raw/eval_cache"),
    results_dir: Path = Path("reports"),
    adapters_override: list[ModelAdapter] | None = None,
) -> tuple[list[ModelResult], list[ScoreRecord], list[str]]:
    """Run selected available models on up to `limit` tasks with caching and budget guard."""
    cap, specs = load_model_configs()
    if budget_cap_override is not None:
        cap = budget_cap_override

    selected_specs = [
        s for s in specs if model_ids is None or s.id in model_ids or s.provider in model_ids
    ]
    subset = tasks[:limit]

    if dry_run:
        est = estimate_dry_run_cost(selected_specs, len(subset))
        write_cost_report(est, cap, len(subset), is_dry_run=True, out_path=results_dir / "cost.md")
        return [], [], []

    adapters = adapters_override or [ModelAdapter(s) for s in selected_specs]
    skipped: list[str] = []
    active: list[ModelAdapter] = []
    for ad in adapters:
        if ad.is_available():
            active.append(ad)
        else:
            skipped.append(ad.spec.id)

    est = estimate_dry_run_cost([a.spec for a in active], len(subset))
    if sum(est.values(), Decimal("0")) > cap:
        raise BudgetExceededError(
            f"Estimated cost ${sum(est.values()):.4f} exceeds budget cap ${cap:.2f}"
        )

    cache_dir.mkdir(parents=True, exist_ok=True)
    cache = Cache(str(cache_dir))
    sem = asyncio.Semaphore(concurrency)
    all_results: list[ModelResult] = []
    all_scores: list[ScoreRecord] = []
    spend_by_model: dict[str, Decimal] = {a.spec.id: Decimal("0") for a in active}
    total_spend = Decimal("0")

    try:
        for adapter in active:

            async def _eval_one(t: Task, ad: ModelAdapter = adapter) -> ModelResult:
                key = f"{ad.spec.id}:{t.id}:{prompt_hash(t.question)}"
                cached = cache.get(key)
                if isinstance(cached, str):
                    return ModelResult.model_validate_json(cached)
                async with sem:
                    res = await ad.answer(t)
                cache.set(key, res.model_dump_json())
                return res

            model_results = await asyncio.gather(*[_eval_one(t) for t in subset])
            for t, res in zip(subset, model_results, strict=True):
                total_spend += res.cost_usd
                spend_by_model[adapter.spec.id] += res.cost_usd
                if total_spend > cap:
                    raise BudgetExceededError(
                        f"Cumulative spend ${total_spend:.4f} exceeded ${cap:.2f}"
                    )
                all_results.append(res)
                all_scores.append(score_result(t, res))
    finally:
        cache.close()

    results_dir.mkdir(parents=True, exist_ok=True)
    with (results_dir / "model_results.jsonl").open("w", encoding="utf-8") as fh:
        for r in all_results:
            fh.write(r.model_dump_json() + "\n")
    with (results_dir / "scores.jsonl").open("w", encoding="utf-8") as fh:
        for s in all_scores:
            fh.write(s.model_dump_json() + "\n")

    write_cost_report(
        spend_by_model, cap, len(subset), is_dry_run=False, out_path=results_dir / "cost.md"
    )
    if all_results:
        write_leaderboard_and_failures(subset, all_results, all_scores, reports_dir=results_dir)
    return all_results, all_scores, skipped
