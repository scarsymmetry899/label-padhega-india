"""Pure-Python ingredient-list parser for Indian packaged foods."""

from __future__ import annotations

import re

from lpi.schemas.health import DecodedAdditive, IngredientInsights, TrafficLight

HIDDEN_SUGAR_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "Sugar / Sucrose",
        re.compile(r"\b(?:refined\s+)?(?:sugar|sucrose|cane sugar|brown sugar)\b", re.I),
    ),
    (
        "Liquid Glucose / Glucose Syrup",
        re.compile(r"\b(?:liquid\s+glucose|glucose\s+syrup|corn\s+syrup)\b", re.I),
    ),
    ("Invert Sugar Syrup", re.compile(r"\binvert\s+(?:sugar|syrup)\b", re.I)),
    (
        "High Fructose Corn Syrup (HFCS)",
        re.compile(r"\b(?:high\s+fructose|hfcs|fructose\s+syrup)\b", re.I),
    ),
    ("Maltodextrin", re.compile(r"\bmaltodextrin\b", re.I)),
    ("Dextrose / Glucose", re.compile(r"\b(?:dextrose|glucose)\b", re.I)),
    ("Caramelised Sugar", re.compile(r"\bcaramelis?ed\s+sugar\b", re.I)),
    (
        "Jaggery / Honey (Natural Sugars)",
        re.compile(r"\b(?:jaggery|gur|honey|date\s+syrup)\b", re.I),
    ),
]

OIL_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "Palm Oil / Palmolein",
        re.compile(r"\b(?:refined\s+)?palm(?:\s+kernel)?\s*oil|palmolein\b", re.I),
        "palm",
    ),
    (
        "Hydrogenated Fat / Vanaspati",
        re.compile(
            r"\b(?:hydrogenated|partially\s+hydrogenated|vanaspati|shortening|margarine)\b", re.I
        ),
        "hydrogenated",
    ),
    (
        "Cold-Pressed / Wood-Pressed Oil",
        re.compile(r"\b(?:cold[\s\-]pressed|wood[\s\-]pressed|kachi\s+ghani)\b", re.I),
        "clean",
    ),
    (
        "Olive / Mustard / Groundnut / Coconut Oil / Ghee",
        re.compile(
            r"\b(?:olive\s+oil|mustard\s+oil|groundnut\s+oil|peanut\s+oil|coconut\s+oil|cow\s+ghee|pure\s+ghee|a2\s+ghee)\b",
            re.I,
        ),
        "clean",
    ),
    (
        "Sunflower / Rice Bran / Soy Oil",
        re.compile(
            r"\b(?:sunflower\s+oil|rice\s+bran\s+oil|soyabean\s+oil|soybean\s+oil|cottonseed\s+oil)\b",
            re.I,
        ),
        "neutral",
    ),
    (
        "Edible Vegetable Oil (Unspecified)",
        re.compile(r"\bedible\s+vegetable\s+oil\b", re.I),
        "unspecified",
    ),
]

MAIDA_RE = re.compile(
    r"\b(?:refined\s+wheat\s+flour|maida|enriched\s+(?:wheat\s+)?flour|all[\s\-]purpose\s+flour)\b",
    re.I,
)

WHOLE_FOOD_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "Whole Wheat / Atta",
        re.compile(r"\b(?:whole\s+wheat|wheat\s+atta|chakki\s+atta|whole\s+grain\s+wheat)\b", re.I),
    ),
    (
        "Millets (Ragi / Jowar / Bajra / Foxtail)",
        re.compile(
            r"\b(?:ragi|finger\s+millet|jowar|sorghum|bajra|pearl\s+millet|millets?|kodo|foxtail)\b",
            re.I,
        ),
    ),
    ("Oats / Quinoa", re.compile(r"\b(?:oats?|rolled\s+oats|quinoa)\b", re.I)),
    (
        "Pulses / Besan / Lentils",
        re.compile(
            r"\b(?:besan|chickpea|gram\s+flour|moong|urad|chana|lentils?|soya\s+chunks)\b", re.I
        ),
    ),
    (
        "Nuts / Seeds / Makhana",
        re.compile(
            r"\b(?:almonds?|cashews?|walnuts?|pistachios?|peanuts?|makhana|fox\s+nuts?|lotus\s+seeds?|chia|flax|pumpkin\s+seeds?)\b",
            re.I,
        ),
    ),
]

ORGANIC_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Organic Ingredients", re.compile(r"\b(?:certified\s+)?organic\b", re.I)),
    (
        "No Added Sugar / Unsweetened",
        re.compile(r"\b(?:no\s+added\s+sugar|zero\s+added\s+sugar|unsweetened)\b", re.I),
    ),
    ("No Preservatives", re.compile(r"\b(?:no\s+preservatives?|preservative[\s\-]free)\b", re.I)),
]

ARTIFICIAL_FLAVOUR_RE = re.compile(
    r"\b(?:artificial\s+flavour|nature[\s\-]identical\s+flavour|synthetic\s+flavour|added\s+flavouring\s+substances)\b",
    re.I,
)


def _split_top_ingredients(text: str) -> list[str]:
    """Split an ingredient string by top-level commas, respecting parentheses."""
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")" and depth > 0:
            depth -= 1
        if ch in (",", ";") and depth == 0:
            tok = "".join(buf).strip(" .:-\n\t")
            if tok:
                parts.append(tok)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip(" .:-\n\t")
    if tail:
        parts.append(tail)
    # Remove leading label prefix like "Ingredients:"
    cleaned: list[str] = []
    for idx, p in enumerate(parts):
        item = re.sub(r"^ingredients?\s*:\s*", "", p, flags=re.I).strip() if idx == 0 else p
        if item:
            cleaned.append(item[:90])
    return cleaned


def parse_ingredients_insights(
    ingredients_text: str | None,
    decoded_additives: list[DecodedAdditive] | None = None,
    product_name: str = "",
) -> IngredientInsights:
    """Extract consumer-facing insights (top ingredients, hidden sugars, oils, NOVA) from text."""
    text = (ingredients_text or "").strip()
    combined = f"{product_name} {text}".strip()
    additives = decoded_additives or []

    if not text:
        organic_hits = [label for label, pat in ORGANIC_PATTERNS if pat.search(combined)]
        whole_hits = [label for label, pat in WHOLE_FOOD_PATTERNS if pat.search(combined)]
        return IngredientInsights(
            whole_food_markers=whole_hits,
            organic_markers=organic_hits,
            nova_group_est=1 if (whole_hits and not additives) else (4 if additives else 3),
        )

    all_parts = _split_top_ingredients(text)
    top3 = all_parts[:3]

    hidden_sugars: list[str] = []
    for label, pat in HIDDEN_SUGAR_PATTERNS:
        if pat.search(text):
            hidden_sugars.append(label)

    oils_found: list[str] = []
    palm_oil = False
    hydrogenated = False
    for label, pat, kind in OIL_PATTERNS:
        if pat.search(text):
            oils_found.append(label)
            if kind == "palm":
                palm_oil = True
            elif kind == "hydrogenated":
                hydrogenated = True

    maida = bool(MAIDA_RE.search(text))
    whole_hits = [label for label, pat in WHOLE_FOOD_PATTERNS if pat.search(combined)]
    organic_hits = [label for label, pat in ORGANIC_PATTERNS if pat.search(combined)]
    artificial_flav = bool(ARTIFICIAL_FLAVOUR_RE.search(text))

    has_red_or_amber_additives = any(
        a.risk_tier in (TrafficLight.RED, TrafficLight.AMBER) for a in additives
    )
    ultra_markers = (
        len(additives) >= 2
        or has_red_or_amber_additives
        or artificial_flav
        or palm_oil
        or hydrogenated
        or any(
            "Maltodextrin" in s or "HFCS" in s or "Invert" in s or "Liquid Glucose" in s
            for s in hidden_sugars
        )
    )
    if len(all_parts) <= 2 and not additives and not hidden_sugars and not palm_oil and not maida:
        nova = 1
    elif ultra_markers or len(all_parts) >= 8:
        nova = 4
    elif len(all_parts) >= 3 or hidden_sugars or maida:
        nova = 3
    else:
        nova = 2

    return IngredientInsights(
        top_ingredients=top3,
        hidden_sugars=hidden_sugars,
        oils_found=oils_found,
        palm_oil=palm_oil,
        hydrogenated_fat=hydrogenated,
        refined_flour_maida=maida,
        whole_food_markers=whole_hits,
        artificial_flavours=artificial_flav,
        organic_markers=organic_hits,
        nova_group_est=nova,
    )
