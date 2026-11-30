"""Seeded parametric sampler for synthetic Indian packaged-food labels."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

import numpy as np

from lpi.generate.rda import compute_rda_percentages, load_ins_catalog
from lpi.schemas.common import Difficulty, LangMode, NutrientValue, NutritionUnit, VegMark
from lpi.schemas.label import (
    IngredientItem,
    LabelColours,
    LabelFonts,
    LabelSpec,
    NutritionPanel,
    NutritionValues,
)

LABEL_LAYOUTS = (
    "vertical_table",
    "horizontal_strip",
    "two_column",
    "side_seam",
    "tetra_panel",
    "tiny_pouch",
)

BRAND_POOL = (
    "Crunchy Chacha",
    "Masala Mantra",
    "Biskoot Bros",
    "Namkeen Nagar",
    "Chai Pe Chips",
    "Tiffin Tales",
    "Gharana Grains",
    "Desi Dabba",
    "Mirchi Magic",
    "Swad Sagar",
)

PACK_PALETTES: tuple[LabelColours, ...] = (
    LabelColours(
        background="#FFF8E7",
        accent="#F2B705",
        text="#14213D",
        panel_bg="#FFFFFF",
        panel_border="#14213D",
    ),
    LabelColours(
        background="#FCE7F3",
        accent="#BE185D",
        text="#14213D",
        panel_bg="#FFFFFF",
        panel_border="#14213D",
    ),
    LabelColours(
        background="#FEF2F2",
        accent="#D7263D",
        text="#14213D",
        panel_bg="#FFFFFF",
        panel_border="#14213D",
    ),
    LabelColours(
        background="#ECFDF5",
        accent="#1E8E3E",
        text="#14213D",
        panel_bg="#FFFFFF",
        panel_border="#14213D",
    ),
    LabelColours(
        background="#EFF6FF",
        accent="#2F5DA8",
        text="#14213D",
        panel_bg="#FFFFFF",
        panel_border="#14213D",
    ),
    LabelColours(
        background="#FFF7ED",
        accent="#FF8C42",
        text="#14213D",
        panel_bg="#FFFFFF",
        panel_border="#14213D",
    ),
)

BRAND_FONT_POOL = ("Baloo 2", "Roboto Condensed", "Inter", "Kalam")
PANEL_FONT_POOL = ("Liberation Sans", "Roboto Condensed")
INDIC_FONT_POOL = ("Noto Sans Devanagari", "Noto Sans Telugu")

ADDRESS_POOL = (
    "Plot 42, MIDC Bhosari, Pune, Maharashtra 411026",
    "Survey 18, KIADB Industrial Area, Peenya, Bengaluru 560058",
    "Unit 9, Sanand GIDC Phase II, Ahmedabad, Gujarat 382110",
    "Block C-14, HSIIDC Kundli, Sonipat, Haryana 131028",
    "Plot 7, IDA Uppal, Hyderabad, Telangana 500039",
)

ALLERGEN_POOL = ("Wheat", "Milk", "Soy", "Nuts", "Mustard", "Sesame")


@dataclass(frozen=True)
class CategoryProfile:
    """Calibrated nutrient ranges (per 100 g/ml) and pack metadata for a category."""

    name: str
    products: tuple[str, ...]
    pack_shapes: tuple[str, ...]
    net_qty_unit: str
    net_qty_choices: tuple[int, ...]
    serving_choices: tuple[int, ...]
    mrp_choices: tuple[int, ...]
    protein_range: tuple[float, float]
    carbs_range: tuple[float, float]
    sugar_ratio_range: tuple[float, float]
    fat_range: tuple[float, float]
    sat_fat_ratio_range: tuple[float, float]
    sodium_mg_range: tuple[float, float]
    base_ingredients: tuple[str, ...]
    ins_classes: tuple[str, ...]
    claims: tuple[str, ...]


CATEGORY_PROFILES: dict[str, CategoryProfile] = {
    "chips": CategoryProfile(
        name="chips",
        products=("Classic Salted Potato Chips", "Pudina Crunch Chips", "Tangy Tomato Wafers"),
        pack_shapes=("pillow_pouch",),
        net_qty_unit="g",
        net_qty_choices=(30, 52, 90),
        serving_choices=(20, 30),
        mrp_choices=(10, 20, 35),
        protein_range=(5.0, 8.5),
        carbs_range=(48.0, 62.0),
        sugar_ratio_range=(0.02, 0.10),
        fat_range=(26.0, 36.0),
        sat_fat_ratio_range=(0.35, 0.50),
        sodium_mg_range=(500.0, 1200.0),
        base_ingredients=(
            "Potatoes",
            "Edible Vegetable Oil (Palmolein)",
            "Iodised Salt",
            "Spices & Condiments",
        ),
        ins_classes=("flavour_enhancer", "anticaking_agent", "acidity_regulator"),
        claims=("0g Trans Fat", "Crispy Kettle Style"),
    ),
    "biscuits": CategoryProfile(
        name="biscuits",
        products=("Butter Jeera Biscuits", "Elaichi Cream Cookies", "Atta Digestive Marie"),
        pack_shapes=("biscuit_wrapper",),
        net_qty_unit="g",
        net_qty_choices=(75, 100, 150, 200),
        serving_choices=(25, 30),
        mrp_choices=(10, 20, 30, 45),
        protein_range=(5.5, 9.0),
        carbs_range=(60.0, 74.0),
        sugar_ratio_range=(0.24, 0.46),
        fat_range=(14.0, 24.0),
        sat_fat_ratio_range=(0.40, 0.55),
        sodium_mg_range=(220.0, 520.0),
        base_ingredients=(
            "Refined Wheat Flour (Maida)",
            "Sugar",
            "Edible Vegetable Oil (Palm)",
            "Invert Sugar Syrup",
            "Iodised Salt",
        ),
        ins_classes=("emulsifier", "raising_agent", "antioxidant"),
        claims=("Source of Fibre", "Contains Added Flavours"),
    ),
    "juices": CategoryProfile(
        name="juices",
        products=("Alphonso Mango Nectar", "Pink Guava Sip", "Nimbu Masala Cooler"),
        pack_shapes=("tetra_pack",),
        net_qty_unit="ml",
        net_qty_choices=(180, 200, 250, 1000),
        serving_choices=(200, 250),
        mrp_choices=(20, 25, 110),
        protein_range=(0.0, 0.8),
        carbs_range=(10.0, 16.0),
        sugar_ratio_range=(0.75, 0.96),
        fat_range=(0.0, 0.3),
        sat_fat_ratio_range=(0.0, 0.2),
        sodium_mg_range=(10.0, 95.0),
        base_ingredients=("Water", "Fruit Pulp Concentrate", "Sugar", "Iodised Salt"),
        ins_classes=("acidity_regulator", "antioxidant", "thickener", "preservative"),
        claims=("Rich in Vitamin C", "Serve Chilled"),
    ),
    "namkeen": CategoryProfile(
        name="namkeen",
        products=("Bikaneri Bhujia Sev", "Khatta Meetha Mix", "Moong Dal Crunch"),
        pack_shapes=("pillow_pouch",),
        net_qty_unit="g",
        net_qty_choices=(45, 150, 200, 400),
        serving_choices=(25, 30),
        mrp_choices=(10, 45, 60, 110),
        protein_range=(9.0, 16.0),
        carbs_range=(42.0, 58.0),
        sugar_ratio_range=(0.02, 0.16),
        fat_range=(24.0, 38.0),
        sat_fat_ratio_range=(0.35, 0.50),
        sodium_mg_range=(480.0, 1150.0),
        base_ingredients=(
            "Gram Flour (Besan)",
            "Edible Vegetable Oil (Palmolein)",
            "Moth Bean Flour",
            "Iodised Salt",
            "Spices",
        ),
        ins_classes=("acidity_regulator", "colour", "antioxidant"),
        claims=("Authentic Desi Crunch",),
    ),
    "noodles": CategoryProfile(
        name="noodles",
        products=("2-Min Masala Noodles", "Hot Garlic Atta Noodles", "Curry Tadka Noodles"),
        pack_shapes=("noodle_pack",),
        net_qty_unit="g",
        net_qty_choices=(70, 140, 280),
        serving_choices=(70,),
        mrp_choices=(14, 28, 56),
        protein_range=(7.5, 11.0),
        carbs_range=(58.0, 68.0),
        sugar_ratio_range=(0.03, 0.10),
        fat_range=(13.0, 19.0),
        sat_fat_ratio_range=(0.40, 0.55),
        sodium_mg_range=(750.0, 1250.0),
        base_ingredients=(
            "Wheat Flour (Atta)",
            "Edible Vegetable Oil (Palm)",
            "Iodised Salt",
            "Mixed Spices",
            "Dehydrated Vegetables",
        ),
        ins_classes=("thickener", "flavour_enhancer", "raising_agent", "colour"),
        claims=("With Real Spices", "Source of Iron"),
    ),
    "chocolate": CategoryProfile(
        name="chocolate",
        products=("Roasted Almond Milk Bar", "Dark Hazelnut Bite", "Caramel Crunch Bar"),
        pack_shapes=("bar_wrapper",),
        net_qty_unit="g",
        net_qty_choices=(36, 50, 110),
        serving_choices=(18, 25),
        mrp_choices=(20, 45, 99),
        protein_range=(5.5, 9.5),
        carbs_range=(46.0, 60.0),
        sugar_ratio_range=(0.65, 0.88),
        fat_range=(26.0, 36.0),
        sat_fat_ratio_range=(0.50, 0.68),
        sodium_mg_range=(45.0, 160.0),
        base_ingredients=(
            "Sugar",
            "Cocoa Solids",
            "Cocoa Butter",
            "Milk Solids",
            "Edible Vegetable Fat",
        ),
        ins_classes=("emulsifier", "flavour_enhancer"),
        claims=("100% Sustainably Sourced Cocoa",),
    ),
    "cereal": CategoryProfile(
        name="cereal",
        products=("Desi Masala Oats", "Honey Almond Flakes", "Ragi Millet Crunch"),
        pack_shapes=("cereal_box",),
        net_qty_unit="g",
        net_qty_choices=(250, 400, 500),
        serving_choices=(30, 40),
        mrp_choices=(120, 185, 240),
        protein_range=(8.0, 14.0),
        carbs_range=(62.0, 76.0),
        sugar_ratio_range=(0.06, 0.35),
        fat_range=(2.5, 9.0),
        sat_fat_ratio_range=(0.20, 0.40),
        sodium_mg_range=(180.0, 650.0),
        base_ingredients=("Wholegrain Oats", "Corn Grit", "Sugar", "Malt Extract", "Iodised Salt"),
        ins_classes=("antioxidant", "emulsifier", "colour"),
        claims=("High in Fibre", "Wholegrain Goodness"),
    ),
    "ghee": CategoryProfile(
        name="ghee",
        products=("Danedar Cow Ghee", "Bilona Cultured Ghee", "A2 Desi Ghee"),
        pack_shapes=("ghee_tin",),
        net_qty_unit="ml",
        net_qty_choices=(200, 500, 1000),
        serving_choices=(10, 15),
        mrp_choices=(160, 360, 690),
        protein_range=(0.0, 0.2),
        carbs_range=(0.0, 0.2),
        sugar_ratio_range=(0.0, 0.0),
        fat_range=(99.0, 99.7),
        sat_fat_ratio_range=(0.58, 0.68),
        sodium_mg_range=(0.0, 10.0),
        base_ingredients=("Milk Fat",),
        ins_classes=(),
        claims=("Rich Aroma", "Granular Texture"),
    ),
    "masala": CategoryProfile(
        name="masala",
        products=("Shahi Garam Masala", "Pav Bhaji Spice Mix", "Chana Masala Blend"),
        pack_shapes=("masala_box",),
        net_qty_unit="g",
        net_qty_choices=(50, 100, 200),
        serving_choices=(5, 10),
        mrp_choices=(45, 85, 155),
        protein_range=(9.0, 15.0),
        carbs_range=(40.0, 58.0),
        sugar_ratio_range=(0.04, 0.14),
        fat_range=(8.0, 16.0),
        sat_fat_ratio_range=(0.20, 0.35),
        sodium_mg_range=(800.0, 4500.0),
        base_ingredients=(
            "Coriander",
            "Cumin",
            "Red Chilli",
            "Turmeric",
            "Black Pepper",
            "Iodised Salt",
        ),
        ins_classes=("anticaking_agent",),
        claims=("100% Pure Spices", "No Artificial Colour"),
    ),
}


def _q(val: float, decimals: int = 1) -> Decimal:
    fmt = "0." + ("0" * decimals) if decimals > 0 else "0"
    return Decimal(str(val)).quantize(Decimal(fmt), rounding=ROUND_HALF_UP)


def _sample_decimal(
    rng: np.random.Generator, low: float, high: float, decimals: int = 1
) -> Decimal:
    return _q(float(rng.uniform(low, high)), decimals=decimals)


def sample_label_spec(
    rng: np.random.Generator,
    category: str | None = None,
    layout_id: str | None = None,
    lang_mode: LangMode | None = None,
    difficulty: Difficulty = Difficulty.MEDIUM,
    allow_inconsistent: bool = False,
) -> LabelSpec:
    """Generate a deterministic, internally consistent synthetic LabelSpec."""
    cat_key = category or str(rng.choice(sorted(CATEGORY_PROFILES.keys())))
    profile = CATEGORY_PROFILES[cat_key]

    if layout_id is None:
        if cat_key == "juices":
            layout = "tetra_panel"
        elif difficulty >= Difficulty.HARD:
            layout = str(rng.choice(LABEL_LAYOUTS))
        else:
            layout = str(
                rng.choice(("vertical_table", "horizontal_strip", "two_column", "tiny_pouch"))
            )
    else:
        layout = layout_id

    if lang_mode is None:
        if difficulty == Difficulty.EASY:
            lang = LangMode.EN
        elif difficulty == Difficulty.MEDIUM:
            lang = LangMode(str(rng.choice((LangMode.EN, LangMode.EN_HI))))
        else:
            lang = LangMode(
                str(rng.choice((LangMode.EN, LangMode.EN_HI, LangMode.EN_TE, LangMode.HI)))
            )
    else:
        lang = lang_mode

    decimals = 2 if difficulty >= Difficulty.HARD else 1
    protein_v = _sample_decimal(rng, *profile.protein_range, decimals=decimals)
    carbs_v = _sample_decimal(rng, *profile.carbs_range, decimals=decimals)
    sugar_ratio = float(rng.uniform(*profile.sugar_ratio_range))
    total_sugars_v = min(carbs_v, _q(float(carbs_v) * sugar_ratio, decimals=decimals))
    added_ratio = float(rng.uniform(0.4, 0.9)) if total_sugars_v > Decimal("0") else 0.0
    added_sugars_v = min(total_sugars_v, _q(float(total_sugars_v) * added_ratio, decimals=decimals))

    total_fat_v = _sample_decimal(rng, *profile.fat_range, decimals=decimals)
    sat_ratio = float(rng.uniform(*profile.sat_fat_ratio_range))
    sat_fat_v = min(total_fat_v, _q(float(total_fat_v) * sat_ratio, decimals=decimals))
    trans_max = max(Decimal("0"), total_fat_v - sat_fat_v)
    trans_fat_v = min(trans_max, _q(float(rng.choice((0.0, 0.1, 0.2))), decimals=decimals))

    sodium_v = _sample_decimal(rng, *profile.sodium_mg_range, decimals=1)
    chol_v = Decimal("210.0") if cat_key == "ghee" else Decimal("0.0")

    base_kcal = Decimal("4") * protein_v + Decimal("4") * carbs_v + Decimal("9") * total_fat_v
    jitter = Decimal(str(round(float(rng.uniform(0.97, 1.03)), 4)))
    energy_kcal_v = (base_kcal * jitter).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)

    use_kj = difficulty >= Difficulty.HARD and bool(rng.random() < 0.35)
    energy_val = (
        (energy_kcal_v * Decimal("4.184")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        if use_kj
        else energy_kcal_v
    )
    energy_unit = NutritionUnit.KJ if use_kj else NutritionUnit.KCAL

    per_100 = NutritionValues(
        energy=NutrientValue(value=energy_val, unit=energy_unit),
        protein=NutrientValue(value=protein_v, unit=NutritionUnit.G),
        carbs=NutrientValue(value=carbs_v, unit=NutritionUnit.G),
        total_sugars=NutrientValue(value=total_sugars_v, unit=NutritionUnit.G),
        added_sugars=NutrientValue(value=added_sugars_v, unit=NutritionUnit.G),
        total_fat=NutrientValue(value=total_fat_v, unit=NutritionUnit.G),
        sat_fat=NutrientValue(value=sat_fat_v, unit=NutritionUnit.G),
        trans_fat=NutrientValue(value=trans_fat_v, unit=NutritionUnit.G),
        cholesterol=NutrientValue(value=chol_v, unit=NutritionUnit.MG),
        sodium=NutrientValue(value=sodium_v, unit=NutritionUnit.MG),
    )

    net_qty = Decimal(str(int(rng.choice(profile.net_qty_choices))))
    serving_g = Decimal(str(int(rng.choice(profile.serving_choices))))
    servings_per_pack = (net_qty / serving_g).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)

    def _scale(nv: NutrientValue) -> NutrientValue:
        scaled = (nv.value * serving_g / Decimal("100")).quantize(
            Decimal("0.01") if decimals == 2 else Decimal("0.1"),
            rounding=ROUND_HALF_UP,
        )
        return NutrientValue(value=scaled, unit=nv.unit)

    per_serve = NutritionValues(
        energy=_scale(per_100.energy),
        protein=_scale(per_100.protein),
        carbs=_scale(per_100.carbs),
        total_sugars=_scale(per_100.total_sugars),
        added_sugars=_scale(per_100.added_sugars),
        total_fat=_scale(per_100.total_fat),
        sat_fat=_scale(per_100.sat_fat),
        trans_fat=_scale(per_100.trans_fat),
        cholesterol=_scale(per_100.cholesterol),
        sodium=_scale(per_100.sodium),
    )
    rda_pct = compute_rda_percentages(per_serve)

    ins_catalog = load_ins_catalog()
    chosen_ins: list[IngredientItem] = []
    if profile.ins_classes:
        candidates = [e for e in ins_catalog if e.ins_class in profile.ins_classes]
        if candidates:
            count = min(len(candidates), int(rng.integers(1, 4)))
            picks = rng.choice(len(candidates), size=count, replace=False)
            for idx in picks:
                entry = candidates[int(idx)]
                chosen_ins.append(
                    IngredientItem(
                        name=f"{entry.ins_class.replace('_', ' ').title()} ({entry.name})",
                        ins_codes=[entry.code],
                    )
                )

    ingredients: list[IngredientItem] = []
    for i, ing_name in enumerate(profile.base_ingredients):
        pct = (
            Decimal(str(int(rng.integers(25, 65))))
            if i == 0 and len(profile.base_ingredients) > 1
            else None
        )
        ingredients.append(IngredientItem(name=ing_name, pct=pct))
    ingredients.extend(chosen_ins)

    allergen_count = 0 if cat_key in ("ghee", "juices", "masala") else int(rng.integers(1, 3))
    if cat_key == "ghee":
        allergens = ["Milk"]
    elif allergen_count > 0:
        a_picks = rng.choice(len(ALLERGEN_POOL), size=allergen_count, replace=False)
        allergens = [ALLERGEN_POOL[int(i)] for i in a_picks]
    else:
        allergens = []

    mfd = date(2026, 11, 30) - timedelta(days=int(rng.integers(5, 85)))
    months = int(rng.choice((6, 9, 12)))
    fssai_prefix = str(rng.choice(("1", "2")))
    fssai_rest = "".join(str(int(d)) for d in rng.integers(0, 10, size=13))

    palette = PACK_PALETTES[int(rng.integers(0, len(PACK_PALETTES)))]
    indic_font = "Noto Sans Telugu" if lang == LangMode.EN_TE else "Noto Sans Devanagari"
    fonts = LabelFonts(
        brand_font=str(rng.choice(BRAND_FONT_POOL)),
        panel_font=str(rng.choice(PANEL_FONT_POOL)),
        indic_font=indic_font,
    )

    return LabelSpec(
        brand=str(rng.choice(BRAND_POOL)),
        product_name=str(rng.choice(profile.products)),
        category=cat_key,
        pack_shape=str(rng.choice(profile.pack_shapes)),
        layout_id=layout,
        colours=palette,
        fonts=fonts,
        lang_mode=lang,
        fssai_lic_no=f"{fssai_prefix}{fssai_rest}",
        veg_mark=VegMark.VEG,
        net_qty_value=net_qty,
        net_qty_unit="ml" if profile.net_qty_unit == "ml" else "g",
        serving_size_g=serving_g,
        servings_per_pack=servings_per_pack,
        mrp_inr=Decimal(f"{int(rng.choice(profile.mrp_choices))}.00"),
        mfd_date=mfd,
        best_before=f"{months} months from manufacture",
        batch_no=f"LPI{mfd.strftime('%y%m')}{int(rng.integers(100, 999))}",
        manufacturer=(
            f"{str(rng.choice(BRAND_POOL))} Foods Pvt. Ltd., {str(rng.choice(ADDRESS_POOL))}"
        ),
        customer_care=f"1800-102-{int(rng.integers(1000, 9999))}",
        ingredients=ingredients,
        allergens=allergens,
        nutrition=NutritionPanel(
            basis="per_100ml" if profile.net_qty_unit == "ml" else "per_100g",
            per_100=per_100,
            per_serve=per_serve,
            rda_pct=rda_pct,
        ),
        claims=list(profile.claims),
        allow_inconsistent=allow_inconsistent,
    )
