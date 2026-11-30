# ANTIGRAVITY MASTER PROMPT: Label Padhega India (Innodata AI Hackathon · Visual Task Factory)

> **How to use:** open the empty repo folder in Antigravity, make sure `AGENTS.md` and `DESIGN.md` are at the repo root, switch the agent to **Planning mode**, and paste everything below the line. Then run it one phase at a time. The agent stops after each phase and waits for your "go".

---

## ROLE
You are the lead engineer building **Label Padhega India**, a **Visual Task Factory** for the Innodata AI Hackathon (India, Hack2skill). Follow `AGENTS.md` (rules) and `DESIGN.md` (visuals) at all times. Work in **phases P0–P9**, and at the end of each phase produce a **Walkthrough artifact** (see AGENTS.md §12) and **stop for my approval**.

**You must NOT submit anything to Hack2skill/Innodata, fill any form there, make the repo public, or spend more than US$10 on model APIs. I (Abhi) do all of that.**

## THE CHALLENGE (what judges want)
Build a reusable pipeline that **generates visual tasks for evaluating frontier multimodal models**, with **automatically validated ground truth**, controllable difficulty, and meaningful variation. Deliverables: runnable source, sample task packages, validation logs, technical docs, prototype demo. Submission (done by me) = challenge selection, prototype brief, tech stack, public GitHub link, demo video link, PDF deck (official template, ≤ 5 MB).

**Judging, which drives every decision:**
| Criterion | Weight | How we win it |
|---|---|---|
| Working Implementation | 25% | `make all` works from a clean clone; live demo UI; CI green; real model runs |
| Accuracy & Validation | 25% | Answers computed from specs (oracle), never by models; round-trip DOM checks; property-based tests; 0 oracle disputes; verified real-label lane with provenance |
| Meaningful Variation | 20% | 3 task families × ≥ 6 label layouts × 8 question categories × ≥ 8 perturbations × 3 languages × 4 difficulty levels; dedupe + diversity metrics prove it |
| Originality & Engineering | 15% | Indian-label domain (FSSAI, INS codes, ₹ MRP, GST, Hindi/Telugu); bbox evidence per task; unanswerable/adversarial tasks; clean architecture |
| Practical Impact & Clarity | 15% | Real failure insights (e.g., "glare drops accuracy by X pts"); usable packages for model builders; label-literacy story for 1.4 B people; crisp README/deck/video |

## THE IDEA IN ONE PARAGRAPH
Indians are increasingly reading food labels (sugar, additives, sodium) before they buy. Indian packs are dense, bilingual, glossy, crumpled, and full of regulatory marks (FSSAI licence, veg/non-veg dot, INS additive codes, MRP incl. taxes, per-100 g vs per-serve tables). That makes them a great *hard, real-world* benchmark for multimodal AI. We **generate** realistic synthetic Indian labels (plus restaurant GST bills and prescriptions as secondary families) from parameters, ask questions whose answers we **compute from those parameters**, perturb images to control difficulty, and also anchor the benchmark with **real Indian labels** from open data. We then score Gemini, GPT, Claude and open models and report exactly where they break.

## RECOMMENDED STACK (use unless you justify a change in the P0 plan)
- **Python 3.12 + uv**, **pydantic v2** schemas, **Typer** CLI, **structlog**.
- **Rendering:** **Jinja2 HTML/CSS templates → Playwright (Chromium) screenshots** (great Indic shaping via HarfBuzz; exact bboxes from `element.bounding_box()`). Fonts: Noto Sans Devanagari/Telugu, Baloo 2, Liberation Sans, Roboto Condensed, etc., self-hosted.
- **Perturbations:** **Pillow + OpenCV + albumentations** (rotation, perspective, Gaussian/motion blur, glare/specular blob, crumple via mesh warp + shading, low-res down/up-scale, JPEG artefacts, occlusion with thumb/price-sticker sprite, shadow). Bboxes transformed with the same matrix.
- **Real labels:** Open Food Facts dump (JSONL/Parquet; the Hugging Face `openfoodfacts/product-database` works too) filtered to `en:india`; API v2 search / v3 product reads only for top-ups; `httpx` + `tenacity` + `requests-cache`/diskcache; optional OCR via **PaddleOCR** or **Tesseract (hin, tel, eng)** *only for cross-checking*.
- **Dedupe/diversity:** `imagehash` (pHash), `rapidfuzz` for question text, simple embeddings optional (skip if time-poor).
- **Eval harness:** thin adapters: `google-genai` (Gemini), `openai`, `anthropic`, and **OpenRouter** (OpenAI-compatible) for open models (Qwen2.5-VL / Llama-3.2-Vision / Gemma 3). Async with concurrency limits, response caching, cost logging.
- **Demo UI:** **FastAPI + Jinja + HTMX + Alpine.js**, styled per DESIGN.md (zero JS build step). Optional extra: Streamlit for a quick internal viewer. Deploy to Render/Railway/HF Spaces only if I approve (free tier).
- **Quality:** pytest + Hypothesis + pytest-cov, ruff, mypy, gitleaks; **GitHub Actions** CI (lint → type → test → smoke-generate 20 tasks; Playwright cached).
- **Docs/deck:** Markdown in `docs/`; deck content in `docs/deck-content.md` mapped to the official template; charts exported as PNG from matplotlib, styled with DESIGN.md colours.

## ANTIGRAVITY WORKING STYLE
- Use **Planning mode** for each phase: write an Implementation Plan artifact first, then execute. Keep tasks small (≤ ~45 min each).
- Produce **artifacts**: plan, task list, walkthrough with screenshots and test output at each phase end.
- Use the **browser agent** to (a) visually check rendered labels for Indic shaping, overflow, and realism, (b) click through the demo UI, and (c) screenshot for the walkthrough.
- Use the terminal for `make` targets. Paste exact pass/fail counts in walkthroughs.
- Don't run long or paid jobs without asking. Use `LIMIT=` flags.
- If a step is blocked (rate limit, missing key, site disallows scraping), log it in `docs/PROGRESS.md`, choose the documented fallback, and continue.
- Commit after each green sub-step (Conventional Commits). Never force-push.

---

## PHASES

### P0: Repo setup (target: Tue 1 Dec)
1. Scaffold the structure in AGENTS.md §2: `pyproject.toml` (uv), `Makefile`, `.env.example`, `.gitignore` (data/raw, .env, `__pycache__`, large packages), `LICENSE` (MIT for code; data under ODbL/CC BY-SA noted separately), `README.md` skeleton, `docs/PROGRESS.md`.
2. `make setup`: uv sync, `playwright install chromium`, font download script with SHA checks.
3. GitHub Actions `ci.yml`: ruff, mypy, pytest, smoke generation; cache uv + Playwright.
4. A "font torture" render: one HTML page with English, Hindi (क्ष, श्र, ज्ञ, ड़), Telugu (చక్కెర, ఉప్పు, కొవ్వు) and ₹ symbol → PNG artifact. Verify it with the browser agent.
5. Schemas in `lpi/schemas/`:
   - `LabelSpec` (brand, product_name, category, pack_shape, layout_id, colours, fonts, lang_mode, fssai_lic_no, veg_mark, net_qty_g/ml, serving_size_g, servings_per_pack, mrp_inr, mfd_date, best_before, batch_no, manufacturer, ingredients[ {name, pct?, ins_codes[]} ], allergens[], nutrition{ per_100g{energy_kcal, protein_g, carbs_g, total_sugars_g, added_sugars_g, total_fat_g, sat_fat_g, trans_fat_g, cholesterol_mg, sodium_mg}, per_serve{…}, rda_pct{…} }, claims[]),
   - `BillSpec` (restaurant, gstin, items[{name, qty, rate}], service_charge_pct?, discount?, cgst 2.5, sgst 2.5, round_off, total),
   - `RxSpec` (clinic, doctor DEMO, patient pseudonym, age, date, meds[{name, strength, dose_pattern "1-0-1", food_relation, days}], advice, follow_up_date),
   - `Task` (id, family, image_path, image_sha256, question, question_lang, category, template_id, difficulty, perturbations[{name, severity, params}], answer, answer_type [number|text|bool|choice|list|unanswerable], unit, tolerance, derivation, evidence_bboxes[{field, x,y,w,h}], source {synthetic|real, provenance}, seed, version),
   - `Manifest`, `ModelResult`, `Score`.

**Done when:** CI green, font torture PNG looks right, schemas tested.

### P1: Real-label ingestion (target: Tue 1 – Wed 2 Dec)
Goal: a **verified set of real Indian product labels** for anchor tasks and to calibrate synthetic distributions (realistic ranges for sugar, sodium, serving sizes, common INS codes).

1. **Open Food Facts first** (open licence):
   - Preferred: download the JSONL/Parquet dump once (or stream the HF parquet), filter `countries_tags ∋ en:india`, keep products with `nutriments` (per 100 g) and `ingredients_text` / `additives_tags`. Store a slim Parquet in `data/raw/off_india.parquet` (gitignored) + a **200-row committed sample**.
   - Top-ups by API: `GET https://world.openfoodfacts.org/api/v2/search?countries_tags_en=india&fields=code,product_name,brands,nutriments,ingredients_text,additives_tags,allergens_tags,serving_size,image_nutrition_url,image_ingredients_url,image_front_url,last_modified_t&page_size=100` and `GET /api/v3/product/{barcode}` for single items. **Custom User-Agent** `LabelPadhegaIndia/0.1 (<LPI_CONTACT_EMAIL>)`. Rate-limit **≤ 10 product reads/min and ≤ 6 searches/min** (the published limits are 15 and 10). Backoff on 429/503. Cache everything. Read-only.
   - Download **nutrition/ingredient panel images** only for a curated subset (≤ 150), at modest resolution, with **CC BY-SA attribution** recorded per image (product URL + image URL + contributor credit where available).
2. **Normalise:** units (g/mg/kcal/kJ), sodium↔salt (salt = sodium × 2.5), per-serve derivation where serving size exists, INS code extraction (`en:e322` → INS 322), allergen mapping.
3. **Verify (human-verifiable ground truth):**
   - Optional OCR (Tesseract `eng+hin+tel` or PaddleOCR) on the nutrition panel image → parse table → compare with OFF structured values. Within tolerance (±2% or ±0.1 unit) → `verifier=ocr-match`, confidence ≥ 0.9.
   - Disagreement or missing → `needs_review.jsonl`. Build a tiny **review page** in the demo UI (`/review`) showing the image beside the fields with ✔/✖ buttons that write `verifier=human`. I'll verify ~50 myself.
   - **Only verified fields become answers.** Questions on real labels only touch verified fields.
4. **Other sources (BigBasket, Blinkit, Amazon.in, JioMart, Zepto, Instamart):** do **not** scrape by default. Write `lpi/ingest/robots.py` that fetches robots.txt and reports allowed/disallowed paths for a URL; produce `docs/source-audit.md` summarising robots.txt + ToS for each site (fetch the policy pages once, by hand, no crawling). If everything disallows, the real lane stays OFF-only. Say so in README as an ethics feature. If a site explicitly allows it, ask me before any collection, and even then store facts + URL only, never their images.
5. Write `data/licences/ATTRIBUTION.md` (ODbL/DbCL/CC BY-SA text links + per-image credits) and a **provenance record** on every real item: `source, source_url, licence, retrieved_at (+05:30), sha256, fields_verified, confidence, verifier`.
6. Emit `reports/real_label_stats.md`: count, categories, value distributions (these feed the synthetic samplers' ranges).

**Done when:** ≥ 150 normalised, ≥ 50 verified, provenance 100%, tests with recorded fixtures (no network in CI).

### P2: Synthetic generator & renderer (target: Wed 2 – Thu 3 Dec)
1. **Spec samplers** (`lpi/generate/`), seeded:
   - Category-aware ranges from P1 stats (chips: sodium 500–1200 mg/100 g; biscuits: sugar 15–35 g/100 g; juices per 100 ml; namkeen; noodles; chocolate; breakfast cereal; ghee; masala).
   - **Internal consistency:** energy ≈ 4·protein + 4·carbs + 9·fat (±8%), sugars ≤ carbs, sat fat ≤ total fat, per-serve = per-100g × serve/100, %RDA from a configurable reference (FSSAI/ICMR-NIN 2,000 kcal adult, sourced in config). Inconsistent specs are rejected unless the task is an intentional "spot the inconsistency" adversarial item.
   - Ingredient lists from a curated vocabulary (wheat flour (atta), edible vegetable oil (palmolein), sugar, iodised salt, spices & condiments…) with **INS codes** from a curated table (`lpi/generate/ins_codes.csv`: code, name, class e.g. emulsifier/preservative/colour/flavour enhancer). Cite the source in the CSV header.
   - FSSAI licence no. (14 digits, synthetic, starts with 1/2), veg/non-veg mark, MRP (₹, ending .00), net qty, dates (mfd within last 90 days; best-before as date or "X months from manufacture"), batch, fictional brand names (DESIGN.md §9), fake 1800 numbers, synthetic addresses.
   - **Bills:** 2–12 items from a restaurant menu pool (biryani, paneer tikka, lassi, filter coffee…), qty, rate, optional service charge (flag it as optional), CGST 2.5% + SGST 2.5% on the taxable value, round-off to nearest rupee, synthetic GSTIN with valid format + checksum.
   - **Prescriptions:** DEMO doctor/clinic, 1–5 meds from a common-OTC/generic list with strength, `1-0-1` patterns, before/after food, days, follow-up date. Watermark "SPECIMEN". Keep it clearly synthetic and educational.
2. **Templates** (`lpi/render/templates/`): ≥ 6 label layouts (vertical table, horizontal strip, two-column, side-seam rotated, Tetra side panel, tiny back-of-pouch), 2 bill layouts (58 mm/80 mm thermal), 2 Rx layouts (letterhead, pad). CSS variables for colours/fonts per DESIGN.md §9. Language modes: EN, EN+HI headings, EN+TE headings, HI-heavy.
3. **Renderer:** Playwright renders HTML at a seeded viewport/DPR. It extracts **bbox for every field** via `data-field` attributes and the **rendered text** (`innerText`) for round-trip checks. Saves PNG + `render.json` (bboxes, DOM text, fonts used).
4. **Difficulty knobs** (each task gets a level 1–4): font size, table density, number of distractor fields (both per-100g and per-serve shown), bilingual mixing, layout rotation, decimal precision, units mixing (kJ + kcal, mg sodium vs g salt), and perturbation severity.

**Done when:** 30 sample renders across families/levels reviewed via the browser agent (artifact gallery), round-trip test green.

### P3: Perturbations (target: Thu 3 Dec)
Implement in `lpi/perturb/` with severity 0–3 and deterministic params: **rotation (±3°–±25°), perspective warp, Gaussian/motion blur, glare (specular ellipse + bloom), crumple (mesh warp + crease shading), low-res (down to 0.35× then up), JPEG q 15–60, occlusion (thumb / price sticker / torn corner; can hide a target field → unanswerable), shadow gradient, colour cast (tube-light green / warm bulb)**. All bboxes are transformed with the same geometry. Per perturbation, record whether each required field is still **legible** (a visibility heuristic: bbox area left after occlusion, plus a blur/contrast metric). Otherwise mark the task unanswerable.

**Done when:** ≥ 8 perturbations, bbox transform tests pass, before/after gallery artifact.

### P4: Question generator + answer oracle (target: Thu 3 – Fri 4 Dec)
Template registry (`lpi/questions/templates.yaml` + Python), ≥ 12 templates across **8 categories**:
1. **Lookup:** "How much total sugar per 100 g?" / "What is the MRP?" / "What's the FSSAI licence number?"
2. **Arithmetic:** "Sugar in the whole pack?" (= per100 × net_qty/100); "Sugar if you eat 2 servings?"; "Energy in kJ?" (×4.184); "Bill: CGST amount?"; "Total after round-off?"; "Rx: tablets needed for the full course?" (dose pattern sum × days).
3. **Comparison (two images):** "Which of these two biscuits has less sodium per 100 g?" ("A"/"B"/"equal").
4. **Threshold / health-rule judgment:** "Is this product 'high in sugar' by rule X?" Rules live in `lpi/validate/rules.yaml` with **citations and access dates**. Defaults: the UK FSA front-of-pack "high" thresholds (sugars > 22.5 g/100 g, fat > 17.5 g, sat fat > 5 g, salt > 1.5 g/100 g) and WHO guidance; plus FSSAI/WHO-SEARO nutrient-profile thresholds **only after you verify and cite the current official document** (if unclear, mark that rule `status: draft` and exclude it from scoring).
5. **Additive identification:** "Which INS code is the emulsifier?" / "Does it contain a flavour enhancer (INS 627/631/635)?" / "List all INS codes."
6. **Counting:** "How many ingredients are listed?" / "How many items on the bill?" / "How many medicines are prescribed after food?"
7. **Multilingual:** question in Hindi or Telugu ("प्रति 100 ग्राम में कितनी चीनी है?", "100 గ్రాములకు ఎంత చక్కెర?"); answer language-agnostic (number+unit). Also a reading-only Hindi field ("What does the Hindi heading say for 'Total Fat'?" with an exact string match).
8. **Adversarial / unanswerable:** asks for a field that's absent ("What is the vitamin D content?" → `NOT_ON_LABEL`), occluded (→ `NOT_VISIBLE`), or a misleading prefix ("This sugar-free biscuit has how much sugar?" when the label shows 18 g → the answer is 18 g, and a claim-vs-fact check). Default 8% of tasks.

**Oracle (`lpi/validate/oracle.py`)**: pure functions `answer = f(spec)` per template, returning answer, unit, tolerance and a derivation string. **No model calls.** Rules:
- Numeric: normalise ("12,5 g", "12.50 grams", Devanagari/Telugu digits, "₹1,234.00"), unit conversion (g↔mg, kcal↔kJ, sodium↔salt), tolerance = max(0.05 abs, 1% rel) unless the template says otherwise; money exact to ₹0.01 or ₹1 after round-off.
- Text: casefold, strip punctuation, alias tables (e.g., "INS 322" = "E322" = "lecithin").
- Lists: set match (precision/recall reported; strict = exact set).
- Bool/choice: exact.
- Unanswerable: exact token, with synonyms accepted ("not visible", "can't see", "नहीं दिखा").
**Self-consistency checks** per task: required fields are in the DOM text and visible after perturbation; answer recomputed twice from a fresh spec load; derivation evaluates to the answer.

**Done when:** 1,000 tasks generated with **0 oracle failures**, Hypothesis tests green, `reports/validation-<date>.log` written.

### P5: Dedupe & diversity (target: Fri 4 Dec)
- Exact dedupe by spec hash + question text; near-dupe by pHash (Hamming ≤ 6) + question fuzzy ratio ≥ 92 → drop.
- Diversity report `reports/diversity.md`: counts and entropy across family, layout, category, template, language, difficulty, perturbation; numeric answer distribution; % unanswerable; pairwise pHash distance histogram; coverage matrix (category × difficulty) with no empty cells.

### P6: Model evaluation harness (target: Fri 4 – Sat 5 Dec)
- Adapters with one interface `answer(image(s), question) -> {raw, parsed, latency_ms, tokens, cost_usd}`. The prompt asks for strict JSON `{"answer": ..., "unit": ..., "confidence": 0-1}` with "say NOT_VISIBLE or NOT_ON_LABEL if you can't read it or it's absent."
- Models (only those whose keys exist in `.env`): a cheap Gemini Flash-tier, a cheap GPT mini-tier, a Claude Haiku/Sonnet-tier, plus one open VLM via OpenRouter. Use the model IDs that are current at build time; list them in `configs/models.yaml`.
- Runner: async, concurrency 4, retry with backoff, disk cache keyed by (model, task_id, prompt_hash). `--limit`, `--dry-run` (cost estimate). Hard stop at a budget cap (default $10 total; **ask me** before exceeding it).
- Scoring: per-task correct/within-tolerance/wrong/abstain-correct/hallucinated; aggregates by **family × difficulty × perturbation × category × language**; **robustness drop** (clean vs perturbed twin of the same spec, which is a great "meaningful variation" signal); abstention precision/recall; calibration (confidence vs accuracy).
- Failure analysis: a confusion table for choice tasks, top error types (unit confusion, per-100g vs per-serve mix-up, digit misread, Hindi misread, INS hallucination), and a **failure gallery** (images + wrong answers) in `reports/failures.html`.
- Leaderboard `reports/leaderboard.md` + `.html` + `leaderboard.json`. Rule-based "remarks" (no LLM) per DESIGN.md §5.

### P7: Task packages & logs (target: Sat 5 Dec)
`packages/lpi-sample-v1/`:
- `tasks.jsonl` (one Task per line), `images/` (PNG/JPEG), `specs/` (the source specs, so anyone can re-verify), `manifest.json` (version, seed, generator git SHA, counts, schema version, licence notes, sha256 per file), `README.md` (how to load and score), `validation.log`.
- Sizes: ~300 synthetic tasks + ~50 real-label tasks committed (≤ 25 MB). Provide `make generate N=5000` for the full set.
- `lpi score --package ... --predictions preds.jsonl` CLI so others can score their own model. This is the "reusable pipeline" proof.

### P8: Demo web UI (target: Sat 5 Dec)
FastAPI + Jinja + HTMX, styled exactly per DESIGN.md:
- **Factory:** pipeline diagram, "Paper banao" (generate 20 with seed), live progress.
- **Exam Paper:** task grid with filters (family, difficulty, perturbation, category, language, real/synthetic).
- **Task detail:** label viewer with bbox layers, before/after perturbation slider, question, **ground truth + derivation**, provenance pill for real labels, "Run model" dropdown (uses cached results by default; a live call only if the key exists and I click), score chip.
- **Merit List:** leaderboard + heatmap.
- **Proof room:** validation stats, test summary, dedupe/diversity charts, provenance table.
- `/review` page for human verification of real labels.
- Verify every screen with the **browser agent**; attach screenshots to the walkthrough. Lighthouse accessibility ≥ 90.

### P9: Docs, deck content, demo script (target: Sat 5 – Sun 6 Dec)
1. **README.md**: one-line pitch, GIF, quickstart (`git clone → make setup → make all → make web`), architecture diagram (Mermaid), task schema, how validation works, results table, how to add a template, data licences & attribution, ethics (robots/ToS audit, synthetic Rx/bills), limitations, roadmap.
2. `docs/architecture.md` (component diagram + data flow), `docs/task-schema.md`, `docs/validation.md` (oracle rules, tolerances, tests), `docs/source-audit.md`.
3. **`docs/deck-content.md`**: slide-by-slide text + which chart/screenshot goes where, mapped to the **official template** (https://docs.google.com/presentation/d/1fXZJ86GvJ-UnR4C7CkeWoTnzNqC7-gznV7efty8Su50/edit). Sections:
   - **Idea brief**: problem (labels are hard for AI; manual eval sets are expensive and unverifiable), solution (generated tasks with computed answers).
   - **Opportunity & USP**: model-free oracle, bbox evidence, Indian regulatory realism, multilingual, real-label anchors with licences, robustness twins.
   - **Features**: families, categories, perturbations, difficulty, packages, eval harness, UI.
   - **Process flow**: Source → Spec → Render → Perturb → Ask → Oracle → Validate → Dedupe → Package → Evaluate → Report.
   - **Architecture**: module diagram.
   - **Technologies**: the stack above.
   - **Deliverables**: runnable source (GitHub), sample task packages, validation logs, tech docs, prototype demo (UI + video).
   - **Results**: leaderboard + 3 sharp insights.
   - **Wireframes (optional)**: UI screenshots.
   - **Cost (optional)**: generation cost ≈ ₹0 (local rendering; X tasks/min on a laptop); eval cost per 1,000 tasks per model from `reports/cost.md`.
   - Close with the tagline + links.
   The deck PDF is **≤ 5 MB**: compress images, subset fonts. I'll paste the content into the template myself unless I ask you to build a `.pptx`.
4. **`docs/demo-script.md`**: a 3-minute script following the DESIGN.md §11 storyboard, with exact clicks, timings and VO lines; plus a 60-second fallback cut.
5. **`docs/submission-brief.md`**: draft text for the form fields (I paste it in):
   - Challenge selection: *Visual Task Factory*
   - Prototype brief (≤ 150 words)
   - Tech stack (one line)
   - GitHub URL (placeholder until I make it public)
   - Demo video link (placeholder)
   - PDF deck (filename)

---

## DAY-BY-DAY PLAN (IST)
| Day | Focus | End-of-day checkpoint |
|---|---|---|
| **Tue 1 Dec** | P0 setup + schemas; start P1 (OFF dump download, filter India) | CI green; font torture PNG; 200-row OFF sample committed |
| **Wed 2 Dec** | P1 finish (normalise, OCR cross-check, review page stub, attribution); P2 samplers. **Attend the Innodata AMA (time on the Hack2skill dashboard)**: note any rule clarifications in `docs/PROGRESS.md` and adjust the plan | ≥ 50 verified real labels; first synthetic renders |
| **Thu 3 Dec** | P2 templates (6 label + 2 bill + 2 Rx) + P3 perturbations | 30-render gallery; perturbation gallery; round-trip tests green |
| **Fri 4 Dec** | P4 questions + oracle (1,000 tasks, 0 failures); P5 dedupe/diversity; start P6 adapters (dry-run) | validation log + diversity report |
| **Sat 5 Dec** | P6 real model runs (≤ $10); P7 package; P8 demo UI; browser-agent QA | leaderboard + failure gallery + working UI |
| **Sun 6 Dec** | P9 README/docs/deck content/demo script; I record the video, export the PDF (≤ 5 MB), make the repo public, and **submit by ~8 PM IST** (hard cutoff **11:55 PM IST**) | Submission checklist all ✅ |

Buffer rule: if behind on Fri night, cut scope in this order: Telugu full panels → Rx family → open-model adapter → crumple perturbation. **Never cut** the oracle, tests, packages, or README.

## SUBMISSION CHECKLIST (agent prepares, **Abhi submits**)
- [ ] Challenge selected: **Visual Task Factory**
- [ ] Prototype brief text ready (`docs/submission-brief.md`)
- [ ] Tech stack line ready
- [ ] GitHub repo **public** (Abhi flips), README complete, CI badge green, licence + ATTRIBUTION present, no secrets (gitleaks clean)
- [ ] `make all` verified from a fresh clone (agent runs this in a temp dir and pastes the output)
- [ ] Sample task package + validation logs + leaderboard committed
- [ ] Demo video uploaded (unlisted YouTube is fine) and link in README
- [ ] Deck PDF from the official template, **≤ 5 MB**, links clickable
- [ ] Final walkthrough artifact with screenshots
- [ ] **The agent has NOT submitted anything.** Abhi submits on Hack2skill.

## FINAL INSTRUCTION
Start with **P0 only**. Produce the Implementation Plan artifact (files to create, commands, risks, any stack deviations with reasons), wait for my "go", execute, then present the P0 walkthrough and stop.
