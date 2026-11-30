"""Pydantic v2 schemas for model evaluation results and scoring."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import Field, StrictBool

from lpi.schemas.common import NonNegDecimal, StrictModel

ParsedAnswerValue = StrictBool | Decimal | list[str] | str


class ScoreStatus(StrEnum):
    """Outcome category for a scored model prediction."""

    CORRECT = "correct"
    WITHIN_TOLERANCE = "within_tolerance"
    WRONG = "wrong"
    ABSTAIN_CORRECT = "abstain_correct"
    HALLUCINATED = "hallucinated"
    ERROR = "error"


class ModelResult(StrictModel):
    """Raw and parsed response returned by a model adapter."""

    task_id: str = Field(min_length=1)
    model_id: str = Field(min_length=1)
    raw_response: str
    parsed_answer: ParsedAnswerValue | None = None
    parsed_unit: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    latency_ms: float = Field(ge=0.0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cost_usd: NonNegDecimal = Decimal("0")
    error: str | None = None
    recorded_at: datetime


class ScoreRecord(StrictModel):
    """Deterministic score comparing a ModelResult against Task ground truth."""

    task_id: str = Field(min_length=1)
    model_id: str = Field(min_length=1)
    status: ScoreStatus
    is_correct: bool
    abs_error: NonNegDecimal | None = None
    notes: str = ""
