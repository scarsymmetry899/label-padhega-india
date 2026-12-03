# AGENTS.md: Label Padhega India (Consumer Food-Label Awareness App & Database)

> Always-on rules for every agent working in this repository.
> If something here conflicts with an explicit chat instruction from Abhi, ask Abhi before acting.

## 1. Project overview
**Label Padhega India** (*"Label padhega India, toh healthy khayega India"*) is an Indian packaged-food transparency platform and consumer database inspired by label-literacy movements (e.g. FoodPharmer):

1. **Full-Fledged Indian Product Database:** Aggregates, normalises, and indexes real Indian packaged-food products from Open Food Facts India (`ODbL` / `DbCL`), official Codex Alimentarius / FSSAI INS additive registries, and verified community/user label uploads.
2. **Deterministic Health & Kid-Safety Scorer:** Evaluates every product's nutrition per 100 g and per serving against transparent **FSSAI / WHO / ICMR-NIN** thresholds (free sugars in teaspoons & % daily limit, sodium, saturated fat, trans fat, protein, whole grains/fibre) plus ingredient & INS-additive decoding (hidden sugars, palm oil/palmolein, refined wheat flour/maida, synthetic azo colours, artificial sweeteners, preservatives, flavour enhancers).
3. **Snap / Scan a Label:** Upload any food packet nutrition/ingredients photo (or paste ingredient text) to decode red flags and get an instant **Healthy Choice / Eat Occasionally / Limit** report card, with optional saving into the local SQLite catalog.
4. **Side-by-Side Product Battle & Healthier Alternatives:** Compare two products before buying (e.g. for grocery/quick-commerce carts or children's snacks) and discover cleaner, lower-sugar, additive-free swaps in the same category.

## 2. Repo structure
```
label-padhega-india/
├── AGENTS.md                 # this file
├── DESIGN.md                 # visual system (palette, fonts, components)
├── README.md
├── pyproject.toml            # uv-managed, Python 3.12
├── .env.example              # key names only, no values
├── lpi/
│   ├── schemas/              # pydantic v2 models (Product, HealthReport, Additive, ScanResult)
│   ├── ingest/               # Open Food Facts India dump/API loader, cache, normaliser, OCR, robots.py
│   ├── health/               # deterministic health scorer, INS additive wiki, ingredient parser, alternatives
│   ├── catalog/              # SQLite FTS5 Indian product catalog + ingestion + CSV/community import
│   ├── scanner/              # image OCR (RapidOCR + optional Gemini Vision extraction) -> HealthReport
│   ├── validate/             # numeric/unit/Indic normaliser & pure-Python consistency checks
│   └── cli.py                # `lpi` Typer CLI
├── web/                      # Consumer FastAPI + Jinja2 app
│   ├── app.py                # routes: /, /product/{barcode}, /scan, /compare, /additives, /contribute
│   ├── static/               # fonts, styles.css
│   └── templates/            # consumer HTML templates
├── data/
│   ├── raw/                  # cached source responses (gitignored except small samples)
│   ├── real/                 # normalised Indian product records & attribution
│   ├── catalog/              # SQLite product database (products.db)
│   └── licences/             # ATTRIBUTION.md
├── reports/                  # source audit, catalog nutrition stats
└── tests/                    # pytest suite (offline, deterministic, no paid calls in CI)
```

## 3. Coding conventions
- Python 3.12, `uv`, `ruff` (format + lint), `mypy --strict` on `lpi/schemas`, `lpi/health`, and `lpi/validate`.
- pydantic v2 for data models crossing module boundaries.
- Type hints everywhere and concise docstrings on public functions/classes.
- Money/nutrition quantities use `Decimal` (rounded consistently); nutrition values carry explicit units (`g`, `mg`, `kcal`, `kJ`).
- Keep modules focused (~300–450 lines max).
- Logging via `structlog` (avoid raw `print` outside CLI tools).
- Frontend strictly follows **DESIGN.md**: Haldi, Veg Green, Sindoor Red, Kattha Brown, Ruled-Line Blue, Fountain Ink, Newsprint Cream, Blackboard dark mode, Indian Noto/Baloo fonts, and accessible dot-vs-triangle shapes alongside colour.

## 4. Health & ground-truth rules (non-negotiable)
1. **Deterministic health verdicts:** Never let an LLM invent a health score, sugar teaspoon count, daily % limit, or additive risk rating. All scoring, threshold checks, and red/green flags are computed deterministically in `lpi/health/` from transparent FSSAI / WHO / ICMR-NIN rules.
2. **Optional AI role:** Vision/LLM models (if API keys exist in `.env`) may be used *only* as an optional OCR/text extraction assist in `lpi/scanner/` when reading a user-uploaded label photo—never to bypass rule-based scoring. Local `RapidOCR` works offline by default.
3. **Educational framing:** Present clear, evidence-backed label literacy and ingredient facts (e.g. `"18.4 g total sugar per 100 g (~1.4 tsp per 30 g serving)"`, `"Contains INS 102 Tartrazine — synthetic azo dye"`). Never diagnose diseases or make unverified medical claims.

## 5. Data provenance & scraping ethics
- **Primary open database: Open Food Facts (`en:india`).** ODbL 1.0 database, DbCL 1.0 contents, CC BY-SA images.
  - Prefer streaming the Hugging Face `openfoodfacts/product-database` Parquet dump filtered to `countries_tags` contains `en:india`.
  - Any live API call must send `User-Agent: LabelPadhegaIndia/0.2 (${LPI_CONTACT_EMAIL})` and respect rate limits + on-disk caching.
  - Maintain attribution in `data/licences/ATTRIBUTION.md` and UI footers.
- **Quick-commerce & retail sites (Blinkit, BigBasket, Zepto, Swiggy Instamart, Amazon.in, JioMart):** Off by default for automated scraping. Use `lpi/ingest/robots.py` to check `robots.txt` and respect ToS. Never bypass logins, CAPTCHAs, or anti-bot protections. Support manual product submission, photo label upload, and user-supplied CSV imports instead.
- **No PII:** Never store personal health records, phone numbers, or emails in public catalog records.

## 6. Testing & CI requirements
- `ruff format --check .`, `ruff check .`, `mypy --strict`, and `pytest -q` must pass before committing.
- **No network calls and no paid API calls in CI.** External HTTP/model calls must be mocked or fixture-backed in tests.

## 7. Secrets & API spend
- API keys belong only in `.env` (gitignored); `.env.example` holds key names only.
- Never print, log, or commit secrets. Keep optional paid model calls within the strict budget guardrails.
