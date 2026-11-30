"""Model-free deterministic answer oracle and self-consistency verifier (mypy --strict)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import yaml

from lpi.schemas.bill import BillSpec
from lpi.schemas.common import AnswerType, BBox, round_money
from lpi.schemas.label import LabelSpec
from lpi.schemas.rx import RxSpec
from lpi.schemas.task import AnswerValue, Task
from lpi.validate.normalise import convert_value_to_unit

RULES_PATH = Path(__file__).resolve().parent / "rules.yaml"


class OracleConsistencyError(RuntimeError):
    """Raised when a task fails oracle or round-trip consistency verification."""


@dataclass(frozen=True)
class OracleOutput:
    """Authoritative ground-truth computation derived strictly from specs."""

    answer: AnswerValue
    answer_type: AnswerType
    unit: str | None
    tolerance: Decimal | None
    derivation: str
    required_fields: tuple[str, ...]


def load_active_rules(path: Path = RULES_PATH) -> dict[str, dict[str, Any]]:
    """Load active rules from rules.yaml (excluding any rule with status='draft')."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    rules = raw.get("rules", {}) if isinstance(raw, dict) else {}
    return {
        str(k): dict(v)
        for k, v in rules.items()
        if isinstance(v, dict) and v.get("status") == "active"
    }


def _numeric_tol(answer: Decimal) -> Decimal:
    return max(Decimal("0.05"), (abs(answer) * Decimal("0.01")).quantize(Decimal("0.01")))


def _to_g(val: Decimal, unit: str) -> Decimal:
    converted = convert_value_to_unit(val, unit, "g")
    if converted is None:
        raise ValueError(f"Cannot convert unit {unit} to g")
    return converted


def _to_mg(val: Decimal, unit: str) -> Decimal:
    converted = convert_value_to_unit(val, unit, "mg")
    if converted is None:
        raise ValueError(f"Cannot convert unit {unit} to mg")
    return converted


def _to_kcal(val: Decimal, unit: str) -> Decimal:
    converted = convert_value_to_unit(val, unit, "kcal")
    if converted is None:
        raise ValueError(f"Cannot convert unit {unit} to kcal")
    return converted


def _to_kj(val: Decimal, unit: str) -> Decimal:
    converted = convert_value_to_unit(val, unit, "kJ")
    if converted is None:
        raise ValueError(f"Cannot convert unit {unit} to kJ")
    return converted


def compute_label_oracle(
    template_id: str,
    spec: LabelSpec,
    secondary_spec: LabelSpec | None = None,
) -> OracleOutput:
    """Compute exact ground-truth answer from a LabelSpec (and optional comparison spec)."""
    p100 = spec.nutrition.per_100
    sugars_g = _to_g(p100.total_sugars.value, p100.total_sugars.unit.value)
    fat_g = _to_g(p100.total_fat.value, p100.total_fat.unit.value)
    sodium_mg = _to_mg(p100.sodium.value, p100.sodium.unit.value)

    if template_id in (
        "lookup_sugar_100g",
        "multi_hi_sugar_100g",
        "multi_te_sugar_100g",
        "adv_misleading_prefix",
    ):
        ans = sugars_g.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return OracleOutput(
            answer=ans,
            answer_type=AnswerType.NUMBER,
            unit="g",
            tolerance=_numeric_tol(ans),
            derivation=(
                f"per_100.total_sugars = {p100.total_sugars.value} "
                f"{p100.total_sugars.unit.value} -> {ans} g"
            ),
            required_fields=("per_100_total_sugars",),
        )

    if template_id == "lookup_mrp":
        ans = round_money(spec.mrp_inr)
        return OracleOutput(
            answer=ans,
            answer_type=AnswerType.NUMBER,
            unit="INR",
            tolerance=Decimal("0.01"),
            derivation=f"mrp_inr = ₹ {ans}",
            required_fields=("mrp_inr",),
        )

    if template_id == "lookup_fssai":
        return OracleOutput(
            answer=spec.fssai_lic_no,
            answer_type=AnswerType.TEXT,
            unit=None,
            tolerance=None,
            derivation=f"fssai_lic_no = {spec.fssai_lic_no}",
            required_fields=("fssai_lic_no",),
        )

    if template_id == "arith_sugar_whole_pack":
        ans = (sugars_g * spec.net_qty_value / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        return OracleOutput(
            answer=ans,
            answer_type=AnswerType.NUMBER,
            unit="g",
            tolerance=_numeric_tol(ans),
            derivation=(
                f"{sugars_g} g/100 * {spec.net_qty_value} {spec.net_qty_unit} / 100 = {ans} g"
            ),
            required_fields=("per_100_total_sugars", "net_qty"),
        )

    if template_id == "arith_sugar_n_servings":
        servings = Decimal("2")
        ans = (sugars_g * spec.serving_size_g / Decimal("100") * servings).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        return OracleOutput(
            answer=ans,
            answer_type=AnswerType.NUMBER,
            unit="g",
            tolerance=_numeric_tol(ans),
            derivation=f"{sugars_g} g/100 * {spec.serving_size_g} g / 100 * 2 = {ans} g",
            required_fields=("per_100_total_sugars", "serving_size"),
        )

    if template_id == "arith_energy_kj":
        ans = _to_kj(p100.energy.value, p100.energy.unit.value).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        )
        if p100.energy.unit.value == "kcal":
            deriv = f"{p100.energy.value} kcal * 4.184 = {ans} kJ"
        else:
            deriv = f"per_100.energy = {p100.energy.value} kJ"
        return OracleOutput(
            answer=ans,
            answer_type=AnswerType.NUMBER,
            unit="kJ",
            tolerance=_numeric_tol(ans),
            derivation=deriv,
            required_fields=("per_100_energy",),
        )

    if template_id == "compare_sodium_two_packs":
        if secondary_spec is None:
            raise ValueError("compare_sodium_two_packs requires secondary_spec")
        sb = secondary_spec.nutrition.per_100.sodium
        sodium_b = _to_mg(sb.value, sb.unit.value)
        if sodium_mg < sodium_b:
            choice = "A"
        elif sodium_b < sodium_mg:
            choice = "B"
        else:
            choice = "equal"
        return OracleOutput(
            answer=choice,
            answer_type=AnswerType.CHOICE,
            unit=None,
            tolerance=None,
            derivation=f"A sodium={sodium_mg} mg vs B sodium={sodium_b} mg -> {choice}",
            required_fields=("per_100_sodium",),
        )

    if template_id == "threshold_high_sugar_ukfsa":
        rules = load_active_rules()
        r = rules["uk_fsa_high_sugars"]
        cutoff = Decimal(
            str(r["liquid_gt_per_100ml"] if spec.net_qty_unit == "ml" else r["solid_gt_per_100g"])
        )
        is_high = sugars_g > cutoff
        return OracleOutput(
            answer=is_high,
            answer_type=AnswerType.BOOL,
            unit=None,
            tolerance=None,
            derivation=f"sugars {sugars_g} g > UK FSA {cutoff} g -> {is_high}",
            required_fields=("per_100_total_sugars", "net_qty"),
        )

    if template_id == "threshold_high_fat_ukfsa":
        rules = load_active_rules()
        r = rules["uk_fsa_high_fat"]
        cutoff = Decimal(
            str(r["liquid_gt_per_100ml"] if spec.net_qty_unit == "ml" else r["solid_gt_per_100g"])
        )
        is_high = fat_g > cutoff
        return OracleOutput(
            answer=is_high,
            answer_type=AnswerType.BOOL,
            unit=None,
            tolerance=None,
            derivation=f"total_fat {fat_g} g > UK FSA {cutoff} g -> {is_high}",
            required_fields=("per_100_total_fat", "net_qty"),
        )

    if template_id == "additive_contains_flavour_enhancer":
        codes = [c for ing in spec.ingredients for c in ing.ins_codes]
        enhancers = {"INS 621", "INS 627", "INS 631", "INS 635"}
        hit = any(c in enhancers for c in codes)
        return OracleOutput(
            answer=hit,
            answer_type=AnswerType.BOOL,
            unit=None,
            tolerance=None,
            derivation=f"INS codes {codes} intersect {sorted(enhancers)} -> {hit}",
            required_fields=("ingredients",),
        )

    if template_id == "additive_list_ins":
        codes = sorted({c for ing in spec.ingredients for c in ing.ins_codes})
        return OracleOutput(
            answer=codes,
            answer_type=AnswerType.LIST,
            unit=None,
            tolerance=None,
            derivation=f"Extracted INS codes from ingredients = {codes}",
            required_fields=("ingredients",),
        )

    if template_id == "count_ingredients":
        count_val = Decimal(len(spec.ingredients))
        return OracleOutput(
            answer=count_val,
            answer_type=AnswerType.NUMBER,
            unit=None,
            tolerance=Decimal("0"),
            derivation=f"len(ingredients) = {count_val}",
            required_fields=("ingredients",),
        )

    if template_id == "multi_hi_heading_total_fat":
        return OracleOutput(
            answer="कुल वसा",
            answer_type=AnswerType.TEXT,
            unit=None,
            tolerance=None,
            derivation="Hindi heading for Total Fat in bilingual table = कुल वसा",
            required_fields=("nutrition_table",),
        )

    if template_id == "unans_vitamin_d":
        return OracleOutput(
            answer="NOT_ON_LABEL",
            answer_type=AnswerType.UNANSWERABLE,
            unit=None,
            tolerance=None,
            derivation="Vitamin D not declared on synthetic nutrition panel -> NOT_ON_LABEL",
            required_fields=(),
        )

    raise ValueError(f"Unknown label template_id: {template_id}")


def compute_bill_oracle(template_id: str, spec: BillSpec) -> OracleOutput:
    """Compute exact ground-truth answer from a BillSpec."""
    if template_id == "bill_gstin":
        return OracleOutput(
            answer=spec.gstin,
            answer_type=AnswerType.TEXT,
            unit=None,
            tolerance=None,
            derivation=f"gstin = {spec.gstin}",
            required_fields=("gstin",),
        )
    if template_id == "bill_cgst":
        ans = round_money(spec.cgst_amount)
        return OracleOutput(
            answer=ans,
            answer_type=AnswerType.NUMBER,
            unit="INR",
            tolerance=Decimal("0.01"),
            derivation=f"cgst_amount = ₹ {ans} (2.5% of taxable value)",
            required_fields=("cgst_amount",),
        )
    if template_id == "bill_total_after_roundoff":
        ans = round_money(spec.total)
        return OracleOutput(
            answer=ans,
            answer_type=AnswerType.NUMBER,
            unit="INR",
            tolerance=Decimal("0.01"),
            derivation=f"total = ₹ {ans}",
            required_fields=("total",),
        )
    if template_id == "count_bill_items":
        cnt = Decimal(len(spec.items))
        return OracleOutput(
            answer=cnt,
            answer_type=AnswerType.NUMBER,
            unit=None,
            tolerance=Decimal("0"),
            derivation=f"len(items) = {cnt}",
            required_fields=("items_table",),
        )
    raise ValueError(f"Unknown bill template_id: {template_id}")


def compute_rx_oracle(template_id: str, spec: RxSpec) -> OracleOutput:
    """Compute exact ground-truth answer from an RxSpec."""
    if template_id == "rx_followup":
        if spec.follow_up_date is None:
            return OracleOutput(
                answer="NOT_ON_LABEL",
                answer_type=AnswerType.UNANSWERABLE,
                unit=None,
                tolerance=None,
                derivation="follow_up_date is None -> NOT_ON_LABEL",
                required_fields=(),
            )
        return OracleOutput(
            answer=spec.follow_up_date.isoformat(),
            answer_type=AnswerType.TEXT,
            unit=None,
            tolerance=None,
            derivation=f"follow_up_date = {spec.follow_up_date.isoformat()}",
            required_fields=("follow_up_date",),
        )
    if template_id == "rx_total_tablets":
        med = spec.meds[0]
        per_day = sum(int(part) for part in med.dose_pattern.split("-"))
        total_doses = Decimal(per_day * med.days)
        return OracleOutput(
            answer=total_doses,
            answer_type=AnswerType.NUMBER,
            unit=None,
            tolerance=Decimal("0"),
            derivation=f"({med.dose_pattern}) = {per_day}/day * {med.days} days = {total_doses}",
            required_fields=("med_0",),
        )
    if template_id == "count_rx_after_food":
        cnt = Decimal(sum(1 for m in spec.meds if m.food_relation == "after food"))
        return OracleOutput(
            answer=cnt,
            answer_type=AnswerType.NUMBER,
            unit=None,
            tolerance=Decimal("0"),
            derivation=f"count(food_relation == 'after food') = {cnt}",
            required_fields=("meds_table",),
        )
    raise ValueError(f"Unknown rx template_id: {template_id}")


def verify_task_consistency(
    task: Task,
    spec: LabelSpec | BillSpec | RxSpec,
    all_bboxes: list[BBox],
    secondary_spec: LabelSpec | None = None,
) -> None:
    """Re-run oracle from fresh spec load and assert visibility/unanswerable alignment."""
    # Recompute from freshly deserialised spec JSON
    if isinstance(spec, LabelSpec):
        fresh_label = LabelSpec.model_validate_json(spec.model_dump_json())
        fresh_sec = (
            LabelSpec.model_validate_json(secondary_spec.model_dump_json())
            if secondary_spec is not None
            else None
        )
        oracle_1 = compute_label_oracle(task.template_id, fresh_label, fresh_sec)
        oracle_2 = compute_label_oracle(task.template_id, fresh_label, fresh_sec)
    elif isinstance(spec, BillSpec):
        fresh_bill = BillSpec.model_validate_json(spec.model_dump_json())
        oracle_1 = compute_bill_oracle(task.template_id, fresh_bill)
        oracle_2 = compute_bill_oracle(task.template_id, fresh_bill)
    else:
        fresh_rx = RxSpec.model_validate_json(spec.model_dump_json())
        oracle_1 = compute_rx_oracle(task.template_id, fresh_rx)
        oracle_2 = compute_rx_oracle(task.template_id, fresh_rx)

    if oracle_1 != oracle_2:
        raise OracleConsistencyError(f"Non-deterministic oracle on {task.id}")

    if task.answer_type == AnswerType.UNANSWERABLE:
        if task.answer == "NOT_VISIBLE":
            if not any(not b.visible for b in task.evidence_bboxes):
                raise OracleConsistencyError(
                    f"Task {task.id} marked NOT_VISIBLE without any invisible evidence bbox"
                )
            return
        if task.answer == "NOT_ON_LABEL" and oracle_1.answer == "NOT_ON_LABEL":
            return
        raise OracleConsistencyError(f"Task {task.id} unanswerable state mismatch")

    # Answerable tasks MUST have all required evidence fields visible
    bbox_by_field = {b.field: b for b in all_bboxes}
    for req in oracle_1.required_fields:
        box = bbox_by_field.get(req)
        if box is None or not box.visible:
            raise OracleConsistencyError(
                f"Task {task.id} depends on occluded/missing field '{req}' but is not NOT_VISIBLE"
            )

    if task.answer != oracle_1.answer:
        raise OracleConsistencyError(
            f"Task {task.id} answer mismatch: stored={task.answer!r} vs oracle={oracle_1.answer!r}"
        )
