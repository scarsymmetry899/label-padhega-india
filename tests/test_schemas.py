"""Tests for strict Pydantic v2 schemas in lpi.schemas."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from lpi.schemas import (
    AnswerType,
    BBox,
    BillItem,
    BillSpec,
    Difficulty,
    Family,
    IngredientItem,
    LabelSpec,
    LangMode,
    Manifest,
    MedItem,
    ModelResult,
    NutrientValue,
    NutritionPanel,
    NutritionUnit,
    NutritionValues,
    PackageFileEntry,
    PerturbationRecord,
    Provenance,
    QuestionCategory,
    RxSpec,
    ScoreRecord,
    ScoreStatus,
    SourceKind,
    Task,
    TaskSource,
    VegMark,
    VerifierType,
    round_money,
)

IST = timezone(timedelta(hours=5, minutes=30))
SAMPLE_SHA = "a" * 64


def _make_nutrition(
    carbs: Decimal = Decimal("54.2"),
    sugars: Decimal = Decimal("2.4"),
    added_sugars: Decimal = Decimal("1.5"),
    total_fat: Decimal = Decimal("32.0"),
    sat_fat: Decimal = Decimal("14.5"),
    trans_fat: Decimal = Decimal("0.0"),
) -> NutritionValues:
    return NutritionValues(
        energy=NutrientValue(value=Decimal("532"), unit=NutritionUnit.KCAL),
        protein=NutrientValue(value=Decimal("6.8"), unit=NutritionUnit.G),
        carbs=NutrientValue(value=carbs, unit=NutritionUnit.G),
        total_sugars=NutrientValue(value=sugars, unit=NutritionUnit.G),
        added_sugars=NutrientValue(value=added_sugars, unit=NutritionUnit.G),
        total_fat=NutrientValue(value=total_fat, unit=NutritionUnit.G),
        sat_fat=NutrientValue(value=sat_fat, unit=NutritionUnit.G),
        trans_fat=NutrientValue(value=trans_fat, unit=NutritionUnit.G),
        cholesterol=NutrientValue(value=Decimal("0"), unit=NutritionUnit.MG),
        sodium=NutrientValue(value=Decimal("680"), unit=NutritionUnit.MG),
    )


def _make_label(**overrides: object) -> LabelSpec:
    base: dict[str, object] = {
        "brand": "Crunchy Chacha",
        "product_name": "Masala Chips",
        "category": "chips",
        "pack_shape": "pillow_pouch",
        "layout_id": "vertical_table",
        "lang_mode": LangMode.EN_HI,
        "fssai_lic_no": "10012011000123",
        "veg_mark": VegMark.VEG,
        "net_qty_value": Decimal("90"),
        "net_qty_unit": "g",
        "serving_size_g": Decimal("30"),
        "servings_per_pack": Decimal("3"),
        "mrp_inr": Decimal("20.005"),
        "mfd_date": date(2026, 11, 1),
        "best_before": "6 months from manufacture",
        "batch_no": "CC2611A",
        "manufacturer": "Chacha Foods Pvt. Ltd., Pune 411001",
        "customer_care": "1800-000-1234",
        "ingredients": [
            IngredientItem(name="Potatoes", pct=Decimal("62.5")),
            IngredientItem(name="Edible Vegetable Oil (Palmolein)"),
            IngredientItem(name="Flavour Enhancer", ins_codes=["INS 627", "INS 631"]),
        ],
        "allergens": ["Soy"],
        "nutrition": NutritionPanel(per_100=_make_nutrition()),
        "claims": ["No Trans Fat"],
    }
    base.update(overrides)
    return LabelSpec.model_validate(base)


def test_round_money_half_up() -> None:
    assert round_money(Decimal("20.005")) == Decimal("20.01")
    assert round_money(Decimal("20.004")) == Decimal("20.00")


def test_label_spec_round_trip() -> None:
    spec = _make_label()
    assert spec.mrp_inr == Decimal("20.01")
    restored = LabelSpec.model_validate_json(spec.model_dump_json())
    assert restored == spec


@pytest.mark.parametrize(
    "bad_overrides",
    [
        {"fssai_lic_no": "30012011000123"},
        {"fssai_lic_no": "10012011"},
        {
            "nutrition": NutritionPanel(
                per_100=_make_nutrition(carbs=Decimal("10"), sugars=Decimal("12"))
            )
        },
        {
            "nutrition": NutritionPanel(
                per_100=_make_nutrition(sugars=Decimal("5"), added_sugars=Decimal("6"))
            )
        },
        {
            "nutrition": NutritionPanel(
                per_100=_make_nutrition(
                    total_fat=Decimal("10"), sat_fat=Decimal("9"), trans_fat=Decimal("2")
                )
            )
        },
        {"unknown_field": "nope"},
    ],
)
def test_label_spec_rejects_invalid(bad_overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _make_label(**bad_overrides)


def test_label_spec_allows_inconsistent_when_flagged() -> None:
    spec = _make_label(
        allow_inconsistent=True,
        nutrition=NutritionPanel(
            per_100=_make_nutrition(carbs=Decimal("10"), sugars=Decimal("12"))
        ),
    )
    assert spec.allow_inconsistent is True


def test_bill_spec_round_trip_and_validation() -> None:
    bill = BillSpec(
        restaurant="Darshini Express",
        address="12 MG Road, Bengaluru 560001",
        gstin="29ABCDE1234F1Z5",
        invoice_no="INV-2026-0042",
        bill_date=date(2026, 11, 20),
        items=[
            BillItem(name="Masala Dosa", qty=2, rate=Decimal("95.00")),
            BillItem(name="Filter Coffee", qty=1, rate=Decimal("45.00")),
        ],
        cgst_amount=Decimal("5.88"),
        sgst_amount=Decimal("5.88"),
        round_off=Decimal("0.24"),
        total=Decimal("247.00"),
    )
    restored = BillSpec.model_validate_json(bill.model_dump_json())
    assert restored == bill

    with pytest.raises(ValidationError):
        BillSpec(
            restaurant="Darshini Express",
            address="12 MG Road, Bengaluru 560001",
            gstin="INVALID",
            invoice_no="INV-1",
            bill_date=date(2026, 11, 20),
            items=[BillItem(name="Masala Dosa", qty=1, rate=Decimal("100"))],
            cgst_amount=Decimal("2.50"),
            sgst_amount=Decimal("2.50"),
            round_off=Decimal("0.00"),
            total=Decimal("105.00"),
        )

    with pytest.raises(ValidationError):
        BillSpec(
            restaurant="Darshini Express",
            address="12 MG Road, Bengaluru 560001",
            gstin="29ABCDE1234F1Z5",
            invoice_no="INV-1",
            bill_date=date(2026, 11, 20),
            items=[BillItem(name="Masala Dosa", qty=1, rate=Decimal("100"))],
            cgst_amount=Decimal("9.99"),
            sgst_amount=Decimal("2.50"),
            round_off=Decimal("0.00"),
            total=Decimal("112.49"),
        )


def test_rx_spec_requires_demo_and_round_trip() -> None:
    rx = RxSpec(
        clinic="Asha Community Clinic (Specimen)",
        doctor="Dr. A. Demo, MBBS",
        reg_no="DEMO-12345",
        patient_pseudonym="Patient A",
        age=34,
        rx_date=date(2026, 11, 25),
        meds=[
            MedItem(
                name="Paracetamol",
                strength="500 mg",
                dose_pattern="1-0-1",
                food_relation="after food",
                days=5,
            )
        ],
        advice=["Rest and hydration"],
    )
    assert RxSpec.model_validate_json(rx.model_dump_json()) == rx

    with pytest.raises(ValidationError):
        RxSpec(
            clinic="Real Clinic",
            doctor="Dr. X",
            reg_no="KA-99881",
            patient_pseudonym="Patient A",
            age=34,
            rx_date=date(2026, 11, 25),
            meds=[MedItem(name="Paracetamol", strength="500 mg", dose_pattern="1-0-1", days=3)],
        )


def test_task_manifest_and_eval_round_trip() -> None:
    prov = Provenance(
        source="openfoodfacts",
        source_url="https://world.openfoodfacts.org/product/8901234567890",
        licence="ODbL-1.0",
        retrieved_at=datetime(2026, 11, 30, 14, 0, tzinfo=IST),
        sha256=SAMPLE_SHA,
        fields_verified=["total_sugars", "sodium"],
        confidence=0.96,
        verifier=VerifierType.OCR_MATCH,
    )
    task = Task(
        id="lpi-food-0001",
        family=Family.FOOD_LABEL,
        image_path="images/lpi-food-0001.png",
        image_sha256=SAMPLE_SHA,
        question="What is the total sugar in 2 servings?",
        question_lang=LangMode.EN,
        category=QuestionCategory.ARITHMETIC,
        template_id="sugar_n_servings",
        difficulty=Difficulty.MEDIUM,
        perturbations=[PerturbationRecord(name="glare", severity=1, params={"alpha": 0.35})],
        answer=Decimal("1.44"),
        answer_type=AnswerType.NUMBER,
        unit="g",
        tolerance=Decimal("0.05"),
        derivation="2.4 * 30 / 100 * 2 = 1.44",
        evidence_bboxes=[BBox(field="total_sugars", x=10.0, y=20.0, w=120.0, h=18.0)],
        source=TaskSource(kind=SourceKind.REAL, provenance=prov),
        seed=42,
    )
    assert Task.model_validate_json(task.model_dump_json()) == task

    manifest = Manifest(
        package_name="lpi-sample-v1",
        version="0.1.0",
        seed=42,
        git_sha="deadbeef",
        created_at=datetime(2026, 11, 30, 21, 0, tzinfo=IST),
        total_tasks=1,
        synthetic_tasks=0,
        real_tasks=1,
        family_counts={Family.FOOD_LABEL: 1},
        licence_notes="ODbL / CC BY-SA",
        files=[PackageFileEntry(path="tasks.jsonl", sha256=SAMPLE_SHA, size_bytes=512)],
    )
    assert Manifest.model_validate_json(manifest.model_dump_json()) == manifest

    result = ModelResult(
        task_id=task.id,
        model_id="gemini-flash-test",
        raw_response='{"answer": 1.44, "unit": "g", "confidence": 0.92}',
        parsed_answer=Decimal("1.44"),
        parsed_unit="g",
        confidence=0.92,
        latency_ms=410.5,
        input_tokens=500,
        output_tokens=24,
        cost_usd=Decimal("0.0002"),
        recorded_at=datetime(2026, 11, 30, 21, 5, tzinfo=UTC),
    )
    score = ScoreRecord(
        task_id=task.id,
        model_id="gemini-flash-test",
        status=ScoreStatus.CORRECT,
        is_correct=True,
        abs_error=Decimal("0.00"),
    )
    assert ModelResult.model_validate_json(result.model_dump_json()) == result
    assert ScoreRecord.model_validate_json(score.model_dump_json()) == score


def test_task_unanswerable_and_provenance_guards() -> None:
    with pytest.raises(ValidationError):
        Provenance(
            source="openfoodfacts",
            source_url="https://example.com",
            licence="ODbL",
            retrieved_at=datetime(2026, 11, 30, 14, 0),  # naive datetime rejected
            sha256=SAMPLE_SHA,
            confidence=0.95,
            verifier=VerifierType.HUMAN,
        )

    with pytest.raises(ValidationError):
        TaskSource(kind=SourceKind.REAL, provenance=None)

    with pytest.raises(ValidationError):
        Task(
            id="bad-unans",
            family=Family.FOOD_LABEL,
            image_path="img.png",
            image_sha256=SAMPLE_SHA,
            question="Vitamin D?",
            category=QuestionCategory.UNANSWERABLE,
            template_id="absent_field",
            difficulty=Difficulty.ADVERSARIAL,
            answer="12 mg",
            answer_type=AnswerType.UNANSWERABLE,
            derivation="absent",
            source=TaskSource(kind=SourceKind.SYNTHETIC, spec_id="s1"),
            seed=42,
        )
