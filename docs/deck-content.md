# Deck Content — Label Padhega India (Innodata AI Hackathon 2026)

> Maps slide-by-slide onto the official Innodata template (`https://docs.google.com/presentation/d/1fXZJ86GvJ-UnR4C7CkeWoTnzNqC7-gznV7efty8Su50/edit`).
> Style per [DESIGN.md](../DESIGN.md) §10: `--rasoi` (`#FFF8E7`) paper backgrounds, ruled-line motif, `--ink` (`#14213D`) section dividers, `--haldi` (`#F2B705`) oracle highlights, Baloo 2 big stats, red-pen Kalam callouts. Export PDF `<= 5 MB` (JPEG q≈80, `<= 1600 px`).

---

## Slide 1 — Title Slide
- **Title:** Label Padhega India 🟢🔴
- **Tagline:** *Label padhega India. Model bhi padhega?*
- **Subtitle:** A Visual Task Factory for Multimodal AI · Innodata AI Hackathon 2026 · Abhi Teja
- **Visual:** LPI nutrition-table monogram + side-by-side real Open Food Facts label vs synthetic Hindi/Telugu label.

---

## Slide 2 — Idea Brief (Problem & Solution)
- **Problem:**
  - Real-world Indian food packs are dense, bilingual, crumpled, glossy, and full of regulatory marks (FSSAI, INS codes, ₹ MRP, per-100g vs per-serve).
  - Manual VQA annotation is slow, expensive, and error-prone—and using an LLM to grade another LLM introduces hallucinated "ground truth."
- **Solution:**
  - A **Visual Task Factory** that generates realistic Indian food labels, GST restaurant bills, and specimen prescriptions from structured specs, perturbs them deterministically, and **computes every answer directly from the generator's specs**—anchored with verified Open Food Facts real labels.
- **Hero Visual:** Split comparison: Real OFF `Cookies` label (flagging a real OFF contributor error caught by OCR!) vs crisp synthetic Hindi/Telugu label.

---

## Slide 3 — Opportunity & USP
- **Why Label Padhega India wins:**
  1. **Model-Free Oracle:** 0 LLM-generated answers (`1,000` tasks validated with **`0` oracle disputes**).
  2. **Pixel-Exact Evidence:** Every task carries transformed `[data-field]` bounding boxes (`x, y, w, h, visible`).
  3. **Controlled Robustness Twins:** Clean vs perturbed twins measure exact accuracy drop under glare, crumple, rotation, blur, and occlusion.
  4. **Honest Abstention:** Sticker occlusion flips hidden fields to `NOT_VISIBLE`; missing nutrients test `NOT_ON_LABEL` (catching `"Ratta maara"` hallucinations).
  5. **Verified Real-Label Anchors:** `242` Indian OFF products normalised, `51` OCR-verified (`ODbL` / `CC BY-SA` attributed).

---

## Slide 4 — Key Features (Meaningful Variation)
- **Big Numbers (Baloo 2, 96 px):** **`3`** Families · **`10`** HTML/CSS Layouts · **`8`** Question Categories (`24` templates) · **`10`** Perturbations · **`4`** Difficulty Levels · **`3`** Scripts (EN / HI / TE).
- **Zero Empty Coverage Cells:** `657` deduplicated tasks across all `32` (`8 categories × 4 difficulties`) cells (`reports/diversity.md`).
- **Visual:** `p2_labels_fixed.png` (side-seam 90° rotated Hindi pack, Telugu Tetra Pak, Hindi pouch) + `p2_bills.png` + `p2_rx.png`.

---

## Slide 5 — Process Flow
- **Pipeline:** `Open Food Facts (P1 Stats)` → `Parametric Spec (P2)` → `Playwright Render + BBoxes (P2)` → `Perturb + Visibility Check (P3)` → `Question + Model-Free Oracle (P4)` → `pHash/Fuzz Dedupe (P5)` → `Package <= 25 MB (P7)` → `Async Eval + Merit List (P6/P8)`.
- **Visual:** Screenshot of Factory screen (`ui_factory.png`) with `--haldi` highlight on **5. Oracle (0 disputes)**.

---

## Slide 6 — Architecture & Technologies
- **Stack:** Python `3.12` + `uv`, Pydantic v2 (`extra="forbid"`, `Decimal`), Typer CLI, Jinja2 + Playwright Chromium + self-hosted OFL fonts (HarfBuzz Indic shaping), OpenCV + Pillow, PyArrow HTTP-Range Parquet streaming + RapidOCR, `imagehash` + `rapidfuzz`, async `httpx` + `diskcache`, FastAPI + Jinja2, `pytest` + Hypothesis + `ruff` + `mypy --strict` + GitHub Actions CI (`gitleaks`).
- **Visual:** Clean Mermaid architecture diagram from [architecture.md](architecture.md).

---

## Slide 7 — Deliverables
- **Runnable Source:** Clean clone -> `make all` (`setup`, `generate`, `validate`, `package`, `test`) + `make web`.
- **Committed Sample Package ([packages/lpi-sample-v1/](../packages/lpi-sample-v1/README.md)):** `351` tasks (`300` synthetic + `51` real OFF anchors), `19.88 MB`, SHA-256 `manifest.json`, `specs/`, `validation.log`.
- **External Scorer CLI:** `lpi score --package packages/lpi-sample-v1 --predictions preds.jsonl`.
- **Proof & Reports:** `reports/validation-20261201.log` (`0` oracle failures), `reports/diversity.md`, `reports/leaderboard.md`, `docs/source-audit.md` (`robots.txt`/ToS ethics).

---

## Slide 8 — Results & Insights
- **Baseline Benchmark (`n=50`, `rapidocr-baseline`):**
  - Overall accuracy **`24.0%`** (`Food 26.7%`, `Bill 40.0%`, `Rx 0.0%`).
  - **Robustness Drop:** **`+45.1%`** accuracy gap between clean and perturbed tasks (`0.0%` under `crumple`, `rotation`, `shadow`, `low_res`, `jpeg`; `14.3%` under `glare`).
  - **Abstention F1:** **`15.4%`** (`5` hallucinations / `"Ratta maara"` on unanswerables).
- *(Note for Abhi: if you add API keys in `.env` and run `make eval MODELS=gemini,gpt,claude,qwen LIMIT=100` before exporting PDF, paste the multi-model Merit List table here!)*
- **Visual:** `ui_merit.png` screenshot + `p3_crumple.png` / `p3_occlusion.png` pair.

---

## Slide 9 — Prototype Demo (Wireframes / Live UI)
- **Visual:** 3-panel collage of live UI screenshots:
  1. `ui_exam.png` (Exam Paper filter grid + `"ASLI LABEL"` stamp)
  2. `ui_detail.png` (Task Detail with SVG bbox overlays, Clean/Perturbed slider, and Oracle Derivation)
  3. `ui_proof.png` (Proof Room: `351` packaged tasks, `0` oracle failures, `51` verified OFF anchors)

---

## Slide 10 — Cost & Efficiency + Close
- **Generation Cost:** **`₹0`** (100% local Playwright + OpenCV rendering; zero API calls to generate or validate tasks).
- **Eval Cost Projection (`reports/cost.md`):** `100` tasks dry-run estimates `$0.0155` (`gemini-2.5-flash` / `gpt-4o-mini`), `$0.0179` (`qwen2.5-vl-7b`), `$0.0860` (`claude-3-5-haiku`) — well under the `$10.00` cap.
- **Closing:** *"Label padhega India. Model bhi padhega? — Ground truth, not guess truth."*
- **Footer:** `Label Padhega India · Innodata AI Hackathon 2026 · <GitHub URL>`
