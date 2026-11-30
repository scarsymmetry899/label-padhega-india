# Label Padhega India 🟢🔴

**Label padhega India. Model bhi padhega?**  
*A Visual Task Factory for multimodal AI · Innodata AI Hackathon 2026*

Label Padhega India (`lpi`) is a deterministic pipeline that generates synthetic Indian packaged-food labels, GST restaurant bills, and specimen prescriptions from structured specs, renders them with exact bounding boxes, applies controlled visual perturbations, computes ground-truth answers purely from the specs (never from a model), and evaluates multimodal models alongside verified real-label anchors from Open Food Facts.

## Quickstart

```bash
cp .env.example .env
# Add LPI_CONTACT_EMAIL (required for Open Food Facts API calls) and optional model keys

make setup      # uv sync, playwright chromium, self-hosted OFL fonts
make test       # run pytest + coverage
make lint       # ruff + mypy --strict
```

On Windows PowerShell (without GNU `make`):

```powershell
uv sync --all-extras
uv run playwright install chromium
uv run python scripts/fetch_fonts.py
uv run lpi render-font-torture --out reports/font_torture.png
uv run pytest -q --cov=lpi
```

## Project Structure

- `lpi/schemas/` — Strict Pydantic v2 data models (`LabelSpec`, `BillSpec`, `RxSpec`, `Task`, `Manifest`, `ModelResult`, `ScoreRecord`)
- `lpi/ingest/` — Open Food Facts real-label ingestion & provenance verification (P1)
- `lpi/generate/` — Seeded parametric spec samplers (P2)
- `lpi/render/` — Jinja2 HTML/CSS templates + Playwright Chromium renderer + self-hosted fonts (P0/P2)
- `lpi/perturb/` — Deterministic image perturbations & bbox transforms (P3)
- `lpi/questions/` — Multi-category question templates (P4)
- `lpi/validate/` — Model-free answer oracle & consistency checks (P4)
- `lpi/diversity/` — Deduplication & coverage metrics (P5)
- `lpi/evalh/` — Model adapters, runner, scorer & failure analysis (P6)
- `lpi/package/` — Deterministic task package builder (P7)
- `web/` — FastAPI + Jinja + HTMX demo UI (P8)

## Data Licences & Attribution

Contains data from Open Food Facts (ODbL); images CC BY-SA, © Open Food Facts contributors. See [data/licences/ATTRIBUTION.md](data/licences/ATTRIBUTION.md).
