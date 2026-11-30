"""Pydantic v2 schema for benchmark tasks and task metadata."""

from __future__ import annotations

from decimal import Decimal

from pydantic import Field, StrictBool, model_validator

from lpi.schemas.common import (
    AnswerType,
    BBox,
    Difficulty,
    Family,
    LangMode,
    Provenance,
    QuestionCategory,
    SourceKind,
    StrictModel,
)

PerturbationParamValue = float | int | str | bool
AnswerValue = StrictBool | Decimal | str | list[str]


class PerturbationRecord(StrictModel):
    """Single deterministic perturbation applied to a task image."""

    name: str = Field(min_length=1)
    severity: int = Field(ge=0, le=3)
    params: dict[str, PerturbationParamValue] = Field(default_factory=dict)


class TaskSource(StrictModel):
    """Task origin: synthetic spec or verified real-label anchor."""

    kind: SourceKind
    spec_id: str | None = None
    provenance: Provenance | None = None

    @model_validator(mode="after")
    def _require_provenance_for_real(self) -> TaskSource:
        if self.kind == SourceKind.REAL and self.provenance is None:
            raise ValueError("real tasks must include a Provenance record")
        return self


class Task(StrictModel):
    """Canonical evaluation task unit produced by the Visual Task Factory."""

    id: str = Field(min_length=1)
    family: Family
    image_path: str = Field(min_length=1)
    image_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    secondary_image_path: str | None = None
    secondary_image_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    question: str = Field(min_length=1)
    question_lang: LangMode = LangMode.EN
    category: QuestionCategory
    template_id: str = Field(min_length=1)
    difficulty: Difficulty
    perturbations: list[PerturbationRecord] = Field(default_factory=list)
    answer: AnswerValue
    answer_type: AnswerType
    unit: str | None = None
    tolerance: Decimal | None = Field(default=None, ge=Decimal("0"))
    derivation: str = Field(min_length=1)
    evidence_bboxes: list[BBox] = Field(default_factory=list)
    source: TaskSource
    seed: int = Field(ge=0)
    version: str = Field(default="0.1.0", min_length=1)

    @model_validator(mode="after")
    def _validate_unanswerable_token(self) -> Task:
        if self.answer_type == AnswerType.TEXT and isinstance(self.answer, Decimal):
            self.answer = str(self.answer)
        elif self.answer_type == AnswerType.NUMBER and isinstance(self.answer, str):
            self.answer = Decimal(self.answer)
        if self.answer_type == AnswerType.UNANSWERABLE and self.answer not in (
            "NOT_VISIBLE",
            "NOT_ON_LABEL",
        ):
            raise ValueError("unanswerable tasks must have answer 'NOT_VISIBLE' or 'NOT_ON_LABEL'")
        return self
