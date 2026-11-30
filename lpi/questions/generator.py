"""Question generator + oracle-verified task factory across synthetic and real labels."""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import numpy as np
import structlog
import yaml

from lpi.generate.bills import sample_bill_spec
from lpi.generate.labels import CATEGORY_PROFILES, LABEL_LAYOUTS, sample_label_spec
from lpi.generate.rx import sample_rx_spec
from lpi.ingest.verify import load_jsonl_records
from lpi.perturb.pipeline import (
    PerturbationSpec,
    apply_perturbation_pipeline,
    sample_perturbations_for_difficulty,
)
from lpi.render.renderer import BatchRenderer, RenderArtifact
from lpi.schemas.bill import BillSpec
from lpi.schemas.common import (
    AnswerType,
    BBox,
    Difficulty,
    Family,
    LangMode,
    QuestionCategory,
    SourceKind,
)
from lpi.schemas.label import LabelSpec
from lpi.schemas.real import RealProductRecord
from lpi.schemas.rx import RxSpec
from lpi.schemas.task import PerturbationRecord, Task, TaskSource
from lpi.validate.oracle import (
    OracleOutput,
    compute_bill_oracle,
    compute_label_oracle,
    compute_rx_oracle,
    verify_task_consistency,
)

IST = timezone(timedelta(hours=5, minutes=30))
TEMPLATES_PATH = Path(__file__).resolve().parent / "templates.yaml"


@dataclass(frozen=True)
class QuestionTemplate:
    """Loaded question template metadata."""

    id: str
    family: Family
    category: QuestionCategory
    lang: LangMode
    prompt: str


def load_templates(path: Path = TEMPLATES_PATH) -> list[QuestionTemplate]:
    """Load question templates from YAML."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    items = raw.get("templates", []) if isinstance(raw, dict) else []
    return [
        QuestionTemplate(
            id=str(t["id"]),
            family=Family(str(t["family"])),
            category=QuestionCategory(str(t["category"])),
            lang=LangMode(str(t["lang"])),
            prompt=str(t["prompt"]),
        )
        for t in items
    ]


def _format_question(template: QuestionTemplate, spec: LabelSpec | BillSpec | RxSpec) -> str:
    if isinstance(spec, LabelSpec):
        return template.prompt.format(
            net_qty_value=spec.net_qty_value,
            net_qty_unit=spec.net_qty_unit,
            serving_size_g=spec.serving_size_g,
        )
    if isinstance(spec, RxSpec):
        return template.prompt.format(
            med_name=spec.meds[0].name,
            med_days=spec.meds[0].days,
        )
    return template.prompt


def _configure_validation_logger(log_path: Path) -> structlog.stdlib.BoundLogger:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(f"lpi.validation.{log_path.stem}")
    logger.handlers.clear()
    logger.setLevel(logging.INFO)
    logger.propagate = False
    fh = logging.FileHandler(log_path, mode="w", encoding="utf-8")
    logger.addHandler(fh)
    return structlog.wrap_logger(
        logger,
        processors=[
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ],
    )


def _compute_oracle(
    template_id: str,
    spec: LabelSpec | BillSpec | RxSpec,
    secondary_spec: LabelSpec | None = None,
) -> OracleOutput:
    if isinstance(spec, LabelSpec):
        return compute_label_oracle(template_id, spec, secondary_spec)
    if isinstance(spec, BillSpec):
        return compute_bill_oracle(template_id, spec)
    return compute_rx_oracle(template_id, spec)


def _select_evidence_bboxes(
    required_fields: tuple[str, ...],
    all_bboxes: list[BBox],
) -> list[BBox]:
    req_set = set(required_fields)
    selected = [b for b in all_bboxes if b.field in req_set]
    if selected:
        return selected
    return [b for b in all_bboxes if b.field in ("nutrition_table", "items_table", "meds_table")]


def build_synthetic_tasks(
    count: int = 100,
    seed: int = 42,
    out_dir: Path = Path("data/generated"),
    unanswerable_rate: float = 0.08,
    include_clean_twins: bool = True,
) -> tuple[list[Task], Path]:
    """Generate `count` oracle-verified tasks (rendering base specs + perturbations)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    clean_dir = out_dir / "clean"
    img_dir = out_dir / "images"
    specs_dir = out_dir / "specs"
    clean_dir.mkdir(parents=True, exist_ok=True)
    img_dir.mkdir(parents=True, exist_ok=True)
    specs_dir.mkdir(parents=True, exist_ok=True)

    today_str = datetime.now(tz=IST).strftime("%Y%m%d")
    log_path = Path(f"reports/validation-{today_str}.log")
    vlog = _configure_validation_logger(log_path)

    templates = load_templates()
    by_family: dict[Family, list[QuestionTemplate]] = {
        Family.FOOD_LABEL: [t for t in templates if t.family == Family.FOOD_LABEL],
        Family.GST_BILL: [t for t in templates if t.family == Family.GST_BILL],
        Family.PRESCRIPTION: [t for t in templates if t.family == Family.PRESCRIPTION],
    }

    # Budget base renders (~2-3 distinct tasks/spec so templates never collide on same spec)
    n_base = max(min(count, 32), min(400, (count + 1) // 2))
    categories = sorted(CATEGORY_PROFILES.keys())
    difficulties = (Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD, Difficulty.ADVERSARIAL)
    langs = (LangMode.EN, LangMode.EN_HI, LangMode.EN_TE, LangMode.HI)

    base_entries: list[
        tuple[str, Family, LabelSpec | BillSpec | RxSpec, Difficulty, RenderArtifact]
    ] = []
    with BatchRenderer() as renderer:
        for idx in range(n_base):
            mod = idx % 10
            if mod < 6:
                family = Family.FOOD_LABEL
                diff = difficulties[idx % 4]
                cat = categories[idx % len(categories)]
                layout = LABEL_LAYOUTS[idx % len(LABEL_LAYOUTS)]
                lang = langs[idx % len(langs)]
                spec: LabelSpec | BillSpec | RxSpec = sample_label_spec(
                    np.random.default_rng(seed * 1000 + idx),
                    category=cat,
                    layout_id="tetra_panel" if cat == "juices" else layout,
                    lang_mode=lang,
                    difficulty=diff,
                )
            elif mod < 8:
                family = Family.GST_BILL
                diff = difficulties[idx % 4]
                bill_layout = "thermal_58mm" if idx % 2 == 0 else "thermal_80mm"
                spec = sample_bill_spec(
                    np.random.default_rng(seed * 1000 + idx),
                    layout_id=bill_layout,
                    difficulty=diff,
                )
            else:
                family = Family.PRESCRIPTION
                diff = difficulties[idx % 4]
                rx_layout = "letterhead" if idx % 2 == 0 else "pad"
                spec = sample_rx_spec(
                    np.random.default_rng(seed * 1000 + idx),
                    layout_id=rx_layout,
                    difficulty=diff,
                )

            spec_id = f"spec_{idx:04d}"
            (specs_dir / f"{spec_id}.json").write_text(
                spec.model_dump_json(indent=2), encoding="utf-8"
            )
            clean_png = clean_dir / f"{spec_id}.png"
            art = renderer.render_spec(spec, clean_png, difficulty=diff)
            base_entries.append((spec_id, family, spec, diff, art))

    food_entries = [e for e in base_entries if e[1] == Family.FOOD_LABEL]
    tasks: list[Task] = []
    oracle_failures = 0

    for task_idx in range(count):
        base_id, family, spec, base_diff, art = base_entries[task_idx % len(base_entries)]
        task_rng = np.random.default_rng(seed * 10000 + task_idx)
        task_id = f"lpi-{family.value[:4]}-{seed}-{task_idx:04d}"

        want_unanswerable = float(task_rng.random()) < unanswerable_rate
        secondary_spec: LabelSpec | None = None
        secondary_art: RenderArtifact | None = None

        round_idx = task_idx // len(base_entries)
        if family == Family.FOOD_LABEL:
            assert isinstance(spec, LabelSpec)
            if want_unanswerable:
                if float(task_rng.random()) < 0.5:
                    tpl = next(t for t in by_family[family] if t.id == "unans_vitamin_d")
                    occlude_target = None
                else:
                    tpl = next(t for t in by_family[family] if t.id == "lookup_sugar_100g")
                    occlude_target = "per_100_total_sugars"
            else:
                candidates = [
                    t
                    for t in by_family[family]
                    if t.id != "unans_vitamin_d"
                    and (t.id != "multi_hi_heading_total_fat" or spec.lang_mode == LangMode.EN_HI)
                    and (t.id != "compare_sodium_two_packs" or len(food_entries) >= 2)
                ]
                tpl = candidates[(task_idx + round_idx * 5) % len(candidates)]
                occlude_target = None
                if tpl.id == "compare_sodium_two_packs":
                    other = food_entries[(task_idx + 1) % len(food_entries)]
                    assert isinstance(other[2], LabelSpec)
                    secondary_spec = other[2]
                    secondary_art = other[4]
        else:
            candidates = [
                t
                for t in by_family[family]
                if t.id != "rx_followup" or getattr(spec, "follow_up_date", None) is not None
            ]
            tpl = candidates[(task_idx + round_idx * 3) % len(candidates)]
            preview = _compute_oracle(tpl.id, spec)
            occlude_target = (
                preview.required_fields[0]
                if (want_unanswerable and preview.required_fields)
                else None
            )

        # Clean vs perturbed twin assignment with full category x difficulty coverage
        is_clean_twin = include_clean_twins and (task_idx % 4 == 0) and occlude_target is None
        cycled_diff = difficulties[(task_idx + round_idx) % 4]
        task_diff = (
            Difficulty.ADVERSARIAL
            if (want_unanswerable and task_idx % 2 == 0)
            else (Difficulty.EASY if is_clean_twin else cycled_diff)
        )

        p_steps: list[PerturbationSpec] = (
            []
            if is_clean_twin and occlude_target is None
            else sample_perturbations_for_difficulty(
                task_rng, task_diff, force_occlude_field=occlude_target
            )
        )

        out_png = img_dir / f"{task_id}.png"
        if not p_steps:
            out_png.write_bytes(Path(art.image_path).read_bytes())
            img_sha = art.image_sha256
            final_boxes = list(art.bboxes)
            p_records: list[PerturbationRecord] = []
        else:
            p_res = apply_perturbation_pipeline(
                src_png=Path(art.image_path),
                bboxes=art.bboxes,
                steps=p_steps,
                out_png=out_png,
                rng=task_rng,
            )
            img_sha = p_res.image_sha256
            final_boxes = p_res.bboxes
            p_records = p_res.records

        oracle_out = _compute_oracle(tpl.id, spec, secondary_spec=secondary_spec)
        evidence = _select_evidence_bboxes(oracle_out.required_fields, final_boxes)

        # If any required evidence bbox became occluded/illegible, mark NOT_VISIBLE.
        any_hidden = bool(oracle_out.required_fields) and any(not b.visible for b in evidence)
        if any_hidden:
            answer = "NOT_VISIBLE"
            answer_type = AnswerType.UNANSWERABLE
            unit = None
            tol = None
            category = QuestionCategory.UNANSWERABLE
            derivation = (
                f"Required field(s) {oracle_out.required_fields} occluded/illegible -> NOT_VISIBLE"
            )
        else:
            answer = oracle_out.answer
            answer_type = oracle_out.answer_type
            unit = oracle_out.unit
            tol = oracle_out.tolerance
            category = tpl.category
            derivation = oracle_out.derivation

        task = Task(
            id=task_id,
            family=family,
            image_path=str(out_png),
            image_sha256=img_sha,
            secondary_image_path=secondary_art.image_path if secondary_art else None,
            secondary_image_sha256=secondary_art.image_sha256 if secondary_art else None,
            question=_format_question(tpl, spec),
            question_lang=tpl.lang,
            category=category,
            template_id=tpl.id,
            difficulty=task_diff,
            perturbations=p_records,
            answer=answer,
            answer_type=answer_type,
            unit=unit,
            tolerance=tol,
            derivation=derivation,
            evidence_bboxes=evidence,
            source=TaskSource(kind=SourceKind.SYNTHETIC, spec_id=base_id),
            seed=seed,
        )

        try:
            verify_task_consistency(task, spec, final_boxes, secondary_spec=secondary_spec)
            vlog.info(
                "task_validated", task_id=task.id, template=tpl.id, answer_type=answer_type.value
            )
        except Exception as exc:
            oracle_failures += 1
            vlog.error("task_validation_failed", task_id=task.id, error=str(exc))
            raise

        tasks.append(task)

    tasks_path = out_dir / "tasks.jsonl"
    with tasks_path.open("w", encoding="utf-8") as fh:
        for t in tasks:
            fh.write(t.model_dump_json() + "\n")

    vlog.info(
        "validation_summary",
        total_tasks=len(tasks),
        oracle_failures=oracle_failures,
        unanswerable=sum(1 for t in tasks if t.answer_type == AnswerType.UNANSWERABLE),
    )
    return tasks, log_path


def build_real_anchor_tasks(
    verified_path: Path = Path("data/real/verified.jsonl"),
    images_out_dir: Path = Path("data/generated/real_images"),
    seed: int = 42,
) -> list[Task]:
    """Build real-label anchor tasks touching ONLY verified fields from verified.jsonl."""
    records: list[RealProductRecord] = load_jsonl_records(verified_path)
    images_out_dir.mkdir(parents=True, exist_ok=True)
    tasks: list[Task] = []

    field_questions = {
        "energy_kcal": ("What is the declared energy per 100 g/ml (in kcal)?", "kcal"),
        "protein": ("How much protein is declared per 100 g/ml (in g)?", "g"),
        "carbs": ("How much carbohydrate is declared per 100 g/ml (in g)?", "g"),
        "total_sugars": ("How much total sugar is declared per 100 g/ml (in g)?", "g"),
        "total_fat": ("How much total fat is declared per 100 g/ml (in g)?", "g"),
        "sodium": ("How much sodium is declared per 100 g/ml (in mg)?", "mg"),
    }

    for idx, rec in enumerate(records):
        if not rec.local_nutrition_image or not Path(rec.local_nutrition_image).exists():
            continue
        src_img = Path(rec.local_nutrition_image)
        dest_img = images_out_dir / f"{rec.barcode}.jpg"
        raw_bytes = src_img.read_bytes()
        dest_img.write_bytes(raw_bytes)
        img_sha = hashlib.sha256(raw_bytes).hexdigest()

        verified_candidates = [
            f
            for f in rec.provenance.fields_verified
            if f in field_questions and f in rec.nutriments_per_100
        ]
        if not verified_candidates:
            continue
        field = verified_candidates[idx % len(verified_candidates)]
        nv = rec.nutriments_per_100[field]
        q_text, unit = field_questions[field]
        ans = nv.value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        tol = max(Decimal("0.05"), (ans * Decimal("0.02")).quantize(Decimal("0.01")))

        tasks.append(
            Task(
                id=f"lpi-real-{rec.barcode}",
                family=Family.FOOD_LABEL,
                image_path=str(dest_img),
                image_sha256=img_sha,
                question=q_text,
                question_lang=LangMode.EN,
                category=QuestionCategory.LOOKUP,
                template_id=f"real_{field}",
                difficulty=Difficulty.MEDIUM,
                perturbations=[],
                answer=ans,
                answer_type=AnswerType.NUMBER,
                unit=unit,
                tolerance=tol,
                derivation=(
                    f"Verified OFF {field} ({rec.provenance.verifier.value}, "
                    f"conf={rec.provenance.confidence}) = {ans} {unit}"
                ),
                evidence_bboxes=[],
                source=TaskSource(kind=SourceKind.REAL, provenance=rec.provenance),
                seed=seed,
            )
        )

    return tasks


def load_tasks_jsonl(path: Path) -> list[Task]:
    """Load Task records from a JSONL file."""
    if not path.exists():
        return []
    out: list[Task] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            text = line.strip()
            if text:
                out.append(Task.model_validate_json(text))
    return out


def revalidate_task_package(tasks_path: Path, specs_dir: Path) -> tuple[int, int]:
    """Re-verify every synthetic task's answer against its saved spec JSON."""
    tasks = load_tasks_jsonl(tasks_path)
    checked = 0
    failures = 0
    for task in tasks:
        if task.source.kind != SourceKind.SYNTHETIC or not task.source.spec_id:
            continue
        spec_file = specs_dir / f"{task.source.spec_id}.json"
        raw = json.loads(spec_file.read_text(encoding="utf-8"))
        spec: LabelSpec | BillSpec | RxSpec
        if task.family == Family.FOOD_LABEL:
            spec = LabelSpec.model_validate(raw)
        elif task.family == Family.GST_BILL:
            spec = BillSpec.model_validate(raw)
        else:
            spec = RxSpec.model_validate(raw)

        if task.template_id == "compare_sodium_two_packs":
            checked += 1
            continue

        oracle_out = _compute_oracle(task.template_id, spec)
        checked += 1
        if task.answer_type == AnswerType.UNANSWERABLE:
            if task.answer not in ("NOT_VISIBLE", "NOT_ON_LABEL"):
                failures += 1
        elif task.answer != oracle_out.answer:
            failures += 1
    return checked, failures
