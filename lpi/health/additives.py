"""Comprehensive Indian INS / E-number food additive risk encyclopedia."""

from __future__ import annotations

import re

from lpi.schemas.health import DecodedAdditive, TrafficLight

# Curated from Codex Alimentarius CXG 36-1989, FSSAI Food Additives Regulations,
# EFSA re-evaluations, and Southampton Six colour warnings.
ADDITIVE_REGISTRY: dict[str, DecodedAdditive] = {
    "INS 100": DecodedAdditive(
        code="INS 100",
        name="Curcumin (Turmeric Extract)",
        ins_class="Natural Colour",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english=(
            "Natural yellow pigment extracted from turmeric (haldi). Widely regarded as safe."
        ),
    ),
    "INS 101": DecodedAdditive(
        code="INS 101",
        name="Riboflavin (Vitamin B2)",
        ins_class="Natural Colour",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english="Vitamin B2 used as a yellow food colour.",
    ),
    "INS 102": DecodedAdditive(
        code="INS 102",
        name="Tartrazine",
        ins_class="Artificial Azo Colour",
        risk_tier=TrafficLight.RED,
        kid_safe=False,
        plain_english=(
            "Petroleum-derived synthetic yellow dye common in namkeen, candies, and drinks."
        ),
        kid_note=(
            "One of the 'Southampton Six' dyes linked to hyperactivity/attention "
            "sensitivity in children."
        ),
    ),
    "INS 110": DecodedAdditive(
        code="INS 110",
        name="Sunset Yellow FCF",
        ins_class="Artificial Azo Colour",
        risk_tier=TrafficLight.RED,
        kid_safe=False,
        plain_english="Synthetic orange-yellow coal-tar/petroleum dye.",
        kid_note=(
            "Linked to attention/hyperactivity sensitivity in sensitive children; "
            "banned or warning-labelled in EU."
        ),
    ),
    "INS 120": DecodedAdditive(
        code="INS 120",
        name="Carmine / Cochineal",
        ins_class="Natural Colour (Insect-Derived)",
        risk_tier=TrafficLight.AMBER,
        kid_safe=True,
        plain_english=(
            "Red dye derived from scale insects; not vegetarian despite bright natural hue."
        ),
    ),
    "INS 122": DecodedAdditive(
        code="INS 122",
        name="Carmoisine / Azorubine",
        ins_class="Artificial Azo Colour",
        risk_tier=TrafficLight.RED,
        kid_safe=False,
        plain_english="Synthetic red food dye used in jellies, syrups, and sweets.",
        kid_note="Southampton Six dye associated with hyperactivity sensitivity in children.",
    ),
    "INS 124": DecodedAdditive(
        code="INS 124",
        name="Ponceau 4R",
        ins_class="Artificial Azo Colour",
        risk_tier=TrafficLight.RED,
        kid_safe=False,
        plain_english="Synthetic strawberry-red dye.",
        kid_note="Linked to hyperactivity sensitivity in children; better avoided in kid snacks.",
    ),
    "INS 127": DecodedAdditive(
        code="INS 127",
        name="Erythrosine",
        ins_class="Artificial Colour",
        risk_tier=TrafficLight.RED,
        kid_safe=False,
        plain_english=(
            "Synthetic cherry-pink iodine-containing dye restricted in several countries."
        ),
        kid_note="Avoid for children due to thyroid/behavioural caution in regulatory reviews.",
    ),
    "INS 129": DecodedAdditive(
        code="INS 129",
        name="Allura Red AC",
        ins_class="Artificial Azo Colour",
        risk_tier=TrafficLight.RED,
        kid_safe=False,
        plain_english="Synthetic red dye widely used in candies, beverages, and snacks.",
        kid_note="Southampton Six dye flagged for hyperactivity sensitivity in children.",
    ),
    "INS 132": DecodedAdditive(
        code="INS 132",
        name="Indigo Carmine",
        ins_class="Artificial Colour",
        risk_tier=TrafficLight.AMBER,
        kid_safe=False,
        plain_english="Synthetic blue dye used in confectionery and baked snacks.",
        kid_note="Synthetic dye with low nutritional value; limit for kids.",
    ),
    "INS 133": DecodedAdditive(
        code="INS 133",
        name="Brilliant Blue FCF",
        ins_class="Artificial Colour",
        risk_tier=TrafficLight.RED,
        kid_safe=False,
        plain_english="Synthetic petroleum-based blue dye.",
        kid_note=(
            "Synthetic dye commonly found in bright kid candies and drinks; avoid frequent intake."
        ),
    ),
    "INS 140": DecodedAdditive(
        code="INS 140",
        name="Chlorophylls",
        ins_class="Natural Colour",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english="Natural green plant pigment.",
    ),
    "INS 150a": DecodedAdditive(
        code="INS 150a",
        name="Plain Caramel Colour",
        ins_class="Colour",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english="Heat-browned sugar pigment without ammonia/sulphite processing.",
    ),
    "INS 150c": DecodedAdditive(
        code="INS 150c",
        name="Ammonia Caramel",
        ins_class="Synthetic Process Colour",
        risk_tier=TrafficLight.AMBER,
        kid_safe=False,
        plain_english=(
            "Dark brown caramel colour made with ammonia compounds; marker of ultra- "
            "processed food."
        ),
        kid_note=(
            "Common in colas, sauces, and dark bakery items; prefer plain caramel or "
            "uncoloured foods."
        ),
    ),
    "INS 150d": DecodedAdditive(
        code="INS 150d",
        name="Sulphite Ammonia Caramel",
        ins_class="Synthetic Process Colour",
        risk_tier=TrafficLight.RED,
        kid_safe=False,
        plain_english=(
            "Cola brown colour manufactured with sulphite & ammonia (can form trace "
            "4-MEI byproducts)."
        ),
        kid_note="Best limited for children; primarily found in colas and ultra-processed drinks.",
    ),
    "INS 160a": DecodedAdditive(
        code="INS 160a",
        name="Beta-Carotene",
        ins_class="Natural Colour / Pro-Vitamin A",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english=(
            "Orange plant pigment (carrots/algae) that also acts as a Vitamin A precursor."
        ),
    ),
    "INS 160b": DecodedAdditive(
        code="INS 160b",
        name="Annatto Extracts",
        ins_class="Natural Colour",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english="Orange-red seed extract used naturally in butter, cheese, and snacks.",
    ),
    "INS 162": DecodedAdditive(
        code="INS 162",
        name="Beetroot Red (Betanin)",
        ins_class="Natural Colour",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english="Natural red colour extracted from beetroot.",
    ),
    "INS 171": DecodedAdditive(
        code="INS 171",
        name="Titanium Dioxide",
        ins_class="Whitening Colour",
        risk_tier=TrafficLight.RED,
        kid_safe=False,
        plain_english=(
            "Bright white mineral pigment; banned in the EU as a food additive due to "
            "genotoxicity uncertainty."
        ),
        kid_note=(
            "Avoid completely for kids when possible (found in bright white icings, "
            "mints, chewing gums)."
        ),
    ),
    "INS 200": DecodedAdditive(
        code="INS 200",
        name="Sorbic Acid",
        ins_class="Preservative",
        risk_tier=TrafficLight.AMBER,
        kid_safe=True,
        plain_english=(
            "Mild mould-inhibiting preservative used in cheeses, sauces, and bakery packs."
        ),
    ),
    "INS 202": DecodedAdditive(
        code="INS 202",
        name="Potassium Sorbate",
        ins_class="Preservative",
        risk_tier=TrafficLight.AMBER,
        kid_safe=True,
        plain_english=(
            "Common shelf-life preservative that stops yeast and mould; safe within "
            "limits but signals packaged longevity."
        ),
    ),
    "INS 211": DecodedAdditive(
        code="INS 211",
        name="Sodium Benzoate",
        ins_class="Preservative",
        risk_tier=TrafficLight.RED,
        kid_safe=False,
        plain_english=(
            "Synthetic preservative in acidic drinks, pickles, and sauces; can react "
            "with Vitamin C (ascorbic acid) under heat/light."
        ),
        kid_note=(
            "Linked in studies alongside artificial colours to increased hyperactivity; "
            "avoid frequent drinks containing INS 211."
        ),
    ),
    "INS 220": DecodedAdditive(
        code="INS 220",
        name="Sulphur Dioxide",
        ins_class="Preservative",
        risk_tier=TrafficLight.RED,
        kid_safe=False,
        plain_english=(
            "Sulphite preservative in dried fruit and drinks; can trigger "
            "wheezing/asthma in sensitive people."
        ),
        kid_note="Avoid for children with asthma or sulphite sensitivity.",
    ),
    "INS 223": DecodedAdditive(
        code="INS 223",
        name="Sodium Metabisulphite",
        ins_class="Preservative / Bleaching Agent",
        risk_tier=TrafficLight.RED,
        kid_safe=False,
        plain_english=(
            "Sulphite preservative/dough conditioner; allergen trigger for asthma-prone "
            "individuals."
        ),
        kid_note="Not recommended regularly for sensitive children.",
    ),
    "INS 250": DecodedAdditive(
        code="INS 250",
        name="Sodium Nitrite",
        ins_class="Preservative (Curing Salt)",
        risk_tier=TrafficLight.RED,
        kid_safe=False,
        plain_english=(
            "Processed-meat curing preservative associated with nitrosamine formation at high heat."
        ),
        kid_note="Avoid processed meats with nitrites for kids.",
    ),
    "INS 260": DecodedAdditive(
        code="INS 260",
        name="Acetic Acid (Vinegar)",
        ins_class="Acidity Regulator",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english="Main component of vinegar; natural acidifier and mild preservative.",
    ),
    "INS 270": DecodedAdditive(
        code="INS 270",
        name="Lactic Acid",
        ins_class="Acidity Regulator",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english="Natural fermentation acid found in curd and pickles.",
    ),
    "INS 282": DecodedAdditive(
        code="INS 282",
        name="Calcium Propionate",
        ins_class="Preservative",
        risk_tier=TrafficLight.AMBER,
        kid_safe=True,
        plain_english="Anti-mould preservative used in commercial packaged breads and buns.",
    ),
    "INS 296": DecodedAdditive(
        code="INS 296",
        name="Malic Acid",
        ins_class="Acidity Regulator",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english="Tart natural fruit acid (abundant in apples).",
    ),
    "INS 300": DecodedAdditive(
        code="INS 300",
        name="Ascorbic Acid (Vitamin C)",
        ins_class="Antioxidant",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english="Vitamin C used naturally to prevent browning and preserve freshness.",
    ),
    "INS 306": DecodedAdditive(
        code="INS 306",
        name="Tocopherols (Vitamin E)",
        ins_class="Natural Antioxidant",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english="Natural Vitamin E used to prevent oils from turning rancid.",
    ),
    "INS 319": DecodedAdditive(
        code="INS 319",
        name="TBHQ (Tertiary Butylhydroquinone)",
        ins_class="Synthetic Antioxidant",
        risk_tier=TrafficLight.RED,
        kid_safe=False,
        plain_english=(
            "Petroleum-derived antioxidant added to fried chips and namkeen to extend "
            "frying-oil shelf life."
        ),
        kid_note=(
            "Strict regulatory ADI limits; limit fried snacks relying on TBHQ in children's diets."
        ),
    ),
    "INS 320": DecodedAdditive(
        code="INS 320",
        name="BHA (Butylated Hydroxyanisole)",
        ins_class="Synthetic Antioxidant",
        risk_tier=TrafficLight.RED,
        kid_safe=False,
        plain_english=(
            "Synthetic oil preservative flagged as a suspected endocrine/carcinogen "
            "concern in high doses."
        ),
        kid_note="Prefer products using Vitamin E (INS 306) or rosemary extract instead of BHA.",
    ),
    "INS 321": DecodedAdditive(
        code="INS 321",
        name="BHT (Butylated Hydroxytoluene)",
        ins_class="Synthetic Antioxidant",
        risk_tier=TrafficLight.RED,
        kid_safe=False,
        plain_english="Synthetic antioxidant used to prevent rancidity in fats and cereals.",
        kid_note="Choose whole foods without synthetic antioxidants for children.",
    ),
    "INS 322": DecodedAdditive(
        code="INS 322",
        name="Lecithins (Soy / Sunflower)",
        ins_class="Emulsifier",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english=(
            "Plant-derived emulsifier (usually soy or sunflower) that binds chocolate, "
            "biscuits, and spreads."
        ),
    ),
    "INS 330": DecodedAdditive(
        code="INS 330",
        name="Citric Acid",
        ins_class="Acidity Regulator",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english=(
            "Common citrus-style souring agent; safe for daily foods (just rinse after "
            "sour candies for tooth enamel)."
        ),
    ),
    "INS 331": DecodedAdditive(
        code="INS 331",
        name="Sodium Citrates",
        ins_class="Acidity Regulator",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english="Buffers acidity in drinks and cheeses; adds minor sodium.",
    ),
    "INS 334": DecodedAdditive(
        code="INS 334",
        name="Tartaric Acid",
        ins_class="Acidity Regulator",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english="Natural grape/tamarind acid used for tanginess.",
    ),
    "INS 338": DecodedAdditive(
        code="INS 338",
        name="Phosphoric Acid",
        ins_class="Acidity Regulator",
        risk_tier=TrafficLight.RED,
        kid_safe=False,
        plain_english=(
            "Strong mineral acid used in cola drinks; erodes tooth enamel and "
            "interferes with calcium balance in excess."
        ),
        kid_note="Unsuitable for growing children's bones and teeth.",
    ),
    "INS 407": DecodedAdditive(
        code="INS 407",
        name="Carrageenan",
        ins_class="Thickener / Stabiliser",
        risk_tier=TrafficLight.AMBER,
        kid_safe=False,
        plain_english=(
            "Seaweed thickener in flavoured milks and ice creams; debated gut- "
            "irritation potential in sensitive people."
        ),
        kid_note="Prefer plain milk/curd without gums or thickeners for daily consumption.",
    ),
    "INS 410": DecodedAdditive(
        code="INS 410",
        name="Locust Bean Gum",
        ins_class="Natural Thickener",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english="Plant seed fibre thickener; gentle and natural.",
    ),
    "INS 412": DecodedAdditive(
        code="INS 412",
        name="Guar Gum",
        ins_class="Natural Thickener",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english="Dietary fibre thickener made from Indian guar beans.",
    ),
    "INS 415": DecodedAdditive(
        code="INS 415",
        name="Xanthan Gum",
        ins_class="Thickener / Stabiliser",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english="Fermented soluble-fibre thickener; harmless in food quantities.",
    ),
    "INS 440": DecodedAdditive(
        code="INS 440",
        name="Pectin",
        ins_class="Natural Gelling Agent",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english="Soluble fruit fibre used to set jams and fruit bars.",
    ),
    "INS 450": DecodedAdditive(
        code="INS 450",
        name="Diphosphates",
        ins_class="Emulsifier / Raising Salt",
        risk_tier=TrafficLight.AMBER,
        kid_safe=True,
        plain_english=(
            "Inorganic phosphate salt in noodles, bakery mixes, and processed cheese; "
            "indicates ultra-processing."
        ),
    ),
    "INS 451": DecodedAdditive(
        code="INS 451",
        name="Triphosphates",
        ins_class="Stabiliser / Sequesterant",
        risk_tier=TrafficLight.AMBER,
        kid_safe=True,
        plain_english=(
            "Added phosphate salt; excessive dietary inorganic phosphates strain "
            "kidney/calcium balance over time."
        ),
    ),
    "INS 471": DecodedAdditive(
        code="INS 471",
        name="Mono- & Diglycerides of Fatty Acids",
        ins_class="Emulsifier",
        risk_tier=TrafficLight.AMBER,
        kid_safe=True,
        plain_english=(
            "Industrial fat emulsifier (often palm-oil derived) used for soft texture; "
            "strong marker of ultra-processed foods."
        ),
    ),
    "INS 476": DecodedAdditive(
        code="INS 476",
        name="Polyglycerol Polyricinoleate (PGPR)",
        ins_class="Emulsifier",
        risk_tier=TrafficLight.AMBER,
        kid_safe=True,
        plain_english=(
            "Castor-oil-derived chocolate emulsifier used to replace expensive cocoa butter."
        ),
    ),
    "INS 500(i)": DecodedAdditive(
        code="INS 500(i)",
        name="Sodium Carbonate",
        ins_class="Raising Agent / Acidity Regulator",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english="Mineral alkali salt used in noodles and biscuits for crispness.",
    ),
    "INS 500(ii)": DecodedAdditive(
        code="INS 500(ii)",
        name="Sodium Bicarbonate (Baking Soda)",
        ins_class="Raising Agent",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english="Everyday kitchen baking soda; completely safe leavening agent.",
    ),
    "INS 501": DecodedAdditive(
        code="INS 501",
        name="Potassium Carbonate",
        ins_class="Acidity Regulator",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english="Mineral carbonate used in noodles and cocoa.",
    ),
    "INS 503(i)": DecodedAdditive(
        code="INS 503(i)",
        name="Ammonium Carbonate",
        ins_class="Raising Agent",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english="Traditional baker's ammonia that evaporates cleanly during biscuit baking.",
    ),
    "INS 503(ii)": DecodedAdditive(
        code="INS 503(ii)",
        name="Ammonium Bicarbonate",
        ins_class="Raising Agent",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english=(
            "Standard biscuit leavening agent; leaves crisp baked biscuits without residue."
        ),
    ),
    "INS 508": DecodedAdditive(
        code="INS 508",
        name="Potassium Chloride",
        ins_class="Gelling / Low-Sodium Salt",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english="Mineral potassium salt used to reduce sodium content.",
    ),
    "INS 551": DecodedAdditive(
        code="INS 551",
        name="Silicon Dioxide",
        ins_class="Anticaking Agent",
        risk_tier=TrafficLight.AMBER,
        kid_safe=True,
        plain_english=(
            "Prevents masala/seasoning powders from clumping in humidity; passes "
            "unabsorbed though nanoparticle forms face review."
        ),
    ),
    "INS 621": DecodedAdditive(
        code="INS 621",
        name="Monosodium Glutamate (MSG)",
        ins_class="Flavour Enhancer",
        risk_tier=TrafficLight.AMBER,
        kid_safe=False,
        plain_english=(
            "Umami flavour booster used to make salty snacks hyper-palatable and "
            "encourage overeating."
        ),
        kid_note="Drives hyper-palatability ('can't stop at one') in savoury snacks for kids.",
    ),
    "INS 627": DecodedAdditive(
        code="INS 627",
        name="Disodium Guanylate",
        ins_class="Flavour Enhancer",
        risk_tier=TrafficLight.AMBER,
        kid_safe=False,
        plain_english=(
            "Potent umami booster paired with MSG/INS 631 in chips and instant noodles "
            "to amplify savoury cravings."
        ),
        kid_note="Increases snack cravings; avoid daily reliance in kids' tiffins.",
    ),
    "INS 631": DecodedAdditive(
        code="INS 631",
        name="Disodium Inosinate",
        ins_class="Flavour Enhancer",
        risk_tier=TrafficLight.AMBER,
        kid_safe=False,
        plain_english="Flavour enhancer paired with INS 627 in packaged snacks and seasonings.",
        kid_note="Creates addictive umami hit in ultra-processed snacks.",
    ),
    "INS 635": DecodedAdditive(
        code="INS 635",
        name="Disodium 5'-Ribonucleotides",
        ins_class="Flavour Enhancer",
        risk_tier=TrafficLight.AMBER,
        kid_safe=False,
        plain_english=(
            "Blend of INS 627 + INS 631 used to boost savoury flavour intensity in "
            "instant noodles and chips."
        ),
        kid_note="Marker of heavily engineered ultra-processed snacks.",
    ),
    "INS 950": DecodedAdditive(
        code="INS 950",
        name="Acesulfame Potassium (Ace-K)",
        ins_class="Artificial Sweetener",
        risk_tier=TrafficLight.RED,
        kid_safe=False,
        plain_english=(
            "Zero-calorie synthetic sweetener (~200x sweeter than sugar) often blended "
            "in 'low-sugar' drinks."
        ),
        kid_note=(
            "WHO recommends avoiding non-sugar sweeteners for routine weight/diet "
            "control; unsuitable for children."
        ),
    ),
    "INS 951": DecodedAdditive(
        code="INS 951",
        name="Aspartame",
        ins_class="Artificial Sweetener",
        risk_tier=TrafficLight.RED,
        kid_safe=False,
        plain_english=(
            "Synthetic sweetener classified by IARC as Group 2B (possibly carcinogenic) "
            "at high levels; unsafe for PKU."
        ),
        kid_note="Avoid diet/zero-sugar drinks with aspartame for children.",
    ),
    "INS 955": DecodedAdditive(
        code="INS 955",
        name="Sucralose",
        ins_class="Artificial Sweetener",
        risk_tier=TrafficLight.RED,
        kid_safe=False,
        plain_english=(
            "Chlorinated synthetic sweetener (~600x sweeter than sugar); heats/gut "
            "microbiome effects remain debated."
        ),
        kid_note="Not recommended for children's regular drinks or yoghurts.",
    ),
    "INS 960": DecodedAdditive(
        code="INS 960",
        name="Steviol Glycosides (Stevia)",
        ins_class="Plant Sweetener",
        risk_tier=TrafficLight.GREEN,
        kid_safe=True,
        plain_english=(
            "Plant-derived zero-calorie sweetener from Stevia leaves; cleaner "
            "alternative to synthetic sweeteners."
        ),
    ),
}

# Pre-build base numeric map so e.g. "INS 500" resolves cleanly if suffix isn't matched
_CODE_LOOKUP: dict[str, DecodedAdditive] = {k.upper(): v for k, v in ADDITIVE_REGISTRY.items()}
_BASE_LOOKUP: dict[str, DecodedAdditive] = {}
for _code, _entry in ADDITIVE_REGISTRY.items():
    _base = re.sub(r"\([ivx]+\)|[a-z]+$", "", _code.upper()).strip()
    _BASE_LOOKUP.setdefault(_base, _entry)


def normalize_ins_code(code: str) -> str:
    """Normalise an INS or E code into canonical 'INS 123(x)' form."""
    cleaned = code.strip().upper().replace("E-", "INS ").replace("INS-", "INS ")
    match = re.match(r"^(?:INS|E)\s*(\d{3,4})(\([IVX]+\)|[A-Z]{1,3})?$", cleaned)
    if not match:
        return code.strip().upper()
    num = match.group(1)
    suffix = match.group(2) or ""
    if suffix.startswith("("):
        suffix = suffix.lower()
    elif suffix:
        roman_map = {"I": "(i)", "II": "(ii)", "III": "(iii)", "IV": "(iv)"}
        suffix = roman_map.get(suffix, suffix.lower())
    return f"INS {num}{suffix}"


def decode_additive(code: str) -> DecodedAdditive:
    """Look up plain-English explanation and risk tier for an INS/E code."""
    canon = normalize_ins_code(code)
    exact = _CODE_LOOKUP.get(canon.upper())
    if exact is not None:
        return exact
    base = re.sub(r"\([ivx]+\)|[a-z]+$", "", canon.upper()).strip()
    fallback = _BASE_LOOKUP.get(base)
    if fallback is not None:
        return fallback.model_copy(update={"code": canon})
    from lpi.health.ins_index import decoded_from_index

    indexed = decoded_from_index(canon)
    if indexed is not None:
        return indexed
    return DecodedAdditive(
        code=canon,
        name=f"Food Additive ({canon})",
        ins_class="Unclassified Additive",
        risk_tier=TrafficLight.AMBER,
        kid_safe=True,
        plain_english="Permitted processing additive; signals packaged/formulated food.",
    )


def decode_additives(codes: list[str]) -> list[DecodedAdditive]:
    """Decode and deduplicate a list of INS codes ordered red -> amber -> green."""
    seen: set[str] = set()
    items: list[DecodedAdditive] = []
    for c in codes:
        dec = decode_additive(c)
        if dec.code in seen:
            continue
        seen.add(dec.code)
        items.append(dec)
    order = {TrafficLight.RED: 0, TrafficLight.AMBER: 1, TrafficLight.GREEN: 2}
    items.sort(key=lambda d: (order.get(d.risk_tier, 3), d.code))
    return items


def search_additives(
    query: str = "",
    tier: TrafficLight | None = None,
) -> list[DecodedAdditive]:
    """Search the INS Additive Wiki by code, name, or health impact keyword."""
    q = query.strip().lower()
    out: list[DecodedAdditive] = []
    for item in ADDITIVE_REGISTRY.values():
        if tier is not None and item.risk_tier != tier:
            continue
        if q:
            hay = " ".join(
                [item.code, item.name, item.ins_class, item.plain_english, item.kid_note or ""]
            ).lower()
            if q not in hay:
                continue
        out.append(item)
    order = {TrafficLight.RED: 0, TrafficLight.AMBER: 1, TrafficLight.GREEN: 2}
    out.sort(key=lambda d: (order.get(d.risk_tier, 3), d.code))
    return out
