# Label Padhega India — Progress Log

All timestamps in IST (UTC+5:30).

- **2026-11-30 21:35 IST — P0 (Setup):** Initialized repository scaffold, `.agents/rules/design.md`, `pyproject.toml` (Python 3.12 via `uv`), `Makefile`, `.env.example`, `.gitignore`, `LICENSE`, GitHub Actions CI, self-hosted OFL font fetcher + `font_torture.png` Playwright render, and strict Pydantic v2 schemas in `lpi/schemas/`.
- **2026-12-01 01:35 IST — P1 (Real-label ingestion):** Streamed Open Food Facts India Parquet (`242` normalised products, `200`-row committed sample in `data/real/`), fetched `150` nutrition panel images (`data/raw/images/`, gitignored) with CC BY-SA credits in `data/licences/ATTRIBUTION.md`, verified `51` via row-aligned RapidOCR (`191` routed to `needs_review.jsonl`), added `/review` FastAPI UI, audited `robots.txt`/ToS in `docs/source-audit.md` (OFF-only ethics posture), and emitted `reports/real_label_stats.md`. Note: live OFF API calls skipped until `LPI_CONTACT_EMAIL` is set in `.env`; bulk HF Parquet dump used instead.
