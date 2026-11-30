"""Pydantic v2 schema for normalised real-world Open Food Facts records."""

from __future__ import annotations

from decimal import Decimal

from pydantic import Field

from lpi.schemas.common import NutrientValue, Provenance, StrictModel


class RealProductRecord(StrictModel):
    """Normalised Indian packaged-food record with mandatory provenance."""

    barcode: str = Field(min_length=4)
    product_name: str = Field(min_length=1)
    brands: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    countries_tags: list[str] = Field(default_factory=list)
    serving_size_text: str | None = None
    serving_size_g: Decimal | None = Field(default=None, gt=Decimal("0"))
    ingredients_text: str | None = None
    ins_codes: list[str] = Field(default_factory=list)
    allergens: list[str] = Field(default_factory=list)
    nutriments_per_100: dict[str, NutrientValue] = Field(default_factory=dict)
    nutriments_per_serve: dict[str, NutrientValue] = Field(default_factory=dict)
    image_nutrition_url: str | None = None
    image_ingredients_url: str | None = None
    image_front_url: str | None = None
    local_nutrition_image: str | None = None
    image_attribution: str | None = None
    provenance: Provenance
