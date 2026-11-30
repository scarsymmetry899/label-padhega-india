# AGENTS.md: Label Padhega India (Innodata AI Hackathon, Visual Task Factory)

> Always-on rules for every Antigravity agent working in this repo. Put this file at the **repo root**.
> If something here conflicts with a chat instruction, ask Abhi before acting.

## 1. Project overview
**Label Padhega India** is a *Visual Task Factory*: a reusable pipeline that **generates synthetic Indian packaged-food labels (plus GST restaurant bills and prescriptions), asks questions about them, and computes the correct answers from the generator's own parameters**. It then scores multimodal models (Gemini, GPT, Claude, open models) against that ground truth. A second lane ingests **real Indian product labels** from open sources (Open Food Facts first) and turns them into verified "real-world anchor" tasks.

- Owner: Abhi Teja (solo entrant). Timezone: IST (UTC+5:30).
- Hard deadline: **Sun 6 Dec 2026, 11:55 PM IST** (hosted on Hack2skill).
- Judging: Working Implementation 25% · Accuracy & Validation 25% · Meaningful Variation 20% · Originality & Engineering 15% · Practical Impact & Clarity 15%.
- The product is the **pipeline**, not a consumer app. The demo UI exists to show the pipeline working.

## 2. Repo structure (keep to this)
```
label-padhega-india/
├── AGENTS.md                 # this file
├── DESIGN.md                 # visual system (UI, deck, label renders)
├── README.md
├── pyproject.toml            # uv-managed, Python 3.12
├── .env.example              # key names only, no values
├── Makefile                  # all commands below
├── lpi/                      # the Python package
│   ├── schemas/              # pydantic v2 models: LabelSpec, BillSpec, RxSpec, Task, Answer, Manifest
│   ├── ingest/               # real-label lane: off_client.py, dump_loader.py, robots.py, cache.py, ocr.py, verify.py
│   ├── generate/             # parametric spec samplers (labels, bills, rx) + difficulty knobs
│   ├── render/               # Jinja2 HTML templates + Playwright screenshotter + fonts/
│   ├── perturb/              # rotation, blur, glare, crumple, low-res, occlusion, JPEG, perspective
│   ├── questions/            # template registry + question generators per family
│   ├── validate/             # answer oracle, normaliser, tolerance, unit conversion, self-consistency checks
│   ├── diversity/            # dedupe (pHash + text hash) and diversity metrics
│   ├── evalh/                # model adapters + runner + scorer + failure analysis
│   ├── package/              # JSONL + images + manifest writer, checksums
│   └── cli.py                # `lpi` Typer CLI
├── web/                      # demo UI (FastAPI + Jinja + HTMX by default)
├── data/
│   ├── raw/                  # cached source responses (gitignored except small samples)
│   ├── real/                 # verified real-label ground truth (committed sample only)
│   └── licences/             # ATTRIBUTION.md + per-source licence notes
├── packages/                 # sample task packages (committed: small, ≤ 25 MB total)
├── reports/                  # validation logs, leaderboard.md/html, failure analysis
├── tests/                    # pytest
├── docs/                     # architecture.md, task-schema.md, deck-content.md, demo-script.md
└── .github/workflows/ci.yml
```

## 3. Commands (all through `make`, which wraps `uv run`)
| Command | What it does |
|---|---|
| `make setup` | `uv sync`, `playwright install chromium`, download Noto fonts into `lpi/render/fonts/` |
| `make ingest-sample` | Pull ≤ 200 Indian products from Open Food Facts (dump or rate-limited API), cache, normalise |
| `make generate N=500 SEED=42` | Sample specs, render, perturb, create questions, validate |
| `make validate` | Re-run the oracle + self-consistency on a package; writes `reports/validation-*.log` |
| `make eval MODELS=gemini,gpt,claude,qwen LIMIT=100` | Run models; writes `reports/leaderboard.*` |
| `make package` | Build `packages/lpi-sample-v1/` (tasks.jsonl, images/, manifest.json, checksums) |
| `make web` | Serve demo at http://localhost:8000 |
| `make test` / `make lint` | pytest (+ coverage) / ruff + mypy |
| `make all` | setup → generate → validate → package → test (no paid model calls) |

Every run must be **deterministic given a seed**. Same seed, same images (byte-equal PNGs aside from metadata), same tasks.

## 4. Coding conventions
- Python 3.12, `uv`, `ruff` (format + lint), `mypy --strict` on `lpi/schemas` and `lpi/validate`.
- pydantic v2 for every data object that crosses a module boundary. No bare dicts in public functions.
- Type hints everywhere. Docstrings on public functions (one line is fine).
- Money is `Decimal` and rounds half-up to 2 dp. Nutrition is `Decimal` with an explicit unit (`g`, `mg`, `kcal`, `kJ`).
- No hidden global state. Randomness only via a `numpy.random.Generator` passed in, seeded from the task id.
- Keep modules small (≈ 300 lines max). One template family per file.
- Logging via `structlog` (JSON lines) into `reports/`. No `print` outside the CLI.
- Frontend follows **DESIGN.md**: tokens, fonts, components. Don't invent new colours.

## 5. Ground-truth rule (non-negotiable)
1. **Never use an LLM or VLM to create, fix, or "check" an answer.** Answers come from:
   - synthetic tasks → the generator's parameters (the spec the image was rendered from), computed by pure Python in `lpi/validate/oracle.py`;
   - real-label tasks → the **verified** structured record in `data/real/` (source field values, human-confirmed where flagged).
2. Models may be used only (a) as the **systems under test** in `evalh/`, and (b) optionally as an *OCR assist* in ingestion, whose output is **never** ground truth until it matches the source's structured data or a human confirms it.
3. Every task stores `answer`, `answer_type`, `tolerance`, `unit`, `derivation` (a human-readable formula such as `sugars_100g × serving_g / 100 × servings`), and `evidence` (bounding boxes of the label regions needed).
4. Every rendered label must pass a **round-trip check**: the text that was rendered (from the DOM) must contain every field the question depends on. If occlusion or a perturbation hides a required field, the task becomes `unanswerable` on purpose, or it gets dropped. Never silently.
5. Unanswerable / adversarial tasks must have the expected answer `"NOT_VISIBLE"` or `"NOT_ON_LABEL"`. These are generated deliberately, never as an accident.

## 6. Data provenance & scraping ethics
- **Preferred source: Open Food Facts (OFF).** Database is ODbL, contents are DbCL, product images are CC BY-SA. Steps:
  - Prefer the bulk **JSONL/Parquet dump** (or the Hugging Face `openfoodfacts/product-database` parquet) filtered to `countries_tags` contains `en:india`.
  - If you use the live API: custom `User-Agent: LabelPadhegaIndia/0.1 (${LPI_CONTACT_EMAIL})` (email read from `.env`), ≤ **10 req/min** for product reads (limit is 15) and ≤ **6 req/min** for search (limit is 10), exponential backoff with jitter on 429/503, and cache every response on disk. Never re-fetch a cached product in the same day.
  - Read-only. **Never write or upload to OFF.**
  - Attribution goes in `data/licences/ATTRIBUTION.md` and the README: "Contains data from Open Food Facts (ODbL); images CC BY-SA, © Open Food Facts contributors." Derived databases we publish stay ODbL (share-alike).
- **Retail sites (BigBasket, Blinkit, Amazon.in, JioMart, Swiggy Instamart, Zepto):** off by default. Before touching any of them: fetch and parse `robots.txt` with `lpi/ingest/robots.py`, read the ToS, and **ask Abhi**. If either disallows automated access, don't scrape. Use manual reference (a person looks at the page) or skip it. No login walls, no CAPTCHA bypass, no API reverse-engineering, no proxy rotation. Store at most a link and the facts (numbers), never their product photos, unless the licence allows it.
- **Brand websites / FSSAI public documents:** fine to read for thresholds and label rules. Cite URL + access date.
- Every real record stores: `source`, `source_url`, `licence`, `retrieved_at` (ISO 8601 with +05:30), `sha256` of the raw payload, `fields_verified` (list), `confidence` (0–1), `verifier` (`source-structured` | `ocr-match` | `human`).
- Records with `confidence < 0.9`, or where OCR and the structured data disagree by more than tolerance, go to `data/real/needs_review.jsonl`. They don't become tasks until a human verifies them.
- No personal data. Prescriptions and bills are **fully synthetic**: fake doctor names, fake clinic, made-up registration numbers clearly marked `DEMO`, no real patient data.

## 7. Testing requirements
- `pytest -q` must pass before every commit to `main`. CI runs lint, mypy, tests, and a 20-task smoke generation.
- Required test groups:
  - `test_schemas.py`: round-trip serialisation, invalid specs rejected.
  - `test_oracle.py`: property-based (Hypothesis) tests for every arithmetic template (servings, %RDA, GST split, CGST = SGST, totals, unit conversions g↔mg, kJ↔kcal with 4.184).
  - `test_normalise.py`: "12.5 g", "12,5g", "12.50 grams", "१२.५ ग्राम" all go to `Decimal("12.5") g`.
  - `test_render_roundtrip.py`: every required field appears in the rendered DOM text and its bbox lies inside the image.
  - `test_perturb.py`: perturbations are deterministic per seed and bboxes transform correctly.
  - `test_unanswerable.py`: occluded fields give `NOT_VISIBLE`.
  - `test_dedupe.py`: duplicates are caught, near-duplicates are measured.
  - `test_ingest_off.py`: uses recorded fixtures (no network in CI), respects the rate limiter, handles missing nutriments.
  - `test_eval_scoring.py`: scoring with mocked model outputs, including malformed JSON.
- Coverage target: ≥ 85% on `lpi/validate`, ≥ 70% overall.
- **No network and no paid APIs in CI.** Model calls are mocked.

## 8. Definition of done per phase
| Phase | Done when |
|---|---|
| P0 Setup | repo + CI green, `make setup` works from clean clone, fonts render Devanagari & Telugu correctly (screenshot artifact) |
| P1 Real-label ingest | ≥ 150 Indian products normalised; ≥ 50 marked verified; provenance fields 100% filled; ATTRIBUTION.md exists |
| P2 Generator + renderer | 3 label layouts + bill + Rx render at 3 difficulty levels; round-trip test green; 30 sample PNGs reviewed by browser agent |
| P3 Perturbations | ≥ 8 perturbations with bbox-correct transforms; severity 0–3; deterministic |
| P4 Questions + oracle | ≥ 12 templates across 8 categories; 0 oracle failures in 1,000 generated tasks; unanswerable rate configurable (default 8%) |
| P5 Diversity | dedupe report + diversity metrics in `reports/diversity.md` |
| P6 Eval harness | ≥ 2 real models run on ≥ 100 tasks (cheap tiers); leaderboard by family × difficulty × perturbation; failure gallery |
| P7 Package | `packages/lpi-sample-v1` ≤ 25 MB, manifest with checksums, validation log |
| P8 Demo UI | browse, filter, run a model, see scored answer + bbox evidence; verified by browser agent with screenshots |
| P9 Docs/deck/video | README, architecture.md, deck-content.md mapped to template, demo-script.md, deck PDF ≤ 5 MB |

## 9. Commit conventions
- Conventional Commits: `feat(render): add Telugu nutrition panel`, `fix(oracle): round GST half-up`, `test:`, `docs:`, `chore:`, `data:` (for committed sample data).
- Small commits, one concern each. Push to `main` only with CI green; use short-lived branches `p<phase>-<topic>`.
- Never rewrite pushed history. Never force-push.
- Tag milestones: `v0.1-p4`, `v1.0-submission`.

## 10. Secrets
- Keys live only in `.env` (gitignored). `.env.example` lists names: `GEMINI_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENROUTER_API_KEY` (or `TOGETHER_API_KEY`/`GROQ_API_KEY` for open models), `LPI_CONTACT_EMAIL`.
- Never print, log, echo, or commit a key. Redact headers in logs. Add `gitleaks` to CI.
- If a key is missing, skip that model with a warning. Don't fail and don't ask for the key in a log.

## 11. What NOT to do
- ❌ **Do not submit anything** to Hack2skill/Innodata, and don't fill any form there. Abhi submits.
- ❌ Do not make the GitHub repo public, rename it, or delete it without Abhi saying so (he'll flip it public before submission).
- ❌ No paid API usage beyond the **budget cap of US$10 total** without asking. Use cheap/flash tiers and `LIMIT`. Log the estimated cost per eval run in `reports/cost.md`.
- ❌ No scraping of sites whose robots.txt/ToS disallow it; no logins, CAPTCHAs, or paywalls.
- ❌ No model-made answers (see §5). No "the model agreed, so it's correct."
- ❌ No real patient data, real doctor names, or real prescription images.
- ❌ No health claims beyond the stated rule thresholds. The UI says "label literacy", not "medical advice".
- ❌ Don't add heavy dependencies (Torch, etc.) unless a phase truly needs them. OCR assist is optional.
- ❌ Don't delete user files or `data/raw` caches.

## 12. How to report progress
At the end of each phase, produce an **Artifact/Walkthrough** with:
1. What was built (files touched), with a 3–5 bullet summary.
2. Commands run and results (test counts, task counts, oracle failures = 0?).
3. Screenshots (renders, UI) from the browser agent.
4. Numbers: tasks generated, % unanswerable, diversity score, model accuracies.
5. Risks / open questions for Abhi, and the exact next step.
Then **stop and wait for Abhi's "go"** before the next phase, unless he said "continue through Pn".
Keep `docs/PROGRESS.md` updated with a dated line per phase (IST).
