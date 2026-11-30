"""Pydantic v2 schema for fully synthetic specimen prescriptions."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field, field_validator

from lpi.schemas.common import StrictModel


class MedItem(StrictModel):
    """Single prescribed medication item."""

    name: str = Field(min_length=1)
    strength: str = Field(min_length=1)
    dose_pattern: str = Field(pattern=r"^[0-9]+-[0-9]+-[0-9]+$")
    food_relation: Literal["before food", "after food", "with food", "any time"] = "after food"
    days: int = Field(ge=1, le=90)


class RxSpec(StrictModel):
    """Synthetic educational prescription specification (no real PHI)."""

    clinic: str = Field(min_length=1)
    doctor: str = Field(min_length=1)
    reg_no: str = Field(min_length=4)
    patient_pseudonym: str = Field(min_length=1)
    age: int = Field(ge=1, le=120)
    rx_date: date
    layout_id: Literal["letterhead", "pad"] = "letterhead"
    meds: list[MedItem] = Field(min_length=1, max_length=8)
    advice: list[str] = Field(default_factory=list)
    follow_up_date: date | None = None
    watermark: str = "SPECIMEN, NOT A REAL PRESCRIPTION"

    @field_validator("reg_no")
    @classmethod
    def _require_demo_reg_no(cls, value: str) -> str:
        if "DEMO" not in value.upper():
            raise ValueError("reg_no must contain DEMO to guarantee synthetic specimen status")
        return value
