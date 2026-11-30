"""Seeded parametric sampler for synthetic Indian restaurant GST bills."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

import numpy as np

from lpi.schemas.bill import BillItem, BillSpec
from lpi.schemas.common import Difficulty, round_money

GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

RESTAURANT_POOL = (
    ("Darshini Express", "12 MG Road, Bengaluru 560001", "29"),
    ("Chai & Chaat Bhavan", "44 Connaught Circus, New Delhi 110001", "07"),
    ("Biryani Bazaar", "88 Jubilee Hills Road, Hyderabad 500033", "36"),
    ("Dabba Junction", "19 Linking Road, Bandra West, Mumbai 400050", "27"),
    ("Dakshin Tiffin House", "5 Cathedral Road, Chennai 600086", "33"),
)

MENU_POOL: tuple[tuple[str, int, int], ...] = (
    ("Masala Dosa", 85, 130),
    ("Paneer Tikka", 220, 320),
    ("Veg Dum Biryani", 210, 290),
    ("Filter Coffee", 35, 60),
    ("Mango Lassi", 70, 120),
    ("Butter Naan", 45, 75),
    ("Dal Makhani", 190, 260),
    ("Chole Bhature", 130, 190),
    ("Idli Vada Combo", 70, 110),
    ("Jeera Rice", 120, 170),
    ("Gulab Jamun (2 pcs)", 60, 95),
    ("Fresh Lime Soda", 50, 85),
    ("Tandoori Roti", 30, 50),
    ("Palak Paneer", 210, 280),
)


def compute_gstin_check_digit(prefix_14: str) -> str:
    """Compute the mod-36 check character for the first 14 characters of an Indian GSTIN."""
    if len(prefix_14) != 14:
        raise ValueError("prefix_14 must be 14 characters")
    total = 0
    for idx, ch in enumerate(prefix_14.upper()):
        val = GSTIN_CHARS.index(ch)
        factor = 1 if idx % 2 == 0 else 2
        prod = val * factor
        total += (prod // 36) + (prod % 36)
    check_val = (36 - (total % 36)) % 36
    return GSTIN_CHARS[check_val]


def generate_synthetic_gstin(rng: np.random.Generator, state_code: str = "29") -> str:
    """Generate a synthetic 15-character GSTIN with a valid mod-36 check digit."""
    letters = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    pan_prefix = "".join(str(rng.choice(letters)) for _ in range(5))
    pan_digits = "".join(str(int(d)) for d in rng.integers(0, 10, size=4))
    pan_last = str(rng.choice(letters))
    entity = str(int(rng.integers(1, 5)))
    prefix_14 = f"{state_code}{pan_prefix}{pan_digits}{pan_last}{entity}Z"
    return prefix_14 + compute_gstin_check_digit(prefix_14)


def sample_bill_spec(
    rng: np.random.Generator,
    layout_id: Literal["thermal_58mm", "thermal_80mm"] | None = None,
    difficulty: Difficulty = Difficulty.MEDIUM,
) -> BillSpec:
    """Generate a deterministic synthetic Indian GST restaurant bill."""
    rest_name, rest_addr, state_code = RESTAURANT_POOL[int(rng.integers(0, len(RESTAURANT_POOL)))]
    layout: Literal["thermal_58mm", "thermal_80mm"] = (
        layout_id
        if layout_id is not None
        else ("thermal_58mm" if int(rng.integers(0, 2)) == 0 else "thermal_80mm")
    )

    n_items = int(rng.integers(2, 5)) if difficulty == Difficulty.EASY else int(rng.integers(4, 10))
    chosen_indices = rng.choice(len(MENU_POOL), size=min(n_items, len(MENU_POOL)), replace=False)

    items: list[BillItem] = []
    for idx in chosen_indices:
        dish, low_rate, high_rate = MENU_POOL[int(idx)]
        qty = int(rng.integers(1, 4))
        rate_val = int(rng.integers(low_rate, high_rate + 1))
        if difficulty <= Difficulty.MEDIUM:
            rate_val = (rate_val // 5) * 5
        items.append(BillItem(name=dish, qty=qty, rate=Decimal(f"{rate_val}.00")))

    subtotal = sum((item.line_total for item in items), Decimal("0.00"))
    service_charge_pct = (
        Decimal("5.0") if difficulty >= Difficulty.HARD and bool(rng.random() < 0.5) else None
    )
    service_charge = (
        round_money(subtotal * service_charge_pct / Decimal("100"))
        if service_charge_pct is not None
        else Decimal("0.00")
    )
    discount = (
        round_money(Decimal(str(int(rng.choice((20, 50, 75))))))
        if difficulty >= Difficulty.MEDIUM
        and subtotal > Decimal("250.00")
        and bool(rng.random() < 0.4)
        else Decimal("0.00")
    )

    taxable = round_money(subtotal + service_charge - discount)
    cgst_amount = round_money(taxable * Decimal("2.5") / Decimal("100"))
    sgst_amount = round_money(taxable * Decimal("2.5") / Decimal("100"))
    pre_round = round_money(taxable + cgst_amount + sgst_amount)
    rounded_total = pre_round.quantize(Decimal("1"), rounding=ROUND_HALF_UP).quantize(
        Decimal("0.01")
    )
    round_off = round_money(rounded_total - pre_round)

    bill_date = date(2026, 11, 30) - timedelta(days=int(rng.integers(0, 45)))
    invoice_no = f"LPI/{bill_date.strftime('%y%m')}/{int(rng.integers(1000, 9999))}"

    return BillSpec(
        restaurant=rest_name,
        address=rest_addr,
        gstin=generate_synthetic_gstin(rng, state_code=state_code),
        invoice_no=invoice_no,
        bill_date=bill_date,
        layout_id=layout,
        items=items,
        service_charge_pct=service_charge_pct,
        discount=discount,
        cgst_pct=Decimal("2.5"),
        sgst_pct=Decimal("2.5"),
        cgst_amount=cgst_amount,
        sgst_amount=sgst_amount,
        round_off=round_off,
        total=rounded_total,
    )
