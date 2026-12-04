"""Healthier alternative & whole-food swap recommender."""

from __future__ import annotations

from decimal import Decimal

from lpi.schemas.health import AlternativeSuggestion, ProductHealthReport
from lpi.schemas.real import RealProductRecord


def _sugar_grams(record: RealProductRecord) -> Decimal | None:
    """Total sugars per 100 g, or added sugars when total is not declared."""
    nutriments = record.nutriments_per_100
    total = nutriments.get("total_sugars")
    if total is not None:
        return total.value
    added = nutriments.get("added_sugars")
    return added.value if added is not None else None


# How many catalog rows each store feeds into the ranker. Same cap on every backend.
ALTERNATIVE_POOL = 120

HOMEMADE_SWAPS: dict[str, list[tuple[str, str]]] = {
    "Chips & Namkeen": [
        (
            "Roasted Makhana (Fox Nuts) in 1 tsp Ghee + Rock Salt",
            "Zero palm oil, zero TBHQ (INS 319), crisp & filling for kids.",
        ),
        (
            "Roasted Chana or Unsalted Mixed Nuts",
            "Natural protein & fibre with zero flavour enhancers (INS 627/631).",
        ),
    ],
    "Biscuits & Cookies": [
        (
            "Handful of Almonds/Walnuts + Dates",
            "Natural sweetness with fibre & minerals instead of Maida + Palm Oil.",
        ),
        (
            "Homemade Oats-Jaggery / Besan Bites",
            "Whole-grain energy without emulsifiers or refined palmolein.",
        ),
    ],
    "Juices & Beverages": [
        (
            "Fresh Nimbu Pani / Coconut Water / Chaas",
            "Zero added sugar, natural electrolytes, zero preservatives (INS 211).",
        ),
        (
            "Whole Seasonal Fruit (Orange / Apple / Guava)",
            "Whole-fruit fibre slows sugar absorption vs packaged fruit drinks.",
        ),
    ],
    "Noodles & Instant Meals": [
        (
            "Homemade Vegetable Vermicelli (Semiya) or Besan Chilla",
            "Fresh spices, zero INS 635/621 flavour enhancers, low sodium.",
        ),
        (
            "Vegetable Poha / Daliya Upma (10-min cook)",
            "Whole grains & lower sodium than instant seasoning sachets.",
        ),
    ],
    "Chocolates & Sweets": [
        (
            "70%+ Dark Chocolate Square or Stuffed Dates with Peanut Butter",
            "Much less added sugar and zero artificial colours/PGPR.",
        ),
    ],
    "Breakfast & Cereals": [
        (
            "Plain Rolled Oats or Ragi Porridge + Fresh Banana",
            "0 g added refined sugar vs sugary boxed cereals.",
        ),
    ],
    "Sauces, Jams & Spreads": [
        (
            "100% Unsweetened Peanut Butter or Homemade Tomato Chutney",
            "Zero liquid glucose, high protein, zero sodium benzoate.",
        ),
    ],
}


def find_healthier_alternatives(
    target_record: RealProductRecord,
    target_report: ProductHealthReport,
    candidates: list[tuple[RealProductRecord, ProductHealthReport]],
    limit: int = 4,
) -> list[AlternativeSuggestion]:
    """Recommend higher-scoring, lower-sugar catalog items + practical kitchen swaps."""
    target_sug_val = _sugar_grams(target_record)

    # Prefer same consumer category first, then adjacent clean snacks
    ranked: list[tuple[int, AlternativeSuggestion]] = []
    for rec, rep in candidates:
        if rec.barcode == target_record.barcode:
            continue
        if rep.score <= max(target_report.score + 5, 62):
            continue
        same_cat = rep.consumer_category == target_report.consumer_category
        cand_sug_val = _sugar_grams(rec)
        sugar_saved: Decimal | None = None
        if (
            target_sug_val is not None
            and cand_sug_val is not None
            and target_sug_val > cand_sug_val
        ):
            sugar_saved = target_sug_val - cand_sug_val

        reasons: list[str] = [f"Score {rep.score}/100 (Grade {rep.grade})"]
        if sugar_saved is not None and sugar_saved >= Decimal("2"):
            reasons.append(f"{sugar_saved} g less sugar/100g")
        if target_report.ingredients_insights.palm_oil and not rep.ingredients_insights.palm_oil:
            reasons.append("No Palm Oil")
        if (
            target_report.ingredients_insights.refined_flour_maida
            and not rep.ingredients_insights.refined_flour_maida
        ):
            reasons.append("No Maida")
        if not rep.decoded_additives:
            reasons.append("Zero INS additives")

        priority = rep.score + (40 if same_cat else 0) + (10 if sugar_saved else 0)
        ranked.append(
            (
                priority,
                AlternativeSuggestion(
                    barcode=rec.barcode,
                    product_name=rec.product_name,
                    brands=rec.brands,
                    score=rep.score,
                    grade=rep.grade,
                    sugar_saved_per_100_g=sugar_saved,
                    reason=" · ".join(reasons),
                    is_homemade_swap=False,
                ),
            )
        )

    ranked.sort(key=lambda item: (-item[0], item[1].product_name.casefold(), item[1].barcode or ""))
    out = [item[1] for item in ranked[:limit]]

    # Always append real-food kitchen swap(s) if category matches
    swaps = HOMEMADE_SWAPS.get(
        target_report.consumer_category,
        [
            (
                "Whole Fresh Fruit, Roasted Makhana, or Nuts",
                "Zero ultra-processing, zero hidden sugars or industrial oils.",
            )
        ],
    )
    for title, why in swaps[:2]:
        out.append(
            AlternativeSuggestion(
                barcode=None,
                product_name=title,
                brands=["Kitchen Swap (Whole Food)"],
                score=95,
                grade="A",
                sugar_saved_per_100_g=None,
                reason=why,
                is_homemade_swap=True,
            )
        )
    return out
