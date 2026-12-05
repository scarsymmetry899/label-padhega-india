"""Ingredient names that should light up even when no INS code is printed.

Each blurb is a class-level statement with a public source. The longer card
in ``education.py`` uses the same slug.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class IngredientAlias:
    """A searchable ingredient name and the education card it opens."""

    slug: str
    label: str
    tier: str
    patterns: tuple[str, ...]
    blurb: str


# Patterns are matched case-insensitively with letter boundaries.
HIDDEN_ALIASES: tuple[IngredientAlias, ...] = (
    IngredientAlias(
        slug="maltodextrin",
        label="Maltodextrin",
        tier="amber",
        patterns=("maltodextrin",),
        blurb=(
            "Maltodextrin is a processed starch used as a filler and carrier. "
            "It is a refined carbohydrate, not listed as sugar on the sugars line."
        ),
    ),
    IngredientAlias(
        slug="invert-syrup",
        label="Invert syrup",
        tier="amber",
        patterns=("invert sugar syrup", "invert syrup", "invert sugar"),
        blurb=(
            "Invert syrup is sucrose split into glucose and fructose. "
            "WHO counts syrups as free sugars."
        ),
    ),
    IngredientAlias(
        slug="liquid-glucose",
        label="Liquid glucose",
        tier="amber",
        patterns=("liquid glucose", "glucose syrup", "corn syrup"),
        blurb=(
            "Glucose syrup (liquid glucose) is a free-sugar syrup used to sweeten and soften foods."
        ),
    ),
    IngredientAlias(
        slug="hfcs",
        label="High fructose corn syrup",
        tier="red",
        patterns=("high fructose corn syrup", "high-fructose corn syrup", "hfcs"),
        blurb="High fructose corn syrup is a free sugar. WHO advises limiting free sugars.",
    ),
    IngredientAlias(
        slug="hydrogenated-fat",
        label="Hydrogenated vegetable fat",
        tier="red",
        patterns=(
            "partially hydrogenated",
            "hydrogenated vegetable fat",
            "hydrogenated fat",
            "hydrogenated vegetable oil",
            "vanaspati",
        ),
        blurb=(
            "Hydrogenated vegetable fat is an industrial fat. "
            "Partially hydrogenated fats are the ones that contain trans fat. "
            "FSSAI caps industrial trans fat in oils and fats."
        ),
    ),
    IngredientAlias(
        slug="palm-oil",
        label="Palm oil",
        tier="red",
        patterns=("palm kernel oil", "palm oil", "palmolein"),
        blurb=(
            "Palm oil and palmolein are named fats that are high in saturated fat. "
            "WHO advises keeping saturated fat low. They are not banned in India."
        ),
    ),
    IngredientAlias(
        slug="maida",
        label="Maida",
        tier="amber",
        patterns=("refined wheat flour", "all-purpose flour", "all purpose flour", "maida"),
        blurb=(
            "Maida is refined wheat flour with most of the bran and germ removed. "
            "It is a marker of a refined staple, not an additive code."
        ),
    ),
    IngredientAlias(
        slug="ins-621",
        label="MSG",
        tier="amber",
        patterns=("monosodium glutamate", "ajinomoto", "msg"),
        blurb=(
            "Monosodium glutamate (INS 621) is a flavour enhancer. "
            "EFSA has set an ADI. A self-reported sensitivity is not a confirmed disease."
        ),
    ),
    IngredientAlias(
        slug="ins-965",
        label="Maltitol",
        tier="amber",
        patterns=("maltitol syrup", "maltitol"),
        blurb=(
            "Maltitol (INS 965) is a polyol sweetener. "
            "Large amounts can cause bloating or a laxative effect (EFSA)."
        ),
    ),
    IngredientAlias(
        slug="ins-420",
        label="Sorbitol",
        tier="amber",
        patterns=("sorbitol syrup", "sorbitol"),
        blurb=(
            "Sorbitol (INS 420) is a polyol sweetener and humectant. "
            "Large amounts can cause bloating or a laxative effect (EFSA)."
        ),
    ),
)
