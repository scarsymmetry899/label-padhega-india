# Hack2skill Submission Brief (Draft for Abhi to Paste)

> **Reminder:** Abhi reviews, flips the repo public, uploads the video & deck PDF (`<= 5 MB`), and submits manually on Hack2skill before **Sun 6 Dec 2026, 11:55 PM IST** (target ~8 PM IST).

- **Challenge Selection:** `Visual Task Factory`

- **Prototype Brief (138 words, limit <= 150):**
  **Label Padhega India** is a deterministic Visual Task Factory that generates, perturbs, and validates multimodal AI benchmarks on Indian packaged-food labels, GST restaurant bills, and specimen prescriptions—anchored with verified real Indian labels from Open Food Facts (`ODbL` / `CC BY-SA`). Instead of relying on expensive manual transcription or LLM-judged answers, our pipeline samples category-calibrated specs, renders `10` HTML/CSS layouts (English, Hindi, Telugu) via Playwright with pixel-exact DOM bounding boxes, applies `10` geometric/photometric perturbations (glare, crumple, rotation, perspective, sticker occlusion), and computes every ground-truth answer directly from the specs using a pure-Python oracle (`1,000` tasks validated with `0` disputes). When occlusion hides a required field, the task flips deliberately to `NOT_VISIBLE` to catch hallucinations. Ships with a `351`-task `lpi-sample-v1` package (`19.88 MB`), `lpi score` CLI, async eval harness, and 6-screen FastAPI Demo UI.

- **Tech Stack (One Line):**
  `Python 3.12, uv, Pydantic v2, Typer, Playwright + Jinja2 (OFL Indic fonts), OpenCV + Pillow, PyArrow, RapidOCR, imagehash + RapidFuzz, async httpx + diskcache, FastAPI, pytest + Hypothesis, ruff, mypy --strict, GitHub Actions`

- **GitHub URL:** `<PASTE PUBLIC GITHUB REPO URL HERE>`

- **Demo Video Link:** `<PASTE UNLISTED YOUTUBE / VIDEO LINK HERE>`

- **PDF Deck Filename:** `<EXPORTED OFFICIAL TEMPLATE PDF <= 5 MB>`
