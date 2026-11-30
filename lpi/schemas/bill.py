"""Pydantic v2 schema for synthetic Indian GST restaurant bills."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import Field, field_validator, model_validator

from lpi.schemas.common import NonNegDecimal, StrictModel, round_money

GSTIN_PATTERN = r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$"


class BillItem(StrictModel):
    """Single line item on a restaurant receipt."""

    name: str = Field(min_length=1)
    qty: int = Field(ge=1)
    rate: Decimal = Field(gt=Decimal("0"))
    hsn_sac: str = Field(default="996331", min_length=4, max_length=8)

    @field_validator("rate")
    @classmethod
    def _quantise_rate(cls, value: Decimal) -> Decimal:
        return round_money(value)

    @property
    def line_total(self) -> Decimal:
        """Return quantity * rate rounded half-up to 2 decimal places."""
        return round_money(self.rate * Decimal(self.qty))


class BillSpec(StrictModel):
    """Complete parametric specification of a synthetic Indian GST restaurant bill."""

    restaurant: str = Field(min_length=1)
    address: str = Field(min_length=1)
    gstin: str = Field(pattern=GSTIN_PATTERN)
    invoice_no: str = Field(min_length=1)
    bill_date: date
    layout_id: Literal["thermal_58mm", "thermal_80mm"] = "thermal_80mm"
    items: list[BillItem] = Field(min_length=1)
    service_charge_pct: NonNegDecimal | None = None
    discount: NonNegDecimal = Decimal("0.00")
    cgst_pct: NonNegDecimal = Decimal("2.5")
    sgst_pct: NonNegDecimal = Decimal("2.5")
    cgst_amount: NonNegDecimal
    sgst_amount: NonNegDecimal
    round_off: Decimal
    total: NonNegDecimal

    @field_validator("discount", "cgst_amount", "sgst_amount", "round_off", "total")
    @classmethod
    def _quantise_money(cls, value: Decimal) -> Decimal:
        return round_money(value)

    @model_validator(mode="after")
    def _check_bill_maths(self) -> BillSpec:
        subtotal = sum((item.line_total for item in self.items), Decimal("0.00"))
        service_charge = (
            round_money(subtotal * self.service_charge_pct / Decimal("100"))
            if self.service_charge_pct is not None
            else Decimal("0.00")
        )
        taxable = round_money(subtotal + service_charge - self.discount)
        if taxable < Decimal("0.00"):
            raise ValueError("discount cannot exceed subtotal + service charge")
        expected_cgst = round_money(taxable * self.cgst_pct / Decimal("100"))
        expected_sgst = round_money(taxable * self.sgst_pct / Decimal("100"))
        if self.cgst_amount != expected_cgst:
            raise ValueError(f"cgst_amount {self.cgst_amount} != expected {expected_cgst}")
        if self.sgst_amount != expected_sgst:
            raise ValueError(f"sgst_amount {self.sgst_amount} != expected {expected_sgst}")
        pre_round = round_money(taxable + self.cgst_amount + self.sgst_amount)
        if round_money(pre_round + self.round_off) != self.total:
            raise ValueError("pre_round + round_off must equal total")
        return self
