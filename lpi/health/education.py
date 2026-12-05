"""Searchable ingredient cards: INS codes plus hidden sugar, salt and fat names.

Health sentences are either the curated registry note, an EFSA field copied from
the Open Food Facts taxonomy, or a class-level statement with a public source.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from lpi.health.additives import ADDITIVE_REGISTRY, normalize_ins_code
from lpi.health.aliases import HIDDEN_ALIASES
from lpi.health.ins_index import class_label, index_meta, load_index

_CODEX = "Codex Alimentarius CXG 36-1989 (Class Names and the International Numbering System)."
_FSSAI = (
    "FSSAI Food Safety and Standards (Food Products Standards and Food Additives) "
    "Regulations, 2011, as amended. Permission is food-category specific."
)
_OFF = (
    "Open Food Facts additives taxonomy, ODbL "
    "(https://github.com/openfoodfacts/openfoodfacts-server/blob/main/taxonomies/additives.txt)."
)
_WHO_SUGAR = "WHO guideline: sugars intake for adults and children (2015)."
_WHO_NSS = "WHO guideline on non-sugar sweeteners (2023)."
_WHO_SAT = "WHO guideline on saturated fatty acid and trans-fatty acid intake (2023 / 2018)."
_EFSA_POLYOL = (
    "EFSA notes a laxative effect from polyols at high intakes. "
    "EU Regulation 1169/2011 requires a laxative statement when polyols exceed 10%."
)
_FSSAI_TRANS = (
    "FSSAI capped industrial trans fat at 2% in edible oils, fats and foods "
    "(phased in through 2022)."
)

_SOUTHAMPTON = frozenset({"INS 102", "INS 104", "INS 110", "INS 122", "INS 124", "INS 129"})
_SOUTHAMPTON_NOTE = (
    "In the European Union, foods containing this dye must say it may have an adverse "
    "effect on activity and attention in children (Regulation (EC) No 1333/2008, Annex V)."
)
_EXTRA_RULES = {
    "INS 924": "FSSAI removed potassium bromate from additives permitted in bread (2016).",
    "INS 924a": "FSSAI removed potassium bromate from additives permitted in bread (2016).",
    "INS 952": "Cyclamate is not authorised as a food additive by the US FDA.",
}

_WHY = {
    "preservative": "Used to slow spoilage from microbes so a packaged food keeps longer.",
    "colour": "Used to add or restore colour lost in processing.",
    "sweetener": "Used to sweeten with little or no sugar.",
    "flavour-enhancer": "Used to boost savoury taste.",
    "emulsifier": "Used to keep fat and water mixed.",
    "hidden": "Used for sweetness, bulk, texture, or frying under a name other than sugar or oil.",
    "other": "Used for the job in its Codex class, such as acid, thickener, or antioxidant.",
}


@dataclass(frozen=True)
class EducationCard:
    """One ingredients-education card."""

    slug: str
    code: str | None
    name: str
    family: str
    risk: str
    what: str
    why: str
    health: str
    regulatory: str
    child: str
    sources: tuple[str, ...]
    synonyms: tuple[str, ...]


def _family(classes: list[str]) -> str:
    if "preservative" in classes:
        return "preservative"
    if "sweetener" in classes:
        return "sweetener"
    if "colour" in classes or "color" in classes:
        return "colour"
    if "flavour-enhancer" in classes:
        return "flavour-enhancer"
    if "emulsifier" in classes:
        return "emulsifier"
    return "other"


def _slug(code: str) -> str:
    return code.lower().replace(" ", "-").replace("(", "").replace(")", "")


def _curated(code: str):
    exact = ADDITIVE_REGISTRY.get(code)
    if exact is not None:
        return exact
    try:
        canon = normalize_ins_code(code)
    except Exception:
        return None
    return ADDITIVE_REGISTRY.get(canon)


def _card_from_index(code: str, record: dict[str, object]) -> EducationCard:
    classes = [str(item) for item in record.get("classes") or []]
    family = _family(classes)
    curated = _curated(code)
    risk = (
        curated.risk_tier.value
        if curated is not None
        else str(record.get("fallback_risk") or "amber")
    )
    if risk not in ("red", "amber", "green"):
        risk = "amber"
    name = curated.name if curated is not None else str(record.get("name") or code)
    role = curated.ins_class if curated is not None else class_label(classes)
    role_text = (role[0].lower() + role[1:]) if role else "food additive"
    what = f"{name} ({code}) is a {role_text} in Codex CXG 36-1989."
    why = _WHY.get(family, _WHY["other"])
    health_bits: list[str] = []
    if curated is not None:
        health_bits.append(curated.plain_english)
    efsa = record.get("efsa") if isinstance(record.get("efsa"), dict) else None
    if efsa and efsa.get("title"):
        adi = f" ADI {efsa.get('adi')} mg/kg body weight per day." if efsa.get("adi") else ""
        flag = efsa.get("overexposure") or "not flagged"
        health_bits.append(
            f"EFSA re-evaluation ({efsa.get('date') or 'on file'}): {efsa.get('title')}.{adi} "
            f"The taxonomy records the overexposure flag as {flag}. "
            "That compares population intake with the ADI. It is not a diagnosis."
        )
    elif curated is None:
        health_bits.append(
            "No additive-specific health assessment is stored beyond the Codex class. "
            "Seeing it on a label means the food was formulated."
        )
    if family == "sweetener":
        health_bits.append(
            "Polyols (maltitol, sorbitol and the other sugar alcohols) can cause a laxative effect "
            "in large amounts. " + _EFSA_POLYOL
            if any(token in name.lower() for token in ("itol", "isomalt"))
            else "WHO recommends against using non-sugar sweeteners to control body weight."
        )
    regulatory = _FSSAI
    if code in _SOUTHAMPTON:
        regulatory = f"{regulatory} {_SOUTHAMPTON_NOTE}"
    extra = _EXTRA_RULES.get(code)
    if extra:
        regulatory = f"{regulatory} {extra}"
    if curated is not None and curated.kid_note:
        child = curated.kid_note
    elif record.get("children_over_adi"):
        child = (
            "EFSA's exposure assessment found that children can exceed the ADI at high intakes. "
            "That is a population figure, not a prediction for one child."
        )
    elif family == "sweetener":
        child = (
            "Not an infant food. FSSAI standards for foods for infants generally do not allow "
            "this class, and WHO advises against non-sugar sweeteners for weight control."
        )
    else:
        child = "No child-specific caution is stored beyond the FSSAI limit for the food category."
    sources = [_CODEX, _FSSAI, _OFF]
    if efsa and efsa.get("url"):
        sources.append(f"EFSA: {efsa['url']}")
    if curated is not None and curated.source_citation:
        sources.append(curated.source_citation)
    wiki = record.get("wikipedia")
    if isinstance(wiki, str) and wiki.startswith("http"):
        sources.append(wiki)
    synonyms = tuple(str(item) for item in record.get("synonyms") or [])
    return EducationCard(
        slug=_slug(code),
        code=code,
        name=name,
        family=family,
        risk=risk,
        what=what,
        why=why,
        health=" ".join(health_bits),
        regulatory=regulatory,
        child=child,
        sources=tuple(dict.fromkeys(sources)),
        synonyms=synonyms,
    )


def _hidden_cards() -> list[EducationCard]:
    copy: dict[str, tuple[str, str, str, tuple[str, ...]]] = {
        "maltodextrin": (
            "Maltodextrin is a starch broken into short glucose chains. "
            "It is a food ingredient, not an INS sweetener.",
            "Used as a filler, thickener and flavour carrier. "
            "It adds carbohydrate and often does not appear in the sugars line.",
            "It is a refined carbohydrate. This card does not convert it into teaspoons of sugar. "
            + _WHO_SUGAR,
            (_WHO_SUGAR, "US FDA GRAS notice history for maltodextrin as a starch hydrolysate."),
        ),
        "invert-syrup": (
            "Invert syrup is sucrose split into glucose and fructose.",
            "Used because it stays syrupy and tastes sweeter than the same weight of sucrose.",
            "WHO counts syrups as free sugars and advises keeping them under 10% of energy.",
            (_WHO_SUGAR,),
        ),
        "liquid-glucose": (
            "Liquid glucose and glucose syrup are hydrolysed starch syrups.",
            "Used to sweeten, hold moisture, and soften confectionery and drinks.",
            "They are free sugars under the WHO sugars guideline, even without the word sugar.",
            (_WHO_SUGAR,),
        ),
        "hfcs": (
            "High fructose corn syrup is a maize syrup with a raised fructose share.",
            "Used as a liquid sweetener in drinks and processed foods.",
            "It is a free sugar. WHO advises limiting free sugars. This card adds no extra claim.",
            (_WHO_SUGAR,),
        ),
        "hydrogenated-fat": (
            "Hydrogenated vegetable fat (vanaspati) is liquid oil hardened with hydrogen.",
            "Used for a solid fry-fat or shortening that stays stable on the shelf.",
            "Partially hydrogenated fats are the industrial source of trans fat. "
            "Fully hydrogenated fats are mostly saturated. Check the trans-fat line. "
            + _FSSAI_TRANS,
            (_FSSAI_TRANS, _WHO_SAT),
        ),
        "palm-oil": (
            "Palm oil and palmolein are fats pressed from the oil palm.",
            "Used for frying and for a fat that stays semi-solid at room temperature in India.",
            "They are high in saturated fat. WHO advises limiting saturated fat. "
            "This is not a statement that palm oil is banned in India.",
            (_WHO_SAT, _FSSAI),
        ),
        "maida": (
            "Maida is refined wheat flour (the endosperm, without most bran and germ).",
            "Used for a soft, pale texture in biscuits, breads and snacks.",
            "It is a refined staple, not an INS additive. A whole-grain flour keeps more fibre.",
            ("ICMR-NIN Dietary Guidelines for Indians: prefer whole grains over refined flour.",),
        ),
    }
    cards: list[EducationCard] = []
    for alias in HIDDEN_ALIASES:
        if alias.slug.startswith("ins-"):
            continue
        what, why, health, extra_sources = copy[alias.slug]
        cards.append(
            EducationCard(
                slug=alias.slug,
                code=None,
                name=alias.label,
                family="hidden",
                risk=alias.tier,
                what=what,
                why=why,
                health=health,
                regulatory=_FSSAI,
                child=(
                    "A frequent children's snack sweetened or fried this way is worth swapping "
                    "for a plainer option. This is label literacy, not a medical instruction."
                ),
                sources=(_CODEX, _FSSAI, *extra_sources),
                synonyms=alias.patterns,
            )
        )
    return cards


@lru_cache(maxsize=1)
def all_cards() -> tuple[EducationCard, ...]:
    """Every INS card plus the hidden-ingredient cards."""
    cards = [_card_from_index(code, record) for code, record in load_index().items()]
    present = {card.code for card in cards}
    for code, curated in ADDITIVE_REGISTRY.items():
        if code in present:
            continue
        cards.append(
            _card_from_index(
                code,
                {
                    "name": curated.name,
                    "classes": [],
                    "synonyms": [curated.name],
                    "fallback_risk": curated.risk_tier.value,
                },
            )
        )
    cards.extend(_hidden_cards())
    order = {"red": 0, "amber": 1, "green": 2}
    cards.sort(key=lambda card: (order.get(card.risk, 3), card.code or card.name))
    return tuple(cards)


def search_cards(
    query: str = "",
    tier: str = "",
    family: str = "",
) -> list[EducationCard]:
    """Filter cards by code, name, synonym, class, or health text."""
    needle = " ".join(query.lower().split())
    picked: list[EducationCard] = []
    for card in all_cards():
        if tier and card.risk != tier:
            continue
        if family and card.family != family:
            continue
        if needle:
            hay = " ".join(
                (
                    card.code or "",
                    card.name,
                    card.family,
                    card.what,
                    card.health,
                    " ".join(card.synonyms),
                )
            ).lower()
            if needle not in hay and needle.replace(" ", "") not in hay.replace(" ", ""):
                continue
        picked.append(card)
    return picked


def card_count() -> int:
    """How many education cards are loaded."""
    return len(all_cards())


def source_note() -> str:
    """One-line provenance for the page footer."""
    meta = index_meta()
    return str(meta.get("source") or _OFF)
