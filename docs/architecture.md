# Architecture — Label Padhega India

## Component Diagram

```mermaid
flowchart TB
  subgraph P1["1. Real-Label Lane (lpi/ingest)"]
    HF["Hugging Face OFF Parquet\n(HTTPRangeFile)"] --> DL["dump_loader.py"]
    API["OFF API v2/v3\n(RateLimiter + Cache)"] --> NORM["normalise.py\n(salt=2.5*Na, INS, units)"]
    DL --> NORM
    NORM --> IMG["images.py\n(<=150 CC BY-SA images)"]
    IMG --> OCR["ocr.py + verify.py\n(RapidOCR cross-check)"]
    OCR -->|conf >= 0.9| VER["data/real/verified.jsonl"]
    OCR -->|disagree/missing| REV["data/real/needs_review.jsonl\n-> /review UI"]
  end

  subgraph P2P4["2. Synthetic Visual Task Factory (lpi/generate, render, perturb, questions, validate)"]
    STAT["real_label_stats.md"] --> GEN["labels.py / bills.py / rx.py\n(seeded np.random.Generator)"]
    GEN --> REN["renderer.py (Playwright)\n10 HTML/CSS layouts + BBoxes"]
    REN --> PERT["perturb/pipeline.py\n10 transforms + occlusion mask"]
    PERT --> Q["questions/generator.py\n24 templates across 8 categories"]
    GEN --> ORA["validate/oracle.py\n(pure Python f(spec))"]
    Q --> ORA
  end

  subgraph P5P8["3. Package, Eval & Demo UI (lpi/diversity, package, evalh, web)"]
    ORA --> DED["diversity/metrics.py\n(pHash + RapidFuzz)"]
    VER --> PKG
    DED --> PKG["package/builder.py\n(lpi-sample-v1 <= 25 MB)"]
    PKG --> EV["evalh/runner.py + scorer.py\n(async + $10 cap + Merit List)"]
    PKG --> WEB["web/app.py\n(FastAPI + Jinja2)"]
    EV --> WEB
  end
```

## Module Responsibilities

| Package | Role | Key Invariant |
|---|---|---|
| `lpi/schemas/` | Strict Pydantic v2 models (`extra="forbid"`) | `Decimal` money/nutrition; tz-aware `Provenance` |
| `lpi/ingest/` | OFF Parquet/API ingestion, `robots.txt`, OCR verify | Real fields become answers only after verification |
| `lpi/generate/` | Seeded category-aware label, bill, and Rx samplers | Atwater `4P+4C+9F` (±8%) & GST mod-36 invariants |
| `lpi/render/` | Jinja2 HTML/CSS templates + Playwright `BatchRenderer` | Self-hosted OFL fonts; DOM round-trip check |
| `lpi/perturb/` | 10 deterministic CV transforms + bbox warps | Occluded required fields flip task to `NOT_VISIBLE` |
| `lpi/questions/` | YAML registry (24 templates) + deterministic builder | Configurable unanswerable rate + clean/perturbed twins |
| `lpi/validate/` | Model-free oracle, unit/digit normalisers, `rules.yaml` | `mypy --strict`; 0 LLM calls ever |
| `lpi/diversity/` | Exact + pHash/RapidFuzz dedupe + coverage metrics | Shannon entropy + 0-empty-cell coverage matrix |
| `lpi/evalh/` | Async REST adapters, disk cache, `$10` budget guard, scorer | Strict JSON parsing; rule-based Kalam remarks |
| `lpi/package/` | Reproducible bundle + SHA-256 `manifest.json` + `lpi score` | `packages/lpi-sample-v1` <= 25 MB |
| `web/` | 6-screen `DESIGN.md` FastAPI UI | Accessible, SVG bbox overlays, `/review` queue |
