"""Pydantic v2 schema for synthetic and normalised Indian packaged-food labels."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import Field, field_validator, model_validator

from lpi.schemas.common import (
    LangMode,
    NonNegDecimal,
    NutrientValue,
    NutritionUnit,
    StrictModel,
    VegMark,
    round_money,
)


class LabelColours(StrictModel):
    """Palette for a rendered synthetic food package."""

    background: str = "#FFF8E7"
    accent: str = "#F2B705"
    text: str = "#14213D"
    panel_bg: str = "#FFFFFF"
    panel_border: str = "#14213D"


class LabelFonts(StrictModel):
    """Font families sampled per label render."""

    brand_font: str = "Baloo 2"
    panel_font: str = "Liberation Sans"
    indic_font: str = "Noto Sans Devanagari"


class IngredientItem(StrictModel):
    """Single ingredient entry with optional percentage and INS additive codes."""

    name: str = Field(min_length=1)
    pct: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("100"))
    ins_codes: list[str] = Field(default_factory=list)


class NutritionValues(StrictModel):
    """Standard Indian nutrition panel rows with explicit units."""

    energy: NutrientValue
    protein: NutrientValue
    carbs: NutrientValue
    total_sugars: NutrientValue
    added_sugars: NutrientValue
    total_fat: NutrientValue
    sat_fat: NutrientValue
    trans_fat: NutrientValue
    cholesterol: NutrientValue
    sodium: NutrientValue

    @model_validator(mode="after")
    def _validate_units(self) -> NutritionValues:
        if self.energy.unit not in (NutritionUnit.KCAL, NutritionUnit.KJ):
            raise ValueError("energy must use kcal or kJ")
        gram_fields = (
            self.protein,
            self.carbs,
            self.total_sugars,
            self.added_sugars,
            self.total_fat,
            self.sat_fat,
            self.trans_fat,
        )
        for item in gram_fields:
            if item.unit not in (NutritionUnit.G, NutritionUnit.MG):
                raise ValueError("macro/fat/sugar values must use g or mg")
        for item in (self.cholesterol, self.sodium):
            if item.unit not in (NutritionUnit.MG, NutritionUnit.G):
                raise ValueError("cholesterol and sodium must use mg or g")
        return self


class RDAPercentages(StrictModel):
    """%RDA values displayed on the nutrition panel."""

    energy: NonNegDecimal | None = None
    total_sugars: NonNegDecimal | None = None
    added_sugars: NonNegDecimal | None = None
    total_fat: NonNegDecimal | None = None
    sat_fat: NonNegDecimal | None = None
    trans_fat: NonNegDecimal | None = None
    sodium: NonNegDecimal | None = None


class NutritionPanel(StrictModel):
    """Full nutrition table specification (per 100 g/ml, optional per serve and %RDA)."""

    basis: Literal["per_100g", "per_100ml"] = "per_100g"
    per_100: NutritionValues
    per_serve: NutritionValues | None = None
    rda_pct: RDAPercentages | None = None


class LabelSpec(StrictModel):
    """Complete parametric specification of an Indian packaged-food label."""

    brand: str = Field(min_length=1)
    product_name: str = Field(min_length=1)
    category: str = Field(min_length=1)
    pack_shape: str = Field(min_length=1)
    layout_id: str = Field(min_length=1)
    colours: LabelColours = Field(default_factory=LabelColours)
    fonts: LabelFonts = Field(default_factory=LabelFonts)
    lang_mode: LangMode = LangMode.EN
    fssai_lic_no: str = Field(pattern=r"^[12][0-9]{13}$")
    veg_mark: VegMark = VegMark.VEG
    net_qty_value: Decimal = Field(gt=Decimal("0"))
    net_qty_unit: Literal["g", "ml"] = "g"
    serving_size_g: Decimal = Field(gt=Decimal("0"))
    servings_per_pack: Decimal = Field(gt=Decimal("0"))
    mrp_inr: NonNegDecimal
    mfd_date: date
    best_before: str = Field(min_length=1)
    batch_no: str = Field(min_length=1)
    manufacturer: str = Field(min_length=1)
    customer_care: str = Field(min_length=1)
    ingredients: list[IngredientItem] = Field(min_length=1)
    allergens: list[str] = Field(default_factory=list)
    nutrition: NutritionPanel
    claims: list[str] = Field(default_factory=list)
    allow_inconsistent: bool = False

    @field_validator("mrp_inr")
    @classmethod
    def _quantise_mrp(cls, value: Decimal) -> Decimal:
        return round_money(value)

    @model_validator(mode="after")
    def _check_nutrition_consistency(self) -> LabelSpec:
        if self.allow_inconsistent:
            return self
        vals = self.nutrition.per_100
        if vals.total_sugars.unit == vals.carbs.unit and vals.total_sugars.value > vals.carbs.value:
            raise ValueError("total_sugars cannot exceed total carbohydrates")
        if (
            vals.added_sugars.unit == vals.total_sugars.unit
            and vals.added_sugars.value > vals.total_sugars.value
        ):
            raise ValueError("added_sugars cannot exceed total_sugars")
        if (
            vals.sat_fat.unit == vals.total_fat.unit
            and vals.trans_fat.unit == vals.total_fat.unit
            and (vals.sat_fat.value + vals.trans_fat.value) > vals.total_fat.value
        ):
            raise ValueError("sat_fat + trans_fat cannot exceed total_fat")
        return self
