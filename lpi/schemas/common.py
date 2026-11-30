"""Shared enums, value types, bounding boxes, and provenance models."""

from __future__ import annotations

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import IntEnum, StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

MONEY_QUANT = Decimal("0.01")


def round_money(value: Decimal) -> Decimal:
    """Round a monetary Decimal half-up to 2 decimal places."""
    return value.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


class StrictModel(BaseModel):
    """Base Pydantic model forbidding unknown fields."""

    model_config = ConfigDict(extra="forbid")


class Family(StrEnum):
    """Task document family."""

    FOOD_LABEL = "food_label"
    GST_BILL = "gst_bill"
    PRESCRIPTION = "prescription"


class Difficulty(IntEnum):
    """Task difficulty level (1 = Easy .. 4 = Adversarial)."""

    EASY = 1
    MEDIUM = 2
    HARD = 3
    ADVERSARIAL = 4


class LangMode(StrEnum):
    """Language mix on a label or question."""

    EN = "en"
    EN_HI = "en_hi"
    EN_TE = "en_te"
    HI = "hi"
    TE = "te"


class QuestionCategory(StrEnum):
    """Eight question categories across the benchmark."""

    LOOKUP = "lookup"
    ARITHMETIC = "arithmetic"
    COMPARISON = "comparison"
    THRESHOLD = "threshold"
    ADDITIVE = "additive"
    COUNTING = "counting"
    MULTILINGUAL = "multilingual"
    UNANSWERABLE = "unanswerable"


class AnswerType(StrEnum):
    """Expected answer type for scoring and normalisation."""

    NUMBER = "number"
    TEXT = "text"
    BOOL = "bool"
    CHOICE = "choice"
    LIST = "list"
    UNANSWERABLE = "unanswerable"


class VegMark(StrEnum):
    """Indian FSSAI-style veg / non-veg symbol."""

    VEG = "veg"
    NON_VEG = "non_veg"


class NutritionUnit(StrEnum):
    """Explicit nutrition quantity units."""

    G = "g"
    MG = "mg"
    KCAL = "kcal"
    KJ = "kJ"


class VerifierType(StrEnum):
    """How a real-label record's ground truth was verified."""

    SOURCE_STRUCTURED = "source-structured"
    OCR_MATCH = "ocr-match"
    HUMAN = "human"


class SourceKind(StrEnum):
    """Whether a task image is synthetically rendered or a real anchor."""

    SYNTHETIC = "synthetic"
    REAL = "real"


NonNegDecimal = Annotated[Decimal, Field(ge=Decimal("0"))]


class NutrientValue(StrictModel):
    """Nutrition measurement paired with an explicit unit."""

    value: NonNegDecimal
    unit: NutritionUnit


class BBox(StrictModel):
    """Pixel bounding box extracted from rendered DOM or transformed by perturbation."""

    field: str = Field(min_length=1)
    x: float = Field(ge=0.0)
    y: float = Field(ge=0.0)
    w: float = Field(gt=0.0)
    h: float = Field(gt=0.0)
    visible: bool = True


class Provenance(StrictModel):
    """Mandatory data provenance for every real-label record."""

    source: str = Field(min_length=1)
    source_url: str = Field(min_length=1)
    licence: str = Field(min_length=1)
    retrieved_at: datetime
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    fields_verified: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    verifier: VerifierType

    @field_validator("retrieved_at")
    @classmethod
    def _require_tz_aware(cls, dt: datetime) -> datetime:
        if dt.tzinfo is None or dt.utcoffset() is None:
            raise ValueError("retrieved_at must be timezone-aware (ISO 8601 with +05:30)")
        return dt
