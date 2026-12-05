"""Deterministic consumer health scoring against FSSAI, WHO, and ICMR-NIN thresholds."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

from lpi.health.additives import decode_additives
from lpi.health.ingredients_parser import parse_ingredients_insights
from lpi.schemas.common import NutrientValue
from lpi.schemas.health import (
    DecodedAdditive,
    HealthVerdict,
    IngredientInsights,
    KidVerdict,
    NutrientTrafficItem,
    ProductHealthReport,
    TrafficLight,
)
from lpi.schemas.real import RealProductRecord

# Daily limits used for % calculations (WHO Free Sugars / ICMR-NIN Sodium):
ADULT_SUGAR_LIMIT_G = Decimal("25")
KID_SUGAR_LIMIT_G = Decimal("20")
DAILY_SODIUM_LIMIT_MG = Decimal("2000")
GRAMS_PER_TEASPOON = Decimal("4")
_NUTRITION_KEYS = frozenset(
    {
        "energy_kcal",
        "energy_kj",
        "protein",
        "carbs",
        "total_sugars",
        "added_sugars",
        "total_fat",
        "sat_fat",
        "trans_fat",
        "fiber",
        "sodium",
        "salt",
    }
)

CATEGORY_RULES: list[tuple[str, tuple[str, ...]]] = [
    (
        "Juices & Beverages",
        (
            "juice",
            "beverage",
            "drink",
            "soda",
            "cola",
            "nectar",
            "tea",
            "coffee",
            "squash",
            "syrup",
            "lassi",
        ),
    ),
    ("Biscuits & Cookies", ("biscuit", "cookie", "cracker", "rusk", "wafer", "marie", "digestive")),
    (
        "Chips & Namkeen",
        (
            "chip",
            "crisp",
            "namkeen",
            "bhujia",
            "sev",
            "mixture",
            "extruded",
            "kurkure",
            "snack",
            "popcorn",
            "fryum",
        ),
    ),
    (
        "Noodles & Instant Meals",
        (
            "noodle",
            "pasta",
            "vermicelli",
            "ramen",
            "macaroni",
            "soup",
            "ready meal",
            "upma",
            "poha",
        ),
    ),
    (
        "Chocolates & Sweets",
        (
            "chocolate",
            "candy",
            "candies",
            "sweet",
            "confection",
            "toffee",
            "mithai",
            "bar",
            "cake",
            "dessert",
            "ice cream",
        ),
    ),
    (
        "Breakfast & Cereals",
        ("cereal", "muesli", "oats", "granola", "corn flakes", "chocos", "porridge", "breakfast"),
    ),
    (
        "Dairy & Curd",
        (
            "milk",
            "curd",
            "yogurt",
            "yoghurt",
            "paneer",
            "cheese",
            "butter",
            "ghee",
            "dahi",
            "khoa",
            "lassi",
        ),
    ),
    (
        "Sauces, Jams & Spreads",
        (
            "sauce",
            "ketchup",
            "jam",
            "spread",
            "peanut butter",
            "mayo",
            "chutney",
            "pickle",
            "honey",
        ),
    ),
    (
        "Nuts, Seeds & Makhana",
        (
            "makhana",
            "lotus seed",
            "almond",
            "cashew",
            "pistachio",
            "walnut",
            "peanut",
            "raisin",
            "fig",
            "anjeer",
            "seed",
            "dry fruit",
            "panchmeva",
            "blueberr",
        ),
    ),
    (
        "Atta, Grains & Staples",
        (
            "atta",
            "flour",
            "rice",
            "dal",
            "lentil",
            "spice",
            "masala",
            "chilli",
            "turmeric",
            "pulse",
            "grain",
            "besan",
            "cereal",
            "millet",
            "legume",
            "condiment",
        ),
    ),
    (
        "Fresh Produce & Whole Foods",
        (
            "fresh produce",
            "green leafy",
            "other vegetables",
            "roots and tubers",
            "mushrooms",
            "poultry",
            "animal meat",
            "marine fish",
            "fresh water fish",
            "shellfish",
            "egg and egg",
            "fruits",
        ),
    ),
]


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _q1(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def _keyword_pattern(keyword: str) -> re.Pattern[str]:
    """Match a grocery word, not a letter sequence inside a longer word.

    ``cola`` must not match ``chocolate``. A trailing ``s`` still counts as the
    same word (``chocolate`` / ``chocolates``). The stem ``blueberr`` stays a prefix.
    """
    if keyword.endswith("berr"):
        body = re.escape(keyword)
        return re.compile(rf"(?<![a-z0-9]){body}", re.IGNORECASE)
    plural = "" if keyword.endswith("s") else "s?"
    return re.compile(rf"(?<![a-z0-9]){re.escape(keyword)}{plural}(?![a-z0-9])", re.IGNORECASE)


_COMPILED_CATEGORIES: list[tuple[str, tuple[re.Pattern[str], ...]]] = [
    (cat, tuple(_keyword_pattern(word) for word in words)) for cat, words in CATEGORY_RULES
]
_DAIRY_DRINK = tuple(
    _keyword_pattern(word) for word in ("milk", "lassi", "shake", "buttermilk", "chaas")
)


def _hits(hay: str, patterns: tuple[re.Pattern[str], ...]) -> bool:
    return any(pattern.search(hay) for pattern in patterns)


def infer_consumer_category(record: RealProductRecord) -> tuple[str, bool]:
    """Map OFF categories and product name into an Indian grocery category & beverage flag.

    Keywords match whole words, so ``cola`` does not match inside ``chocolate``.
    The first matching category still wins, which keeps ``Masala Potato Chips``
    in chips rather than letting a later ``masala`` rule take it.
    """
    raw_cat = " ".join(record.categories).lower()
    name = record.product_name.lower()

    # Name first, so a noisy OFF tag cannot override "Makhana" or "Chocolate".
    for hay in (name, f"{name} {raw_cat}"):
        for cat, patterns in _COMPILED_CATEGORIES:
            if _hits(hay, patterns):
                is_bev = cat == "Juices & Beverages" or (
                    cat == "Dairy & Curd" and _hits(name, _DAIRY_DRINK)
                )
                return cat, is_bev
    return "Packaged Foods", False


def _get_val(nutriments: dict[str, NutrientValue], key: str) -> Decimal | None:
    nv = nutriments.get(key)
    return nv.value if nv is not None else None


def has_nutrition_data(nutriments: dict[str, NutrientValue]) -> bool:
    """Return True when the panel has at least one scored nutrient."""
    return any(key in nutriments for key in _NUTRITION_KEYS)


def effective_sugar_per_100g(record: RealProductRecord) -> Decimal | None:
    """Sugars per 100 g, using added sugars when total sugars are absent."""
    total = _get_val(record.nutriments_per_100, "total_sugars")
    if total is not None:
        return total
    return _get_val(record.nutriments_per_100, "added_sugars")


def sugar_sort_sentinel(value: float | None, *, descending: bool) -> float:
    """Sort key that places unknown sugar after every declared value."""
    if value is not None:
        return value
    return -1.0 if descending else 9999.0


def score_product(record: RealProductRecord) -> ProductHealthReport:
    """Compute a transparent, deterministic consumer health verdict from nutrition + ingredients."""
    category, is_beverage = infer_consumer_category(record)
    p100 = record.nutriments_per_100
    serving_g = record.serving_size_g if record.serving_size_g is not None else Decimal("30")
    ps = record.nutriments_per_serve

    def per_serve(key: str) -> Decimal | None:
        if key in ps:
            return ps[key].value
        v100 = _get_val(p100, key)
        if v100 is None:
            return None
        return _q2(v100 * serving_g / Decimal("100"))

    decoded_adds = decode_additives(record.ins_codes)
    insights = parse_ingredients_insights(
        record.ingredients_text, decoded_additives=decoded_adds, product_name=record.product_name
    )

    total_sugar_100 = _get_val(p100, "total_sugars")
    added_sugar_100 = _get_val(p100, "added_sugars")
    if total_sugar_100 is not None:
        sugar_100: Decimal | None = total_sugar_100
        sugar_basis: str | None = "total_sugars"
    elif added_sugar_100 is not None:
        sugar_100 = added_sugar_100
        sugar_basis = "added_sugars"
    else:
        sugar_100 = None
        sugar_basis = None
    sat_fat_100 = _get_val(p100, "sat_fat")
    trans_fat_100 = _get_val(p100, "trans_fat")
    sodium_100 = _get_val(p100, "sodium")
    protein_100 = _get_val(p100, "protein")
    fiber_100 = _get_val(p100, "fiber")
    kcal_100 = _get_val(p100, "energy_kcal")

    if sugar_100 is None or sugar_basis is None:
        sugar_serve = None
    elif sugar_basis in ps:
        sugar_serve = ps[sugar_basis].value
    else:
        sugar_serve = _q2(sugar_100 * serving_g / Decimal("100"))
    tsp_100 = _q1(sugar_100 / GRAMS_PER_TEASPOON) if sugar_100 is not None else None
    tsp_serve = _q1(sugar_serve / GRAMS_PER_TEASPOON) if sugar_serve is not None else None
    pct_adult = (
        _q1(sugar_serve * Decimal("100") / ADULT_SUGAR_LIMIT_G) if sugar_serve is not None else None
    )
    pct_kid = (
        _q1(sugar_serve * Decimal("100") / KID_SUGAR_LIMIT_G) if sugar_serve is not None else None
    )

    score = Decimal("76")
    red_flags: list[str] = []
    green_positives: list[str] = []
    kid_warnings: list[str] = []
    traffic: list[NutrientTrafficItem] = []

    # 1. Energy
    if kcal_100 is not None:
        k_serve = per_serve("energy_kcal")
        k_light = (
            TrafficLight.GREEN
            if kcal_100 <= (Decimal("40") if is_beverage else Decimal("200"))
            else (
                TrafficLight.RED
                if kcal_100 > (Decimal("100") if is_beverage else Decimal("450"))
                else TrafficLight.AMBER
            )
        )
        traffic.append(
            NutrientTrafficItem(
                key="energy_kcal",
                label="Energy",
                per_100_value=kcal_100,
                per_serve_value=k_serve,
                unit="kcal",
                light=k_light,
                note="Calorie density per 100 g/ml",
            )
        )

    # 2. Total Sugar (FSSAI/WHO traffic light thresholds)
    sug_low = Decimal("2.5") if is_beverage else Decimal("5.0")
    sug_high = Decimal("6.0") if is_beverage else Decimal("15.0")
    if sugar_100 is not None:
        if sugar_100 > sug_high:
            s_light = TrafficLight.RED
            penalty = min(Decimal("32"), Decimal("16") + (sugar_100 - sug_high) * Decimal("0.55"))
            score -= penalty
            red_flags.append(f"High sugar ({sugar_100} g per 100 g/ml ≈ {tsp_100} tsp)")
            if pct_kid is not None and pct_kid >= Decimal("35"):
                kid_warnings.append(
                    f"1 serving is {pct_kid}% of a child's 20 g daily sugar cap ({tsp_serve} tsp)."
                )
        elif sugar_100 > sug_low:
            s_light = TrafficLight.AMBER
            score -= Decimal("7")
        else:
            s_light = TrafficLight.GREEN
            score += Decimal("6")
            green_positives.append(f"Low sugar ({sugar_100} g per 100 g/ml)")

        s_note = (
            f"~{tsp_serve} tsp per {serving_g} g serving ({pct_adult}% WHO adult daily limit)"
            if tsp_serve is not None and pct_adult is not None
            else f"Threshold: ≤ {sug_low} g green, > {sug_high} g high"
        )
        if sugar_basis == "added_sugars":
            s_note += " Total sugars were not declared; added sugars are used for this check."
        traffic.append(
            NutrientTrafficItem(
                key=sugar_basis or "total_sugars",
                label="Added Sugars" if sugar_basis == "added_sugars" else "Total Sugars",
                per_100_value=sugar_100,
                per_serve_value=sugar_serve,
                unit="g",
                light=s_light,
                daily_limit_pct=pct_adult,
                note=s_note,
            )
        )

    if (
        total_sugar_100 is not None
        and added_sugar_100 is not None
        and added_sugar_100 > Decimal("0")
    ):
        add_s_serve = per_serve("added_sugars")
        add_light = TrafficLight.RED if added_sugar_100 > Decimal("10") else TrafficLight.AMBER
        if added_sugar_100 > Decimal("10"):
            score -= Decimal("6")
        traffic.append(
            NutrientTrafficItem(
                key="added_sugars",
                label="Added Sugars",
                per_100_value=added_sugar_100,
                per_serve_value=add_s_serve,
                unit="g",
                light=add_light,
                note="Refined/syrup sugars added during manufacturing",
            )
        )

    # 3. Saturated Fat & Trans Fat
    if sat_fat_100 is not None:
        sf_serve = per_serve("sat_fat")
        if sat_fat_100 > Decimal("5.0"):
            sf_light = TrafficLight.RED
            score -= min(
                Decimal("16"), Decimal("7") + (sat_fat_100 - Decimal("5")) * Decimal("0.7")
            )
            red_flags.append(f"High saturated fat ({sat_fat_100} g / 100 g)")
        elif sat_fat_100 > Decimal("1.5"):
            sf_light = TrafficLight.AMBER
            score -= Decimal("3")
        else:
            sf_light = TrafficLight.GREEN
            score += Decimal("3")
        traffic.append(
            NutrientTrafficItem(
                key="sat_fat",
                label="Saturated Fat",
                per_100_value=sat_fat_100,
                per_serve_value=sf_serve,
                unit="g",
                light=sf_light,
                note="WHO/FSSAI high cutoff: > 5.0 g per 100 g",
            )
        )

    if trans_fat_100 is not None:
        tf_serve = per_serve("trans_fat")
        if trans_fat_100 > Decimal("0.2"):
            tf_light = TrafficLight.RED
            score -= Decimal("18")
            red_flags.append(f"Contains industrial/elevated trans fat ({trans_fat_100} g / 100 g)")
            kid_warnings.append("Contains measurable trans fat — heart-unfriendly fat.")
        else:
            tf_light = TrafficLight.GREEN
        traffic.append(
            NutrientTrafficItem(
                key="trans_fat",
                label="Trans Fat",
                per_100_value=trans_fat_100,
                per_serve_value=tf_serve,
                unit="g",
                light=tf_light,
                note="Should stay ≤ 0.2 g per 100 g",
            )
        )

    # 4. Sodium (mg / 100 g)
    if sodium_100 is not None:
        na_serve = per_serve("sodium")
        na_pct = (
            _q1(na_serve * Decimal("100") / DAILY_SODIUM_LIMIT_MG) if na_serve is not None else None
        )
        if sodium_100 > Decimal("600"):
            na_light = TrafficLight.RED
            score -= min(
                Decimal("18"), Decimal("9") + (sodium_100 - Decimal("600")) / Decimal("120")
            )
            red_flags.append(f"High sodium ({sodium_100} mg / 100 g)")
            if na_pct is not None and na_pct >= Decimal("20"):
                kid_warnings.append(f"Salty pack: 1 serving gives {na_pct}% of daily sodium limit.")
        elif sodium_100 > Decimal("120"):
            na_light = TrafficLight.AMBER
            score -= Decimal("2")
        else:
            na_light = TrafficLight.GREEN
            score += Decimal("4")
            green_positives.append(f"Low sodium ({sodium_100} mg / 100 g)")
        traffic.append(
            NutrientTrafficItem(
                key="sodium",
                label="Sodium",
                per_100_value=sodium_100,
                per_serve_value=na_serve,
                unit="mg",
                light=na_light,
                daily_limit_pct=na_pct,
                note="WHO daily cap: 2,000 mg sodium (~5 g salt)",
            )
        )

    # 5. Protein & Fibre (positive nutritional value)
    if protein_100 is not None:
        pr_serve = per_serve("protein")
        if protein_100 >= Decimal("10"):
            pr_light = TrafficLight.GREEN
            score += Decimal("7")
            green_positives.append(f"Good protein source ({protein_100} g / 100 g)")
        elif protein_100 >= Decimal("4"):
            pr_light = TrafficLight.AMBER
        else:
            pr_light = TrafficLight.AMBER
        traffic.append(
            NutrientTrafficItem(
                key="protein",
                label="Protein",
                per_100_value=protein_100,
                per_serve_value=pr_serve,
                unit="g",
                light=pr_light,
                note="Higher protein supports satiety",
            )
        )

    if fiber_100 is not None:
        fb_serve = per_serve("fiber")
        if fiber_100 >= Decimal("5"):
            fb_light = TrafficLight.GREEN
            score += Decimal("7")
            green_positives.append(f"High dietary fibre ({fiber_100} g / 100 g)")
        elif fiber_100 >= Decimal("2.5"):
            fb_light = TrafficLight.AMBER
            score += Decimal("3")
        else:
            fb_light = TrafficLight.AMBER
        traffic.append(
            NutrientTrafficItem(
                key="fiber",
                label="Dietary Fibre",
                per_100_value=fiber_100,
                per_serve_value=fb_serve,
                unit="g",
                light=fb_light,
                note="≥ 5 g per 100 g helps blunt blood-sugar spikes",
            )
        )

    # 6. Ingredient & Additive Penalties / Bonuses
    if insights.palm_oil:
        score -= Decimal("12")
        red_flags.append("Uses Palm Oil / Palmolein (high saturated fat, industrial oil)")
    if insights.hydrogenated_fat:
        score -= Decimal("18")
        red_flags.append("Contains hydrogenated fat / vanaspati")
        kid_warnings.append("Contains hydrogenated vegetable fat.")
    if insights.refined_flour_maida:
        maida_first = bool(
            insights.top_ingredients
            and "maida" in insights.top_ingredients[0].lower()
            or (insights.top_ingredients and "refined wheat" in insights.top_ingredients[0].lower())
        )
        score -= Decimal("11") if maida_first else Decimal("7")
        red_flags.append(
            "Maida (refined wheat flour) is ingredient #1"
            if maida_first
            else "Contains refined wheat flour (Maida)"
        )

    extra_syrups = [
        s
        for s in insights.hidden_sugars
        if s not in ("Sugar / Sucrose", "Jaggery / Honey (Natural Sugars)")
    ]
    if extra_syrups:
        score -= Decimal("6")
        red_flags.append(f"Hidden syrups/sugars: {', '.join(extra_syrups[:3])}")

    red_adds = [a for a in decoded_adds if a.risk_tier == TrafficLight.RED]
    amber_adds = [a for a in decoded_adds if a.risk_tier == TrafficLight.AMBER]
    if red_adds:
        score -= min(Decimal("24"), Decimal(len(red_adds)) * Decimal("9"))
        red_names = ", ".join(a.code + " " + a.name.split("(")[0].strip() for a in red_adds[:3])
        red_flags.append(f"Red-tier additives ({len(red_adds)}): {red_names}")
        for ra in red_adds:
            if not ra.kid_safe and ra.kid_note:
                kid_warnings.append(f"{ra.code} ({ra.name}): {ra.kid_note}")
    if amber_adds:
        score -= min(Decimal("10"), Decimal(len(amber_adds)) * Decimal("3"))
        for aa in amber_adds:
            if not aa.kid_safe and aa.kid_note:
                kid_warnings.append(f"{aa.code} ({aa.name}): {aa.kid_note}")

    if insights.artificial_flavours:
        score -= Decimal("4")

    if insights.whole_food_markers:
        score += min(Decimal("10"), Decimal(len(insights.whole_food_markers)) * Decimal("5"))
        green_positives.append(f"Whole-food base: {', '.join(insights.whole_food_markers[:2])}")
    if insights.organic_markers:
        score += Decimal("6")
        green_positives.append(f"Clean/organic signal: {', '.join(insights.organic_markers[:2])}")
    if not decoded_adds and record.ingredients_text:
        score += Decimal("5")
        green_positives.append("Zero INS chemical additives detected")
    if insights.nova_group_est == 1:
        score += Decimal("8")
        green_positives.append("Minimally processed / single-ingredient style food (NOVA 1)")
    elif insights.nova_group_est == 4:
        score -= Decimal("5")

    clamped = int(
        max(Decimal("0"), min(Decimal("100"), score.quantize(Decimal("1"), rounding=ROUND_HALF_UP)))
    )
    if clamped >= 80:
        grade = "A"
    elif clamped >= 65:
        grade = "B"
    elif clamped >= 48:
        grade = "C"
    elif clamped >= 30:
        grade = "D"
    else:
        grade = "E"

    if clamped >= 65 and not red_adds and not insights.hydrogenated_fat:
        verdict = HealthVerdict.HEALTHY_CHOICE
    elif clamped >= 45:
        verdict = HealthVerdict.EAT_OCCASIONALLY
    else:
        verdict = HealthVerdict.LIMIT_UNHEALTHY

    if (
        verdict == HealthVerdict.LIMIT_UNHEALTHY
        or any(not a.kid_safe and a.risk_tier == TrafficLight.RED for a in decoded_adds)
        or (pct_kid is not None and pct_kid >= Decimal("60"))
        or insights.hydrogenated_fat
    ):
        kid_verdict = KidVerdict.AVOID_FOR_KIDS
    elif (
        verdict == HealthVerdict.HEALTHY_CHOICE
        and all(a.kid_safe for a in decoded_adds)
        and (pct_kid is None or pct_kid <= Decimal("25"))
        and not insights.palm_oil
    ):
        kid_verdict = KidVerdict.KID_FRIENDLY
    else:
        kid_verdict = KidVerdict.OCCASIONAL_TREAT

    insufficient = not has_nutrition_data(p100)
    if insufficient:
        grade = "U"
        clamped = 0
        verdict = HealthVerdict.INSUFFICIENT_DATA
        kid_verdict = KidVerdict.INSUFFICIENT_DATA
        green_positives = []
        tsp_100 = None
        tsp_serve = None
        pct_adult = None
        pct_kid = None
        sugar_basis = None
        traffic = []
        plain_summary = (
            "Insufficient nutrition data — this product is not graded. "
            "Sugars, sodium, fat, or energy per 100 g are missing."
        )
        is_clean = False
    else:
        plain_summary = _plain_summary(
            sugar_100=sugar_100,
            sug_high=sug_high,
            sug_low=sug_low,
            tsp_serve=tsp_serve,
            serving_g=serving_g,
            insights=insights,
            red_adds=red_adds,
            decoded_adds=decoded_adds,
            verdict=verdict,
        )
        is_clean = (
            clamped >= 70
            and not insights.palm_oil
            and not insights.hydrogenated_fat
            and not red_adds
        )

    return ProductHealthReport(
        score=clamped,
        grade=grade,
        verdict=verdict,
        kid_verdict=kid_verdict,
        consumer_category=category,
        is_beverage=is_beverage,
        serving_g_used=serving_g,
        teaspoons_sugar_per_100=tsp_100,
        teaspoons_sugar_per_serve=tsp_serve,
        daily_sugar_pct_adult=pct_adult,
        daily_sugar_pct_kid=pct_kid,
        sugar_basis=sugar_basis,
        insufficient_data=insufficient,
        traffic_lights=traffic,
        decoded_additives=decoded_adds,
        ingredients_insights=insights,
        red_flags=red_flags,
        green_positives=green_positives,
        kid_warnings=kid_warnings,
        plain_english_summary=plain_summary,
        is_organic_or_clean=is_clean,
    )


def _plain_summary(
    *,
    sugar_100: Decimal | None,
    sug_high: Decimal,
    sug_low: Decimal,
    tsp_serve: Decimal | None,
    serving_g: Decimal,
    insights: IngredientInsights,
    red_adds: list[DecodedAdditive],
    decoded_adds: list[DecodedAdditive],
    verdict: HealthVerdict,
) -> str:
    # Concise straight-talk summary
    summary_parts: list[str] = []
    if tsp_serve is not None and sugar_100 is not None:
        if sugar_100 > sug_high:
            summary_parts.append(
                f"Packs {sugar_100} g sugar/100 g (~{tsp_serve} tsp per {serving_g} g serve)."
            )
        elif sugar_100 <= sug_low:
            summary_parts.append(f"Low in sugar ({sugar_100} g per 100 g).")
    if insights.palm_oil or insights.refined_flour_maida:
        combo = " & ".join(
            x
            for x, b in (("Maida", insights.refined_flour_maida), ("Palm Oil", insights.palm_oil))
            if b
        )
        summary_parts.append(f"Built with {combo}.")
    if red_adds:
        codes_str = ", ".join(a.code for a in red_adds[:3])
        summary_parts.append(f"Contains {len(red_adds)} red-flag additive(s) ({codes_str}).")
    elif not decoded_adds and insights.whole_food_markers:
        summary_parts.append(f"Clean ingredient list anchored by {insights.whole_food_markers[0]}.")
    if not summary_parts:
        summary_parts.append(
            "Clean everyday option with balanced nutrition."
            if verdict == HealthVerdict.HEALTHY_CHOICE
            else "Moderately processed packaged food — check portion size."
        )
    return " ".join(summary_parts)


def overlay_missing_sugar(
    record: RealProductRecord, report: ProductHealthReport
) -> ProductHealthReport:
    """Fill teaspoon and WHO fields on a stored report that only declared added sugars."""
    if report.insufficient_data:
        return report
    if report.teaspoons_sugar_per_100 is not None or report.teaspoons_sugar_per_serve is not None:
        return report
    grams = effective_sugar_per_100g(record)
    if grams is None:
        return report
    basis = (
        "total_sugars"
        if _get_val(record.nutriments_per_100, "total_sugars") is not None
        else "added_sugars"
    )
    serving = report.serving_g_used
    if basis in record.nutriments_per_serve:
        serve = record.nutriments_per_serve[basis].value
    else:
        serve = _q2(grams * serving / Decimal("100"))
    return report.model_copy(
        update={
            "teaspoons_sugar_per_100": _q1(grams / GRAMS_PER_TEASPOON),
            "teaspoons_sugar_per_serve": _q1(serve / GRAMS_PER_TEASPOON),
            "daily_sugar_pct_adult": _q1(serve * Decimal("100") / ADULT_SUGAR_LIMIT_G),
            "daily_sugar_pct_kid": _q1(serve * Decimal("100") / KID_SUGAR_LIMIT_G),
            "sugar_basis": basis,
        }
    )
