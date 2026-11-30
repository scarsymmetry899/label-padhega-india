"""FastAPI demo UI serving Exam Paper, Task Detail, Merit List, Factory, Proof Room, and /review."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from PIL import Image

from lpi.evalh.adapters import ModelAdapter, load_model_configs
from lpi.evalh.scorer import score_result
from lpi.ingest.verify import apply_human_review, load_jsonl_records
from lpi.perturb.pipeline import PerturbationSpec, apply_perturbation_pipeline
from lpi.questions.generator import build_synthetic_tasks, load_tasks_jsonl
from lpi.render.renderer import RenderArtifact
from lpi.schemas.common import BBox
from lpi.schemas.eval import ModelResult, ScoreRecord, ScoreStatus
from lpi.schemas.manifest import Manifest
from lpi.schemas.task import Task

WEB_DIR = Path(__file__).resolve().parent
TEMPLATES = Jinja2Templates(directory=str(WEB_DIR / "templates"))

VERIFIED_PATH = Path("data/real/verified.jsonl")
NEEDS_REVIEW_PATH = Path("data/real/needs_review.jsonl")
RAW_IMAGES_DIR = Path("data/raw/images")

GEN_DIR = Path("data/generated")
PKG_DIR = Path("packages/lpi-sample-v1")
REPORTS_DIR = Path("reports")


@dataclass(frozen=True)
class ScoreChipView:
    """View model for pass/fail/abstain chips."""

    css: str
    label: str


@dataclass(frozen=True)
class TaskCardView:
    """View model for Exam Paper cards."""

    task: Task
    image_url: str
    score_chip: ScoreChipView | None


@dataclass(frozen=True)
class AttemptView:
    """View model for cached or live model attempts in Task Detail."""

    model_id: str
    parsed_answer: Any
    parsed_unit: str | None
    latency_ms: float
    css: str
    label: str
    notes: str


def _chip_for_score(sc: ScoreRecord) -> ScoreChipView:
    if sc.status == ScoreStatus.CORRECT:
        return ScoreChipView("chip-pass", f"● {sc.model_id}")
    if sc.status == ScoreStatus.WITHIN_TOLERANCE:
        return ScoreChipView("chip-pass", f"≈ {sc.model_id}")
    if sc.status == ScoreStatus.ABSTAIN_CORRECT:
        return ScoreChipView("chip-abstain", f"✓ Abstain ({sc.model_id})")
    if sc.status == ScoreStatus.HALLUCINATED:
        return ScoreChipView("chip-halluc", f"▲ Ratta maara ({sc.model_id})")
    return ScoreChipView("chip-fail", f"▲ {sc.model_id}")


def _load_active_tasks() -> tuple[list[Task], str]:
    gen_tasks = GEN_DIR / "tasks.jsonl"
    if gen_tasks.exists():
        return load_tasks_jsonl(gen_tasks), "generated"
    pkg_tasks = PKG_DIR / "tasks.jsonl"
    if pkg_tasks.exists():
        return load_tasks_jsonl(pkg_tasks), "package"
    return [], "none"


def _resolve_image_url(image_path: str | None, source_mode: str) -> str | None:
    if not image_path:
        return None
    p = Path(image_path)
    name = p.name
    if source_mode == "package" or str(image_path).startswith("images/"):
        return f"/pkg-images/{name}"
    if "clean" in p.parts:
        return f"/clean-images/{name}"
    if "real_images" in p.parts:
        return f"/gen-real-images/{name}"
    if (GEN_DIR / "images" / name).exists():
        return f"/gen-images/{name}"
    if (PKG_DIR / "images" / name).exists():
        return f"/pkg-images/{name}"
    return f"/raw-images/{name}"


def _load_cached_scores() -> tuple[
    dict[str, list[ModelResult]], dict[tuple[str, str], ScoreRecord]
]:
    res_by_task: dict[str, list[ModelResult]] = {}
    score_map: dict[tuple[str, str], ScoreRecord] = {}
    res_file = REPORTS_DIR / "model_results.jsonl"
    sc_file = REPORTS_DIR / "scores.jsonl"
    if res_file.exists():
        for line in res_file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = ModelResult.model_validate_json(line)
                res_by_task.setdefault(r.task_id, []).append(r)
    if sc_file.exists():
        for line in sc_file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                s = ScoreRecord.model_validate_json(line)
                score_map[(s.model_id, s.task_id)] = s
    return res_by_task, score_map


def create_app() -> FastAPI:
    """Build the FastAPI application serving all LPI demo UI screens."""
    app = FastAPI(title="Label Padhega India")

    for url_prefix, directory in (
        ("/static", WEB_DIR / "static"),
        ("/raw-images", RAW_IMAGES_DIR),
        ("/gen-images", GEN_DIR / "images"),
        ("/clean-images", GEN_DIR / "clean"),
        ("/gen-real-images", GEN_DIR / "real_images"),
        ("/pkg-images", PKG_DIR / "images"),
    ):
        directory.mkdir(parents=True, exist_ok=True)
        app.mount(url_prefix, StaticFiles(directory=str(directory)), name=url_prefix.strip("/"))

    @app.get("/", response_class=HTMLResponse)
    def exam_paper(
        request: Request,
        family: str = "",
        difficulty: str = "",
        category: str = "",
        perturbation: str = "",
        lang: str = "",
        source: str = "",
    ) -> HTMLResponse:
        all_tasks, mode = _load_active_tasks()
        # Include packaged real anchors alongside generated tasks if not already present
        if mode == "generated" and (PKG_DIR / "tasks.jsonl").exists():
            seen_ids = {t.id for t in all_tasks}
            for rt in load_tasks_jsonl(PKG_DIR / "tasks.jsonl"):
                if rt.source.kind.value == "real" and rt.id not in seen_ids:
                    all_tasks.append(rt)

        filtered = []
        for t in all_tasks:
            if family and t.family.value != family:
                continue
            if difficulty and str(int(t.difficulty)) != difficulty:
                continue
            if category and t.category.value != category:
                continue
            if lang and t.question_lang.value != lang:
                continue
            if source and t.source.kind.value != source:
                continue
            if perturbation:
                p_names = [p.name for p in t.perturbations] if t.perturbations else ["clean"]
                if perturbation not in p_names:
                    continue
            filtered.append(t)

        res_by_task, score_map = _load_cached_scores()
        cards: list[TaskCardView] = []
        for t in filtered[:60]:
            img_url = _resolve_image_url(t.image_path, mode) or ""
            chip: ScoreChipView | None = None
            attempts = res_by_task.get(t.id, [])
            if attempts:
                sc = score_map.get((attempts[0].model_id, t.id))
                if sc is not None:
                    chip = _chip_for_score(sc)
            cards.append(TaskCardView(task=t, image_url=img_url, score_chip=chip))

        return TEMPLATES.TemplateResponse(
            request=request,
            name="exam.html.j2",
            context={
                "active_tab": "exam",
                "tasks": cards,
                "total_count": len(filtered),
                "filters": {
                    "family": family,
                    "difficulty": difficulty,
                    "category": category,
                    "perturbation": perturbation,
                    "lang": lang,
                    "source": source,
                },
            },
        )

    @app.get("/task/{task_id}", response_class=HTMLResponse)
    def task_detail(request: Request, task_id: str) -> HTMLResponse:
        all_tasks, mode = _load_active_tasks()
        if mode == "generated" and (PKG_DIR / "tasks.jsonl").exists():
            seen_ids = {t.id for t in all_tasks}
            for rt in load_tasks_jsonl(PKG_DIR / "tasks.jsonl"):
                if rt.source.kind.value == "real" and rt.id not in seen_ids:
                    all_tasks.append(rt)

        idx = next((i for i, t in enumerate(all_tasks) if t.id == task_id), None)
        if idx is None:
            raise HTTPException(status_code=404, detail=f"Task {task_id} not found")
        task = all_tasks[idx]
        prev_id = all_tasks[idx - 1].id if idx > 0 else None
        next_id = all_tasks[idx + 1].id if idx + 1 < len(all_tasks) else None

        image_url = _resolve_image_url(task.image_path, mode) or ""
        secondary_url = _resolve_image_url(task.secondary_image_path, mode)

        clean_url: str | None = None
        all_bboxes: list[BBox] = list(task.evidence_bboxes)
        img_w, img_h = 0, 0

        disk_img = Path(task.image_path)
        if not disk_img.exists() and (PKG_DIR / task.image_path).exists():
            disk_img = PKG_DIR / task.image_path
        if disk_img.exists():
            with Image.open(disk_img) as im:
                img_w, img_h = im.size

        if task.source.spec_id and (GEN_DIR / "clean" / f"{task.source.spec_id}.png").exists():
            clean_png = GEN_DIR / "clean" / f"{task.source.spec_id}.png"
            clean_json = clean_png.with_suffix(".render.json")
            if task.perturbations:
                clean_url = f"/clean-images/{clean_png.name}"
            if clean_json.exists():
                art = RenderArtifact.model_validate_json(clean_json.read_text(encoding="utf-8"))
                if not task.perturbations:
                    all_bboxes = art.bboxes
                else:
                    # Re-apply deterministic geometry steps quickly to get full perturbed bboxes
                    import numpy as np

                    steps = [
                        PerturbationSpec(name=p.name, severity=p.severity)
                        for p in task.perturbations
                    ]
                    tmp_out = Path("data/raw/cache") / f"_preview_{task.id}.png"
                    p_res = apply_perturbation_pipeline(
                        clean_png,
                        art.bboxes,
                        steps,
                        tmp_out,
                        np.random.default_rng(task.seed),
                    )
                    all_bboxes = p_res.bboxes

        res_by_task, score_map = _load_cached_scores()
        attempts: list[AttemptView] = []
        for r in res_by_task.get(task.id, []):
            sc = score_map.get((r.model_id, task.id)) or score_result(task, r)
            chip = _chip_for_score(sc)
            attempts.append(
                AttemptView(
                    model_id=r.model_id,
                    parsed_answer=r.parsed_answer,
                    parsed_unit=r.parsed_unit,
                    latency_ms=r.latency_ms,
                    css=chip.css,
                    label=chip.label,
                    notes=sc.notes,
                )
            )

        _cap, specs = load_model_configs()
        available_models = [
            {"id": s.id, "display_name": s.display_name, "ready": ModelAdapter(s).is_available()}
            for s in specs
        ]

        return TEMPLATES.TemplateResponse(
            request=request,
            name="task_detail.html.j2",
            context={
                "active_tab": "exam",
                "task": task,
                "prev_id": prev_id,
                "next_id": next_id,
                "image_url": image_url,
                "clean_url": clean_url,
                "secondary_url": secondary_url,
                "img_width": img_w,
                "img_height": img_h,
                "all_bboxes": all_bboxes,
                "attempts": attempts,
                "available_models": available_models,
            },
        )

    @app.post("/task/{task_id}/run")
    async def run_single_task_model(task_id: str, model_id: str = Form(...)) -> RedirectResponse:
        all_tasks, _mode = _load_active_tasks()
        task = next((t for t in all_tasks if t.id == task_id), None)
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found")

        _cap, specs = load_model_configs()
        spec = next((s for s in specs if s.id == model_id), None)
        if spec is None:
            raise HTTPException(status_code=404, detail="Model not found")
        adapter = ModelAdapter(spec)
        if not adapter.is_available():
            return RedirectResponse(url=f"/task/{task_id}", status_code=303)

        res = await adapter.answer(task)
        sc = score_result(task, res)
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        with (REPORTS_DIR / "model_results.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(res.model_dump_json() + "\n")
        with (REPORTS_DIR / "scores.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(sc.model_dump_json() + "\n")
        return RedirectResponse(url=f"/task/{task_id}", status_code=303)

    @app.get("/merit", response_class=HTMLResponse)
    def merit_list(request: Request) -> HTMLResponse:
        lb_file = REPORTS_DIR / "leaderboard.json"
        rows = json.loads(lb_file.read_text(encoding="utf-8")) if lb_file.exists() else []
        pert_cols = sorted({p for r in rows for p in r.get("by_perturbation", {})})
        return TEMPLATES.TemplateResponse(
            request=request,
            name="merit.html.j2",
            context={"active_tab": "merit", "rows": rows, "pert_cols": pert_cols},
        )

    @app.get("/factory", response_class=HTMLResponse)
    def factory_page(request: Request, msg: str = "") -> HTMLResponse:
        all_tasks, _ = _load_active_tasks()
        specs_count = (
            len(list((GEN_DIR / "specs").glob("*.json"))) if (GEN_DIR / "specs").exists() else 0
        )
        verified_real = load_jsonl_records(VERIFIED_PATH)
        return TEMPLATES.TemplateResponse(
            request=request,
            name="factory.html.j2",
            context={
                "active_tab": "factory",
                "message": msg,
                "counts": {
                    "real_verified": len(verified_real),
                    "specs": specs_count,
                    "tasks": len(all_tasks),
                },
            },
        )

    @app.post("/factory/generate")
    def factory_generate(
        count: int = Form(20),
        seed: int = Form(42),
    ) -> RedirectResponse:
        clamped = max(4, min(100, count))
        tasks, _log = build_synthetic_tasks(count=clamped, seed=seed, out_dir=GEN_DIR)
        return RedirectResponse(
            url=f"/factory?msg=Generated+{len(tasks)}+oracle-verified+tasks+(seed={seed})",
            status_code=303,
        )

    @app.get("/proof", response_class=HTMLResponse)
    def proof_room(request: Request) -> HTMLResponse:
        manifest_path = PKG_DIR / "manifest.json"
        manifest = (
            Manifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
            if manifest_path.exists()
            else None
        )
        package_mb = (
            round(sum(f.size_bytes for f in manifest.files) / (1024 * 1024), 2) if manifest else 0.0
        )
        verified_real = load_jsonl_records(VERIFIED_PATH)
        div_file = REPORTS_DIR / "diversity.md"
        diversity_md = div_file.read_text(encoding="utf-8") if div_file.exists() else ""
        all_tasks, _ = _load_active_tasks()
        return TEMPLATES.TemplateResponse(
            request=request,
            name="proof.html.j2",
            context={
                "active_tab": "proof",
                "manifest": manifest,
                "package_mb": package_mb,
                "verified_real": verified_real,
                "diversity_md": diversity_md,
                "total_tasks": len(all_tasks),
            },
        )

    @app.get("/review", response_class=HTMLResponse)
    def review_page(request: Request) -> HTMLResponse:
        pending = load_jsonl_records(NEEDS_REVIEW_PATH)
        verified = load_jsonl_records(VERIFIED_PATH)
        current = pending[0] if pending else None
        image_url: str | None = None
        if current is not None:
            if current.local_nutrition_image:
                img_name = Path(current.local_nutrition_image).name
                if (RAW_IMAGES_DIR / img_name).exists():
                    image_url = f"/raw-images/{img_name}"
            if image_url is None:
                image_url = current.image_nutrition_url
        return TEMPLATES.TemplateResponse(
            request=request,
            name="review.html.j2",
            context={
                "active_tab": "review",
                "current": current,
                "image_url": image_url,
                "pending_count": len(pending),
                "verified_count": len(verified),
            },
        )

    @app.post("/review/{barcode}")
    def submit_review(barcode: str, decision: str = Form(...)) -> RedirectResponse:
        if decision not in ("approve", "reject"):
            raise HTTPException(status_code=400, detail="decision must be approve or reject")
        result = apply_human_review(
            barcode=barcode,
            approved=(decision == "approve"),
            verified_path=VERIFIED_PATH,
            needs_review_path=NEEDS_REVIEW_PATH,
        )
        if result is None:
            raise HTTPException(status_code=404, detail=f"Barcode {barcode} not in needs_review")
        return RedirectResponse(url="/review", status_code=303)

    return app


app = create_app()
