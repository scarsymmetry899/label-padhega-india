"""Property-based (Hypothesis) and unit tests for the model-free answer oracle."""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st

from lpi.generate.bills import generate_synthetic_gstin
from lpi.generate.labels import sample_label_spec
from lpi.schemas.bill import BillItem, BillSpec
from lpi.schemas.common import Difficulty, NutrientValue, NutritionUnit, round_money
from lpi.schemas.rx import MedItem, RxSpec
from lpi.validate.oracle import (
    compute_bill_oracle,
    compute_label_oracle,
    compute_rx_oracle,
    load_active_rules,
)


def _label_with_sugars(
    sugars_100g: Decimal,
    net_qty: Decimal,
    serving_g: Decimal,
    kcal: Decimal,
    sodium_mg: Decimal = Decimal("400"),
) -> object:
    spec = sample_label_spec(
        np.random.default_rng(7), category="biscuits", difficulty=Difficulty.EASY
    )
    carbs_val = max(sugars_100g + Decimal("10"), spec.nutrition.per_100.carbs.value)
    p100 = spec.nutrition.per_100.model_copy(
        update={
            "energy": NutrientValue(value=kcal, unit=NutritionUnit.KCAL),
            "carbs": NutrientValue(value=carbs_val, unit=NutritionUnit.G),
            "total_sugars": NutrientValue(value=sugars_100g, unit=NutritionUnit.G),
            "added_sugars": NutrientValue(value=sugars_100g, unit=NutritionUnit.G),
            "sodium": NutrientValue(value=sodium_mg, unit=NutritionUnit.MG),
        }
    )
    return spec.model_copy(
        update={
            "net_qty_value": net_qty,
            "net_qty_unit": "g",
            "serving_size_g": serving_g,
            "servings_per_pack": (net_qty / serving_g).quantize(Decimal("0.1")),
            "nutrition": spec.nutrition.model_copy(update={"per_100": p100}),
        }
    )


@settings(max_examples=40)
@given(
    sugars=st.decimals(min_value=Decimal("0"), max_value=Decimal("60"), places=1),
    net_qty=st.decimals(min_value=Decimal("20"), max_value=Decimal("500"), places=0),
    serving=st.decimals(min_value=Decimal("10"), max_value=Decimal("50"), places=0),
    kcal=st.decimals(min_value=Decimal("50"), max_value=Decimal("700"), places=0),
)
def test_label_arithmetic_oracle_properties(
    sugars: Decimal,
    net_qty: Decimal,
    serving: Decimal,
    kcal: Decimal,
) -> None:
    spec = _label_with_sugars(sugars, net_qty, serving, kcal)
    whole = compute_label_oracle("arith_sugar_whole_pack", spec)  # type: ignore[arg-type]
    expected_whole = (sugars * net_qty / Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    assert whole.answer == expected_whole

    two_servings = compute_label_oracle("arith_sugar_n_servings", spec)  # type: ignore[arg-type]
    expected_2 = (sugars * serving / Decimal("100") * Decimal("2")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    assert two_servings.answer == expected_2

    kj = compute_label_oracle("arith_energy_kj", spec)  # type: ignore[arg-type]
    expected_kj = (kcal * Decimal("4.184")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    assert kj.answer == expected_kj


@settings(max_examples=40)
@given(
    rate=st.decimals(min_value=Decimal("20"), max_value=Decimal("500"), places=2),
    qty=st.integers(min_value=1, max_value=6),
)
def test_bill_gst_oracle_properties(rate: Decimal, qty: int) -> None:
    rate_q = round_money(rate)
    subtotal = round_money(rate_q * Decimal(qty))
    cgst = round_money(subtotal * Decimal("2.5") / Decimal("100"))
    sgst = round_money(subtotal * Decimal("2.5") / Decimal("100"))
    pre = round_money(subtotal + cgst + sgst)
    total = pre.quantize(Decimal("1"), rounding=ROUND_HALF_UP).quantize(Decimal("0.01"))
    round_off = round_money(total - pre)
    bill = BillSpec(
        restaurant="Test Darshini",
        address="Bengaluru",
        gstin=generate_synthetic_gstin(np.random.default_rng(11)),
        invoice_no="INV-1",
        bill_date=date(2026, 12, 1),
        items=[BillItem(name="Masala Dosa", qty=qty, rate=rate_q)],
        cgst_amount=cgst,
        sgst_amount=sgst,
        round_off=round_off,
        total=total,
    )
    cgst_out = compute_bill_oracle("bill_cgst", bill)
    tot_out = compute_bill_oracle("bill_total_after_roundoff", bill)
    assert cgst_out.answer == cgst
    assert cgst == sgst
    assert tot_out.answer == total


@settings(max_examples=30)
@given(
    m=st.integers(min_value=0, max_value=2),
    a=st.integers(min_value=0, max_value=2),
    n=st.integers(min_value=0, max_value=2),
    days=st.integers(min_value=1, max_value=30),
)
def test_rx_course_oracle_properties(m: int, a: int, n: int, days: int) -> None:
    rx = RxSpec(
        clinic="Demo Clinic",
        doctor="Dr. A. Demo",
        reg_no="DEMO-10001",
        patient_pseudonym="Patient 1",
        age=30,
        rx_date=date(2026, 12, 1),
        meds=[
            MedItem(
                name="Paracetamol",
                strength="500 mg",
                dose_pattern=f"{m}-{a}-{n}",
                food_relation="after food",
                days=days,
            )
        ],
    )
    out = compute_rx_oracle("rx_total_tablets", rx)
    assert out.answer == Decimal((m + a + n) * days)


def test_rules_yaml_excludes_draft_and_comparison_oracle() -> None:
    rules = load_active_rules()
    assert "uk_fsa_high_sugars" in rules
    assert "who_searo_nutrient_profile_draft" not in rules

    low_na = _label_with_sugars(
        Decimal("5"), Decimal("100"), Decimal("20"), Decimal("200"), Decimal("150")
    )
    high_na = _label_with_sugars(
        Decimal("28"), Decimal("100"), Decimal("20"), Decimal("200"), Decimal("800")
    )
    cmp_out = compute_label_oracle("compare_sodium_two_packs", low_na, high_na)  # type: ignore[arg-type]
    assert cmp_out.answer == "A"
    thr_out = compute_label_oracle("threshold_high_sugar_ukfsa", high_na)  # type: ignore[arg-type]
    assert thr_out.answer is True
