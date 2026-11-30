"""Deterministic scoring, aggregation, rule-based remarks, and leaderboard/failure reports."""

from __future__ import annotations

import html
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from lpi.schemas.common import AnswerType, Family
from lpi.schemas.eval import ModelResult, ScoreRecord, ScoreStatus
from lpi.schemas.task import Task
from lpi.validate.normalise import (
    convert_value_to_unit,
    normalise_text,
    normalise_unanswerable,
    parse_numeric_and_unit,
)


def _to_bool(val: Any) -> bool | None:
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        s = val.strip().lower()
        if s in ("true", "yes", "1", "high"):
            return True
        if s in ("false", "no", "0", "not high"):
            return False
    return None


def score_result(task: Task, result: ModelResult) -> ScoreRecord:
    """Deterministically score a single ModelResult against a Task's oracle ground truth."""
    if result.error or result.parsed_answer is None:
        return ScoreRecord(
            task_id=task.id,
            model_id=result.model_id,
            status=ScoreStatus.ERROR,
            is_correct=False,
            notes=result.error or "empty_answer",
        )

    parsed = result.parsed_answer

    if task.answer_type == AnswerType.UNANSWERABLE:
        if isinstance(parsed, str):
            norm_abs = normalise_unanswerable(parsed)
            if norm_abs == task.answer:
                return ScoreRecord(
                    task_id=task.id,
                    model_id=result.model_id,
                    status=ScoreStatus.ABSTAIN_CORRECT,
                    is_correct=True,
                    notes="Abstained accurately",
                )
        return ScoreRecord(
            task_id=task.id,
            model_id=result.model_id,
            status=ScoreStatus.HALLUCINATED,
            is_correct=False,
            notes="Ratta maara (hallucinated on unanswerable)",
        )

    if task.answer_type == AnswerType.NUMBER:
        expected = Decimal(str(task.answer))
        tol = task.tolerance if task.tolerance is not None else Decimal("0.05")
        if isinstance(parsed, (Decimal, int, float)) and not isinstance(parsed, bool):
            num: Decimal | None = Decimal(str(parsed))
            obs_unit = result.parsed_unit
        elif isinstance(parsed, str):
            num, det_unit = parse_numeric_and_unit(parsed)
            obs_unit = result.parsed_unit or det_unit
        else:
            num, obs_unit = None, None

        if num is None:
            return ScoreRecord(
                task_id=task.id,
                model_id=result.model_id,
                status=ScoreStatus.WRONG,
                is_correct=False,
                notes="non_numeric_output",
            )

        if task.unit and obs_unit:
            converted = convert_value_to_unit(num, obs_unit, task.unit)
            if converted is None:
                return ScoreRecord(
                    task_id=task.id,
                    model_id=result.model_id,
                    status=ScoreStatus.WRONG,
                    is_correct=False,
                    notes=f"unit_mismatch:{obs_unit}!={task.unit}",
                )
            num = converted

        abs_err = abs(expected - num)
        if abs_err == Decimal("0"):
            return ScoreRecord(
                task_id=task.id,
                model_id=result.model_id,
                status=ScoreStatus.CORRECT,
                is_correct=True,
                abs_error=Decimal("0"),
            )
        if abs_err <= tol:
            return ScoreRecord(
                task_id=task.id,
                model_id=result.model_id,
                status=ScoreStatus.WITHIN_TOLERANCE,
                is_correct=True,
                abs_error=abs_err.quantize(Decimal("0.01")),
            )
        return ScoreRecord(
            task_id=task.id,
            model_id=result.model_id,
            status=ScoreStatus.WRONG,
            is_correct=False,
            abs_error=abs_err.quantize(Decimal("0.01")),
            notes=f"expected={expected}, got={num}",
        )

    if task.answer_type == AnswerType.BOOL:
        obs_b = _to_bool(parsed)
        ok = obs_b is bool(task.answer)
        return ScoreRecord(
            task_id=task.id,
            model_id=result.model_id,
            status=ScoreStatus.CORRECT if ok else ScoreStatus.WRONG,
            is_correct=ok,
        )

    if task.answer_type == AnswerType.CHOICE:
        ok = (
            isinstance(parsed, str)
            and parsed.strip().casefold() == str(task.answer).strip().casefold()
        )
        return ScoreRecord(
            task_id=task.id,
            model_id=result.model_id,
            status=ScoreStatus.CORRECT if ok else ScoreStatus.WRONG,
            is_correct=ok,
        )

    if task.answer_type == AnswerType.LIST:
        exp_set = (
            {normalise_text(str(x)) for x in task.answer}
            if isinstance(task.answer, list)
            else set()
        )
        if isinstance(parsed, list):
            obs_set = {normalise_text(str(x)) for x in parsed}
        elif isinstance(parsed, str):
            obs_set = {normalise_text(part) for part in parsed.split(",") if part.strip()}
        else:
            obs_set = set()
        ok = obs_set == exp_set
        return ScoreRecord(
            task_id=task.id,
            model_id=result.model_id,
            status=ScoreStatus.CORRECT if ok else ScoreStatus.WRONG,
            is_correct=ok,
            notes="" if ok else f"expected={sorted(exp_set)}, got={sorted(obs_set)}",
        )

    # AnswerType.TEXT
    ok = normalise_text(str(parsed)) == normalise_text(str(task.answer))
    return ScoreRecord(
        task_id=task.id,
        model_id=result.model_id,
        status=ScoreStatus.CORRECT if ok else ScoreStatus.WRONG,
        is_correct=ok,
    )


@dataclass(frozen=True)
class ModelAggregate:
    """Aggregated leaderboard metrics for one model."""

    model_id: str
    total: int
    overall_acc: float
    by_family: dict[str, float]
    by_difficulty: dict[str, float]
    by_perturbation: dict[str, float]
    by_category: dict[str, float]
    by_language: dict[str, float]
    robustness_drop: float
    abstention_f1: float
    hallucinations: int
    cost_per_100_usd: float
    latency_p50_ms: float
    avg_conf_correct: float | None
    avg_conf_wrong: float | None
    remark: str


def _pct(hits: int, total: int) -> float:
    return round((hits / total * 100.0) if total > 0 else 0.0, 1)


def _generate_rule_remark(
    overall: float,
    clean_acc: float,
    by_pert: dict[str, float],
    hallucinations: int,
    by_fam: dict[str, float],
    by_lang: dict[str, float],
) -> str:
    """Generate a red-ink tuition-teacher remark strictly from score rules (never an LLM)."""
    notes: list[str] = []
    if overall >= 85.0:
        notes.append("Shabash! Strong overall accuracy.")
    elif overall < 40.0:
        notes.append("See me after class — needs dense-table practice.")

    if by_pert:
        worst_p, worst_acc = min(by_pert.items(), key=lambda kv: kv[1])
        drop = round(clean_acc - worst_acc, 1)
        if drop >= 15.0:
            notes.append(f"Weak in {worst_p} (-{drop:.0f}%).")

    if hallucinations > 0:
        notes.append(f"Ratta maara: {hallucinations} hallucinated on unanswerables.")

    if "gst_bill" in by_fam and by_fam["gst_bill"] < 50.0:
        notes.append("Trips on GST bill maths.")
    if "hi" in by_lang and by_lang["hi"] >= 70.0:
        notes.append("Good at Hindi.")
    return " ".join(notes) if notes else "Steady across slices."


def aggregate_model_scores(
    tasks: list[Task],
    results: list[ModelResult],
    scores: list[ScoreRecord],
) -> list[ModelAggregate]:
    """Aggregate per-model metrics across family, difficulty, perturbation, category, language."""
    task_map = {t.id: t for t in tasks}
    res_map = {(r.model_id, r.task_id): r for r in results}
    by_model: dict[str, list[ScoreRecord]] = defaultdict(list)
    for sc in scores:
        by_model[sc.model_id].append(sc)

    aggregates: list[ModelAggregate] = []
    for model_id, m_scores in by_model.items():
        fam_hits: Counter[str] = Counter()
        fam_tot: Counter[str] = Counter()
        diff_hits: Counter[str] = Counter()
        diff_tot: Counter[str] = Counter()
        pert_hits: Counter[str] = Counter()
        pert_tot: Counter[str] = Counter()
        cat_hits: Counter[str] = Counter()
        cat_tot: Counter[str] = Counter()
        lang_hits: Counter[str] = Counter()
        lang_tot: Counter[str] = Counter()

        clean_hits = clean_tot = pert_all_hits = pert_all_tot = 0
        tp_abs = fp_abs = fn_abs = hallucinations = 0
        total_cost = Decimal("0")
        latencies: list[float] = []
        conf_correct: list[float] = []
        conf_wrong: list[float] = []

        for sc in m_scores:
            t = task_map.get(sc.task_id)
            if t is None:
                continue
            hit = 1 if sc.is_correct else 0
            fam_hits[t.family.value] += hit
            fam_tot[t.family.value] += 1
            diff_hits[str(int(t.difficulty))] += hit
            diff_tot[str(int(t.difficulty))] += 1
            cat_hits[t.category.value] += hit
            cat_tot[t.category.value] += 1
            lang_hits[t.question_lang.value] += hit
            lang_tot[t.question_lang.value] += 1

            if not t.perturbations:
                clean_hits += hit
                clean_tot += 1
            else:
                pert_all_hits += hit
                pert_all_tot += 1
                for p in t.perturbations:
                    pert_hits[p.name] += hit
                    pert_tot[p.name] += 1

            r = res_map.get((model_id, sc.task_id))
            if r is not None:
                total_cost += r.cost_usd
                latencies.append(r.latency_ms)
                if r.confidence is not None:
                    (conf_correct if sc.is_correct else conf_wrong).append(r.confidence)

            is_unans_gt = t.answer_type == AnswerType.UNANSWERABLE
            pred_abstained = (
                r is not None
                and isinstance(r.parsed_answer, str)
                and normalise_unanswerable(r.parsed_answer) is not None
            )
            if is_unans_gt and sc.status == ScoreStatus.ABSTAIN_CORRECT:
                tp_abs += 1
            elif is_unans_gt and sc.status != ScoreStatus.ABSTAIN_CORRECT:
                fn_abs += 1
                if sc.status == ScoreStatus.HALLUCINATED:
                    hallucinations += 1
            elif not is_unans_gt and pred_abstained:
                fp_abs += 1

        total_n = len(m_scores)
        overall_acc = _pct(sum(1 for s in m_scores if s.is_correct), total_n)
        clean_acc = _pct(clean_hits, clean_tot)
        pert_acc = _pct(pert_all_hits, pert_all_tot)
        rob_drop = round(clean_acc - pert_acc, 1) if (clean_tot and pert_all_tot) else 0.0

        prec = tp_abs / (tp_abs + fp_abs) if (tp_abs + fp_abs) > 0 else 0.0
        rec = tp_abs / (tp_abs + fn_abs) if (tp_abs + fn_abs) > 0 else 0.0
        abs_f1 = round((2 * prec * rec / (prec + rec) * 100.0) if (prec + rec) > 0 else 0.0, 1)

        lat_sorted = sorted(latencies)
        p50 = round(lat_sorted[len(lat_sorted) // 2], 1) if lat_sorted else 0.0
        cost_100 = round(float(total_cost) / max(1, total_n) * 100.0, 4)

        by_fam = {k: _pct(fam_hits[k], fam_tot[k]) for k in sorted(fam_tot)}
        by_diff = {k: _pct(diff_hits[k], diff_tot[k]) for k in sorted(diff_tot)}
        by_pert = {k: _pct(pert_hits[k], pert_tot[k]) for k in sorted(pert_tot)}
        by_cat = {k: _pct(cat_hits[k], cat_tot[k]) for k in sorted(cat_tot)}
        by_lang = {k: _pct(lang_hits[k], lang_tot[k]) for k in sorted(lang_tot)}

        remark = _generate_rule_remark(
            overall_acc, clean_acc, by_pert, hallucinations, by_fam, by_lang
        )
        aggregates.append(
            ModelAggregate(
                model_id=model_id,
                total=total_n,
                overall_acc=overall_acc,
                by_family=by_fam,
                by_difficulty=by_diff,
                by_perturbation=by_pert,
                by_category=by_cat,
                by_language=by_lang,
                robustness_drop=rob_drop,
                abstention_f1=abs_f1,
                hallucinations=hallucinations,
                cost_per_100_usd=cost_100,
                latency_p50_ms=p50,
                avg_conf_correct=round(sum(conf_correct) / len(conf_correct), 3)
                if conf_correct
                else None,
                avg_conf_wrong=round(sum(conf_wrong) / len(conf_wrong), 3) if conf_wrong else None,
                remark=remark,
            )
        )

    aggregates.sort(key=lambda a: (-a.overall_acc, a.model_id))
    return aggregates


def write_leaderboard_and_failures(
    tasks: list[Task],
    results: list[ModelResult],
    scores: list[ScoreRecord],
    reports_dir: Path = Path("reports"),
) -> tuple[Path, Path, Path, Path]:
    """Write leaderboard.{md,html,json} and failures.html."""
    reports_dir.mkdir(parents=True, exist_ok=True)
    aggs = aggregate_model_scores(tasks, results, scores)

    md_lines = [
        "# Merit List — Label Padhega India Leaderboard",
        "",
        "| Rank | Model | Tasks | Overall % | Food % | Bill % | Rx % | "
        "Robustness Drop (Δ) | Abstention F1 | Cost / 100 | p50 (ms) | Teacher's Remark |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for rank, agg in enumerate(aggs, start=1):
        md_lines.append(
            f"| {rank} | `{agg.model_id}` | {agg.total} | **{agg.overall_acc:.1f}%** | "
            f"{agg.by_family.get(Family.FOOD_LABEL.value, 0.0):.1f}% | "
            f"{agg.by_family.get(Family.GST_BILL.value, 0.0):.1f}% | "
            f"{agg.by_family.get(Family.PRESCRIPTION.value, 0.0):.1f}% | "
            f"{agg.robustness_drop:+.1f}% | {agg.abstention_f1:.1f}% | "
            f"${agg.cost_per_100_usd:.4f} | {agg.latency_p50_ms:.0f} | {agg.remark} |"
        )
    md_lines.append("")
    md_path = reports_dir / "leaderboard.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")

    json_payload = [
        {
            "model_id": a.model_id,
            "total": a.total,
            "overall_acc": a.overall_acc,
            "by_family": a.by_family,
            "by_difficulty": a.by_difficulty,
            "by_perturbation": a.by_perturbation,
            "by_category": a.by_category,
            "by_language": a.by_language,
            "robustness_drop": a.robustness_drop,
            "abstention_f1": a.abstention_f1,
            "hallucinations": a.hallucinations,
            "cost_per_100_usd": a.cost_per_100_usd,
            "latency_p50_ms": a.latency_p50_ms,
            "avg_conf_correct": a.avg_conf_correct,
            "avg_conf_wrong": a.avg_conf_wrong,
            "remark": a.remark,
        }
        for a in aggs
    ]
    json_path = reports_dir / "leaderboard.json"
    json_path.write_text(json.dumps(json_payload, indent=2), encoding="utf-8")

    # Failure gallery (top 24 non-correct predictions)
    task_map = {t.id: t for t in tasks}
    res_map = {(r.model_id, r.task_id): r for r in results}
    failure_cards: list[str] = []
    error_counts: Counter[str] = Counter()
    for sc in scores:
        if sc.is_correct:
            continue
        reason = sc.notes or sc.status.value
        error_counts[reason.split(":", 1)[0]] += 1
        if len(failure_cards) >= 24:
            continue
        t = task_map.get(sc.task_id)
        r = res_map.get((sc.model_id, sc.task_id))
        if t is None:
            continue
        obs_str = html.escape(str(r.parsed_answer if r else "N/A"))
        failure_cards.append(
            f"""
            <div class="card">
              <div class="meta"><strong>{html.escape(sc.model_id)}</strong> · {html.escape(t.id)} ·
              <span class="badge">{html.escape(sc.status.value)}</span></div>
              <p><strong>Q:</strong> {html.escape(t.question)}</p>
              <p>
                <strong>Oracle:</strong> <code>{html.escape(str(t.answer))}</code>
                ({html.escape(t.derivation)})<br/>
                <strong>Model said:</strong> <code class="wrong">{obs_str}</code>
              </p>
            </div>
            """
        )

    failures_html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/><title>Failure Gallery · Label Padhega India</title>
<style>
  body {{ font-family: sans-serif; background: #FFF8E7; color: #14213D; margin: 24px; }}
  .grid {{
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(360px, 1fr));
    gap: 16px;
  }}
  .card {{ background: #fff; border: 1px solid #C9CED6; border-radius: 10px; padding: 14px; }}
  .badge {{
    background: #FDE8EA; color: #D7263D; padding: 2px 8px; border-radius: 999px; font-size: 12px;
  }}
  .wrong {{ color: #D7263D; }}
</style></head>
<body>
  <h1>Label Padhega India — Failure Analysis Gallery</h1>
  <p>Top error types: {html.escape(str(dict(error_counts.most_common(8))))}</p>
  <div class="grid">{"".join(failure_cards) or "<p>No failures recorded.</p>"}</div>
</body></html>
"""
    failures_path = reports_dir / "failures.html"
    failures_path.write_text(failures_html, encoding="utf-8")

    lb_rows = "".join(
        f"<tr><td>{i}</td><td><code>{html.escape(a.model_id)}</code></td>"
        f"<td><strong>{a.overall_acc:.1f}%</strong></td>"
        f"<td>{a.by_family.get('food_label', 0.0):.1f}%</td>"
        f"<td>{a.by_family.get('gst_bill', 0.0):.1f}%</td>"
        f"<td>{a.by_family.get('prescription', 0.0):.1f}%</td>"
        f"<td>{a.robustness_drop:+.1f}%</td><td>{a.abstention_f1:.1f}%</td>"
        f"<td style='color:#D7263D;'>{html.escape(a.remark)}</td></tr>"
        for i, a in enumerate(aggs, start=1)
    )
    lb_html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/><title>Merit List · Label Padhega India</title>
<style>
  body {{ font-family: sans-serif; background: #FFF8E7; color: #14213D; margin: 24px; }}
  table {{ width: 100%; border-collapse: collapse; background: #fff; }}
  th, td {{ border: 1px solid #C9CED6; padding: 10px; text-align: left; }}
  th {{ background: #14213D; color: #FFF8E7; }}
</style></head>
<body>
  <h1>Merit List — Label Padhega India</h1>
  <table>
    <thead><tr><th>#</th><th>Model</th><th>Overall</th><th>Food</th><th>Bill</th><th>Rx</th>
    <th>Robustness Δ</th><th>Abstention F1</th><th>Remarks</th></tr></thead>
    <tbody>{lb_rows}</tbody>
  </table>
</body></html>
"""
    lb_html_path = reports_dir / "leaderboard.html"
    lb_html_path.write_text(lb_html, encoding="utf-8")
    return md_path, lb_html_path, json_path, failures_path
