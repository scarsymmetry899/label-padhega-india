# lpi-sample-v1 — Label Padhega India Task Package

- **Total tasks:** 351 (300 synthetic, 51 real Open Food Facts anchors)
- **Seed:** `42`
- **Oracle validation:** `300` synthetic tasks re-verified with `0` failures (`validation.log`)

## Quick Load & Score

```bash
uv run lpi score --package packages/lpi-sample-v1 --predictions preds.jsonl
```

`preds.jsonl` expects one JSON object per line:
```json
{"task_id": "lpi-food-42-0000", "answer": 18.4, "unit": "g", "confidence": 0.92}
```

## Licences & Attribution
- Synthetic images & code: MIT License.
- Real-label data & images: Contains data from Open Food Facts (ODbL 1.0 / DbCL 1.0); images CC BY-SA 3.0+, © Open Food Facts contributors.
