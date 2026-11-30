"""Tests for deterministic P2 parametric spec samplers."""

from __future__ import annotations

from decimal import Decimal

import numpy as np

from lpi.generate.bills import compute_gstin_check_digit, sample_bill_spec
from lpi.generate.labels import CATEGORY_PROFILES, LABEL_LAYOUTS, sample_label_spec
from lpi.generate.rda import load_ins_catalog
from lpi.generate.rx import sample_rx_spec
from lpi.schemas.common import Difficulty, LangMode, NutritionUnit


def test_label_sampler_determinism_and_energy_consistency() -> None:
    s1 = sample_label_spec(np.random.default_rng(101), category="chips", difficulty=Difficulty.HARD)
    s2 = sample_label_spec(np.random.default_rng(101), category="chips", difficulty=Difficulty.HARD)
    assert s1 == s2

    for idx, cat in enumerate(sorted(CATEGORY_PROFILES.keys())):
        spec = sample_label_spec(
            np.random.default_rng(200 + idx),
            category=cat,
            layout_id=LABEL_LAYOUTS[idx % len(LABEL_LAYOUTS)],
            lang_mode=LangMode.EN_HI if idx % 2 == 0 else LangMode.EN_TE,
            difficulty=Difficulty.MEDIUM,
        )
        p100 = spec.nutrition.per_100
        kcal = (
            p100.energy.value
            if p100.energy.unit == NutritionUnit.KCAL
            else p100.energy.value / Decimal("4.184")
        )
        atwater = (
            Decimal("4") * p100.protein.value
            + Decimal("4") * p100.carbs.value
            + Decimal("9") * p100.total_fat.value
        )
        if atwater > Decimal("5"):
            rel_err = abs(kcal - atwater) / atwater
            assert rel_err <= Decimal("0.08")


def test_ins_catalog_loads_with_classes() -> None:
    entries = load_ins_catalog()
    assert len(entries) >= 25
    assert any(e.code == "INS 322" and e.ins_class == "emulsifier" for e in entries)


def test_bill_sampler_determinism_and_gstin_checksum() -> None:
    b1 = sample_bill_spec(
        np.random.default_rng(77), layout_id="thermal_58mm", difficulty=Difficulty.HARD
    )
    b2 = sample_bill_spec(
        np.random.default_rng(77), layout_id="thermal_58mm", difficulty=Difficulty.HARD
    )
    assert b1 == b2
    assert len(b1.gstin) == 15
    assert compute_gstin_check_digit(b1.gstin[:14]) == b1.gstin[14]
    assert b1.cgst_amount == b1.sgst_amount


def test_rx_sampler_determinism_and_specimen_guards() -> None:
    r1 = sample_rx_spec(
        np.random.default_rng(55), layout_id="letterhead", difficulty=Difficulty.MEDIUM
    )
    r2 = sample_rx_spec(
        np.random.default_rng(55), layout_id="letterhead", difficulty=Difficulty.MEDIUM
    )
    assert r1 == r2
    assert "DEMO" in r1.reg_no
    assert "SPECIMEN" in r1.watermark
    assert 1 <= len(r1.meds) <= 8
