"""Typer CLI entrypoint for Label Padhega India (`lpi`)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import typer

from lpi import __version__
from lpi.catalog.common import load_seed_pairs
from lpi.catalog.mongo_store import MongoCatalogStore
from lpi.catalog.store import CatalogStore, create_catalog_store, storage_backend_status
from lpi.diversity.metrics import deduplicate_tasks, write_diversity_report
from lpi.evalh.runner import run_evaluation
from lpi.ingest.dump_loader import (
    load_local_parquet,
    save_off_india_outputs,
    stream_hf_india_products,
)
from lpi.ingest.ifct_loader import fetch_ifct_records
from lpi.ingest.images import download_nutrition_images, update_attribution_doc
from lpi.ingest.normalise import normalise_off_product
from lpi.ingest.robots import (
    DEFAULT_RETAIL_TARGETS,
    check_robots_url,
    write_source_audit_doc,
)
from lpi.ingest.stats import write_real_label_stats
from lpi.ingest.verify import verify_batch
from lpi.package.builder import build_task_package, score_predictions_package
from lpi.questions.generator import (
    build_real_anchor_tasks,
    build_synthetic_tasks,
    load_tasks_jsonl,
    revalidate_task_package,
)
from lpi.render.font_torture import render_font_torture_png
from lpi.render.gallery import build_p2_gallery
from lpi.scanner.label_scanner import scan_image_bytes
from lpi.schemas.real import RealProductRecord

app = typer.Typer(
    name="lpi",
    help="Label Padhega India: Consumer Food-Label Awareness & Database CLI.",
    no_args_is_help=True,
)


@app.command()
def version() -> None:
    """Print the installed LPI version."""
    typer.echo(f"lpi {__version__}")


@app.command("render-font-torture")
def render_font_torture(
    out: Path = typer.Option(
        Path("reports/font_torture.png"),
        "--out",
        help="Output PNG path for the font torture sheet.",
    ),
) -> None:
    """Render the Indic + rupee font torture page via Playwright Chromium."""
    png_path, dom_text = render_font_torture_png(out)
    typer.echo(f"Rendered {png_path} ({len(dom_text)} chars in DOM)")


@app.command("audit-sources")
def audit_sources(
    out: Path = typer.Option(
        Path("docs/source-audit.md"),
        "--out",
        help="Markdown file path for robots.txt audit report.",
    ),
) -> None:
    """Check robots.txt across Open Food Facts and Indian retail sites without scraping."""
    results = [
        check_robots_url(
            name=name,
            robots_url=url,
            sample_path=sample_path,
            tos_and_licence=tos_note,
        )
        for name, url, sample_path, tos_note in DEFAULT_RETAIL_TARGETS
    ]
    written = write_source_audit_doc(results, out_path=out)
    typer.echo(f"Wrote source audit to {written} ({len(results)} targets)")


@app.command()
def ingest(
    limit: int = typer.Option(250, "--limit", help="Max Indian products to stream from OFF dump."),
    max_images: int = typer.Option(
        150, "--max-images", help="Max nutrition panel images to fetch."
    ),
    max_row_groups: int = typer.Option(
        250, "--max-row-groups", help="Max Parquet row groups to inspect."
    ),
    refresh: bool = typer.Option(
        False,
        "--refresh",
        help="Re-stream from Hugging Face even if data/raw/off_india.parquet exists.",
    ),
) -> None:
    """Ingest, normalise, fetch panel images, OCR-verify, and stat real Indian labels."""
    raw_parquet = Path("data/raw/off_india.parquet")
    if raw_parquet.exists() and not refresh:
        typer.echo(f"Loading cached Indian products from {raw_parquet}...")
        raw_rows = load_local_parquet(raw_parquet)[:limit]
    else:
        typer.echo(f"Streaming up to {limit} Indian products from Open Food Facts Parquet...")
        raw_rows, schema = stream_hf_india_products(
            limit=limit,
            max_row_groups=max_row_groups,
            require_nutrition_image=True,
        )
        save_off_india_outputs(raw_rows, schema=schema, sample_size=min(200, len(raw_rows)))

    normalised = [rec for row in raw_rows if (rec := normalise_off_product(row)) is not None]
    typer.echo(f"Normalised {len(normalised)} Indian products with nutrition facts.")

    with_images = download_nutrition_images(normalised, max_images=max_images)
    update_attribution_doc(with_images)

    verified, needs_review = verify_batch(with_images)
    stats_path = write_real_label_stats(with_images, verified)
    typer.echo(
        f"Verified (OCR match): {len(verified)} | Needs review: {len(needs_review)} | "
        f"Stats: {stats_path}"
    )


@app.command("render-gallery")
def render_gallery(
    out_dir: Path = typer.Option(
        Path("reports/p2_gallery"),
        "--out-dir",
        help="Directory to write 30 sample renders and gallery index.html.",
    ),
    seed: int = typer.Option(42, "--seed", help="Random seed for deterministic generation."),
) -> None:
    """Render 30 diverse P2 samples across all 3 families and 10 layouts."""
    index_path, artifacts = build_p2_gallery(out_dir=out_dir, seed=seed)
    typer.echo(f"Rendered {len(artifacts)} samples -> {index_path}")


@app.command()
def generate(
    count: int = typer.Option(500, "--count", help="Number of synthetic tasks to generate."),
    seed: int = typer.Option(42, "--seed", help="Deterministic RNG seed."),
    out_dir: Path = typer.Option(Path("data/generated"), "--out-dir", help="Output directory."),
    unanswerable_rate: float = typer.Option(0.08, "--unanswerable-rate", help="Target rate (0-1)."),
) -> None:
    """Sample specs, render, perturb, generate questions, and oracle-validate tasks."""
    tasks, log_path = build_synthetic_tasks(
        count=count,
        seed=seed,
        out_dir=out_dir,
        unanswerable_rate=unanswerable_rate,
    )
    real_tasks = build_real_anchor_tasks(seed=seed)
    typer.echo(
        f"Generated {len(tasks)} synthetic tasks (+ {len(real_tasks)} real anchors). "
        f"Validation log: {log_path}"
    )


@app.command()
def validate(
    tasks_path: Path = typer.Option(Path("data/generated/tasks.jsonl"), "--tasks"),
    specs_dir: Path = typer.Option(Path("data/generated/specs"), "--specs-dir"),
) -> None:
    """Re-verify every synthetic task's ground truth against its saved spec JSON."""
    checked, failures = revalidate_task_package(tasks_path=tasks_path, specs_dir=specs_dir)
    typer.echo(f"Revalidated {checked} tasks: {failures} oracle failures")
    if failures > 0:
        raise typer.Exit(code=1)


@app.command()
def diversity(
    tasks_path: Path = typer.Option(Path("data/generated/tasks.jsonl"), "--tasks"),
    out: Path = typer.Option(Path("reports/diversity.md"), "--out"),
    dedupe: bool = typer.Option(True, "--dedupe/--no-dedupe"),
) -> None:
    """Run exact + near-duplicate filtering and emit reports/diversity.md."""
    tasks = load_tasks_jsonl(tasks_path)
    summary = deduplicate_tasks(tasks) if dedupe else None
    final_tasks = summary.kept if summary is not None else tasks
    report = write_diversity_report(final_tasks, dedupe=summary, out_path=out)
    typer.echo(f"Kept {len(final_tasks)}/{len(tasks)} tasks -> {report}")


@app.command("eval")
def eval_models(
    tasks_path: Path = typer.Option(Path("data/generated/tasks.jsonl"), "--tasks"),
    models: str = typer.Option(
        "",
        "--models",
        help="Comma-separated model IDs or providers (empty = all configured).",
    ),
    limit: int = typer.Option(100, "--limit", help="Max tasks to evaluate."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Estimate cost without calling models."),
) -> None:
    """Evaluate configured models (skipping missing API keys) and emit Merit List."""
    tasks = load_tasks_jsonl(tasks_path)
    model_ids = [m.strip() for m in models.split(",") if m.strip()] or None
    results, scores, skipped = asyncio.run(
        run_evaluation(tasks=tasks, model_ids=model_ids, limit=limit, dry_run=dry_run)
    )
    if skipped:
        typer.echo(f"Warning: skipped models missing API keys: {', '.join(skipped)}")
    if dry_run:
        typer.echo("Dry-run cost estimate written to reports/cost.md")
    else:
        hits = sum(1 for s in scores if s.is_correct)
        typer.echo(f"Evaluated {len(results)} responses ({hits}/{len(scores)} correct) -> reports/")


@app.command()
def package(
    out_dir: Path = typer.Option(Path("packages/lpi-sample-v1"), "--out-dir"),
    synthetic_limit: int = typer.Option(300, "--synthetic-limit"),
    real_limit: int = typer.Option(51, "--real-limit"),
    seed: int = typer.Option(42, "--seed"),
) -> None:
    """Build a checksummed, <= 25 MB sample task package with manifest and validation log."""
    manifest = build_task_package(
        out_dir=out_dir,
        synthetic_limit=synthetic_limit,
        real_limit=real_limit,
        seed=seed,
    )
    total_mb = sum(f.size_bytes for f in manifest.files) / (1024 * 1024)
    typer.echo(
        f"Built {manifest.package_name}: {manifest.total_tasks} tasks "
        f"({manifest.synthetic_tasks} synthetic, {manifest.real_tasks} real), "
        f"{total_mb:.2f} MB -> {out_dir}"
    )


@app.command()
def score(
    package_dir: Path = typer.Option(Path("packages/lpi-sample-v1"), "--package"),
    predictions: Path = typer.Option(..., "--predictions"),
    model_id: str = typer.Option("external-model", "--model-id"),
) -> None:
    """Score an external predictions JSONL against a packaged LPI dataset."""
    summary = score_predictions_package(package_dir, predictions, model_id=model_id)
    typer.echo(json.dumps(summary, indent=2))


@app.command("catalog-sync")
def catalog_sync(
    limit: int = typer.Option(
        1000, "--limit", help="Max Indian products to stream from OFF Parquet."
    ),
    max_row_groups: int = typer.Option(180, "--max-row-groups", help="Max row groups to inspect."),
    require_image: bool = typer.Option(
        False, "--require-image", help="Require nutrition panel image."
    ),
    db_path: Path = typer.Option(Path("data/catalog/products.db"), "--db"),
) -> None:
    """Seed and expand the Indian packaged-food SQLite catalog from Open Food Facts."""
    store = CatalogStore(db_path=db_path)
    seeded = store.ensure_seeded()
    typer.echo(f"Base local records in catalog: {seeded}")
    rows, _schema = stream_hf_india_products(
        limit=limit,
        max_row_groups=max_row_groups,
        require_nutrition_image=require_image,
    )
    normalised = [rec for row in rows if (rec := normalise_off_product(row)) is not None]
    upserted = store.upsert_many(normalised, source_kind="openfoodfacts")
    stats = store.catalog_stats()
    typer.echo(
        f"Synced {upserted} OFF India products -> total in SQLite: {stats['total']} "
        f"(avg score: {stats['avg_score']}, grades: {stats['grades']})"
    )
    backend_info = storage_backend_status()
    if backend_info["kind"] == "mongodb":
        mongo_store = create_catalog_store(db_path=db_path)
        m_upserted = mongo_store.upsert_many(normalised, source_kind="openfoodfacts")
        typer.echo(
            f"Also synced {m_upserted} products to {backend_info['label']} "
            f"(total: {mongo_store.count()})"
        )


@app.command("mongo-sync")
def mongo_sync(
    db_path: Path = typer.Option(Path("data/catalog/products.db"), "--from-sqlite"),
) -> None:
    """Push all products from local SQLite catalog into configured MONGODB_URI."""
    info = storage_backend_status()
    if info["kind"] != "mongodb":
        typer.echo("MONGODB_URI is not set in .env or environment; cannot sync to MongoDB.")
        raise typer.Exit(code=1)
    pairs = load_seed_pairs(sqlite_seed_path=db_path)
    mongo_store = create_catalog_store(db_path=db_path)
    if not isinstance(mongo_store, MongoCatalogStore):
        typer.echo("MongoDB Atlas is unreachable; refusing to sync into the SQLite fallback.")
        raise typer.Exit(code=1)
    buckets: dict[str, list[RealProductRecord]] = {}
    for rec, kind in pairs:
        buckets.setdefault(kind, []).append(rec)
    n = 0
    for kind, recs in buckets.items():
        n += mongo_store.upsert_many(recs, source_kind=kind)
    typer.echo(f"Synced {n} records to {info['label']} -> total documents: {mongo_store.count()}")


@app.command("ifct-sync")
def ifct_sync(
    db_path: Path = typer.Option(Path("data/catalog/products.db"), "--db"),
) -> None:
    """Import ICMR-NIN Indian Food Composition Tables 2017 (540+ Indian foods) into catalog."""
    records = fetch_ifct_records()
    sqlite_store = CatalogStore(db_path=db_path)
    sqlite_store.ensure_seeded()
    added = sqlite_store.upsert_many(records, source_kind="icmr_nin_ifct")
    stats = sqlite_store.catalog_stats()
    typer.echo(
        f"Synced {added} ICMR-NIN IFCT 2017 Indian foods -> SQLite total: {stats['total']} "
        f"(avg score: {stats['avg_score']})"
    )
    info = storage_backend_status()
    if info["kind"] == "mongodb":
        mongo_store = create_catalog_store(db_path=db_path)
        mongo_store.upsert_many(records, source_kind="icmr_nin_ifct")
        typer.echo(f"Also synced IFCT foods to {info['label']} (total: {mongo_store.count()})")


@app.command("scan-label")
def scan_label(
    image: Path = typer.Option(..., "--image", help="Path to nutrition/ingredients label photo."),
    name: str = typer.Option("", "--name", help="Optional product name hint."),
) -> None:
    """Run local OCR + deterministic health scorer on an uploaded label image."""
    res = scan_image_bytes(
        image.read_bytes(),
        temp_dir=Path("data/raw/scans"),
        product_name_hint=name,
    )
    typer.echo(
        json.dumps(
            {
                "product_name": res.product_name,
                "score": res.report.score,
                "grade": res.report.grade,
                "verdict": res.report.verdict.value,
                "kid_verdict": res.report.kid_verdict.value,
                "red_flags": res.report.red_flags,
                "green_positives": res.report.green_positives,
                "summary": res.report.plain_english_summary,
            },
            indent=2,
        )
    )


@app.command("import-catalog")
def import_catalog(
    csv_path: Path = typer.Argument(..., help="Catalogue CSV, including the staging file."),
    target: str = typer.Option("sqlite", "--target", help="sqlite or mongo."),
    batch: int = typer.Option(500, "--batch", help="Upsert batch size."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Parse and count without writing."),
    db: Path = typer.Option(Path("data/catalog/products.db"), "--db", help="SQLite catalog path."),
    backup_dir: Path = typer.Option(
        Path("data/catalog/backups"), "--backup-dir", help="Where to write the pre-import JSONL."
    ),
) -> None:
    """Upsert a catalogue CSV by barcode. Empty incoming fields keep the stored value.

    Mongo is used only when ``--target mongo`` and ``MONGODB_URI`` is set. A failed
    Atlas connection stops the command. It does not fall back to SQLite.
    """
    import os

    from dotenv import load_dotenv

    from lpi.catalog.bulk_import import run_import
    from lpi.catalog.mongo_store import MongoCatalogStore
    from lpi.catalog.store import CatalogStore

    load_dotenv(override=False)
    text = csv_path.read_text(encoding="utf-8")
    chosen = target.strip().lower()
    if chosen == "sqlite":
        store: CatalogStore | MongoCatalogStore = CatalogStore(db_path=db)
    elif chosen == "mongo":
        uri = os.getenv("MONGODB_URI", "").strip()
        if not uri.startswith(("mongodb://", "mongodb+srv://")):
            typer.echo("MONGODB_URI is not set. Refusing to import.")
            raise typer.Exit(code=1)
        db_name = os.getenv("MONGODB_DB_NAME", "label_padhega_india").strip()
        db_name = db_name or "label_padhega_india"
        col_name = os.getenv("MONGODB_COLLECTION", "catalog_products").strip() or "catalog_products"
        try:
            store = MongoCatalogStore(uri=uri, db_name=db_name, collection_name=col_name)
            store.count()
        except Exception as exc:
            typer.echo(f"MongoDB is unreachable ({type(exc).__name__}). Nothing was written.")
            raise typer.Exit(code=1) from exc
    else:
        typer.echo("target must be sqlite or mongo")
        raise typer.Exit(code=1)
    summary = run_import(
        text,
        store,
        batch=max(1, batch),
        dry_run=dry_run,
        backup_dir=None if dry_run else backup_dir,
        target=chosen,
    )
    typer.echo(summary.render())


if __name__ == "__main__":
    app()
