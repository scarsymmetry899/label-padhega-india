# Label Padhega India 🟢🔴

**Label padhega India. Model bhi padhega?**  
*A Visual Task Factory for evaluating multimodal AI on Indian packaged-food labels, GST restaurant bills, and specimen prescriptions · Innodata AI Hackathon 2026*

Label Padhega India (`lpi`) is a deterministic, reusable task-generation and evaluation pipeline. Instead of paying annotators to transcribe cluttered labels—or asking an LLM to grade another LLM—`lpi` samples structured Indian product specs, renders them via Playwright with pixel-exact DOM bounding boxes, applies controlled real-world perturbations (glare, crumple, rotation, perspective, sticker occlusion), computes ground-truth answers purely from the specs, and anchors the benchmark with verified real Indian labels from Open Food Facts.

---

## Quickstart

```bash
git clone <your-repo-url>
cd label-padhega-india
cp .env.example .env            # Add LPI_CONTACT_EMAIL (and optional model API keys)

make setup                      # uv sync + Playwright Chromium + SHA-verified OFL fonts
make all                        # setup -> generate -> validate -> package -> test (no paid calls)
make web                        # serve Demo UI at http://127.0.0.1:8000
```

On Windows PowerShell (without GNU `make`):

```powershell
uv sync --all-extras
uv run python -m playwright install chromium
uv run python scripts/fetch_fonts.py
uv run python -m lpi.cli generate --count 500 --seed 42
uv run python -m lpi.cli validate
uv run python -m lpi.cli package
uv run python -m pytest -q --cov=lpi
uv run python -m uvicorn web.app:app --host 127.0.0.1 --port 8000
```

---

## Architecture

```mermaid
flowchart LR
  OFF["Open Food Facts\n(HF Parquet / API)"] --> ING["Ingest & Normalise\n(lpi/ingest)"]
  ING --> VER["OCR + /review\n(51+ verified)"]
  VER --> STAT["P1 Stats\n(real_label_stats.md)"]
  STAT --> GEN["Spec Samplers\n(lpi/generate)"]
  GEN --> REN["Playwright Renderer\n10 Layouts + BBoxes"]
  REN --> PERT["Perturb Pipeline\n10 Transforms + Occlusion"]
  PERT --> Q["Question Templates\n(24 templates / 8 cats)"]
  GEN --> ORA["Model-Free Oracle\n(lpi/validate/oracle.py)"]
  Q --> ORA
  ORA --> DED["Dedupe & Diversity\n(pHash + RapidFuzz)"]
  DED --> PKG["Package Builder\n(packages/lpi-sample-v1)"]
  PKG --> EVAL["Eval Harness\n(lpi/evalh)"]
  PKG --> UI["Demo UI\n(Exam Paper / Merit List / Proof)"]
```

---

## Key Capabilities & Variation

- **3 Document Families × 10 HTML/CSS Layouts:**
  - `food_label` (6 layouts: `vertical_table`, `horizontal_strip`, `two_column`, `side_seam` 90°-rotated, `tetra_panel`, `tiny_pouch`) across 9 Indian food categories (`chips`, `biscuits`, `juices`, `namkeen`, `noodles`, `chocolate`, `cereal`, `ghee`, `masala`) with 14-digit FSSAI licence, veg/non-veg dots, ₹ MRP, and INS additive codes.
  - `gst_bill` (2 layouts: `thermal_58mm`, `thermal_80mm`) with mod-36 checksum GSTINs, HSN/SAC 996331, CGST 2.5% + SGST 2.5%, optional service charge, and round-off.
  - `prescription` (2 layouts: `letterhead`, `pad`) strictly marked `SPECIMEN, NOT A REAL PRESCRIPTION` and `DEMO-XXXXX` registration numbers.
- **8 Question Categories (24 templates):** `lookup`, `arithmetic`, `comparison` (two-image), `threshold` (cited UK FSA / WHO rules), `additive`, `counting`, `multilingual` (English, Hindi, Telugu), and `unanswerable` (`NOT_VISIBLE` via sticker occlusion / `NOT_ON_LABEL` + misleading-claim tests).
- **10 Deterministic Perturbations (severity 0–3):** `rotation`, `perspective`, `blur`, `glare`, `crumple`, `low_res`, `jpeg`, `occlusion`, `shadow`, and `colour_cast` with exact geometric bounding-box transforms and visibility checks.
- **Model-Free Oracle Validation:** `1,000` generated tasks re-validated against saved spec JSONs with **`0` oracle failures** (`reports/validation-20261201.log`).

---

## Benchmark & Package Summary

- **Committed Sample Package ([packages/lpi-sample-v1/](packages/lpi-sample-v1/README.md)):** `351` tasks (`300` deduplicated synthetic + `51` OCR-verified real Open Food Facts anchors), `19.88 MB` total (`<= 25 MB`), SHA-256 `manifest.json`, and `validation.log` (`0` errors).
- **Diversity ([reports/diversity.md](reports/diversity.md)):** `657/1000` kept after exact + perceptual-hash deduplication; `0` empty `category × difficulty` cells; `10.96%` unanswerable rate.
- **Score Your Own Model:**
  ```bash
  uv run lpi score --package packages/lpi-sample-v1 --predictions preds.jsonl
  ```
- **Current Leaderboard ([reports/leaderboard.md](reports/leaderboard.md)):**
  - `rapidocr-baseline` (local zero-cost baseline, `n=50`): **`24.0%`** overall (`Food 26.7%`, `Bill 40.0%`, `Rx 0.0%`, Robustness Δ `+45.1%`, Abstention F1 `15.4%`).
  - Frontier adapters (`gemini-2.5-flash`, `gpt-4o-mini`, `claude-3-5-haiku`, `qwen2.5-vl-7b`) are wired in [configs/models.yaml](configs/models.yaml) with a `$10` budget guard ([reports/cost.md](reports/cost.md)) and run automatically once API keys are added to `.env`.

---

## Adding a New Template or Rule

1. **Question template:** Add an entry in [lpi/questions/templates.yaml](lpi/questions/templates.yaml) and a pure deterministic handler in [lpi/validate/oracle.py](lpi/validate/oracle.py).
2. **Label layout:** Add a layout branch or CSS variant in [lpi/render/templates/food_label.html.j2](lpi/render/templates/food_label.html.j2) and register its `layout_id` in [lpi/generate/labels.py](lpi/generate/labels.py).
3. **Verify:** Run `pytest -q` and `lpi validate` to confirm `0` oracle and round-trip errors.

---

## Ethics, Licences & Limitations

- **Open Food Facts Attribution:** Contains data from Open Food Facts (Database: ODbL 1.0, Contents: DbCL 1.0); product images CC BY-SA 3.0+, © Open Food Facts contributors. See [data/licences/ATTRIBUTION.md](data/licences/ATTRIBUTION.md).
- **Retail Scraping Ethics:** All retail e-commerce/quick-commerce sites are disabled by default per [docs/source-audit.md](docs/source-audit.md) (`robots.txt` + ToS audit); no CAPTCHA, login, or anti-bot bypass is ever performed.
- **Synthetic Bills & Prescriptions:** Prescriptions use fictional `DEMO-XXXXX` registrations, `Specimen Patient` pseudonyms, and `SPECIMEN, NOT A REAL PRESCRIPTION` watermarks. Health rule questions report threshold checks only (label literacy, never medical advice).
- **Limitations & Roadmap:** Current OCR baseline (`24.0%`) reflects naive regex/OCR fragility on rotated, crumpled, and arithmetic tasks; adding `.env` keys unlocks full VLM Merit List comparison across Gemini, GPT, Claude, and Qwen.

See [docs/architecture.md](docs/architecture.md), [docs/task-schema.md](docs/task-schema.md), [docs/validation.md](docs/validation.md), [docs/deck-content.md](docs/deck-content.md), and [docs/demo-script.md](docs/demo-script.md).
