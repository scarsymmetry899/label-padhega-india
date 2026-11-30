# Validation & Oracle Guarantees

## Non-Negotiable Ground-Truth Rule

**No LLM or VLM ever creates, edits, or validates a task's ground-truth answer.**

- **Synthetic tasks:** Computed deterministically in Python (`lpi/validate/oracle.py`) directly from the same `LabelSpec`, `BillSpec`, or `RxSpec` JSON that rendered the HTML/PNG.
- **Real-label anchors:** Derived exclusively from `fields_verified` in `data/real/verified.jsonl`, where Open Food Facts structured nutriments matched row-aligned RapidOCR extraction within `±2%` or `±0.1` unit across `>= 2` fields (with `0` disagreements) or were human-confirmed in `/review`.

## Verification Gates

1. **Schema Invariants (`lpi/schemas/`):**
   - Food labels enforce `added_sugars <= total_sugars <= carbs`, `sat_fat + trans_fat <= total_fat`, 14-digit FSSAI format, and `Decimal` precision.
   - Bills enforce exact half-up 2-decimal-place `CGST`, `SGST`, `round_off`, and `total` math plus valid mod-36 GSTIN check digits.
   - Prescriptions enforce `DEMO` registration numbers and specimen watermarks.
2. **DOM & BBox Round-Trip (`lpi/render/renderer.py`):**
   - `verify_render_roundtrip()` asserts every required value appears in Chromium's rendered `innerText` and every `[data-field]` bounding box lies inside `(0, 0, width, height)`.
3. **Perturbation Visibility Tracking (`lpi/perturb/pipeline.py`):**
   - After geometric warping (`rotation`, `perspective`, `crumple`) and masking (`occlusion`, `glare`, `blur`), `compute_visible_bboxes()` checks remaining unoccluded pixel area (`>= 55%`) and local contrast (`std >= 8.0`).
   - If any required field becomes illegible/occluded, `generator.py` deliberately flips the task to `AnswerType.UNANSWERABLE` (`"NOT_VISIBLE"`).
4. **Post-Generation Self-Consistency & Package Revalidation:**
   - `verify_task_consistency()` reloads each spec from JSON, computes the oracle twice, asserts determinism, and verifies visibility/unanswerable alignment.
   - `lpi validate` re-verifies `1,000` generated tasks (`0` oracle failures in `reports/validation-20261201.log`).
   - `packages/lpi-sample-v1/validation.log` records `300` packaged synthetic tasks re-verified with `0` failures, alongside SHA-256 checksums for every packaged file in `manifest.json`.
5. **Normalisers & Cited Threshold Rules (`lpi/validate/normalise.py`, `rules.yaml`):**
   - Handles Devanagari (`०-९`) and Telugu (`౦-౯`) numerals, decimal commas (`12,5g`), currency (`₹1,234.00`), unit conversions (`g<->mg`, `kcal<->kJ` via `4.184`), and additive aliases (`INS 322` = `E322` = `lecithin`).
   - Threshold questions cite UK FSA (2016) & WHO (2015) guidelines with access dates; draft WHO-SEARO entries carry `status: draft` and are programmatically excluded by `load_active_rules()`.
6. **Property-Based & Unit Tests (`tests/`):**
   - Hypothesis tests (`tests/test_oracle.py`) fuzz label sugar/energy, GST bill math, and Rx course totals across randomized decimals and integers.
