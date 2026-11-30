"""Seeded parametric sampler for clearly marked specimen prescriptions."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

import numpy as np

from lpi.schemas.common import Difficulty
from lpi.schemas.rx import MedItem, RxSpec

CLINIC_POOL = (
    "Asha Community Health Centre (Specimen)",
    "Janata Demo Clinic (Educational)",
    "Swasthya Training Dispensary (Specimen)",
)

DOCTOR_POOL = (
    "Dr. A. Demo, MBBS",
    "Dr. K. Specimen, MBBS, MD",
    "Dr. R. Sample, MBBS",
)

MED_POOL: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("Paracetamol", "500 mg", ("1-0-1", "1-1-1")),
    ("Cetirizine", "10 mg", ("0-0-1",)),
    ("Pantoprazole", "40 mg", ("1-0-0", "1-0-1")),
    ("Oral Rehydration Salts (ORS)", "21.8 g sachet", ("1-1-1", "1-0-1")),
    ("Vitamin C (Ascorbic Acid)", "500 mg", ("1-0-0", "1-0-1")),
    ("Zinc Sulphate", "20 mg", ("0-1-0", "1-0-0")),
    ("Ibuprofen", "400 mg", ("1-0-1",)),
    ("Dextromethorphan Syrup", "10 ml", ("1-0-1", "1-1-1")),
)

ADVICE_POOL = (
    "Adequate hydration and rest",
    "Avoid chilled beverages for 3 days",
    "Complete full course as directed",
    "Monitor temperature twice daily",
)

FOOD_RELATIONS: tuple[Literal["before food", "after food", "with food", "any time"], ...] = (
    "before food",
    "after food",
    "with food",
    "any time",
)


def sample_rx_spec(
    rng: np.random.Generator,
    layout_id: Literal["letterhead", "pad"] | None = None,
    difficulty: Difficulty = Difficulty.MEDIUM,
) -> RxSpec:
    """Generate a deterministic synthetic specimen RxSpec (never real patient data)."""
    layout: Literal["letterhead", "pad"] = (
        layout_id
        if layout_id is not None
        else ("letterhead" if int(rng.integers(0, 2)) == 0 else "pad")
    )
    n_meds = int(rng.integers(1, 3)) if difficulty == Difficulty.EASY else int(rng.integers(2, 6))
    picks = rng.choice(len(MED_POOL), size=min(n_meds, len(MED_POOL)), replace=False)

    meds: list[MedItem] = []
    for idx in picks:
        name, strength, patterns = MED_POOL[int(idx)]
        pattern = str(rng.choice(patterns))
        relation = FOOD_RELATIONS[int(rng.integers(0, len(FOOD_RELATIONS)))]
        days = int(rng.choice((3, 5, 7, 10)))
        meds.append(
            MedItem(
                name=name,
                strength=strength,
                dose_pattern=pattern,
                food_relation=relation,
                days=days,
            )
        )

    rx_date = date(2026, 11, 30) - timedelta(days=int(rng.integers(0, 30)))
    follow_up = rx_date + timedelta(days=int(rng.choice((5, 7, 14))))
    adv_count = int(rng.integers(1, 3))
    adv_picks = rng.choice(len(ADVICE_POOL), size=adv_count, replace=False)
    advice = [ADVICE_POOL[int(i)] for i in adv_picks]

    return RxSpec(
        clinic=str(rng.choice(CLINIC_POOL)),
        doctor=str(rng.choice(DOCTOR_POOL)),
        reg_no=f"DEMO-{int(rng.integers(10000, 99999))}",
        patient_pseudonym=f"Specimen Patient #{int(rng.integers(100, 999))}",
        age=int(rng.integers(18, 72)),
        rx_date=rx_date,
        layout_id=layout,
        meds=meds,
        advice=advice,
        follow_up_date=follow_up,
    )
