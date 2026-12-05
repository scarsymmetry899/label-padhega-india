"""Pydantic v2 schemas for deterministic consumer health scoring and label scanning."""

from __future__ import annotations

from decimal import Decimal
from enum import StrEnum

from pydantic import Field

from lpi.schemas.common import NutrientValue, StrictModel


class TrafficLight(StrEnum):
    GREEN = "green"
    AMBER = "amber"
    RED = "red"
    UNKNOWN = "unknown"


class HealthVerdict(StrEnum):
    HEALTHY_CHOICE = "healthy_choice"
    EAT_OCCASIONALLY = "eat_occasionally"
    LIMIT_UNHEALTHY = "limit_unhealthy"
    INSUFFICIENT_DATA = "insufficient_data"


class KidVerdict(StrEnum):
    KID_FRIENDLY = "kid_friendly"
    OCCASIONAL_TREAT = "occasional_treat"
    AVOID_FOR_KIDS = "avoid_for_kids"
    INSUFFICIENT_DATA = "insufficient_data"


class DecodedAdditive(StrictModel):
    """Plain-English explanation and risk tier for an INS/E food additive."""

    code: str
    name: str
    ins_class: str
    risk_tier: TrafficLight
    kid_safe: bool
    plain_english: str
    kid_note: str | None = None
    source_citation: str = "Codex CXG 36-1989 / FSSAI Food Additives Regulations"


class NutrientTrafficItem(StrictModel):
    """Single nutrient assessment against transparent FSSAI/WHO/ICMR-NIN thresholds."""

    key: str
    label: str
    per_100_value: Decimal | None = None
    per_serve_value: Decimal | None = None
    unit: str
    light: TrafficLight
    daily_limit_pct: Decimal | None = None
    note: str


class IngredientInsights(StrictModel):
    """Structured consumer breakdown extracted from raw ingredient text."""

    top_ingredients: list[str] = Field(default_factory=list)
    hidden_sugars: list[str] = Field(default_factory=list)
    oils_found: list[str] = Field(default_factory=list)
    palm_oil: bool = False
    hydrogenated_fat: bool = False
    refined_flour_maida: bool = False
    whole_food_markers: list[str] = Field(default_factory=list)
    artificial_flavours: bool = False
    organic_markers: list[str] = Field(default_factory=list)
    nova_group_est: int = Field(default=3, ge=1, le=4)


class ProductHealthReport(StrictModel):
    """Complete deterministic consumer health verdict for an Indian packaged food."""

    score: int = Field(ge=0, le=100)
    grade: str = Field(pattern="^[A-EU]$")
    verdict: HealthVerdict
    kid_verdict: KidVerdict
    consumer_category: str
    is_beverage: bool = False
    serving_g_used: Decimal
    teaspoons_sugar_per_100: Decimal | None = None
    teaspoons_sugar_per_serve: Decimal | None = None
    daily_sugar_pct_adult: Decimal | None = None
    daily_sugar_pct_kid: Decimal | None = None
    # "total_sugars" or "added_sugars" when teaspoons were filled from that panel.
    sugar_basis: str | None = None
    insufficient_data: bool = False
    traffic_lights: list[NutrientTrafficItem] = Field(default_factory=list)
    decoded_additives: list[DecodedAdditive] = Field(default_factory=list)
    ingredients_insights: IngredientInsights
    red_flags: list[str] = Field(default_factory=list)
    green_positives: list[str] = Field(default_factory=list)
    kid_warnings: list[str] = Field(default_factory=list)
    plain_english_summary: str
    is_organic_or_clean: bool = False


class AlternativeSuggestion(StrictModel):
    """Healthier packaged or homemade food swap recommendation."""

    barcode: str | None = None
    product_name: str
    brands: list[str] = Field(default_factory=list)
    score: int = Field(ge=0, le=100)
    grade: str = Field(pattern="^[A-E]$")
    sugar_saved_per_100_g: Decimal | None = None
    reason: str
    is_homemade_swap: bool = False


class ScannedLabelResult(StrictModel):
    """Output of scanning an uploaded label image or pasted ingredient text."""

    barcode: str
    product_name: str
    brands: list[str] = Field(default_factory=list)
    serving_size_g: Decimal | None = None
    ingredients_text: str | None = None
    ins_codes: list[str] = Field(default_factory=list)
    nutriments_per_100: dict[str, NutrientValue] = Field(default_factory=dict)
    ocr_raw_text: str = ""
    extractor_used: str
    report: ProductHealthReport
