# Label Padhega India

> *"Label padhega India, toh healthy khayega India."*

A FoodPharmer-inspired **Consumer Food-Label Scanner, Ingredient Decoder & Indian Packaged-Food Database** powered by deterministic **FSSAI / WHO / ICMR-NIN** health thresholds.

---

## Core Features

1. **Discover DB (`/`):** Search and filter **482+ real Indian packaged foods** (from Open Food Facts India) by **Kid-Safe Only**, **No Palm Oil**, **Low Sugar (<= 5 g/100g)**, **Zero Red INS Additives**, **Healthy Choices**, or **Watch-Out / Limit**, with Health Grades `A–E` and `0–100` scores.
2. **Product Health Report Card (`/product/{barcode}`):** Shows plain-English verdicts, sugar in **teaspoons** and % of adult (`25 g`) / child (`20 g`) WHO daily limits, nutrition traffic lights, Top-3 dominant ingredients, decoded INS additives, and **Healthier Alternatives** + real-food kitchen swaps.
3. **Scan Any Label (`/scan`):** Upload a packet nutrition/ingredients photo (local `RapidOCR` offline by default, or **Gemini 2.5 Flash Vision** when `GEMINI_API_KEY` is configured) or paste ingredient text to score any product on the spot and optionally save it to the catalog.
4. **Compare Products (`/compare`):** Side-by-side Cart Check battle across sugar teaspoons, Palm Oil, Maida, NOVA processing group, red additives, and kid safety.
5. **INS Additive Wiki (`/additives`):** Searchable Codex Alimentarius / FSSAI INS & E-number encyclopedia linked to live catalog usage counts.
6. **Contribute & Sources (`/contribute`):** Manual product submission, CSV batch upload, catalog pulse stats, and ethical sourcing transparency (`robots.txt` / ToS).

---

## Quick Start (Local)

```bash
uv venv --python 3.12
uv sync --all-extras
.venv\Scripts\python.exe -m uvicorn web.app:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000** in your browser.

### Optional AI Vision Key (`.env`)

1. Copy `.env.example` to `.env` in the repository root.
2. Add your Google Gemini API key:
   ```env
   GEMINI_API_KEY=your_gemini_api_key_here
   ```
3. Restart `uvicorn` (or set `GEMINI_API_KEY` in Vercel Project Environment Variables for cloud photo scanning). All health scores, sugar teaspoons, and additive risk ratings remain **100% deterministic rule-based Python**.

---

## Data Provenance & Attribution

- **Open Food Facts (`en:india`):** ODbL 1.0 database, DbCL 1.0 contents, CC BY-SA images.
- **Thresholds & Registries:** WHO Free Sugars & Sodium guidelines, ICMR-NIN Dietary Guidelines for Indians, Codex Alimentarius CXG 36-1989 / FSSAI Food Additives Regulations.
